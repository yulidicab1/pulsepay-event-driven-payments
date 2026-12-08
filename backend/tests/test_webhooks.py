"""Synthetic outgoing-webhook contract, privacy, rotation and outbox tests."""

import base64
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
import socket
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.api.deps import build_payment_service, build_worker_service
from app.core.config import settings
from app.core.secret_cipher import SecretCipher, SecretDecryptionError
from app.models.payment import Payment, PaymentStatus
from app.models.webhook import (
    WebhookDelivery,
    WebhookDeliveryAttempt,
    WebhookSigningKey,
)
from app.repositories.webhook_repository import (
    SigningMaterial,
    SqlAlchemyWebhookRepository,
)
from app.services.webhook_endpoint_service import (
    WebhookEndpointService,
    decrypt_material,
    load_cipher,
)
from app.services.webhook_sender import SendResult, WebhookSender
from app.services.webhook_service import WebhookDeliveryService, WebhookEnqueuer
from app.services.webhook_signing import (
    build_signature,
    signature_header_value,
    verify_signature,
)
from test_postgres_auth import payment_payload


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Webhook test attempted an external connection")

    monkeypatch.setattr(socket.socket, "connect", forbidden)


@pytest.fixture
def keyring(tmp_path, monkeypatch):
    path = tmp_path / "synthetic-keyring.json"
    path.write_text(
        json.dumps(
            {
                "active_key_id": "synthetic-aes-1",
                "keys": {
                    "synthetic-aes-1": base64.b64encode(bytes(range(32))).decode(),
                    "synthetic-aes-2": base64.b64encode(bytes(range(32, 64))).decode(),
                },
            }
        )
    )
    monkeypatch.setattr(settings, "webhook_keyring_file", path)
    return path


class FakeSender(WebhookSender):
    def __init__(self, result=SendResult(200), session=None):
        self.result, self.calls, self.session = result, [], session

    def send(self, **params):
        if self.session is not None:
            assert not self.session.in_transaction()
        self.calls.append(params)
        return self.result


def make_endpoint(session, merchant_id, keyring, enabled=True):
    svc = WebhookEndpointService(SqlAlchemyWebhookRepository(session), keyring)
    revealed = svc.create(merchant_id, "https://merchant.example.com/hook", [])
    svc.activate(merchant_id, revealed.endpoint.id, revealed.version)
    if enabled:
        svc.configure(merchant_id, revealed.endpoint.id, enabled=True)
    return revealed


def queue_payment(session, merchant_id, keyring):
    endpoint = make_endpoint(session, merchant_id, keyring)
    payment = build_payment_service(session).create_payment(
        payment_payload("synthetic-webhook"), merchant_id=merchant_id
    )
    build_worker_service(session).process_available_events()
    return endpoint, payment


def deliver(session, keyring, sender, **kwargs):
    return WebhookDeliveryService(
        repository=SqlAlchemyWebhookRepository(session),
        sender=sender,
        cipher=load_cipher(keyring),
        **kwargs,
    ).process_pending_deliveries(batch_size=1)


def test_api_secret_is_only_revealed_once_and_only_ciphertext_is_stored(
    client, db_session, keyring, caplog
):
    response = client.post(
        "/api/v1/webhook-endpoints", json={"url": "https://merchant.example.com/hook"}
    )
    assert response.status_code == 201
    body = response.json()
    secret = body["secret"]
    assert (
        len(secret) >= 48
        and body["enabled"] is False
        and response.headers["cache-control"] == "no-store"
    )
    for path in ["", "/" + body["id"]]:
        listing = client.get("/api/v1/webhook-endpoints" + path)
        assert (
            listing.status_code == 200
            and secret not in listing.text
            and '"secret"' not in listing.text
        )
        assert (
            "ciphertext" not in listing.text and "encryption_key_id" not in listing.text
        )
    key = db_session.get(WebhookSigningKey, UUID(body["version"]))
    assert (
        secret.encode() not in key.ciphertext
        and key.encryption_key_id == "synthetic-aes-1"
        and len(key.nonce) == 12
    )
    assert secret not in caplog.text


