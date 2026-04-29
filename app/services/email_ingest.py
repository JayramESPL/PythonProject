from __future__ import annotations

import email
import imaplib
import re
from email.header import decode_header, make_header
from email.message import Message

from app.config import Settings
from app.schemas import EmailWebhookPayload, LeadPayload
from app.services.supabase_db import SupabaseService


class EmailIntakeService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = SupabaseService(settings)

    async def webhook_to_lead_payload(self, payload: EmailWebhookPayload, webhook_token: str | None) -> LeadPayload:
        recipient = (payload.to_email or payload.metadata.get("to") or "").strip().lower()
        realtor = None
        if webhook_token:
            realtor = await self.db.get_realtor_by_token(webhook_token)
        if not realtor and recipient:
            realtor = await self.db.get_realtor_by_inbound_email(recipient)
        if not realtor:
            raise ValueError("Unable to resolve realtor for inbound email")

        body = self._clean_body(payload.text or payload.html or "")
        return LeadPayload(
            realtor_id=realtor["id"],
            webhook_token=webhook_token,
            name=payload.from_name,
            phone=self._extract_phone(body),
            email=payload.from_email,
            message=body or (payload.subject or "New email lead"),
            source="email",
            channel="EMAIL",
            metadata={
                **payload.metadata,
                "email_subject": payload.subject,
                "to_email": recipient,
            },
        )

    async def poll_imap_messages(self) -> list[LeadPayload]:
        if not self.settings.imap_enabled or not self.settings.imap_host or not self.settings.imap_username:
            return []
        mailbox = imaplib.IMAP4_SSL(self.settings.imap_host, self.settings.imap_port) if self.settings.imap_use_ssl else imaplib.IMAP4(self.settings.imap_host, self.settings.imap_port)
        mailbox.login(self.settings.imap_username, self.settings.imap_password)
        mailbox.select(self.settings.imap_folder)
        status, message_ids = mailbox.search(None, "UNSEEN")
        if status != "OK":
            mailbox.logout()
            return []

        leads: list[LeadPayload] = []
        for message_id in message_ids[0].split():
            _, data = mailbox.fetch(message_id, "(RFC822)")
            if not data or not data[0]:
                continue
            raw_email = data[0][1]
            parsed = email.message_from_bytes(raw_email)
            payload = self._message_to_webhook_payload(parsed)
            try:
                lead_payload = await self.webhook_to_lead_payload(payload, webhook_token=None)
                leads.append(lead_payload)
            except ValueError:
                continue
        mailbox.logout()
        return leads

    def _message_to_webhook_payload(self, message: Message) -> EmailWebhookPayload:
        subject = str(make_header(decode_header(message.get("Subject", ""))))
        from_header = email.utils.parseaddr(message.get("From", ""))
        to_header = email.utils.parseaddr(message.get("To", ""))
        text_body = self._extract_text_from_message(message)
        return EmailWebhookPayload(
            to_email=to_header[1],
            from_email=from_header[1],
            from_name=from_header[0] or None,
            subject=subject,
            text=text_body,
            metadata={"imap": True},
        )

    def _extract_text_from_message(self, message: Message) -> str:
        if message.is_multipart():
            parts = []
            for part in message.walk():
                if part.get_content_type() == "text/plain" and "attachment" not in (part.get("Content-Disposition") or ""):
                    charset = part.get_content_charset() or "utf-8"
                    parts.append(part.get_payload(decode=True).decode(charset, errors="ignore"))
            return "\n".join(parts).strip()
        charset = message.get_content_charset() or "utf-8"
        payload = message.get_payload(decode=True)
        if payload is None:
            return ""
        return payload.decode(charset, errors="ignore").strip()

    def _extract_phone(self, body: str) -> str | None:
        match = re.search(r"(\+?\d[\d\-\s\(\)]{7,}\d)", body)
        return match.group(1).strip() if match else None

    def _clean_body(self, raw: str) -> str:
        text = re.sub(r"<[^>]+>", " ", raw)
        text = re.sub(r"\s+", " ", text)
        return text.strip()
