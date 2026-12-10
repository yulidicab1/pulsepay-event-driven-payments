from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.webhook_events import ALL_EVENT_TYPES, PUBLIC_DELIVERY_ERRORS


class WebhookEndpointCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    url: str = Field(max_length=2048)
    event_types: list[str] = Field(default_factory=list, max_length=2)

    @field_validator("event_types")
    @classmethod
    def valid_events(cls, value):
        if len(set(value)) != len(value) or any(
            item not in ALL_EVENT_TYPES for item in value
        ):
            raise ValueError("Invalid subscription.")
        return value


class WebhookEndpointSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    event_types: list[str] | None = Field(default=None, max_length=2)
    _events = field_validator("event_types")(
        lambda value: (
            None if value is None else WebhookEndpointCreate.valid_events(value)
        )
    )


class WebhookRotation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    replace_pending: bool = False


class WebhookActivation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: UUID
    overlap_seconds: int = Field(default=86400, ge=0, le=86400)


class WebhookEndpointItem(BaseModel):
    id: UUID
    url: str
    enabled: bool
    event_types: list[str]
    created_at: datetime
    active_version: UUID | None
    pending_version: UUID | None


class WebhookEndpointCreated(WebhookEndpointItem):
    version: UUID
    secret: str = Field(repr=False)


class WebhookDeliveryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    endpoint_id: UUID
    payment_id: UUID | None
    event_id: UUID | None
    event_type: str
    status: str
    attempts: int
    available_at: datetime
    response_status: int | None
    last_error: str | None
    blocked_reason: str | None
    created_at: datetime

    @field_validator("last_error", "blocked_reason", mode="before")
    @classmethod
    def public_error(cls, value):

        return (
            value
            if value is None or value in PUBLIC_DELIVERY_ERRORS
            else "delivery_unconfirmed"
        )


class WebhookAttemptItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    number: int
    outcome: str
    response_status: int | None
    error_code: str | None
    started_at: datetime
    finished_at: datetime | None
    _error = field_validator("error_code", mode="before")(
        lambda value: WebhookDeliveryItem.public_error(value)
    )
