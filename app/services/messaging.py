import asyncio
import base64
import logging
from email.message import EmailMessage

import aiosmtplib
import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class MessagingService:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def send_message(self, realtor: dict, lead: dict, body: str, channel: str) -> tuple[str | None, str]:
        try:
            if channel == "EMAIL" and lead.get("email"):
                message_id = await self.send_email(lead["email"], body)
                return message_id, "email_sent" if message_id else "failed"
            if lead.get("phone"):
                message_id = await self.send_sms(
                    twilio_sid=realtor.get("twilio_account_sid"),
                    twilio_token=realtor.get("twilio_auth_token"),
                    to_phone=lead["phone"],
                    from_phone=realtor.get("twilio_phone_number"),
                    body=body,
                )
                return message_id, "sent" if message_id else "failed"
            logger.info("message_skipped_no_target", extra={"lead_id": lead.get("id")})
            return None, "skipped"
        except Exception as exc:  # noqa: BLE001
            logger.warning("message_send_failed", extra={"error": str(exc), "lead_id": lead.get("id")})
            return None, "failed"

    async def send_sms(
        self,
        twilio_sid: str | None,
        twilio_token: str | None,
        to_phone: str,
        from_phone: str | None,
        body: str,
    ) -> str | None:
        if not twilio_sid or not twilio_token or not from_phone:
            logger.info("sms_skipped_missing_realtor_config")
            return None

        auth = base64.b64encode(f"{twilio_sid}:{twilio_token}".encode()).decode()
        sms_body = f"{body} Reply STOP to unsubscribe"
        url = f"https://api.twilio.com/2010-04-01/Accounts/{twilio_sid}/Messages.json"
        for attempt in range(self.settings.request_retry_count):
            try:
                async with httpx.AsyncClient(timeout=self.settings.http_timeout_seconds) as client:
                    response = await client.post(
                        url,
                        headers={"Authorization": f"Basic {auth}"},
                        data={"To": to_phone, "From": from_phone, "Body": sms_body},
                    )
                    response.raise_for_status()
                    return response.json().get("sid")
            except httpx.HTTPError as exc:
                logger.warning("sms_retry", extra={"attempt": attempt + 1, "error": str(exc)})
                if attempt == self.settings.request_retry_count - 1:
                    return None
                await asyncio.sleep((self.settings.request_retry_backoff_ms / 1000) * (attempt + 1))
        return None

    async def send_email(self, to_email: str, body: str) -> str | None:
        if not self.settings.smtp_host:
            logger.info("email_skipped_missing_config")
            return None

        message = EmailMessage()
        message["From"] = self.settings.default_from_email
        message["To"] = to_email
        message["Subject"] = "Quick follow-up on your real estate inquiry"
        message.set_content(body)

        for attempt in range(self.settings.request_retry_count):
            try:
                await aiosmtplib.send(
                    message,
                    hostname=self.settings.smtp_host,
                    port=self.settings.smtp_port,
                    username=self.settings.smtp_username or None,
                    password=self.settings.smtp_password or None,
                    start_tls=self.settings.smtp_use_tls,
                )
                return message["Message-ID"]
            except Exception as exc:  # noqa: BLE001
                logger.warning("email_retry", extra={"attempt": attempt + 1, "error": str(exc)})
                if attempt == self.settings.request_retry_count - 1:
                    return None
                await asyncio.sleep((self.settings.request_retry_backoff_ms / 1000) * (attempt + 1))
        return None
