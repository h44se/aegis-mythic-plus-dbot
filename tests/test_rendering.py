from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aegis_mythic_plus_dbot.config import Config, Dungeon
from aegis_mythic_plus_dbot.models import (
    Event,
    EventStatus,
    GroupRole,
    Signup,
    SignupState,
)
from aegis_mythic_plus_dbot.rendering import event_embed


def test_maximum_signup_fields_fit_discord_embed_value_limit() -> None:
    now = datetime.now(UTC)
    config = Config(
        discord_token="token",
        guild_id=1,
        event_channel_id=2,
        timezone=ZoneInfo("UTC"),
        manager_role_ids=(),
        dungeons=(Dungeon("test", "Test Dungeon", "Test"),),
        key_levels=(10,),
        database_path=Path("unused.db"),
    )
    event = Event(
        id=1,
        guild_id=1,
        channel_id=2,
        message_id=None,
        creator_id=3,
        dungeon_id="test",
        key_min=10,
        key_max=10,
        starts_at=now,
        status=EventStatus.SCHEDULED,
        created_at=now,
        updated_at=now,
    )
    capacities = {GroupRole.TANK: 1, GroupRole.HEALER: 1, GroupRole.DPS: 3}
    next_user_id = 10_000_000_000_000_000_000
    signups: list[Signup] = []
    for role, capacity in capacities.items():
        for state, count in (
            (SignupState.ACTIVE, capacity),
            (SignupState.WAITLISTED, 25),
        ):
            for _ in range(count):
                signups.append(Signup(event.id, next_user_id, role, state, now))
                next_user_id += 1

    embed = event_embed(config, event, signups)
    signup_fields = embed.fields[1:]

    assert len(signup_fields) == 3
    for field in signup_fields:
        assert field.value is not None
        assert len(field.value) <= 1024
