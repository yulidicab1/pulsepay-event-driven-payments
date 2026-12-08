"""Merchant-owned endpoint management; AES master keys never enter the database."""

from dataclasses import dataclass, field
from datetime import timedelta
import base64
import json
from pathlib import Path
import secrets
from uuid import UUID, uuid4

from sqlalchemy import update

from app.core.secret_cipher import (
    EncryptedSecret,
    SecretCipher,
    SecretCipherError,
    SecretDecryptionError,
    SecretConfigurationError,
)
from app.domain.webhook_events import ALL_EVENT_TYPES
from app.models.webhook import WebhookDelivery, WebhookEndpoint, WebhookSigningKey
from app.repositories.webhook_repository import (
    SigningMaterial,
    SqlAlchemyWebhookRepository,
)
from app.services.webhook_target import canonical_url


class WebhookError(Exception):
    def __init__(
        self, message="Webhook operation could not be completed.", status_code=409
    ):
        super().__init__(message)
        self.status_code = status_code


def load_cipher(path: Path | None) -> SecretCipher:
    backend = Path(__file__).resolve().parents[2]
    project = backend.parent if backend.name == "backend" else backend
    if path is not None and Path(path).resolve().is_relative_to(project):
        raise SecretConfigurationError("Encryption key file must be external.")
    cipher = SecretCipher.from_key_file(path)
    # Distinct key IDs must represent independently generated AES key material.
    try:
        values = [
            base64.b64decode(value, validate=True)
            for value in json.loads(Path(path).read_text())["keys"].values()
        ]
        if len(set(values)) != len(values):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise SecretConfigurationError(
            "Encryption key configuration is invalid."
        ) from None
    return cipher


def decrypt_material(
    cipher: SecretCipher,
    material: SigningMaterial,
    merchant_id: UUID,
    endpoint_id: UUID,
) -> str:
    try:
        value = json.loads(
            cipher.decrypt(
                material.encrypted, merchant_id=merchant_id, endpoint_id=endpoint_id
            )
        )
        if (
            set(value) != {"key_version", "secret"}
            or value["key_version"] != str(material.id)
            or not isinstance(value["secret"], str)
            or not 8 <= len(value["secret"]) <= 255
        ):
            raise ValueError
        return value["secret"]
    except (ValueError, KeyError, TypeError):
        raise SecretDecryptionError("Unable to decrypt secret.") from None


@dataclass(frozen=True)
class RevealedCredential:
    endpoint: WebhookEndpoint
    version: UUID
    secret: str = field(repr=False)


