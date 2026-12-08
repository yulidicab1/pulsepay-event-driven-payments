"""Independent opt-in webhook dispatcher. No payment/provider execution here."""

from dataclasses import asdict
import time

from app.core.config import settings
from app.core.logging import configure_logging, get_logger, log_event
from app.db.base import *  # noqa: F403
from app.db.session import SessionLocal
from app.repositories.webhook_repository import SqlAlchemyWebhookRepository
from app.services.webhook_endpoint_service import load_cipher
from app.services.webhook_sender import SecureWebhookSender
from app.services.webhook_service import WebhookDeliveryService


def run_worker():
    if not settings.webhook_worker_enabled:
        raise SystemExit("Webhook delivery requires explicit opt-in.")
    configure_logging()
    logger = get_logger(__name__)
    cipher = load_cipher(settings.webhook_keyring_file)
    sender = SecureWebhookSender(timeout=settings.webhook_timeout_seconds)
    while True:
        try:
            with SessionLocal() as session:
                result = WebhookDeliveryService(
                    repository=SqlAlchemyWebhookRepository(session),
                    sender=sender,
                    cipher=cipher,
                    timeout_seconds=settings.webhook_timeout_seconds,
                    lease_seconds=settings.webhook_lease_seconds,
                    max_attempts=settings.webhook_max_attempts,
                    max_age_seconds=settings.webhook_max_age_seconds,
                    retry_delay_seconds=settings.webhook_retry_delay_seconds,
                ).process_pending_deliveries(batch_size=settings.worker_batch_size)
                if result.claimed:
                    log_event(logger, "webhook_batch_processed", **asdict(result))
        except Exception:
            # Never log exception text, URLs, request/response data or signatures.
            log_event(logger, "webhook_batch_unavailable")
        time.sleep(settings.worker_poll_interval_seconds)


if __name__ == "__main__":
    run_worker()
