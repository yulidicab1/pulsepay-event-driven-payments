"""Explicit, resumable secret maintenance; never invoked by startup/migrations.

An apply requires an external backup manifest from a separately verified restore.
The operator attestation is not a substitute for actually performing that restore.
"""

import argparse
import hashlib
import json
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import inspect, select, text

from app.core.secret_cipher import EncryptedSecret, SecretDecryptionError
from app.models.webhook import WebhookSigningKey
from app.repositories.webhook_repository import SigningMaterial
from app.services.webhook_endpoint_service import decrypt_material, load_cipher


def maintenance(
    session,
    cipher,
    *,
    action,
    apply=False,
    backup_manifest=None,
    after=None,
    batch_size=100,
):
    if (
        session.in_transaction()
        or action not in {"legacy", "reencrypt"}
        or not 1 <= batch_size <= 100
    ):
        raise RuntimeError("Invalid maintenance configuration.")
    with session.begin():
        if (
            session.bind.dialect.name != "postgresql"
            or session.scalar(text("SELECT version_num FROM alembic_version"))
            != "w001_secure_webhooks"
        ):
            raise RuntimeError("Unknown schema; an approved recovery plan is required.")
        schema = session.scalar(text("SELECT current_schema()"))
        database = session.scalar(text("SELECT current_database()"))
        if apply:
            try:
                manifest = json.loads(Path(backup_manifest).read_text())
                backup = Path(manifest["backup_file"])
                if (
                    manifest["database"] != database
                    or manifest["schema"] != schema
                    or manifest["restore_verified"] is not True
                    or hashlib.sha256(backup.read_bytes()).hexdigest()
                    != manifest["sha256"]
                ):
                    raise ValueError
            except (OSError, ValueError, TypeError, KeyError):
                raise RuntimeError(
                    "A matching verified backup manifest is required."
                ) from None
        changed = examined = 0
        checkpoint = after
        if action == "legacy":
            if "secret" not in {
                column["name"]
                for column in inspect(session.connection()).get_columns(
                    "webhook_endpoints"
                )
            }:
                return {"examined": 0, "changed": 0, "checkpoint": None}
            rows = session.execute(
                text(
                    "SELECT id,merchant_id,secret FROM webhook_endpoints WHERE (CAST(:after AS uuid) IS NULL OR id > CAST(:after AS uuid)) ORDER BY id LIMIT :limit FOR UPDATE"
                ),
                {"after": str(after) if after else None, "limit": batch_size},
            ).all()
            for row in rows:
                examined += 1
                checkpoint = str(row.id)
                if (
                    not row.secret
                    or not isinstance(row.secret, str)
                    or not 8 <= len(row.secret) <= 255
                ):
                    continue
                if session.scalar(
                    select(WebhookSigningKey.id)
                    .where(WebhookSigningKey.endpoint_id == row.id)
                    .limit(1)
                ):
                    continue
                if apply:
                    version = uuid5(
                        NAMESPACE_URL, "PulsePay/legacy-webhook-key/" + str(row.id)
                    )
                    encrypted = cipher.encrypt(
                        json.dumps(
                            {"key_version": str(version), "secret": row.secret},
                            sort_keys=True,
                        ),
                        merchant_id=row.merchant_id,
                        endpoint_id=row.id,
                    )
                    if (
                        decrypt_material(
                            cipher,
                            SigningMaterial(version, encrypted),
                            row.merchant_id,
                            row.id,
                        )
                        != row.secret
                    ):
                        raise SecretDecryptionError("Unable to decrypt secret.")
                    session.add(
                        WebhookSigningKey(
                            id=version,
                            merchant_id=row.merchant_id,
                            endpoint_id=row.id,
                            state="pending" if len(row.secret) >= 32 else "retired",
                            encryption_key_id=encrypted.key_id,
                            nonce=encrypted.nonce,
                            ciphertext=encrypted.ciphertext,
                            format_version=encrypted.version,
                        )
                    )
                changed += 1
        else:
            query = (
                select(WebhookSigningKey)
                .order_by(WebhookSigningKey.id)
                .limit(batch_size)
                .with_for_update()
            )
            if after is not None:
                query = query.where(WebhookSigningKey.id > UUID(str(after)))
            for key in session.scalars(query):
                examined += 1
                checkpoint = str(key.id)
                if not apply:
                    continue
                original = decrypt_material(
                    cipher,
                    SigningMaterial(
                        key.id,
                        EncryptedSecret(
                            key.encryption_key_id,
                            key.nonce,
                            key.ciphertext,
                            key.format_version,
                        ),
                    ),
                    key.merchant_id,
                    key.endpoint_id,
                )
                encrypted = cipher.encrypt(
                    json.dumps(
                        {"key_version": str(key.id), "secret": original}, sort_keys=True
                    ),
                    merchant_id=key.merchant_id,
                    endpoint_id=key.endpoint_id,
                )
                if encrypted.key_id == key.encryption_key_id:
                    continue
                if (
                    decrypt_material(
                        cipher,
                        SigningMaterial(key.id, encrypted),
                        key.merchant_id,
                        key.endpoint_id,
                    )
                    != original
                ):
                    raise SecretDecryptionError("Unable to decrypt secret.")
                key.encryption_key_id, key.nonce, key.ciphertext, key.format_version = (
                    encrypted.key_id,
                    encrypted.nonce,
                    encrypted.ciphertext,
                    encrypted.version,
                )
                changed += 1
        session.flush()
        return {"examined": examined, "changed": changed, "checkpoint": checkpoint}


def main():
    parser = argparse.ArgumentParser(
        description="Explicit webhook secret maintenance; dry-run by default."
    )
    parser.add_argument("action", choices=["legacy", "reencrypt"])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup-manifest", type=Path)
    parser.add_argument("--after", type=UUID)
    parser.add_argument("--batch-size", type=int, default=100)
    args = parser.parse_args()
    from app.core.config import settings
    from app.db.session import SessionLocal

    try:
        cipher = load_cipher(settings.webhook_keyring_file)
        with SessionLocal() as session:
            print(
                json.dumps(
                    maintenance(
                        session,
                        cipher,
                        action=args.action,
                        apply=args.apply,
                        backup_manifest=args.backup_manifest,
                        after=args.after,
                        batch_size=args.batch_size,
                    )
                )
            )
    except Exception:
        raise SystemExit(
            "Webhook maintenance could not complete safely; no secret values are reported."
        ) from None


if __name__ == "__main__":
    main()
