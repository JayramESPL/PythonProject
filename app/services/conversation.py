from app.domain.enums import LeadState


class ConversationEngine:
    def decide(self, lead: dict) -> dict:
        stage = self._determine_stage(lead)
        if lead.get("booked"):
            return {"next_state": LeadState.BOOKED.value, "stage": "BOOKING", "push_booking": True}
        if lead.get("intent") == "spam" or lead.get("opted_out"):
            return {"next_state": LeadState.DEAD.value, "stage": "DEAD", "push_booking": False}
        if stage == "ENGAGE":
            return {"next_state": LeadState.INITIAL_REPLY.value, "stage": stage, "push_booking": False}
        if stage == "QUALIFY":
            return {"next_state": LeadState.QUALIFYING.value, "stage": stage, "push_booking": False}
        if stage == "POSITION":
            return {"next_state": LeadState.QUALIFYING.value, "stage": stage, "push_booking": False}
        return {"next_state": LeadState.PUSH_TO_BOOK.value, "stage": "BOOKING", "push_booking": True}

    def _determine_stage(self, lead: dict) -> str:
        intent = lead.get("intent")
        budget = lead.get("budget")
        timeline = lead.get("timeline")
        reply_count = int(lead.get("reply_count", 0))

        if intent in {None, "", "unknown"}:
            return "ENGAGE"
        if budget is None or not timeline:
            return "QUALIFY"
        if reply_count < 2:
            return "POSITION"
        return "BOOKING"
