from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.domain.enums import FollowupStatus, LeadState, MessageDirection
from app.schemas import BookingWebhookPayload, InboundMessagePayload, LeadPayload, RealtorSettingsRequest
from app.services.ai import GroqService
from app.services.conversation import ConversationEngine
from app.services.messaging import MessagingService
from app.services.notifications import NotificationService
from app.services.supabase_db import SupabaseService


class LeadWorkflowService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = SupabaseService(settings)
        self.ai = GroqService(settings)
        self.engine = ConversationEngine()
        self.messaging = MessagingService(settings)
        self.notifications = NotificationService(settings, self.messaging)

    async def intake_lead(self, payload: LeadPayload) -> dict:
        realtor = await self._resolve_realtor(payload.realtor_id, payload.webhook_token)
        lead = await self.db.create_lead(
            {
                "realtor_id": realtor["id"],
                "name": payload.name,
                "phone": payload.phone,
                "email": str(payload.email) if payload.email else None,
                "message": payload.message,
                "source": payload.source.lower(),
                "state": LeadState.NEW_LEAD.value,
                "intent": "unknown",
                "current_stage": "ENGAGE",
                "metadata": payload.metadata,
                "last_inbound_at": self._utc_iso(),
            }
        )

        extraction = await self.ai.extract_lead_details(payload.message or "")
        lead["intent"] = extraction["intent"]
        lead["budget"] = extraction["budget"]
        lead["timeline"] = extraction["timeline"]
        lead["location"] = extraction["location"]
        lead["score"] = self._calculate_score(lead)
        lead["hot"] = self._is_hot(lead["score"])
        lead = await self.db.update_lead(
            lead["id"],
            {
                "intent": lead["intent"],
                "budget": lead["budget"],
                "timeline": lead["timeline"],
                "location": lead["location"],
                "score": lead["score"],
                "hot": lead["hot"],
            },
        )

        await self.db.create_conversation(
            {
                "lead_id": lead["id"],
                "channel": payload.channel,
                "direction": MessageDirection.INBOUND.value,
                "body": payload.message or "Lead captured",
                "delivery_status": "received",
            }
        )

        if self._automation_allowed(realtor, lead):
            lead = await self._advance_and_send(realtor, lead, "SMS" if lead.get("phone") else payload.channel)
            await self._schedule_followups(realtor, lead, "SMS" if lead.get("phone") else payload.channel)
        if lead.get("hot"):
            await self.notifications.notify_hot_lead(realtor, lead)
        return self._decorate_lead(lead)

    async def process_inbound_message(self, payload: InboundMessagePayload) -> dict:
        realtor = await self._resolve_realtor(
            payload.realtor_id,
            payload.webhook_token,
            inbound_to_phone=payload.metadata.get("To"),
        )
        lead = await self._resolve_lead(realtor, payload)

        inbound_text = payload.body.strip()
        updates = {
            "reply_count": int(lead.get("reply_count", 0)) + 1,
            "last_inbound_at": self._utc_iso(),
        }

        if "stop" in inbound_text.lower():
            updates["opted_out"] = True
            updates["state"] = LeadState.DEAD.value
            await self.db.cancel_pending_followups(lead["id"])

        if any(word in inbound_text.lower() for word in ["book", "schedule", "call", "meeting"]):
            updates["booked"] = True
            updates["booked_at"] = self._utc_iso()
            updates["booking_source"] = "conversation"
            updates["state"] = LeadState.BOOKED.value

        extraction = await self.ai.extract_lead_details(inbound_text)
        if extraction["intent"] != "unknown":
            updates["intent"] = extraction["intent"]
        if extraction["budget"] is not None:
            updates["budget"] = extraction["budget"]
        if extraction["timeline"]:
            updates["timeline"] = extraction["timeline"]
        if extraction["location"]:
            updates["location"] = extraction["location"]

        lead = {**lead, **updates}
        lead["score"] = self._calculate_score(lead)
        lead["hot"] = self._is_hot(lead["score"])
        lead = await self.db.update_lead(
            lead["id"],
            {
                **updates,
                "score": lead["score"],
                "hot": lead["hot"],
            },
        )

        await self.db.create_conversation(
            {
                "lead_id": lead["id"],
                "channel": payload.channel,
                "direction": MessageDirection.INBOUND.value,
                "body": inbound_text,
                "external_message_id": payload.external_message_id,
                "delivery_status": "received",
            }
        )
        await self.db.cancel_pending_followups(lead["id"])

        if lead.get("booked"):
            await self.notifications.notify_booking(realtor, lead)
            return self._decorate_lead(lead)

        if self._automation_allowed(realtor, lead):
            lead = await self._advance_and_send(realtor, lead, payload.channel)
            await self._schedule_followups(realtor, lead, payload.channel)
        if lead.get("hot"):
            await self.notifications.notify_hot_lead(realtor, lead)
        return self._decorate_lead(lead)

    async def process_calendly_booking(self, payload: BookingWebhookPayload, token: str) -> dict:
        realtor = await self._resolve_realtor(None, token)
        lead = None
        if payload.lead_id:
            lead = await self.db.get_lead_by_id(payload.lead_id)
        if not lead:
            lead = await self.db.find_lead_by_contact(
                realtor["id"],
                payload.invitee_phone,
                str(payload.invitee_email) if payload.invitee_email else None,
            )
        if not lead:
            raise ValueError("Lead not found for booking webhook")

        lead = await self.db.update_lead(
            lead["id"],
            {
                "booked": True,
                "booked_at": (payload.scheduled_at.isoformat() if payload.scheduled_at else self._utc_iso()),
                "booking_source": "calendly",
                "state": LeadState.BOOKED.value,
                "current_stage": "BOOKING",
            },
        )
        await self.db.cancel_pending_followups(lead["id"])
        await self.db.create_conversation(
            {
                "lead_id": lead["id"],
                "channel": "CALENDLY",
                "direction": MessageDirection.SYSTEM.value,
                "body": "Lead booked a meeting through Calendly.",
                "external_message_id": payload.calendly_invitee_uri or payload.calendly_event_uri,
                "delivery_status": "received",
            }
        )
        await self.notifications.notify_booking(realtor, lead)
        return self._decorate_lead(lead)

    async def set_automation_state(self, token: str, paused: bool) -> dict:
        realtor = await self._resolve_realtor(None, token)
        return await self.db.update_realtor(realtor["id"], {"automation_paused": paused})

    async def set_manual_takeover(self, token: str, lead_id: str, manual_takeover: bool) -> dict:
        realtor = await self._resolve_realtor(None, token)
        lead = await self.db.get_lead_by_id(lead_id)
        if not lead or lead.get("realtor_id") != realtor["id"]:
            raise ValueError("Lead not found")
        lead = await self.db.update_lead(lead_id, {"manual_takeover": manual_takeover})
        if manual_takeover:
            await self.db.cancel_pending_followups(lead_id)
        return self._decorate_lead(lead)

    async def get_dashboard(self, token: str) -> dict:
        realtor = await self._resolve_realtor(None, token)
        leads = await self.db.list_leads_for_realtor(realtor["id"])
        metrics = await self.db.get_metrics_for_realtor(realtor["id"])
        return {
            "realtor": realtor,
            "metrics": metrics,
            "leads": [self._decorate_lead(lead) for lead in leads],
        }

    async def get_conversation_view(self, token: str, lead_id: str) -> dict:
        realtor = await self._resolve_realtor(None, token)
        lead = await self.db.get_lead_by_id(lead_id)
        if not lead or lead.get("realtor_id") != realtor["id"]:
            raise ValueError("Lead not found")
        conversations = await self.db.list_conversations_for_lead(lead_id)
        return {
            "lead": self._decorate_lead(lead),
            "messages": conversations,
        }

    async def get_settings_view(self, token: str) -> dict:
        return await self._resolve_realtor(None, token)

    async def update_settings(self, token: str, payload: RealtorSettingsRequest) -> dict:
        realtor = await self._resolve_realtor(None, token)
        updates = payload.model_dump(exclude_none=True)
        if "calendly_link" in updates and updates["calendly_link"] is not None:
            updates["calendly_link"] = str(updates["calendly_link"])
        return await self.db.update_realtor(realtor["id"], updates)

    async def run_due_followups(self) -> int:
        due_items = await self.db.get_due_followups(self._utc_iso())
        sent = 0
        for item in due_items:
            lead = await self.db.get_lead_by_id(item["lead_id"])
            if not lead or lead.get("booked") or lead.get("opted_out"):
                await self.db.mark_followup_sent(item["id"])
                continue
            realtor = await self.db.get_realtor_by_id(lead["realtor_id"])
            if not realtor or not self._automation_allowed(realtor, lead):
                continue
            external_id, delivery_status = await self.messaging.send_message(realtor, lead, item["body"], item["channel"])
            await self.db.create_conversation(
                {
                    "lead_id": lead["id"],
                    "channel": item["channel"],
                    "direction": MessageDirection.OUTBOUND.value,
                    "body": item["body"],
                    "external_message_id": external_id,
                    "delivery_status": delivery_status,
                }
            )
            await self.db.mark_followup_sent(item["id"])
            await self.db.update_lead(
                lead["id"],
                {
                    "state": LeadState.FOLLOWUP.value,
                    "last_outbound_at": self._utc_iso(),
                },
            )
            sent += 1
        return sent

    async def _advance_and_send(self, realtor: dict, lead: dict, channel: str) -> dict:
        decision = self.engine.decide(lead)
        memory = await self.db.get_recent_conversations(lead["id"], self.settings.conversation_memory_messages)
        body = await self.ai.generate_reply(realtor, lead, decision["stage"], memory)
        if decision["stage"] == "BOOKING" and realtor.get("calendly_link") and realtor["calendly_link"] not in body:
            body = f"{body.rstrip('.')} {realtor['calendly_link']}"

        external_id, delivery_status = await self.messaging.send_message(realtor, lead, body, channel)
        if delivery_status == "failed" and not lead.get("manual_takeover"):
            body = self.settings.fallback_reply_text
        lead = await self.db.update_lead(
            lead["id"],
            {
                "state": decision["next_state"],
                "current_stage": decision["stage"],
                "last_outbound_at": self._utc_iso(),
            },
        )
        await self.db.create_conversation(
            {
                "lead_id": lead["id"],
                "channel": channel,
                "direction": MessageDirection.OUTBOUND.value,
                "body": body,
                "external_message_id": external_id,
                "delivery_status": delivery_status,
            }
        )
        return lead

    async def _schedule_followups(self, realtor: dict, lead: dict, channel: str) -> None:
        if lead.get("booked") or lead.get("opted_out") or lead.get("manual_takeover"):
            return
        now = datetime.now(timezone.utc)
        followups = [
            (1, now + timedelta(minutes=5), self._followup_copy(realtor, 1)),
            (2, now + timedelta(hours=1), self._followup_copy(realtor, 2)),
            (3, now + timedelta(hours=24), self._followup_copy(realtor, 3)),
        ]
        for sequence_number, send_at, body in followups:
            await self.db.create_followup(
                {
                    "lead_id": lead["id"],
                    "status": FollowupStatus.PENDING.value,
                    "send_at": send_at.isoformat(),
                    "body": body,
                    "channel": channel,
                    "sequence_number": sequence_number,
                }
            )

    async def _resolve_realtor(
        self,
        realtor_id: str | None,
        token: str | None,
        inbound_to_phone: str | None = None,
    ) -> dict:
        realtor = None
        if realtor_id:
            realtor = await self.db.get_realtor_by_id(realtor_id)
        elif token:
            realtor = await self.db.get_realtor_by_token(token)
        elif inbound_to_phone:
            realtor = await self.db.get_realtor_by_twilio_number(inbound_to_phone)
        if not realtor:
            raise ValueError("Unable to resolve realtor for request")
        return realtor

    async def _resolve_lead(self, realtor: dict, payload: InboundMessagePayload) -> dict:
        lead = None
        if payload.lead_id:
            lead = await self.db.get_lead_by_id(payload.lead_id)
        if not lead:
            lead = await self.db.find_lead_by_contact(
                realtor["id"],
                payload.from_phone,
                str(payload.from_email) if payload.from_email else None,
            )
        if lead:
            return lead
        return await self.db.create_lead(
            {
                "realtor_id": realtor["id"],
                "name": None,
                "phone": payload.from_phone,
                "email": str(payload.from_email) if payload.from_email else None,
                "message": payload.body,
                "source": payload.channel.lower(),
                "state": LeadState.NEW_LEAD.value,
                "intent": "unknown",
                "current_stage": "ENGAGE",
                "metadata": payload.metadata,
                "last_inbound_at": self._utc_iso(),
            }
        )

    def _calculate_score(self, lead: dict) -> int:
        score = 0
        budget = lead.get("budget")
        if budget is not None and float(budget) >= 300000:
            score += 40
        timeline = (lead.get("timeline") or "").lower()
        if timeline in {"asap", "urgent", "immediately", "0-3 months"}:
            score += 30
        if int(lead.get("reply_count", 0)) >= 2:
            score += 20
        if lead.get("intent") in {"buyer", "seller", "investor"}:
            score += 10
        return min(score, 100)

    def _is_hot(self, score: int) -> bool:
        return score >= 60

    def _followup_copy(self, realtor: dict, sequence_number: int) -> str:
        if sequence_number == 1:
            return "Just checking in. Is this for your own move or an investment?"
        if sequence_number == 2:
            return "Still happy to help. What timeline are you working with?"
        link = realtor.get("calendly_link") or ""
        if link:
            return f"If a quick call helps, you can book here: {link}"
        return self.settings.fallback_reply_text

    def _automation_allowed(self, realtor: dict, lead: dict) -> bool:
        return (
            not realtor.get("automation_paused")
            and not lead.get("manual_takeover")
            and not lead.get("opted_out")
        )

    def _decorate_lead(self, lead: dict) -> dict:
        status_label = "New"
        if lead.get("booked"):
            status_label = "Booked"
        elif lead.get("state") == LeadState.DEAD.value or lead.get("opted_out"):
            status_label = "Dead"
        elif int(lead.get("reply_count", 0)) > 0 or lead.get("last_inbound_at"):
            status_label = "Engaged"
        lead["status_label"] = status_label
        return lead

    def _utc_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()