class WebhookEndpointService:
    def __init__(
        self, repository: SqlAlchemyWebhookRepository, keyring_file: Path | None
    ):
        self.repository, self.keyring_file = repository, keyring_file

    def require(self, merchant_id, endpoint_id, *, lock=False):
        endpoint = self.repository.get_endpoint(merchant_id, endpoint_id, lock=lock)
        if endpoint is None:
            raise WebhookError("Webhook endpoint not found.", 404)
        return endpoint

    def _new_key(self, endpoint):
        cipher = load_cipher(self.keyring_file)
        try:
            version, secret = uuid4(), "whsec_" + secrets.token_urlsafe(32)
        except (OSError, ValueError):
            raise SecretCipherError("Unable to create signing credential.") from None
        encrypted = cipher.encrypt(
            json.dumps({"key_version": str(version), "secret": secret}, sort_keys=True),
            merchant_id=endpoint.merchant_id,
            endpoint_id=endpoint.id,
        )
        key = WebhookSigningKey(
            id=version,
            endpoint_id=endpoint.id,
            merchant_id=endpoint.merchant_id,
            state="pending",
            encryption_key_id=encrypted.key_id,
            nonce=encrypted.nonce,
            ciphertext=encrypted.ciphertext,
            format_version=encrypted.version,
        )
        # Authenticate the complete context before persisting/revealing anything.
        if not secrets.compare_digest(
            decrypt_material(
                cipher,
                SigningMaterial(version, encrypted),
                endpoint.merchant_id,
                endpoint.id,
            ),
            secret,
        ):
            raise SecretDecryptionError("Unable to decrypt secret.")
        self.repository.session.add(key)
        return key, secret

    def create(self, merchant_id, url, event_types):
        self.repository.lock_merchant(merchant_id)
        if len(self.repository.list_endpoints(merchant_id)) >= 20:
            raise WebhookError("Endpoint limit reached.")
        endpoint = WebhookEndpoint(
            id=uuid4(),
            merchant_id=merchant_id,
            url=canonical_url(url),
            event_types=event_types,
            enabled=False,
        )
        self.repository.session.add(endpoint)
        self.repository.session.flush()
        key, secret = self._new_key(endpoint)
        self.repository.session.commit()
        return RevealedCredential(endpoint, key.id, secret)

    def prepare_rotation(self, merchant_id, endpoint_id, *, replace_pending=False):
        endpoint = self.require(merchant_id, endpoint_id, lock=True)
        pending = [
            key
            for key in self.repository.keys(merchant_id, endpoint_id)
            if key.state == "pending"
        ]
        if pending and not replace_pending:
            raise WebhookError(
                "A pending key already exists; replace it explicitly if its response was lost."
            )
        for key in pending:
            key.state = "retired"
        self.repository.session.flush()
        key, secret = self._new_key(endpoint)
        self.repository.session.commit()
        return RevealedCredential(endpoint, key.id, secret)

    def activate(self, merchant_id, endpoint_id, version, *, overlap_seconds=86400):
        if type(overlap_seconds) is not int or not 0 <= overlap_seconds <= 86400:
            raise WebhookError("Invalid rotation overlap.", 422)
        endpoint = self.require(merchant_id, endpoint_id, lock=True)
        keys = self.repository.keys(merchant_id, endpoint_id)
        pending = next(
            (key for key in keys if key.id == version and key.state == "pending"), None
        )
        if pending is None:
            raise WebhookError("Pending key not found.", 404)
        cipher = load_cipher(self.keyring_file)
        decrypt_material(
            cipher,
            SigningMaterial(
                pending.id,
                EncryptedSecret(
                    pending.encryption_key_id,
                    pending.nonce,
                    pending.ciphertext,
                    pending.format_version,
                ),
            ),
            merchant_id,
            endpoint_id,
        )
        now = self.repository.now()
        for key in keys:
            if key.state == "previous":
                key.state, key.valid_until = "retired", None
            elif key.state == "active":
                key.state = "previous" if overlap_seconds else "retired"
                key.valid_until = (
                    now + timedelta(seconds=overlap_seconds)
                    if overlap_seconds
                    else None
                )
        self.repository.session.flush()
        pending.state = "active"
        self.repository.session.commit()
        return endpoint

    def configure(self, merchant_id, endpoint_id, *, enabled, event_types=None):
        endpoint = self.require(merchant_id, endpoint_id, lock=True)
        if enabled:
            canonical_url(endpoint.url)
            cipher = load_cipher(self.keyring_file)
            active = next(
                (
                    key
                    for key in self.repository.keys(merchant_id, endpoint_id)
                    if key.state == "active"
                ),
                None,
            )
            if active is None:
                raise WebhookError("Activate a signing key first.")
            decrypt_material(
                cipher,
                SigningMaterial(
                    active.id,
                    EncryptedSecret(
                        active.encryption_key_id,
                        active.nonce,
                        active.ciphertext,
                        active.format_version,
                    ),
                ),
                merchant_id,
                endpoint_id,
            )
            self.repository.session.execute(
                update(WebhookDelivery)
                .where(
                    WebhookDelivery.endpoint_id == endpoint_id,
                    WebhookDelivery.merchant_id == merchant_id,
                    WebhookDelivery.blocked_reason.in_(
                        [
                            "signing_key_unavailable",
                            "unsafe_target",
                            "tls_verification_failed",
                        ]
                    ),
                )
                .values(blocked_reason=None)
            )
        endpoint.enabled = enabled
        if event_types is not None:
            endpoint.event_types = event_types
        self.repository.session.commit()
        return endpoint

    def retry(self, merchant_id, delivery_id):
        delivery = self.repository.get_delivery(merchant_id, delivery_id, lock=True)
        if delivery is None:
            raise WebhookError("Webhook delivery not found.", 404)
        if (
            delivery.status != "FAILED"
            or delivery.contract_version != 1
            or delivery.attempts >= 20
        ):
            raise WebhookError("Delivery is not eligible for retry.")
        now = self.repository.now()
        from app.repositories.webhook_repository import utc

        if (now - utc(delivery.updated_at)).total_seconds() < 30:
            raise WebhookError("Wait before retrying this delivery.", 429)
        delivery.status, delivery.available_at, delivery.manual_retry = (
            "PENDING",
            now,
            True,
        )
        delivery.blocked_reason = None
        self.repository.session.commit()
        return delivery
