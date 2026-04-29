from enum import StrEnum


class LeadState(StrEnum):
    NEW_LEAD = "NEW_LEAD"
    INITIAL_REPLY = "INITIAL_REPLY"
    QUALIFYING = "QUALIFYING"
    PUSH_TO_BOOK = "PUSH_TO_BOOK"
    FOLLOWUP = "FOLLOWUP"
    BOOKED = "BOOKED"
    DEAD = "DEAD"


class MessageDirection(StrEnum):
    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"
    SYSTEM = "SYSTEM"


class FollowupStatus(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    CANCELED = "CANCELED"
