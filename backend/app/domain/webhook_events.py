"""Stable terminal event identity; reuse the existing public disclosure boundary."""

import json
from uuid import UUID, uuid5

from app.models.payment import Payment, PaymentStatus
from app.schemas.provider import PaymentProviderInfo, public_processing_note

EVENT_PAYMENT_COMPLETED = "payment.completed"
EVENT_PAYMENT_FAILED = "payment.failed"
ALL_EVENT_TYPES = (EVENT_PAYMENT_COMPLETED, EVENT_PAYMENT_FAILED)
PUBLIC_DELIVERY_ERRORS = frozenset(
    {
        "unsafe_target",
        "dns_unavailable",
        "delivery_unconfirmed",
        "invalid_payload",
        "invalid_headers",
        "invalid_response",
        "tls_verification_failed",
        "http_error",
        "redirect_refused",
        "signing_key_unavailable",
        "retry_budget_exhausted",
        "lease_budget_exhausted",
        "legacy_review_required",
    }
)
EVENT_NAMESPACE = UUID("dd073fd0-1c98-5b49-a80b-095128f634b8")


def build_payment_webhook_payload(payment: Payment) -> dict:
    event_type = {
        PaymentStatus.COMPLETED: EVENT_PAYMENT_COMPLETED,
        PaymentStatus.FAILED: EVENT_PAYMENT_FAILED,
    }[payment.status]
    event_id = uuid5(
        EVENT_NAMESPACE, f"v1/{payment.merchant_id}/{payment.id}/{event_type}"
    )
    public = PaymentProviderInfo.model_validate(payment)
    return {
        "id": str(event_id),
        "version": 1,
        "event_type": event_type,
        "created_at": payment.updated_at.isoformat(),
        "data": {
            "payment_id": str(payment.id),
            "merchant_reference": payment.merchant_reference,
            "status": payment.status.value,
            "amount": str(payment.amount),
            "currency": payment.currency,
            "provider_reference": public.provider_reference,
            "failure_reason": public_processing_note(payment.failure_reason),
        },
    }


def serialize_payload(payload: dict) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
