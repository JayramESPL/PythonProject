from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx

from app.config import Settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class SupabaseService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.base_url = settings.supabase_url.rstrip("/") + "/rest/v1"
        self.headers = {
            "apikey": settings.supabase_service_role_key,
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    async def _request(self, method: str, path: str, **kwargs) -> Any:
        last_error: Exception | None = None
        for attempt in range(self.settings.request_retry_count):
            try:
                async with httpx.AsyncClient(timeout=self.settings.http_timeout_seconds) as client:
                    response = await client.request(
                        method,
                        f"{self.base_url}/{path}",
                        headers=self.headers,
                        **kwargs,
                    )
                    response.raise_for_status()
                    if not response.text.strip():
                        return []
                    return response.json()
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt == self.settings.request_retry_count - 1:
                    raise
                await asyncio.sleep((self.settings.request_retry_backoff_ms / 1000) * (attempt + 1))
        if last_error:
            raise last_error
        return []

    async def create_realtor(self, payload: dict) -> dict:
        payload.setdefault("automation_paused", False)
        payload.setdefault("created_at", utc_now_iso())
        payload.setdefault("updated_at", utc_now_iso())
        rows = await self._request("POST", "realtors", json=payload)
        return rows[0]

    async def update_realtor(self, realtor_id: str, payload: dict) -> dict:
        payload["updated_at"] = utc_now_iso()
        rows = await self._request("PATCH", f"realtors?id=eq.{realtor_id}", json=payload)
        return rows[0]

    async def get_realtor_by_id(self, realtor_id: str) -> dict | None:
        rows = await self._request("GET", f"realtors?id=eq.{realtor_id}&limit=1")
        return rows[0] if rows else None

    async def get_realtor_by_token(self, token: str) -> dict | None:
        rows = await self._request("GET", f"realtors?lead_webhook_token=eq.{quote(token, safe='')}&limit=1")
        return rows[0] if rows else None

    async def get_realtor_by_twilio_number(self, number: str) -> dict | None:
        rows = await self._request(
            "GET",
            f"realtors?twilio_phone_number=eq.{quote(number, safe='')}&limit=1",
        )
        return rows[0] if rows else None

    async def get_realtor_by_inbound_email(self, email_address: str) -> dict | None:
        rows = await self._request(
            "GET",
            f"realtors?inbound_email_address=eq.{quote(email_address, safe='@+._-')}&limit=1",
        )
        return rows[0] if rows else None

    async def create_lead(self, payload: dict) -> dict:
        payload.setdefault("manual_takeover", False)
        payload.setdefault("current_stage", "ENGAGE")
        payload.setdefault("created_at", utc_now_iso())
        payload.setdefault("updated_at", utc_now_iso())
        rows = await self._request("POST", "leads", json=payload)
        return rows[0]

    async def update_lead(self, lead_id: str, payload: dict) -> dict:
        payload["updated_at"] = utc_now_iso()
        rows = await self._request("PATCH", f"leads?id=eq.{lead_id}", json=payload)
        return rows[0]

    async def get_lead_by_id(self, lead_id: str) -> dict | None:
        rows = await self._request("GET", f"leads?id=eq.{lead_id}&limit=1")
        return rows[0] if rows else None

    async def list_leads_for_realtor(self, realtor_id: str, limit: int = 100) -> list[dict]:
        return await self._request(
            "GET",
            f"leads?realtor_id=eq.{realtor_id}&order=created_at.desc&limit={limit}",
        )

    async def find_lead_by_contact(self, realtor_id: str, phone: str | None, email: str | None) -> dict | None:
        if phone:
            rows = await self._request(
                "GET",
                f"leads?realtor_id=eq.{realtor_id}&phone=eq.{quote(phone, safe=' +()-')}&limit=1",
            )
            if rows:
                return rows[0]
        if email:
            rows = await self._request(
                "GET",
                f"leads?realtor_id=eq.{realtor_id}&email=eq.{quote(email, safe='@._-')}&limit=1",
            )
            if rows:
                return rows[0]
        return None

    async def create_conversation(self, payload: dict) -> dict:
        payload.setdefault("created_at", utc_now_iso())
        payload.setdefault("delivery_status", "logged")
        rows = await self._request("POST", "conversations", json=payload)
        return rows[0]

    async def list_conversations_for_lead(self, lead_id: str, limit: int = 50) -> list[dict]:
        return await self._request(
            "GET",
            f"conversations?lead_id=eq.{lead_id}&order=created_at.asc&limit={limit}",
        )

    async def get_recent_conversations(self, lead_id: str, limit: int) -> list[dict]:
        rows = await self._request(
            "GET",
            f"conversations?lead_id=eq.{lead_id}&order=created_at.desc&limit={limit}",
        )
        return list(reversed(rows))

    async def create_followup(self, payload: dict) -> dict:
        payload.setdefault("created_at", utc_now_iso())
        rows = await self._request("POST", "followups", json=payload)
        return rows[0]

    async def cancel_pending_followups(self, lead_id: str) -> None:
        await self._request(
            "PATCH",
            f"followups?lead_id=eq.{lead_id}&status=eq.PENDING",
            json={"status": "CANCELED"},
        )

    async def get_due_followups(self, now_iso: str) -> list[dict]:
        return await self._request(
            "GET",
            f"followups?status=eq.PENDING&send_at=lte.{quote(now_iso, safe=':TZ-.')}&order=send_at.asc",
        )

    async def mark_followup_sent(self, followup_id: str) -> dict:
        rows = await self._request(
            "PATCH",
            f"followups?id=eq.{followup_id}",
            json={"status": "SENT", "sent_at": utc_now_iso()},
        )
        return rows[0]

    async def get_metrics_for_realtor(self, realtor_id: str) -> dict:
        leads = await self.list_leads_for_realtor(realtor_id, limit=500)
        conversations = await self._request(
            "GET",
            "conversations?direction=eq.OUTBOUND&select=id,lead_id,delivery_status",
        )
        lead_ids = {lead["id"] for lead in leads}
        replies_sent = sum(
            1
            for item in conversations
            if item.get("lead_id") in lead_ids and item.get("delivery_status") in {"sent", "email_sent"}
        )
        calls_booked = sum(1 for lead in leads if lead.get("booked"))
        return {
            "leads_received": len(leads),
            "replies_sent": replies_sent,
            "calls_booked": calls_booked,
        }
