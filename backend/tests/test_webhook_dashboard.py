"""Dashboard contract: session/CSRF gates, bounded history and one-view recovery."""
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.payment import PaymentStatus
from app.models.webhook import WebhookDelivery, WebhookDeliveryAttempt
from app.schemas.webhook import WebhookAttemptItem
from app.services.webhook_sender import SendResult
from app.repositories.auth_repository import SqlAlchemyAuthRepository
from app.services.auth_service import AuthService
from test_webhooks import keyring, no_external_network, make_endpoint, queue_payment, deliver, FakeSender


@pytest.fixture
def dashboard_session(anon_client, db_session, merchant, keyring):
    AuthService(SqlAlchemyAuthRepository(db_session), settings).create_user(
        merchant.id, "synthetic-dashboard@example.com", "Synthetic-dashboard-password-2026!"
    )
    csrf = anon_client.get("/api/v1/auth/csrf").json()["csrf_token"]
    response = anon_client.post("/api/v1/auth/login", json={"email": "synthetic-dashboard@example.com", "password": "Synthetic-dashboard-password-2026!"},
        headers={"Origin": settings.public_origin, "X-CSRF-Token": csrf})
    assert response.status_code == 200
    return {"Origin": settings.public_origin, "X-CSRF-Token": response.json()["csrf_token"]}


@pytest.mark.parametrize("action", ["create", "settings", "rotate", "activate", "retry"])
@pytest.mark.parametrize("invalid", ["missing_csrf", "wrong_csrf", "missing_origin", "wrong_origin"])
def test_every_dashboard_mutation_requires_origin_and_csrf(anon_client, dashboard_session, action, invalid):
    endpoint, delivery = uuid4(), uuid4()
    paths = {
        "create": ("", {"url": "https://receiver.example.com/events"}),
        "settings": (f"/{endpoint}/settings", {"enabled": False}),
        "rotate": (f"/{endpoint}/rotate", {}),
        "activate": (f"/{endpoint}/activate", {"version": str(uuid4())}),
        "retry": (f"/deliveries/{delivery}/retry", None),
    }
    headers = dashboard_session.copy()
    if invalid == "missing_csrf": headers.pop("X-CSRF-Token")
    if invalid == "wrong_csrf": headers["X-CSRF-Token"] = "synthetic-invalid"
    if invalid == "missing_origin": headers.pop("Origin")
    if invalid == "wrong_origin": headers["Origin"] = "https://untrusted.example.com"
    path, body = paths[action]
    assert anon_client.post("/api/v1/webhook-endpoints" + path, json=body, headers=headers).status_code == 403


def test_history_pagination_and_public_projection(client, db_session, merchant, keyring):
    endpoint, _ = queue_payment(db_session, merchant.id, keyring)
    deliver(db_session, keyring, FakeSender())
    delivery = db_session.scalar(select(WebhookDelivery))
    for suffix in [f"/{endpoint.endpoint.id}/deliveries", f"/deliveries/{delivery.id}/attempts"]:
        path = "/api/v1/webhook-endpoints" + suffix
        first = client.get(path + "?limit=1&offset=0")
        assert first.status_code == 200 and len(first.json()) == 1
        assert client.get(path + "?limit=1&offset=1").json() == []
        for query in ["limit=0", "limit=101", "offset=-1", "offset=10001"]:
            assert client.get(path + "?" + query).status_code == 422
        assert first.headers["cache-control"] == "no-store"
        assert not {"secret", "ciphertext", "nonce", "body", "payload", "token", "merchant_id"}.intersection(first.json()[0])


def test_lost_pending_secret_requires_explicit_replacement(client, keyring):
    created = client.post("/api/v1/webhook-endpoints", json={"url": "https://receiver.example.com/events"}).json()
    path = "/api/v1/webhook-endpoints/" + created["id"]
    conflict = client.post(path + "/rotate", json={})
    assert conflict.status_code == 409 and created["secret"] not in conflict.text
    replacement = client.post(path + "/rotate", json={"replace_pending": True}).json()
    assert replacement["version"] != created["version"] and replacement["secret"] != created["secret"]
    assert client.post(path + "/activate", json={"version": created["version"]}).status_code == 404
    metadata = client.get(path)
    assert metadata.json()["pending_version"] == replacement["version"] and metadata.json()["active_version"] is None
    assert all(value not in metadata.text for value in [created["secret"], replacement["secret"]])


@pytest.mark.parametrize(
    "result,outcome,status,error_code",
    [
        (SendResult(204), "DELIVERED", "COMPLETED", None),
        (SendResult(400), "FAILED", "FAILED", "http_error"),
        (SendResult(error_code="delivery_unconfirmed"), "RETRY", "PENDING", "delivery_unconfirmed"),
    ],
)
def test_attempt_api_preserves_confirmed_failed_and_uncertain_evidence(
    client, db_session, merchant, keyring, result, outcome, status, error_code
):
    _, payment = queue_payment(db_session, merchant.id, keyring)
    deliver(db_session, keyring, FakeSender(result, session=db_session))
    delivery = db_session.scalar(select(WebhookDelivery))
    attempt = db_session.scalar(select(WebhookDeliveryAttempt))
    assert (delivery.status, attempt.outcome, attempt.response_status, attempt.error_code) == (
        status, outcome, result.status_code, error_code
    )

    response = client.get(f"/api/v1/webhook-endpoints/deliveries/{delivery.id}/attempts")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    record = response.json()[0]
    assert (record["outcome"], record["response_status"], record["error_code"]) == (
        outcome, result.status_code, error_code
    )
    db_session.refresh(payment)
    db_session.refresh(attempt)
    assert payment.status == PaymentStatus.COMPLETED
    assert (attempt.outcome, attempt.error_code) == (outcome, error_code)


def test_unknown_attempt_projection_retains_uncertainty_and_redacts_private_errors():
    from datetime import UTC, datetime
    from types import SimpleNamespace

    values = dict(number=1, outcome="UNKNOWN", response_status=None,
                  started_at=datetime.now(UTC), finished_at=datetime.now(UTC))
    for code in ("delivery_unconfirmed", "SYNTHETIC_PRIVATE_TRANSPORT_DETAIL"):
        record = WebhookAttemptItem.model_validate(SimpleNamespace(**values, error_code=code))
        public = record.model_dump(mode="json")
        assert public["outcome"] == "UNKNOWN" and public["response_status"] is None
        assert public["error_code"] == "delivery_unconfirmed"
        assert "SYNTHETIC_PRIVATE_TRANSPORT_DETAIL" not in str(public)
