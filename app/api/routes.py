import json
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import Settings, get_settings
from app.schemas import (
    AutomationToggleRequest,
    BookingWebhookPayload,
    DashboardMetrics,
    DashboardResponse,
    EmailWebhookPayload,
    HealthResponse,
    InboundMessagePayload,
    LeadPayload,
    LeadResponse,
    ManualTakeoverRequest,
    RealtorOnboardingRequest,
    RealtorOnboardingResponse,
    RealtorSettingsRequest,
    RealtorSettingsResponse,
    SetupViewModel,
)
from app.services.email_ingest import EmailIntakeService
from app.services.security import SecurityService
from app.services.supabase_db import SupabaseService
from app.services.workflow import LeadWorkflowService

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/", response_class=HTMLResponse)
async def home(request: Request) -> HTMLResponse:
    return templates.TemplateResponse("index.html", {"request": request})


@router.get("/health", response_model=HealthResponse)
async def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(status="ok", environment=settings.app_env)


@router.post("/lead", response_model=LeadResponse)
async def create_lead(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> LeadResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    try:
        payload = await _parse_lead_payload(request, token)
        lead = await LeadWorkflowService(settings).intake_lead(payload)
        return LeadResponse.model_validate(lead)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/message", response_model=LeadResponse)
async def receive_message(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> LeadResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    try:
        payload = await _parse_message_payload(request, token)
        lead = await LeadWorkflowService(settings).process_inbound_message(payload)
        return LeadResponse.model_validate(lead)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/webhooks/calendly", response_model=LeadResponse)
async def calendly_webhook(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> LeadResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    try:
        payload = await _parse_booking_payload(request)
        lead = await LeadWorkflowService(settings).process_calendly_booking(payload, token)
        return LeadResponse.model_validate(lead)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/webhooks/email", response_model=LeadResponse)
async def inbound_email_webhook(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> LeadResponse:
    if settings.sendgrid_inbound_token:
        provided = request.headers.get("X-Inbound-Token") or request.query_params.get("inbound_token")
        if provided != settings.sendgrid_inbound_token:
            raise HTTPException(status_code=401, detail="Invalid inbound email token")
    try:
        email_payload = await _parse_email_webhook_payload(request, token)
        intake = EmailIntakeService(settings)
        lead_payload = await intake.webhook_to_lead_payload(email_payload, webhook_token=token)
        lead = await LeadWorkflowService(settings).intake_lead(lead_payload)
        return LeadResponse.model_validate(lead)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/automation/toggle", response_model=None)
async def toggle_automation(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> dict | RedirectResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    try:
        payload = await _parse_automation_toggle_payload(request)
        realtor = await LeadWorkflowService(settings).set_automation_state(token=token, paused=payload.automation_paused)
        if "text/html" in request.headers.get("accept", ""):
            return RedirectResponse(url=f"/dashboard?token={token}", status_code=303)
        return {"realtor_id": realtor["id"], "automation_paused": realtor["automation_paused"]}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/leads/takeover", response_model=LeadResponse)
async def set_manual_takeover(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> LeadResponse | RedirectResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    try:
        payload = await _parse_manual_takeover_payload(request)
        lead = await LeadWorkflowService(settings).set_manual_takeover(token=token, lead_id=payload.lead_id, manual_takeover=payload.manual_takeover)
        if "text/html" in request.headers.get("accept", ""):
            return RedirectResponse(url=f"/leads/{payload.lead_id}?token={token}", status_code=303)
        return LeadResponse.model_validate(lead)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    data = await LeadWorkflowService(settings).get_dashboard(token=token)
    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "realtor": data["realtor"],
            "metrics": data["metrics"],
            "leads": data["leads"],
            "token": token,
        },
    )


@router.get("/api/dashboard", response_model=DashboardResponse)
async def dashboard_api(
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> DashboardResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    data = await LeadWorkflowService(settings).get_dashboard(token=token)
    return DashboardResponse(
        metrics=DashboardMetrics(**data["metrics"]),
        leads=data["leads"],
    )


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    realtor = await SecurityService(settings).require_realtor_from_token(token)
    return templates.TemplateResponse(
        "settings.html",
        {
            "request": request,
            "realtor": realtor,
            "token": token,
        },
    )


@router.get("/api/settings", response_model=RealtorSettingsResponse)
async def settings_api(
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> RealtorSettingsResponse:
    realtor = await SecurityService(settings).require_realtor_from_token(token)
    return RealtorSettingsResponse.model_validate(realtor)


@router.post("/settings", response_model=None)
async def update_settings(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> RealtorSettingsResponse | RedirectResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    payload = await _parse_settings_payload(request)
    realtor = await LeadWorkflowService(settings).update_settings(token=token, payload=payload)
    if "text/html" in request.headers.get("accept", ""):
        return RedirectResponse(url=f"/settings?token={token}", status_code=303)
    return RealtorSettingsResponse.model_validate(realtor)


@router.get("/leads/{lead_id}", response_class=HTMLResponse)
async def conversation_page(
    lead_id: str,
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    try:
        data = await LeadWorkflowService(settings).get_conversation_view(token=token, lead_id=lead_id)
        return templates.TemplateResponse(
            "conversation.html",
            {
                "request": request,
                "lead": data["lead"],
                "messages": data["messages"],
                "token": token,
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/integrations/zapier", response_class=HTMLResponse)
async def zapier_guide(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    payload_example = {
        "name": "John Smith",
        "phone": "+15551234567",
        "email": "john@example.com",
        "message": "Looking to buy in Austin under $500k",
        "source": "facebook_lead_ads",
    }
    private_url = f"{settings.app_base_url}/lead?token={token}"
    return templates.TemplateResponse(
        "zapier.html",
        {
            "request": request,
            "payload_example_json": json.dumps(payload_example, indent=2),
            "token": token,
            "private_url": private_url,
        },
    )


@router.get("/integrations/twilio", response_class=HTMLResponse)
async def twilio_guide(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    await SecurityService(settings).require_realtor_from_token(token)
    private_url = f"{settings.app_base_url}/message?token={token}"
    return templates.TemplateResponse(
        "twilio.html",
        {"request": request, "private_url": private_url, "token": token},
    )


@router.get("/integrations/email", response_class=HTMLResponse)
async def email_guide(
    request: Request,
    token: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    realtor = await SecurityService(settings).require_realtor_from_token(token)
    return templates.TemplateResponse(
        "email.html",
        {"request": request, "realtor": realtor, "token": token},
    )


@router.post("/onboarding")
async def onboard_realtor(
    request: Request,
    settings: Settings = Depends(get_settings),
):
    payload = await _parse_onboarding_payload(request)
    token = secrets.token_urlsafe(24)
    db = SupabaseService(settings)
    realtor = await db.create_realtor(
        {
            "full_name": payload.full_name,
            "business_name": payload.business_name,
            "bio": payload.bio,
            "email": str(payload.email),
            "phone": payload.phone,
            "calendly_link": str(payload.calendly_link) if payload.calendly_link else None,
            "notification_email": str(payload.email),
            "lead_webhook_token": token,
            "inbound_email_address": f"leads+pending-{token}@{settings.sendgrid_inbound_domain}",
        }
    )
    realtor = await db.update_realtor(
        realtor["id"],
        {"inbound_email_address": f"leads+{realtor['id']}@{settings.sendgrid_inbound_domain}"},
    )

    response = RealtorOnboardingResponse(
        id=realtor["id"],
        dashboard_url=f"{settings.app_base_url}/dashboard?token={token}",
        settings_url=f"{settings.app_base_url}/settings?token={token}",
        zapier_connect_url=f"{settings.app_base_url}/integrations/zapier?token={token}",
    )

    wants_html = "text/html" in request.headers.get("accept", "")
    if wants_html:
        view_model = SetupViewModel(
            id=response.id,
            full_name=payload.full_name,
            dashboard_url=response.dashboard_url,
            settings_url=response.settings_url,
            zapier_connect_url=response.zapier_connect_url,
            inbound_email_address=realtor["inbound_email_address"],
        )
        return templates.TemplateResponse(
            "setup.html",
            {
                "request": request,
                "setup": view_model,
                "token": token,
            },
        )
    return response


async def _parse_lead_payload(request: Request, token: str | None) -> LeadPayload:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        data = await request.json()
    else:
        form = await request.form()
        data = {
            "name": form.get("name") or form.get("full_name"),
            "phone": form.get("phone"),
            "email": form.get("email"),
            "message": form.get("message") or form.get("notes"),
            "source": form.get("source") or "webhook",
            "channel": "WEBHOOK",
            "metadata": dict(form),
        }
    data["webhook_token"] = data.get("webhook_token") or token
    return LeadPayload.model_validate(data)


async def _parse_message_payload(request: Request, token: str | None) -> InboundMessagePayload:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        data = await request.json()
    else:
        form = await request.form()
        data = {
            "webhook_token": token or form.get("webhook_token"),
            "channel": "SMS" if form.get("From") else "EMAIL",
            "from_phone": form.get("From"),
            "from_email": form.get("from_email") or form.get("sender"),
            "body": form.get("Body") or form.get("body") or "",
            "subject": form.get("subject"),
            "external_message_id": form.get("MessageSid") or form.get("message_id"),
            "metadata": dict(form),
        }
    data["webhook_token"] = data.get("webhook_token") or token
    return InboundMessagePayload.model_validate(data)


async def _parse_email_webhook_payload(request: Request, token: str | None) -> EmailWebhookPayload:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        data = await request.json()
    else:
        form = await request.form()
        data = {
            "to_email": form.get("to"),
            "from_email": form.get("from"),
            "from_name": form.get("sender"),
            "subject": form.get("subject"),
            "text": form.get("text"),
            "html": form.get("html"),
            "headers": form.get("headers"),
            "metadata": dict(form),
        }
    data["webhook_token"] = token
    return EmailWebhookPayload.model_validate(data)


async def _parse_booking_payload(request: Request) -> BookingWebhookPayload:
    data = await request.json()
    if "payload" in data and isinstance(data["payload"], dict):
        payload = data["payload"]
    else:
        payload = data
    invitee = payload.get("invitee", {})
    event = payload.get("event", {})
    normalized = {
        "event": payload.get("event_type") or payload.get("event"),
        "invitee_name": invitee.get("name") or payload.get("invitee_name"),
        "invitee_email": invitee.get("email") or payload.get("invitee_email"),
        "invitee_phone": invitee.get("text_reminder_number") or payload.get("invitee_phone"),
        "lead_id": payload.get("lead_id"),
        "calendly_event_uri": event.get("uri") or payload.get("calendly_event_uri"),
        "calendly_invitee_uri": invitee.get("uri") or payload.get("calendly_invitee_uri"),
        "scheduled_at": event.get("start_time") or payload.get("scheduled_at"),
        "metadata": payload,
    }
    return BookingWebhookPayload.model_validate(normalized)


async def _parse_onboarding_payload(request: Request) -> RealtorOnboardingRequest:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        data = await request.json()
    else:
        form = await request.form()
        data = dict(form)
    return RealtorOnboardingRequest.model_validate(data)


async def _parse_automation_toggle_payload(request: Request) -> AutomationToggleRequest:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        data = await request.json()
    else:
        form = await request.form()
        data = dict(form)
        data["automation_paused"] = str(data.get("automation_paused", "")).lower() == "true"
    return AutomationToggleRequest.model_validate(data)


async def _parse_manual_takeover_payload(request: Request) -> ManualTakeoverRequest:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        data = await request.json()
    else:
        form = await request.form()
        data = dict(form)
        data["manual_takeover"] = str(data.get("manual_takeover", "")).lower() == "true"
    return ManualTakeoverRequest.model_validate(data)


async def _parse_settings_payload(request: Request) -> RealtorSettingsRequest:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        data = await request.json()
    else:
        form = await request.form()
        data = dict(form)
        for key, value in list(data.items()):
            if value == "":
                data[key] = None
    return RealtorSettingsRequest.model_validate(data)
