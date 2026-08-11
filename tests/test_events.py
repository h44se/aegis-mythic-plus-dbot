from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from aegis_mythic_plus_dbot.services.events import (
    next_whole_hour,
    parse_event_time,
    parse_key_level,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("+10", (10, 10)), ("+8-+10", (8, 10)), ("10-8", (8, 10))],
)
def test_parses_key_levels(value: str, expected: tuple[int, int]) -> None:
    assert parse_key_level(value, (2, 8, 10)) == expected


def test_rejects_unconfigured_key_level() -> None:
    with pytest.raises(ValueError, match="configured values"):
        parse_key_level("+9", (2, 8, 10))


def test_parses_event_time_in_guild_timezone() -> None:
    future = datetime.now(ZoneInfo("Europe/Berlin")) + timedelta(days=1)

    result = parse_event_time(
        future.strftime("%d.%m.%Y"), future.strftime("%H:%M"), ZoneInfo("Europe/Berlin")
    )

    assert result.tzinfo is UTC
    assert result > datetime.now(UTC)


def test_rejects_non_eu_event_date() -> None:
    with pytest.raises(ValueError, match=r"DD\.MM\.YYYY"):
        parse_event_time("2026-08-12", "20:00", ZoneInfo("Europe/Berlin"))


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        ((2026, 8, 11, 14, 17, 42), (2026, 8, 11, 15, 0, 0)),
        ((2026, 8, 11, 23, 17, 42), (2026, 8, 12, 0, 0, 0)),
    ],
)
def test_next_whole_hour(
    now: tuple[int, int, int, int, int, int],
    expected: tuple[int, int, int, int, int, int],
) -> None:
    timezone = ZoneInfo("Europe/Berlin")

    result = next_whole_hour(timezone, now=datetime(*now, tzinfo=timezone))

    assert result == datetime(*expected, tzinfo=timezone)
