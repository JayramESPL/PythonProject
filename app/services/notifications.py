from app.config import Settings
from app.services.messaging import MessagingService


class NotificationService:
    def __init__(self, settings: Settings, messaging: MessagingService):
        self.settings = settings
        self.messaging = messaging

    async def notify_hot_lead(self, realtor: dict, lead: dict) -> None:
        body = (
            f"Hot lead alert: {lead.get('name') or 'Unknown lead'} scored {lead.get('score')}. "
            f"Intent: {lead.get('intent')}. Timeline: {lead.get('timeline') or 'unknown'}."
        )
        await self._notify(realtor, body)

    async def notify_booking(self, realtor: dict, lead: dict) -> None:
        body = f"Booked lead alert: {lead.get('name') or 'Unknown lead'} booked or requested a call."
        await self._notify(realtor, body)

    async def _notify(self, realtor: dict, body: str) -> None:
        if realtor.get("twilio_account_sid") and realtor.get("twilio_auth_token") and realtor.get("phone"):
            await self.messaging.send_sms(
                twilio_sid=realtor.get("twilio_account_sid"),
                twilio_token=realtor.get("twilio_auth_token"),
                to_phone=realtor.get("phone"),
                from_phone=realtor.get("twilio_phone_number"),
                body=body,
            )
        notification_email = realtor.get("notification_email") or realtor.get("email")
        if notification_email:
            await self.messaging.send_email(notification_email, body)