def test_api_rejects_weak_client_secrets_and_unsafe_input(client, keyring):
    for payload in [
        {"url": "https://merchant.example.com/hook", "secret": "weak"},
        {"url": "http://merchant.example.com/hook"},
        {"url": "https://127.0.0.1/hook"},
        {"url": "https://merchant.example.com/hook", "event_types": ["private.event"]},
    ]:
        assert client.post("/api/v1/webhook-endpoints", json=payload).status_code == 422


def test_missing_keyring_fails_closed_without_raw_errors(client, monkeypatch):
    monkeypatch.setattr(settings, "webhook_keyring_file", None)
    response = client.post(
        "/api/v1/webhook-endpoints", json={"url": "https://merchant.example.com/hook"}
    )
    assert (
        response.status_code == 503 and "configuration is unavailable" in response.text
    )


def test_cookie_management_requires_origin_and_csrf(
    anon_client, db_session, merchant, keyring
):
    from app.repositories.auth_repository import SqlAlchemyAuthRepository
    from app.services.auth_service import AuthService

    AuthService(SqlAlchemyAuthRepository(db_session), settings).create_user(
        merchant.id,
        "synthetic-webhook-owner@example.com",
        "Synthetic-cookie-password-2026!",
    )
    csrf = anon_client.get("/api/v1/auth/csrf").json()["csrf_token"]
    response = anon_client.post(
        "/api/v1/auth/login",
        json={
            "email": "synthetic-webhook-owner@example.com",
            "password": "Synthetic-cookie-password-2026!",
        },
        headers={"Origin": settings.public_origin, "X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    data = {"url": "https://merchant.example/hook"}
    assert anon_client.post("/api/v1/webhook-endpoints", json=data).status_code == 403
    token = response.json()["csrf_token"]
    assert (
        anon_client.post(
            "/api/v1/webhook-endpoints",
            json=data,
            headers={"Origin": "https://foreign.example", "X-CSRF-Token": token},
        ).status_code
        == 403
    )
    created = anon_client.post(
        "/api/v1/webhook-endpoints",
        json=data,
        headers={"Origin": settings.public_origin, "X-CSRF-Token": token},
    )
    assert created.status_code == 201
    assert (
        anon_client.post(
            "/api/v1/webhook-endpoints/" + created.json()["id"] + "/rotate", json={}
        ).status_code
        == 403
    )


def test_tenant_ids_are_not_accessible_through_api(
    client, db_session, merchant, keyring
):
    from app.models.payment import Merchant

    other = Merchant(name="Synthetic other")
    db_session.add(other)
    db_session.commit()
    foreign = make_endpoint(db_session, other.id, keyring)
    endpoint_id = str(foreign.endpoint.id)
    for suffix in ["", "/deliveries"]:
        assert (
            client.get("/api/v1/webhook-endpoints/" + endpoint_id + suffix).status_code
            == 404
        )
    for action, data in [
        ("settings", {"enabled": False}),
        ("rotate", {}),
        ("activate", {"version": str(foreign.version)}),
    ]:
        assert (
            client.post(
                f"/api/v1/webhook-endpoints/{endpoint_id}/{action}", json=data
            ).status_code
            == 404
        )


def test_rotation_preserves_active_key_until_explicit_activation(
    db_session, merchant, keyring
):
    first = make_endpoint(db_session, merchant.id, keyring)
    svc = WebhookEndpointService(SqlAlchemyWebhookRepository(db_session), keyring)
    second = svc.prepare_rotation(merchant.id, first.endpoint.id)
    assert db_session.get(WebhookSigningKey, first.version).state == "active"
    from app.services.webhook_endpoint_service import WebhookError

    with pytest.raises(WebhookError):
        svc.prepare_rotation(merchant.id, first.endpoint.id)
    db_session.rollback()
    svc.activate(merchant.id, first.endpoint.id, second.version, overlap_seconds=300)
    assert db_session.get(WebhookSigningKey, first.version).state == "previous"
    assert db_session.get(WebhookSigningKey, second.version).state == "active"
    third = svc.prepare_rotation(merchant.id, first.endpoint.id)
    svc.activate(merchant.id, first.endpoint.id, third.version, overlap_seconds=0)
    assert (
        db_session.get(WebhookSigningKey, first.version).state
        == db_session.get(WebhookSigningKey, second.version).state
        == "retired"
    )


def test_encrypted_secret_rejects_cross_tenant_endpoint_and_signing_version(
    db_session, merchant, keyring
):
    endpoint = make_endpoint(db_session, merchant.id, keyring)
    key = db_session.get(WebhookSigningKey, endpoint.version)
    from app.core.secret_cipher import EncryptedSecret

    material = SigningMaterial(
        key.id, EncryptedSecret(key.encryption_key_id, key.nonce, key.ciphertext)
    )
    cipher = load_cipher(keyring)
    assert (
        decrypt_material(cipher, material, merchant.id, endpoint.endpoint.id)
        == endpoint.secret
    )
    for mid, eid, m in [
        (uuid4(), endpoint.endpoint.id, material),
        (merchant.id, uuid4(), material),
        (merchant.id, endpoint.endpoint.id, replace(material, id=uuid4())),
    ]:
        with pytest.raises(SecretDecryptionError):
            decrypt_material(cipher, m, mid, eid)


def test_outbox_commits_before_http_and_preserves_body_across_retry(
    db_session, merchant, keyring
):
    endpoint, payment = queue_payment(db_session, merchant.id, keyring)
    row = db_session.scalar(select(WebhookDelivery))
    before = (row.id, row.event_id, row.body, row.payload)
    WebhookEnqueuer(repository=SqlAlchemyWebhookRepository(db_session)).enqueue_payment(
        payment
    )
    db_session.commit()
    assert len(list(db_session.scalars(select(WebhookDelivery)))) == 1
    db_session.commit()
    sender = FakeSender(SendResult(error_code="delivery_unconfirmed"), db_session)
    assert deliver(db_session, keyring, sender).retried == 1
    row.available_at = datetime(2000, 1, 1, tzinfo=UTC)
    db_session.commit()
    success = FakeSender(session=db_session)
    assert deliver(db_session, keyring, success).delivered == 1
    db_session.refresh(row)
    assert (row.id, row.event_id, row.body, row.payload) == before
    assert sender.calls[0]["body"] == success.calls[0]["body"] == row.body.encode()
    for call in [sender.calls[0], success.calls[0]]:
        assert verify_signature(
            [endpoint.secret],
            call["headers"]["X-PulsePay-Signature"],
            call["body"],
            str(row.event_id),
        )
    assert len(list(db_session.scalars(select(WebhookDeliveryAttempt)))) == 2
    assert db_session.get(Payment, payment.id).status == PaymentStatus.COMPLETED


@pytest.mark.parametrize(
    "status,expected",
    [
        (200, "delivered"),
        (204, "delivered"),
        (301, "failed"),
        (400, "failed"),
        (401, "failed"),
        (408, "retried"),
        (429, "retried"),
        (500, "retried"),
        (503, "retried"),
    ],
)
def test_http_outcomes_never_change_payment_state(
    db_session, merchant, keyring, status, expected
):
    _, payment = queue_payment(db_session, merchant.id, keyring)
    result = deliver(db_session, keyring, FakeSender(SendResult(status)))
    assert (
        getattr(result, expected) == 1
        and db_session.get(Payment, payment.id).status == PaymentStatus.COMPLETED
    )


def test_corrupt_secret_blocks_without_http(db_session, merchant, keyring):
    endpoint, _ = queue_payment(db_session, merchant.id, keyring)
    key = db_session.get(WebhookSigningKey, endpoint.version)
    key.ciphertext = bytes([key.ciphertext[0] ^ 1]) + key.ciphertext[1:]
    db_session.commit()
    sender = FakeSender()
    assert deliver(db_session, keyring, sender).blocked == 1 and not sender.calls


def test_real_rotation_signs_with_both_keys_then_excludes_expired_key(
    db_session, merchant, keyring
):
    endpoint, payment = queue_payment(db_session, merchant.id, keyring)
    svc = WebhookEndpointService(SqlAlchemyWebhookRepository(db_session), keyring)
    pending = svc.prepare_rotation(merchant.id, endpoint.endpoint.id)
    svc.activate(
        merchant.id, endpoint.endpoint.id, pending.version, overlap_seconds=300
    )
    sender = FakeSender(SendResult(503))
    assert deliver(db_session, keyring, sender).retried == 1
    call = sender.calls[0]
    event_id = call["headers"]["X-PulsePay-Event-Id"]
    assert verify_signature(
        [endpoint.secret],
        call["headers"]["X-PulsePay-Signature"],
        call["body"],
        event_id,
    )
    assert verify_signature(
        [pending.secret],
        call["headers"]["X-PulsePay-Signature"],
        call["body"],
        event_id,
    )
    old = db_session.get(WebhookSigningKey, endpoint.version)
    old.valid_until = datetime(2000, 1, 1, tzinfo=UTC)
    row = db_session.scalar(select(WebhookDelivery))
    row.available_at = datetime(2000, 1, 1, tzinfo=UTC)
    db_session.commit()
    sender = FakeSender()
    assert deliver(db_session, keyring, sender).delivered == 1
    call = sender.calls[0]
    assert not verify_signature(
        [endpoint.secret],
        call["headers"]["X-PulsePay-Signature"],
        call["body"],
        event_id,
    )
    assert verify_signature(
        [pending.secret],
        call["headers"]["X-PulsePay-Signature"],
        call["body"],
        event_id,
    )


@pytest.mark.parametrize(
    "change", ["body", "event", "timestamp", "signature", "expired", "future"]
)
def test_verification_rejects_tampering_and_stale_timestamps(change):
    event = str(uuid4())
    body = json.dumps(
        {"id": event, "version": 1, "text": "España 日本語"}, ensure_ascii=False
    ).encode()
    secret = "synthetic-signing-secret"
    header = signature_header_value(secret, "1700000000", body)
    now = 1700000000
    assert verify_signature([secret], header, body, event, now=now)
    if change == "body":
        body += b" "
    elif change == "event":
        event = str(uuid4())
    elif change == "timestamp":
        header = header.replace("t=1700000000", "t=1700000001")
    elif change == "signature":
        header = header[:-1] + ("0" if header[-1] != "0" else "1")
    elif change == "expired":
        now += 301
    else:
        now -= 301
    assert not verify_signature([secret], header, body, event, now=now)


def test_hmac_uses_constant_comparison_for_all_keys(monkeypatch):
    import hmac

    calls = []
    compare = hmac.compare_digest
    monkeypatch.setattr(
        hmac, "compare_digest", lambda a, b: calls.append(1) or compare(a, b)
    )
    event = str(uuid4())
    body = json.dumps({"id": event, "version": 1}).encode()
    header = (
        signature_header_value("synthetic-old", "1700000000", body)
        + ",v1="
        + build_signature("synthetic-new", "1700000000", body)
    )
    assert verify_signature(
        ["synthetic-old", "synthetic-new"], header, body, event, now=1700000000
    )
    assert len(calls) == 4


@pytest.mark.parametrize(
    "result",
    [
        SendResult(),
        SendResult(error_code="SYNTHETIC_PRIVATE_ERROR"),
        SendResult(999),
        None,
    ],
)
def test_malformed_transport_outcomes_are_controlled(
    db_session, merchant, keyring, result
):
    queue_payment(db_session, merchant.id, keyring)
    sender = FakeSender(result)
    assert deliver(db_session, keyring, sender).retried == 1
    delivery = db_session.scalar(select(WebhookDelivery))
    assert delivery.last_error in {"delivery_unconfirmed", "invalid_response"}
    assert "SYNTHETIC_PRIVATE_ERROR" not in str(delivery.last_error)


def test_signing_entropy_failure_has_controlled_private_response(
    client, keyring, monkeypatch
):
    import app.services.webhook_endpoint_service as module

    def fail(*args):
        raise OSError("SYNTHETIC_PRIVATE_ENTROPY_FAILURE")

    monkeypatch.setattr(module.secrets, "token_urlsafe", fail)
    response = client.post(
        "/api/v1/webhook-endpoints", json={"url": "https://merchant.example/hook"}
    )
    assert (
        response.status_code == 503
        and "SYNTHETIC_PRIVATE_ENTROPY_FAILURE" not in response.text
    )
