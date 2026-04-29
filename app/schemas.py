from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl


class LeadPayload(BaseModel):
    realtor_id: str | None = None
    webhook_token: str | None = None
    name: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    message: str | None = None
    source: str = "webhook"
    channel: str = "WEBHOOK"
    metadata: dict[str, Any] = Field(default_factory=dict)


class InboundMessagePayload(BaseModel):
    lead_id: str | None = None
    realtor_id: str | None = None
    webhook_token: str | None = None
    channel: str
    from_phone: str | None = None
    from_email: EmailStr | None = None
    subject: str | None = None
    body: str
    external_message_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class EmailWebhookPayload(BaseModel):
    webhook_token: str | None = None
    to_email: str | None = None
    from_email: EmailStr
    from_name: str | None = None
    subject: str | None = None
    text: str | None = None
    html: str | None = None
    headers: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class BookingWebhookPayload(BaseModel):
    event: str | None = None
    invitee_name: str | None = None
    invitee_email: EmailStr | None = None
    invitee_phone: str | None = None
    lead_id: str | None = None
    calendly_event_uri: str | None = None
    calendly_invitee_uri: str | None = None
    scheduled_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AutomationToggleRequest(BaseModel):
    automation_paused: bool


class ManualTakeoverRequest(BaseModel):
    lead_id: str
    manual_takeover: bool


class RealtorSettingsRequest(BaseModel):
    full_name: str | None = None
    business_name: str | None = None
    bio: str | None = None
    phone: str | None = None
    calendly_link: HttpUrl | None = None
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    twilio_phone_number: str | None = None
    notification_email: EmailStr | None = None


class RealtorSettingsResponse(BaseModel):
    id: str
    full_name: str
    business_name: str | None = None
    bio: str | None = None
    email: str
    phone: str | None = None
    calendly_link: str | None = None
    twilio_phone_number: str | None = None
    notification_email: str | None = None
    inbound_email_address: str | None = None
    automation_paused: bool


class LeadResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    realtor_id: str
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    source: str
    state: str
    intent: str
    score: int
    hot: bool
    booked: bool
    manual_takeover: bool = False
    status_label: str | None = None
    current_stage: str | None = None
    created_at: datetime | None = None


class LeadTrackingItem(BaseModel):
    id: str
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    source: str
    state: str
    intent: str | None = None
    score: int = 0
    status_label: str
    current_stage: str | None = None
    reply_count: int = 0
    hot: bool = False
    booked: bool = False
    manual_takeover: bool = False
    created_at: datetime | None = None
    last_inbound_at: datetime | None = None
    last_outbound_at: datetime | None = None


class ConversationMessage(BaseModel):
    id: str | None = None
    channel: str
    direction: str
    body: str
    external_message_id: str | None = None
    created_at: datetime | None = None


class DashboardMetrics(BaseModel):
    leads_received: int
    replies_sent: int
    calls_booked: int


class DashboardResponse(BaseModel):
    metrics: DashboardMetrics
    leads: list[LeadTrackingItem]


class HealthResponse(BaseModel):
    status: str
    environment: str


class RealtorOnboardingRequest(BaseModel):
    full_name: str
    business_name: str | None = None
    bio: str | None = None
    email: EmailStr
    phone: str | None = None
    calendly_link: HttpUrl | None = None


class RealtorOnboardingResponse(BaseModel):
    id: str
    dashboard_url: str
    settings_url: str
    zapier_connect_url: str


class SetupViewModel(BaseModel):
    id: str
    full_name: str
    dashboard_url: str
    settings_url: str
    zapier_connect_url: str
    inbound_email_address: str
