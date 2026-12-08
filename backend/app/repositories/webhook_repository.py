"""Tenant-scoped management and short, durable delivery transactions."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import time
from uuid import UUID, uuid4

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from app.core.secret_cipher import EncryptedSecret
from app.domain.webhook_events import PUBLIC_DELIVERY_ERRORS
from app.models.payment import Merchant
from app.models.webhook import (
    WebhookDelivery,
    WebhookDeliveryAttempt,
    WebhookEndpoint,
    WebhookSigningKey,
)


@dataclass(frozen=True, repr=False)
class SigningMaterial:
    id: UUID
    encrypted: EncryptedSecret


@dataclass(frozen=True)
class WebhookOperation:
    delivery_id: UUID
    endpoint_id: UUID
    merchant_id: UUID
    event_id: UUID
    token: UUID = field(repr=False)
    url: str = field(repr=False)
    body: str = field(repr=False)
    keys: tuple[SigningMaterial, ...] = field(repr=False)
    attempt: int
    lease_until: datetime
    claimed_monotonic: float = field(repr=False)


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


class SqlAlchemyWebhookRepository:
    def __init__(self, session: Session):
        self.session = session

    def now(self) -> datetime:
        return (
            self.session.scalar(select(func.clock_timestamp()))
            if self.session.bind.dialect.name == "postgresql"
            else datetime.now(UTC)
        )

    def lock_merchant(self, merchant_id: UUID):
        return self.session.scalar(
            select(Merchant).where(Merchant.id == merchant_id).with_for_update()
        )

    def get_endpoint(self, merchant_id: UUID, endpoint_id: UUID, *, lock=False):
        query = select(WebhookEndpoint).where(
            WebhookEndpoint.id == endpoint_id,
            WebhookEndpoint.merchant_id == merchant_id,
        )
        return self.session.scalar(
            (query.with_for_update() if lock else query).execution_options(
                populate_existing=True
            )
        )

    def list_endpoints(self, merchant_id: UUID, *, enabled_only=False):
        query = select(WebhookEndpoint).where(
            WebhookEndpoint.merchant_id == merchant_id
        )
        if enabled_only:
            query = query.where(WebhookEndpoint.enabled.is_(True))
        return list(
            self.session.scalars(
                query.order_by(WebhookEndpoint.created_at, WebhookEndpoint.id)
            )
        )

    def keys(self, merchant_id: UUID, endpoint_id: UUID):
        return list(
            self.session.scalars(
                select(WebhookSigningKey)
                .execution_options(populate_existing=True)
                .where(
                    WebhookSigningKey.endpoint_id == endpoint_id,
                    WebhookSigningKey.merchant_id == merchant_id,
                )
            )
        )

    def deliveries(self, merchant_id: UUID, endpoint_id: UUID, limit=50, offset=0):
        return list(
            self.session.scalars(
                select(WebhookDelivery)
                .execution_options(populate_existing=True)
                .where(
                    WebhookDelivery.merchant_id == merchant_id,
                    WebhookDelivery.endpoint_id == endpoint_id,
                )
                .order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id)
                .limit(limit)
                .offset(offset)
            )
        )

    def get_delivery(self, merchant_id: UUID, delivery_id: UUID, *, lock=False):
        query = (
            select(WebhookDelivery)
            .execution_options(populate_existing=True)
            .where(
                WebhookDelivery.id == delivery_id,
                WebhookDelivery.merchant_id == merchant_id,
            )
        )
        return self.session.scalar(
            (query.with_for_update() if lock else query).execution_options(
                populate_existing=True
            )
        )

    def attempts(self, merchant_id: UUID, delivery_id: UUID, limit=50, offset=0):
        return list(
            self.session.scalars(
                select(WebhookDeliveryAttempt)
                .where(
                    WebhookDeliveryAttempt.merchant_id == merchant_id,
                    WebhookDeliveryAttempt.delivery_id == delivery_id,
                )
                .order_by(WebhookDeliveryAttempt.number)
                .limit(limit)
                .offset(offset)
            )
        )

    def add_delivery(self, values: dict):
        if self.session.bind.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        self.session.execute(
            insert(WebhookDelivery)
            .values(**values)
            .on_conflict_do_nothing(index_elements=["endpoint_id", "event_id"])
        )

    def claim(
        self, *, lease_seconds: int, max_attempts: int, max_age_seconds: int
    ) -> WebhookOperation | None:
        if self.session.in_transaction():
            raise RuntimeError("Webhook claims require an idle transaction.")
        started = time.monotonic()
        with self.session.begin():
            now = self.now()
            eligible = or_(
                WebhookDelivery.status == "PENDING",
                and_(
                    WebhookDelivery.status == "PROCESSING",
                    WebhookDelivery.lease_until <= now,
                ),
            )
            busy = aliased(WebhookDelivery)
            endpoints = select(WebhookEndpoint).where(
                WebhookEndpoint.enabled.is_(True),
                ~exists(
                    select(busy.id).where(
                        busy.endpoint_id == WebhookEndpoint.id,
                        busy.status == "PROCESSING",
                        busy.lease_until > now,
                    )
                ),
                exists(
                    select(WebhookDelivery.id).where(
                        WebhookDelivery.endpoint_id == WebhookEndpoint.id,
                        WebhookDelivery.merchant_id == WebhookEndpoint.merchant_id,
                        WebhookDelivery.contract_version == 1,
                        eligible,
                        WebhookDelivery.available_at <= now,
                        WebhookDelivery.blocked_reason.is_(None),
                    )
                ),
            )
            endpoint = self.session.scalar(
                endpoints.execution_options(populate_existing=True)
                .order_by(WebhookEndpoint.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if endpoint is None:
                return None
            # Locking the endpoint serializes claims across distinct deliveries.
            active = self.session.scalar(
                select(WebhookDelivery.id)
                .where(
                    WebhookDelivery.endpoint_id == endpoint.id,
                    WebhookDelivery.status == "PROCESSING",
                    WebhookDelivery.lease_until > now,
                )
                .limit(1)
            )
            if active is not None:
                return None
            delivery = self.session.scalar(
                select(WebhookDelivery)
                .execution_options(populate_existing=True)
                .where(
                    WebhookDelivery.endpoint_id == endpoint.id,
                    WebhookDelivery.merchant_id == endpoint.merchant_id,
                    eligible,
                    WebhookDelivery.available_at <= now,
                    WebhookDelivery.blocked_reason.is_(None),
                    WebhookDelivery.contract_version == 1,
                )
                .order_by(WebhookDelivery.available_at, WebhookDelivery.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if delivery is None:
                return None
            if delivery.execution_token is not None:
                self.session.execute(
                    update(WebhookDeliveryAttempt)
                    .where(
                        WebhookDeliveryAttempt.id == delivery.execution_token,
                        WebhookDeliveryAttempt.outcome == "IN_FLIGHT",
                    )
                    .values(
                        outcome="UNKNOWN",
                        error_code="delivery_unconfirmed",
                        finished_at=now,
                    )
                )
            manual = delivery.manual_retry
            if not manual and (
                delivery.attempts >= max_attempts
                or (now - utc(delivery.created_at)).total_seconds() >= max_age_seconds
            ):
                delivery.status, delivery.execution_token, delivery.lease_until = (
                    "FAILED",
                    None,
                    None,
                )
                delivery.last_error = "retry_budget_exhausted"
                return None
            keys = self.keys(delivery.merchant_id, delivery.endpoint_id)
            active_key = next((key for key in keys if key.state == "active"), None)
            previous = next(
                (
                    key
                    for key in keys
                    if key.state == "previous" and utc(key.valid_until) > now
                ),
                None,
            )
            if active_key is None:
                delivery.status, delivery.execution_token, delivery.lease_until = (
                    "PENDING",
                    None,
                    None,
                )
                delivery.blocked_reason = "signing_key_unavailable"
                return None
            selected = [active_key] + ([previous] if previous is not None else [])
            token = uuid4()
            delivery.status, delivery.execution_token = "PROCESSING", token
            delivery.lease_until, delivery.attempts = (
                now + timedelta(seconds=lease_seconds),
                delivery.attempts + 1,
            )
            delivery.manual_retry = False
            self.session.add(
                WebhookDeliveryAttempt(
                    id=token,
                    delivery_id=delivery.id,
                    endpoint_id=delivery.endpoint_id,
                    merchant_id=delivery.merchant_id,
                    key_id=active_key.id,
                    previous_key_id=previous.id if previous else None,
                    number=delivery.attempts,
                    started_at=now,
                    outcome="IN_FLIGHT",
                )
            )
            self.session.flush()
            return WebhookOperation(
                delivery.id,
                delivery.endpoint_id,
                delivery.merchant_id,
                delivery.event_id,
                token,
                endpoint.url,
                delivery.body,
                tuple(
                    SigningMaterial(
                        key.id,
                        EncryptedSecret(
                            key.encryption_key_id,
                            key.nonce,
                            key.ciphertext,
                            key.format_version,
                        ),
                    )
                    for key in selected
                ),
                delivery.attempts,
                delivery.lease_until,
                started,
            )

    def finish(
        self,
        operation: WebhookOperation,
        *,
        outcome: str,
        error_code: str | None = None,
        response_status: int | None = None,
        delay_seconds: int = 0,
        max_attempts=8,
        max_age_seconds=86400,
    ) -> str | None:
        if self.session.in_transaction():
            raise RuntimeError("Webhook results require an idle transaction.")
        if outcome not in {"DELIVERED", "RETRY", "FAILED", "BLOCKED"}:
            raise ValueError("Invalid webhook outcome.")
        if error_code is not None and error_code not in PUBLIC_DELIVERY_ERRORS:
            raise ValueError("Invalid public webhook error.")
        with self.session.begin():
            delivery = self.get_delivery(
                operation.merchant_id, operation.delivery_id, lock=True
            )
            now = self.now()
            if (
                delivery is None
                or delivery.endpoint_id != operation.endpoint_id
                or delivery.execution_token != operation.token
                or utc(delivery.lease_until) <= now
            ):
                return None
            if outcome == "RETRY" and (
                delivery.attempts >= max_attempts
                or (now - utc(delivery.created_at)).total_seconds() + delay_seconds
                >= max_age_seconds
            ):
                outcome, error_code = "FAILED", "retry_budget_exhausted"
            attempt = self.session.get(WebhookDeliveryAttempt, operation.token)
            (
                attempt.outcome,
                attempt.error_code,
                attempt.response_status,
                attempt.finished_at,
            ) = outcome, error_code, response_status, now
            delivery.status = {
                "DELIVERED": "COMPLETED",
                "RETRY": "PENDING",
                "FAILED": "FAILED",
                "BLOCKED": "PENDING",
            }[outcome]
            delivery.execution_token = delivery.lease_until = None
            delivery.last_error, delivery.response_status = error_code, response_status
            delivery.blocked_reason = error_code if outcome == "BLOCKED" else None
            delivery.available_at = now + timedelta(seconds=delay_seconds)
            self.session.flush()
            return outcome
