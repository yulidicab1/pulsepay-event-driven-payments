from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_merchant, get_db_session
from app.core.config import settings
from app.models.payment import Merchant
from app.repositories.webhook_repository import SqlAlchemyWebhookRepository
from app.schemas.webhook import (
    WebhookActivation,
    WebhookAttemptItem,
    WebhookDeliveryItem,
    WebhookEndpointCreate,
    WebhookEndpointCreated,
    WebhookEndpointItem,
    WebhookEndpointSettings,
    WebhookRotation,
)
from app.services.webhook_endpoint_service import WebhookEndpointService, WebhookError
from app.services.webhook_target import UnsafeWebhookTarget, canonical_url

router = APIRouter()


def service(session: Session = Depends(get_db_session)):
    return WebhookEndpointService(
        SqlAlchemyWebhookRepository(session), settings.webhook_keyring_file
    )


def public_endpoint(record, svc):
    keys = svc.repository.keys(record.merchant_id, record.id)
    try:
        url = canonical_url(record.url)
    except UnsafeWebhookTarget:
        url = "[requires configuration review]"
    return dict(
        id=record.id,
        url=url,
        enabled=record.enabled,
        event_types=record.event_types,
        created_at=record.created_at,
        active_version=next((key.id for key in keys if key.state == "active"), None),
        pending_version=next((key.id for key in keys if key.state == "pending"), None),
    )


@router.post("", response_model=WebhookEndpointCreated, status_code=201)
def create_endpoint(
    payload: WebhookEndpointCreate,
    merchant: Merchant = Depends(get_current_merchant),
    svc=Depends(service),
):
    result = svc.create(merchant.id, payload.url, payload.event_types)
    return {
        **public_endpoint(result.endpoint, svc),
        "version": result.version,
        "secret": result.secret,
    }


@router.get("", response_model=list[WebhookEndpointItem])
def list_endpoints(
    merchant: Merchant = Depends(get_current_merchant), svc=Depends(service)
):
    return [
        public_endpoint(endpoint, svc)
        for endpoint in svc.repository.list_endpoints(merchant.id)
    ]


@router.get("/{endpoint_id}", response_model=WebhookEndpointItem)
def get_endpoint(
    endpoint_id: UUID,
    merchant: Merchant = Depends(get_current_merchant),
    svc=Depends(service),
):
    return public_endpoint(svc.require(merchant.id, endpoint_id), svc)


@router.post("/{endpoint_id}/settings", response_model=WebhookEndpointItem)
def configure_endpoint(
    endpoint_id: UUID,
    payload: WebhookEndpointSettings,
    merchant: Merchant = Depends(get_current_merchant),
    svc=Depends(service),
):
    return public_endpoint(
        svc.configure(
            merchant.id,
            endpoint_id,
            enabled=payload.enabled,
            event_types=payload.event_types,
        ),
        svc,
    )


@router.post("/{endpoint_id}/rotate", response_model=WebhookEndpointCreated)
def rotate(
    endpoint_id: UUID,
    payload: WebhookRotation,
    merchant: Merchant = Depends(get_current_merchant),
    svc=Depends(service),
):
    result = svc.prepare_rotation(
        merchant.id, endpoint_id, replace_pending=payload.replace_pending
    )
    return {
        **public_endpoint(result.endpoint, svc),
        "version": result.version,
        "secret": result.secret,
    }


@router.post("/{endpoint_id}/activate", response_model=WebhookEndpointItem)
def activate(
    endpoint_id: UUID,
    payload: WebhookActivation,
    merchant: Merchant = Depends(get_current_merchant),
    svc=Depends(service),
):
    return public_endpoint(
        svc.activate(
            merchant.id,
            endpoint_id,
            payload.version,
            overlap_seconds=payload.overlap_seconds,
        ),
        svc,
    )


@router.get("/{endpoint_id}/deliveries", response_model=list[WebhookDeliveryItem])
def deliveries(
    endpoint_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0, le=10000),
    merchant: Merchant = Depends(get_current_merchant),
    svc=Depends(service),
):
    svc.require(merchant.id, endpoint_id)
    return svc.repository.deliveries(merchant.id, endpoint_id, limit, offset)


@router.get(
    "/deliveries/{delivery_id}/attempts", response_model=list[WebhookAttemptItem]
)
def attempts(
    delivery_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0, le=10000),
    merchant: Merchant = Depends(get_current_merchant),
    svc=Depends(service),
):
    if svc.repository.get_delivery(merchant.id, delivery_id) is None:
        raise WebhookError("Webhook delivery not found.", 404)
    return svc.repository.attempts(merchant.id, delivery_id, limit, offset)


@router.post("/deliveries/{delivery_id}/retry", response_model=WebhookDeliveryItem)
def retry(
    delivery_id: UUID,
    merchant: Merchant = Depends(get_current_merchant),
    svc=Depends(service),
):
    return svc.retry(merchant.id, delivery_id)
