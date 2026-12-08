"""Transactional outbox and at-least-once delivery orchestration."""

from dataclasses import dataclass
from datetime import UTC, datetime
import secrets
import time
from uuid import UUID, uuid4

from app.core.secret_cipher import SecretCipherError
from app.domain.webhook_events import (
    PUBLIC_DELIVERY_ERRORS,
    build_payment_webhook_payload,
    serialize_payload,
)
from app.models.payment import PaymentStatus
from app.repositories.webhook_repository import SqlAlchemyWebhookRepository
from app.services.webhook_endpoint_service import decrypt_material
from app.services.webhook_sender import SendResult, WebhookSender
from app.services.webhook_signing import (
    EVENT_ID_HEADER,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    build_signature,
)


class WebhookEnqueuer:
    def __init__(self, *, repository: SqlAlchemyWebhookRepository):
        self.repository = repository

    def enqueue_payment(self, payment):
        if payment.merchant_id is None or payment.status not in {
            PaymentStatus.COMPLETED,
            PaymentStatus.FAILED,
        }:
            return
        payload = build_payment_webhook_payload(payment)
        body = serialize_payload(payload)
        if len(body.encode("utf-8")) > 65536:
            raise ValueError("Webhook payload exceeds its limit.")
        for endpoint in self.repository.list_endpoints(
            payment.merchant_id, enabled_only=True
        ):
            if (
                endpoint.event_types
                and payload["event_type"] not in endpoint.event_types
            ):
                continue
            self.repository.add_delivery(
                dict(
                    id=uuid4(),
                    merchant_id=payment.merchant_id,
                    endpoint_id=endpoint.id,
                    payment_id=payment.id,
                    event_id=UUID(payload["id"]),
                    event_type=payload["event_type"],
                    payload=payload,
                    body=body,
                    contract_version=1,
                    status="PENDING",
                    attempts=0,
                    manual_retry=False,
                )
            )
        # Deliberately no commit: financial state and outbox have one transaction.


@dataclass(frozen=True)
class WebhookDeliveryResult:
    claimed: int = 0
    delivered: int = 0
    retried: int = 0
    failed: int = 0
    blocked: int = 0
    stale: int = 0


class WebhookDeliveryService:
    def __init__(
        self,
        *,
        repository,
        sender: WebhookSender,
        cipher,
        timeout_seconds=10,
        lease_seconds=60,
        max_attempts=8,
        max_age_seconds=86400,
        retry_delay_seconds=5,
    ):
        if (
            not 0 < timeout_seconds <= 30
            or lease_seconds < timeout_seconds + 10
            or not 1 <= max_attempts <= 20
            or not 60 <= max_age_seconds <= 604800
            or not 1 <= retry_delay_seconds <= 3600
        ):
            raise ValueError("Invalid webhook delivery limits.")
        self.repository, self.sender, self.cipher = repository, sender, cipher
        self.timeout, self.lease = timeout_seconds, lease_seconds
        self.max_attempts, self.max_age, self.retry_delay = (
            max_attempts,
            max_age_seconds,
            retry_delay_seconds,
        )

    def process_pending_deliveries(self, *, batch_size=10):
        if not 1 <= batch_size <= 100:
            raise ValueError("Invalid webhook batch size.")
        counts = dict(claimed=0, delivered=0, retried=0, failed=0, blocked=0, stale=0)
        for _ in range(batch_size):
            operation = self.repository.claim(
                lease_seconds=self.lease,
                max_attempts=self.max_attempts,
                max_age_seconds=self.max_age,
            )
            if operation is None:
                break
            counts["claimed"] += 1
            try:
                keys = [
                    decrypt_material(
                        self.cipher, key, operation.merchant_id, operation.endpoint_id
                    )
                    for key in operation.keys
                ]
                if (
                    time.monotonic() - operation.claimed_monotonic + self.timeout + 5
                    >= self.lease
                ):
                    result = SendResult(error_code="lease_budget_exhausted")
                else:
                    timestamp = str(int(datetime.now(UTC).timestamp()))
                    raw = operation.body.encode("utf-8")
                    signature = (
                        "t="
                        + timestamp
                        + "".join(
                            ",v1=" + build_signature(key, timestamp, raw)
                            for key in keys
                        )
                    )
                    result = self.sender.send(
                        url=operation.url,
                        headers={
                            "Content-Type": "application/json",
                            TIMESTAMP_HEADER: timestamp,
                            EVENT_ID_HEADER: str(operation.event_id),
                            SIGNATURE_HEADER: signature,
                        },
                        body=raw,
                    )
            except SecretCipherError:
                result = SendResult(error_code="signing_key_unavailable")
            except Exception:
                # Injected/provider transport errors cannot escape with raw details.
                result = SendResult(error_code="delivery_unconfirmed")
            if not isinstance(result, SendResult) or (
                result.status_code is not None
                and (
                    type(result.status_code) is not int
                    or not 100 <= result.status_code <= 599
                )
            ):
                result = SendResult(error_code="invalid_response")
            if result.error_code is not None and (
                not isinstance(result.error_code, str)
                or result.error_code not in PUBLIC_DELIVERY_ERRORS
            ):
                result = SendResult(error_code="delivery_unconfirmed")
            if result.status_code is None and result.error_code is None:
                result = SendResult(error_code="delivery_unconfirmed")
            blocked = result.error_code in {
                "unsafe_target",
                "tls_verification_failed",
                "signing_key_unavailable",
                "invalid_payload",
                "invalid_headers",
            }
            retryable = (
                result.status_code is None
                or result.status_code in {408, 429}
                or 500 <= result.status_code <= 599
            )
            outcome = (
                "DELIVERED"
                if result.is_success()
                else "BLOCKED"
                if blocked
                else "RETRY"
                if retryable
                else "FAILED"
            )
            error = (
                None
                if result.is_success()
                else result.error_code
                or (
                    "redirect_refused"
                    if 300 <= result.status_code < 400
                    else "http_error"
                )
            )
            cap = min(3600, self.retry_delay * 2 ** min(operation.attempt - 1, 10))
            delay = (
                max(
                    1 + secrets.randbelow(cap),
                    min(3600, max(0, result.retry_after_seconds))
                    if type(result.retry_after_seconds) is int
                    else 0,
                )
                if outcome == "RETRY"
                else 0
            )
            applied = self.repository.finish(
                operation,
                outcome=outcome,
                error_code=error,
                response_status=result.status_code,
                delay_seconds=delay,
                max_attempts=self.max_attempts,
                max_age_seconds=self.max_age,
            )
            counts[
                "stale"
                if not applied
                else {
                    "DELIVERED": "delivered",
                    "BLOCKED": "blocked",
                    "RETRY": "retried",
                    "FAILED": "failed",
                }[applied]
            ] += 1
        return WebhookDeliveryResult(**counts)
