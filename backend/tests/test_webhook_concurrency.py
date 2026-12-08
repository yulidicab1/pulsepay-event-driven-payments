from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import socket
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models.webhook import (
    WebhookDelivery,
    WebhookDeliveryAttempt,
    WebhookSigningKey,
)
from app.repositories.webhook_repository import SqlAlchemyWebhookRepository
from test_queue_concurrency import pg_engine, session_factory
from test_postgres_stripe import migrated, owner
from test_webhooks import keyring, queue_payment, FakeSender, deliver


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(
        socket.socket,
        "connect",
        lambda *args: pytest.fail("External connection attempted"),
    )


def seeded(factory, keyring):
    with factory() as session:
        merchant_id = owner(session)
        endpoint, payment = queue_payment(session, merchant_id, keyring)
        delivery = session.scalar(select(WebhookDelivery))
        return merchant_id, endpoint.endpoint.id, delivery.id, payment.id


def claim(factory):
    with factory() as session:
        operation = SqlAlchemyWebhookRepository(session).claim(
            lease_seconds=60, max_attempts=8, max_age_seconds=86400
        )
        assert not session.in_transaction()
        return operation


def test_workers_claim_one_durable_attempt(migrated, keyring):
    seeded(migrated, keyring)
    with ThreadPoolExecutor(max_workers=6) as pool:
        operations = list(pool.map(lambda _: claim(migrated), range(6)))
    assert sum(operation is not None for operation in operations) == 1
    with migrated() as session:
        assert len(list(session.scalars(select(WebhookDeliveryAttempt)))) == 1


def test_concurrent_rotations_create_one_pending_version(migrated, keyring):
    mid, eid, _, _ = seeded(migrated, keyring)
    from app.services.webhook_endpoint_service import (
        WebhookEndpointService,
        WebhookError,
    )

    def rotate(_):
        with migrated() as session:
            try:
                WebhookEndpointService(
                    SqlAlchemyWebhookRepository(session), keyring
                ).prepare_rotation(mid, eid)
                return True
            except WebhookError:
                return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(rotate, range(4))) == 1
    with migrated() as session:
        assert (
            len(
                list(
                    session.scalars(
                        select(WebhookSigningKey).where(
                            WebhookSigningKey.endpoint_id == eid,
                            WebhookSigningKey.state == "pending",
                        )
                    )
                )
            )
            == 1
        )


def test_expired_lease_is_reclaimed_and_stale_result_cannot_overwrite(
    migrated, keyring
):
    seeded(migrated, keyring)
    first = claim(migrated)
    with migrated.begin() as session:
        session.execute(
            text(
                "UPDATE webhook_deliveries SET lease_until=clock_timestamp()-interval '1 second' WHERE id=:id"
            ),
            {"id": first.delivery_id},
        )
    second = claim(migrated)
    assert second.token != first.token and second.attempt == 2
    with migrated() as session:
        repo = SqlAlchemyWebhookRepository(session)
        assert repo.finish(first, outcome="DELIVERED", response_status=200) is None
        assert (
            repo.finish(second, outcome="DELIVERED", response_status=200) == "DELIVERED"
        )
        assert (
            repo.finish(
                first, outcome="FAILED", error_code="http_error", response_status=500
            )
            is None
        )
        assert session.get(WebhookDeliveryAttempt, first.token).outcome == "UNKNOWN"
        assert session.get(WebhookDelivery, first.delivery_id).status == "COMPLETED"


def test_database_rejects_foreign_owner_nonce_reuse_and_event_mutation(
    migrated, keyring
):
    mid, eid, did, pid = seeded(migrated, keyring)
    with migrated() as session:
        key = session.scalar(select(WebhookSigningKey))
        values = {
            "id": uuid4(),
            "endpoint_id": eid,
            "merchant_id": mid,
            "state": "retired",
            "encryption_key_id": key.encryption_key_id,
            "nonce": key.nonce,
            "ciphertext": key.ciphertext,
            "format_version": 1,
        }
        session.add(WebhookSigningKey(**values))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        other = owner(session)
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO webhook_deliveries(id,endpoint_id,merchant_id,event_type,payload,contract_version,status,attempts,manual_retry) VALUES(:id,:eid,:other,'payment.completed','{}',0,'PENDING',0,false)"
                ),
                {"other": other, "id": uuid4(), "eid": eid},
            )
            session.commit()
        session.rollback()
        with pytest.raises(Exception, match="Immutable webhook event evidence"):
            session.execute(
                text("UPDATE webhook_deliveries SET body='{}' WHERE id=:id"),
                {"id": did},
            )
            session.commit()
        session.rollback()
        assert session.get(WebhookDelivery, did).body != "{}"


def test_final_attempt_and_delivery_evidence_cannot_be_deleted(migrated, keyring):
    seeded(migrated, keyring)
    operation = claim(migrated)
    with migrated() as session:
        SqlAlchemyWebhookRepository(session).finish(
            operation, outcome="DELIVERED", response_status=204
        )
        for statement in [
            "DELETE FROM webhook_deliveries",
            "DELETE FROM webhook_delivery_attempts",
            "TRUNCATE webhook_deliveries CASCADE",
            "UPDATE webhook_delivery_attempts SET outcome='FAILED'",
            "UPDATE webhook_deliveries SET status='FAILED'",
        ]:
            with pytest.raises(Exception, match="Immutable webhook|recovery plan"):
                session.execute(text(statement))
                session.commit()
            session.rollback()
        assert session.get(WebhookDelivery, operation.delivery_id).status == "COMPLETED"


def test_stale_identity_map_cannot_bypass_fencing(migrated, keyring):
    seeded(migrated, keyring)
    with migrated() as stale:
        repo = SqlAlchemyWebhookRepository(stale)
        first = repo.claim(lease_seconds=60, max_attempts=8, max_age_seconds=86400)
        held = stale.get(WebhookDelivery, first.delivery_id)
        assert held.execution_token == first.token
        stale.commit()
        with migrated.begin() as other:
            other.execute(
                text(
                    "UPDATE webhook_deliveries SET lease_until=clock_timestamp()-interval '1 second' WHERE id=:id"
                ),
                {"id": first.delivery_id},
            )
        second = claim(migrated)
        assert second.token != first.token
        assert held.execution_token == first.token
        assert repo.finish(first, outcome="DELIVERED", response_status=200) is None
        with migrated() as check:
            current = check.get(WebhookDelivery, first.delivery_id)
            assert (
                current.execution_token == second.token
                and current.status == "PROCESSING"
            )
