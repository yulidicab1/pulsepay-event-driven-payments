from datetime import UTC, datetime
import socket

import pytest
from sqlalchemy import select, text

from app.api.deps import build_worker_service
from app.core.secret_cipher import SecretCipher
from app.models.payment import Payment, PaymentStatus
from app.models.webhook import WebhookDelivery
from app.repositories import SqlAlchemyPaymentRepository
from app.repositories.webhook_repository import SqlAlchemyWebhookRepository
from app.services.webhook_service import WebhookEnqueuer
from test_queue_concurrency import pg_engine, session_factory
from test_postgres_stripe import migrated, owner, stripe_payment, ACCOUNT
from test_stripe_recovery import Provider, worker
from test_webhooks import keyring, make_endpoint, deliver, FakeSender
from test_webhook_concurrency import seeded, claim


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(
        socket.socket,
        "connect",
        lambda *args: pytest.fail("External connection attempted"),
    )


def test_crash_after_financial_commit_does_not_lose_notification(migrated, keyring):
    mid, eid, did, pid = seeded(migrated, keyring)
    # All creating sessions are closed. A new process/session sees durable outbox.
    with migrated() as session:
        assert session.get(Payment, pid).status == PaymentStatus.COMPLETED
        assert session.get(WebhookDelivery, did).status == "PENDING"
        session.commit()
        sender = FakeSender(session=session)
        assert deliver(session, keyring, sender).delivered == 1
        assert session.get(Payment, pid).status == PaymentStatus.COMPLETED


def test_receiver_deduplicates_lost_response_and_restart(migrated, keyring):
    _, _, did, _ = seeded(migrated, keyring)
    effects = set()
    bodies = []

    class Receiver(FakeSender):
        def send(self, **params):
            effects.add(params["headers"]["X-PulsePay-Event-Id"])
            bodies.append(params["body"])
            from app.services.webhook_sender import SendResult

            return (
                SendResult(error_code="delivery_unconfirmed")
                if len(bodies) == 1
                else SendResult(200)
            )

    receiver = Receiver()
    with migrated() as session:
        assert deliver(session, keyring, receiver).retried == 1
    with migrated.begin() as session:
        session.execute(
            text(
                "UPDATE webhook_deliveries SET available_at=clock_timestamp()-interval '1 second' WHERE id=:id"
            ),
            {"id": did},
        )
    with migrated() as session:
        assert deliver(session, keyring, receiver).delivered == 1
    assert len(effects) == 1 and len(bodies) == 2 and bodies[0] == bodies[1]


def test_stripe_terminal_result_and_webhook_outbox_are_atomic(migrated, keyring):
    with migrated() as session:
        mid = owner(session)
        make_endpoint(session, mid, keyring)
        payment = stripe_payment(session, mid)
        payment_id = payment.id
    provider = Provider()
    with migrated() as session:
        service = worker(session, provider)
        service.webhook_enqueuer = WebhookEnqueuer(
            repository=SqlAlchemyWebhookRepository(session)
        )
        assert service.process_available_events().completed == 1
    with migrated() as session:
        assert session.get(Payment, payment_id).status == PaymentStatus.COMPLETED
        delivery = session.scalar(select(WebhookDelivery))
        assert delivery.payment_id == payment_id
        assert delivery.payload["event_type"] == "payment.completed"


def test_failed_outbox_insert_rolls_back_stripe_result_and_can_recover(
    migrated, keyring
):
    with migrated() as session:
        mid = owner(session)
        make_endpoint(session, mid, keyring)
        payment = stripe_payment(session, mid)
        payment_id = payment.id
    provider = Provider()

    class Broken:
        def enqueue_payment(self, payment):
            raise RuntimeError("Synthetic database interruption")

    with migrated() as session:
        service = worker(session, provider)
        service.webhook_enqueuer = Broken()
        with pytest.raises(RuntimeError, match="Synthetic"):
            service.process_available_events()
    with migrated() as session:
        payment = session.get(Payment, payment_id)
        assert (
            payment.status == PaymentStatus.PROCESSING
            and payment.provider_state == "in_flight"
            and session.scalar(select(WebhookDelivery)) is None
        )
        session.execute(
            text(
                "UPDATE payments SET provider_lease_until=clock_timestamp()-interval '1 second' WHERE id=:id"
            ),
            {"id": payment_id},
        )
        session.commit()
        service = worker(session, provider)
        service.webhook_enqueuer = WebhookEnqueuer(
            repository=SqlAlchemyWebhookRepository(session)
        )
        assert service.process_available_events().completed == 1
        assert session.scalar(select(WebhookDelivery)).payment_id == payment_id


def test_retry_limit_and_disable_preserve_financial_state(migrated, keyring):
    mid, eid, did, pid = seeded(migrated, keyring)
    from app.services.webhook_endpoint_service import WebhookEndpointService
    from app.services.webhook_sender import SendResult

    with migrated() as session:
        service = WebhookEndpointService(SqlAlchemyWebhookRepository(session), keyring)
        service.configure(mid, eid, enabled=False)
    assert claim(migrated) is None
    with migrated() as session:
        WebhookEndpointService(SqlAlchemyWebhookRepository(session), keyring).configure(
            mid, eid, enabled=True
        )
        assert (
            deliver(
                session, keyring, FakeSender(SendResult(503)), max_attempts=1
            ).failed
            == 1
        )
        delivery = session.get(WebhookDelivery, did)
        assert (
            delivery.status == "FAILED"
            and delivery.last_error == "retry_budget_exhausted"
        )
        assert session.get(Payment, pid).status == PaymentStatus.COMPLETED
