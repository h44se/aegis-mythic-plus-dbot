from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo


def parse_key_level(value: str, allowed_levels: tuple[int, ...]) -> tuple[int, int]:
    normalized = value.strip().replace("+", "").replace("–", "-")
    parts = [part.strip() for part in normalized.split("-", maxsplit=1)]
    try:
        levels = [int(part) for part in parts]
    except ValueError as error:
        raise ValueError(
            "Use an exact level like +10 or a range like +8-+10"
        ) from error
    if len(levels) == 1:
        levels.append(levels[0])
    key_min, key_max = sorted(levels)
    if key_min not in allowed_levels or key_max not in allowed_levels:
        allowed = ", ".join(f"+{level}" for level in allowed_levels)
        raise ValueError(f"Key levels must be configured values: {allowed}")
    return key_min, key_max


def parse_event_time(date: str, time: str, timezone: ZoneInfo) -> datetime:
    try:
        local = datetime.strptime(
            f"{date.strip()} {time.strip()}", "%d.%m.%Y %H:%M"
        ).replace(tzinfo=timezone)
    except ValueError as error:
        raise ValueError("Use date DD.MM.YYYY and 24-hour time HH:MM") from error

    starts_at = local.astimezone(UTC)
    now = datetime.now(UTC)
    if starts_at <= now:
        raise ValueError("Event time must be in the future")
    if starts_at > now + timedelta(days=14):
        raise ValueError("Events can be scheduled at most 14 days ahead")
    return starts_at


def next_whole_hour(timezone: ZoneInfo, *, now: datetime | None = None) -> datetime:
    local_now = datetime.now(timezone) if now is None else now.astimezone(timezone)
    return (local_now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
