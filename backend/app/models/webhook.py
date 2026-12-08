"""Durable webhook outbox, versioned credentials, and append-only attempt identity."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base
from app.models.payment import JSONType


class WebhookEndpoint(Base):
    __tablename__ = "webhook_endpoints"
    __table_args__ = (
        UniqueConstraint("id", "merchant_id", name="uq_webhook_endpoint_owner"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    merchant_id: Mapped[UUID] = mapped_column(
        ForeignKey("merchants.id", ondelete="RESTRICT"), index=True
    )
    url: Mapped[str] = mapped_column(String(2048))
    event_types: Mapped[list[str]] = mapped_column(JSONType, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class WebhookSigningKey(Base):
    __tablename__ = "webhook_signing_keys"
    __table_args__ = (
        ForeignKeyConstraint(
            ["endpoint_id", "merchant_id"],
            ["webhook_endpoints.id", "webhook_endpoints.merchant_id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "id", "endpoint_id", "merchant_id", name="uq_webhook_key_owner"
        ),
        UniqueConstraint("encryption_key_id", "nonce", name="uq_webhook_key_nonce"),
        CheckConstraint(
            "state IN ('pending','active','previous','retired')",
            name="ck_webhook_key_state",
        ),
        CheckConstraint(
            "format_version = 1 AND length(nonce) = 12 AND length(ciphertext) >= 16",
            name="ck_webhook_key_envelope",
        ),
        CheckConstraint(
            "(state = 'previous' AND valid_until IS NOT NULL) OR (state <> 'previous' AND valid_until IS NULL)",
            name="ck_webhook_key_grace",
        ),
        Index(
            "uq_webhook_key_active",
            "endpoint_id",
            unique=True,
            postgresql_where=text("state = 'active'"),
            sqlite_where=text("state = 'active'"),
        ),
        Index(
            "uq_webhook_key_pending",
            "endpoint_id",
            unique=True,
            postgresql_where=text("state = 'pending'"),
            sqlite_where=text("state = 'pending'"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    endpoint_id: Mapped[UUID] = mapped_column(index=True)
    merchant_id: Mapped[UUID] = mapped_column(index=True)
    state: Mapped[str] = mapped_column(String(16), default="pending")
    encryption_key_id: Mapped[str] = mapped_column(String(64))
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    format_version: Mapped[int] = mapped_column(Integer, default=1)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["endpoint_id", "merchant_id"],
            ["webhook_endpoints.id", "webhook_endpoints.merchant_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["payment_id", "merchant_id"],
            ["payments.id", "payments.merchant_id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "id", "endpoint_id", "merchant_id", name="uq_webhook_delivery_owner"
        ),
        UniqueConstraint("endpoint_id", "event_id", name="uq_webhook_delivery_event"),
        CheckConstraint(
            "status IN ('PENDING','PROCESSING','COMPLETED','FAILED')",
            name="ck_webhook_delivery_status",
        ),
        CheckConstraint("attempts >= 0", name="ck_webhook_attempt_count"),
        CheckConstraint(
            "contract_version = 0 OR (contract_version = 1 AND event_id IS NOT NULL AND payment_id IS NOT NULL AND body IS NOT NULL)",
            name="ck_webhook_delivery_contract",
        ),
        CheckConstraint(
            "contract_version = 0 OR ((status = 'PROCESSING' AND execution_token IS NOT NULL AND lease_until IS NOT NULL) OR (status <> 'PROCESSING' AND execution_token IS NULL AND lease_until IS NULL))",
            name="ck_webhook_delivery_lease",
        ),
        Index("ix_webhook_delivery_claim", "status", "available_at", "lease_until"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    endpoint_id: Mapped[UUID] = mapped_column(index=True)
    merchant_id: Mapped[UUID] = mapped_column(index=True)
    payment_id: Mapped[UUID | None] = mapped_column(index=True)
    event_id: Mapped[UUID | None] = mapped_column()
    event_type: Mapped[str] = mapped_column(String(128))
    payload: Mapped[dict] = mapped_column(JSONType)
    body: Mapped[str | None] = mapped_column(Text)
    contract_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    execution_token: Mapped[UUID | None] = mapped_column()
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    blocked_reason: Mapped[str | None] = mapped_column(String(64))
    last_error: Mapped[str | None] = mapped_column(String(64))
    response_status: Mapped[int | None] = mapped_column(Integer)
    manual_retry: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WebhookDeliveryAttempt(Base):
    __tablename__ = "webhook_delivery_attempts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["delivery_id", "endpoint_id", "merchant_id"],
            [
                "webhook_deliveries.id",
                "webhook_deliveries.endpoint_id",
                "webhook_deliveries.merchant_id",
            ],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["key_id", "endpoint_id", "merchant_id"],
            [
                "webhook_signing_keys.id",
                "webhook_signing_keys.endpoint_id",
                "webhook_signing_keys.merchant_id",
            ],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["previous_key_id", "endpoint_id", "merchant_id"],
            [
                "webhook_signing_keys.id",
                "webhook_signing_keys.endpoint_id",
                "webhook_signing_keys.merchant_id",
            ],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("delivery_id", "number", name="uq_webhook_attempt_number"),
        CheckConstraint("number > 0", name="ck_webhook_attempt_number"),
        CheckConstraint(
            "outcome IN ('IN_FLIGHT','DELIVERED','RETRY','FAILED','UNKNOWN','BLOCKED')",
            name="ck_webhook_attempt_outcome",
        ),
        CheckConstraint(
            "(outcome = 'IN_FLIGHT' AND finished_at IS NULL) OR (outcome <> 'IN_FLIGHT' AND finished_at IS NOT NULL)",
            name="ck_webhook_attempt_finished",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)  # Also the fencing token.
    delivery_id: Mapped[UUID] = mapped_column(index=True)
    endpoint_id: Mapped[UUID] = mapped_column()
    merchant_id: Mapped[UUID] = mapped_column(index=True)
    key_id: Mapped[UUID] = mapped_column()
    previous_key_id: Mapped[UUID | None] = mapped_column()
    number: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(16), default="IN_FLIGHT")
    error_code: Mapped[str | None] = mapped_column(String(64))
    response_status: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
