from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class GroupRole(StrEnum):
    TANK = "tank"
    HEALER = "healer"
    DPS = "dps"


class SignupState(StrEnum):
    ACTIVE = "active"
    WAITLISTED = "waitlisted"


class EventStatus(StrEnum):
    SCHEDULED = "scheduled"
    STARTED = "started"
    CANCELLED = "cancelled"
    ARCHIVED = "archived"


@dataclass(frozen=True, slots=True)
class Event:
    id: int
    guild_id: int
    channel_id: int
    message_id: int | None
    creator_id: int
    dungeon_id: str
    key_min: int
    key_max: int
    starts_at: datetime
    status: EventStatus
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Signup:
    event_id: int
    user_id: int
    role: GroupRole
    state: SignupState
    joined_at: datetime


ROLE_CAPACITY = {
    GroupRole.TANK: 1,
    GroupRole.HEALER: 1,
    GroupRole.DPS: 3,
}
