import asyncio
import json
import logging
import re

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class GroqService:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def extract_lead_details(self, text: str) -> dict:
        if not text:
            return {"intent": "unknown", "budget": None, "timeline": None, "location": None}
        if not self.settings.groq_api_key:
            return self._fallback_extract(text)

        prompt = (
            "Extract intent, budget, timeline, and location from this real estate lead. "
            "Return strict JSON with keys intent,budget,timeline,location. "
            "Intent must be one of buyer,seller,investor,spam,unknown.\n"
            f"Lead text: {text}"
        )
        try:
            content = await self._chat(prompt)
            data = json.loads(content)
            return {
                "intent": data.get("intent", "unknown"),
                "budget": data.get("budget"),
                "timeline": data.get("timeline"),
                "location": data.get("location"),
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("groq_extract_failed", extra={"error": str(exc)})
            return self._fallback_extract(text)

    async def generate_reply(
        self,
        realtor: dict,
        lead: dict,
        stage: str,
        conversation_memory: list[dict],
    ) -> str:
        if not self.settings.groq_api_key:
            return self._fallback_reply(realtor, lead, stage)

        memory_text = "\n".join(
            f"{item.get('direction', 'UNKNOWN')}: {item.get('body', '')}" for item in conversation_memory
        )
        prompt = (
            f"You are an assistant for {realtor.get('full_name', 'the realtor')} "
            f"at {realtor.get('business_name') or 'their real estate business'}. "
            "Write a short natural US-English message for a real estate lead. "
            "Stages: ENGAGE asks if this is for personal use or investment. "
            "QUALIFY asks either budget or timeline, one missing item at a time. "
            "POSITION acknowledges the lead and guides toward the next step. "
            "BOOKING invites the lead to book using the Calendly link. "
            "Rules: do not push booking in the first message, ask only one question, keep under 25 words, natural tone, no complex advice. "
            f"Current stage: {stage}. "
            f"Lead intent: {lead.get('intent')}. Budget: {lead.get('budget')}. Timeline: {lead.get('timeline')}. "
            f"Location: {lead.get('location')}. Calendly link: {realtor.get('calendly_link')}. "
            f"Recent conversation:\n{memory_text or 'No previous messages.'}"
        )
        try:
            reply = await self._chat(prompt)
            cleaned = " ".join(reply.split())
            return cleaned[:180] if cleaned else self.settings.fallback_reply_text
        except Exception as exc:  # noqa: BLE001
            logger.warning("groq_reply_failed", extra={"error": str(exc)})
            return self._fallback_reply(realtor, lead, stage)

    async def _chat(self, prompt: str) -> str:
        headers = {
            "Authorization": f"Bearer {self.settings.groq_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.settings.groq_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        }
        for attempt in range(self.settings.request_retry_count):
            try:
                async with httpx.AsyncClient(timeout=self.settings.http_timeout_seconds) as client:
                    response = await client.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers=headers,
                        json=payload,
                    )
                    response.raise_for_status()
                    body = response.json()
                    return body["choices"][0]["message"]["content"]
            except httpx.HTTPError:
                if attempt == self.settings.request_retry_count - 1:
                    raise
                await asyncio.sleep((self.settings.request_retry_backoff_ms / 1000) * (attempt + 1))
        raise RuntimeError("Groq request failed")

    def _fallback_extract(self, text: str) -> dict:
        lower = text.lower()
        intent = "unknown"
        if "sell" in lower:
            intent = "seller"
        elif "buy" in lower or "house" in lower or "home" in lower:
            intent = "buyer"
        elif "invest" in lower:
            intent = "investor"
        elif "seo" in lower or "marketing" in lower or "loan" in lower:
            intent = "spam"

        budget = None
        match = re.search(r"\$?\s?(\d{3,7})", text.replace(",", ""))
        if match:
            budget = float(match.group(1))

        timeline = None
        for option in ["asap", "urgent", "immediately", "next month", "0-3 months", "3-6 months"]:
            if option in lower:
                timeline = option
                break

        location = None
        location_match = re.search(r"in\s+([A-Z][a-zA-Z\s]+)", text)
        if location_match:
            location = location_match.group(1).strip()

        return {"intent": intent, "budget": budget, "timeline": timeline, "location": location}

    def _fallback_reply(self, realtor: dict, lead: dict, stage: str) -> str:
        link = realtor.get("calendly_link") or ""
        if stage == "ENGAGE":
            return "Thanks for reaching out. Is this for your personal move or an investment?"
        if stage == "QUALIFY":
            if lead.get("budget") is None:
                return "Helpful to know. What price range are you considering?"
            return "Got it. What timeline are you working with?"
        if stage == "POSITION":
            return "Thanks, that helps. I can point you in the right direction. Which area are you focused on?"
        if link:
            return f"Thanks, that gives me a clear picture. Want to grab a quick time here? {link}"
        return self.settings.fallback_reply_text
