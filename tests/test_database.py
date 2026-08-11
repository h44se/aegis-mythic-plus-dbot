import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aegis_mythic_plus_dbot.database import Database
from aegis_mythic_plus_dbot.models import EventStatus, GroupRole, SignupState


async def create_event(database: Database, starts_at: datetime | None = None) -> int:
    event = await database.create_event(
        guild_id=1,
        channel_id=2,
        creator_id=3,
        dungeon_id="test",
        key_min=8,
        key_max=10,
        starts_at=starts_at or datetime.now(UTC) + timedelta(days=1),
    )
    return event.id


async def test_dps_waitlist_promotes_oldest_member(tmp_path: Path) -> None:
    database = Database(tmp_path / "aegis.db")
    await database.connect()
    try:
        event_id = await create_event(database)
        for user_id in (10, 11, 12, 13):
            await database.toggle_signup(event_id, user_id, GroupRole.DPS)

        signups = await database.signups(event_id)
        assert [
            signup.user_id for signup in signups if signup.state is SignupState.ACTIVE
        ] == [
            10,
            11,
            12,
        ]
        assert [
            signup.user_id
            for signup in signups
            if signup.state is SignupState.WAITLISTED
        ] == [13]

        await database.toggle_signup(event_id, 10, GroupRole.DPS)
        signups = await database.signups(event_id)
        assert {signup.user_id for signup in signups} == {11, 12, 13}
        assert all(signup.state is SignupState.ACTIVE for signup in signups)
    finally:
        await database.close()


async def test_switching_roles_promotes_previous_waitlist(tmp_path: Path) -> None:
    database = Database(tmp_path / "aegis.db")
    await database.connect()
    try:
        event_id = await create_event(database)
        await database.toggle_signup(event_id, 10, GroupRole.TANK)
        await database.toggle_signup(event_id, 11, GroupRole.TANK)

        await database.toggle_signup(event_id, 10, GroupRole.HEALER)

        signups = {
            signup.user_id: signup for signup in await database.signups(event_id)
        }
        assert signups[10].role is GroupRole.HEALER
        assert signups[10].state is SignupState.ACTIVE
        assert signups[11].role is GroupRole.TANK
        assert signups[11].state is SignupState.ACTIVE
    finally:
        await database.close()


async def test_concurrent_signups_do_not_overfill_role(tmp_path: Path) -> None:
    database = Database(tmp_path / "aegis.db")
    await database.connect()
    try:
        event_id = await create_event(database)
        await asyncio.gather(
            *(
                database.toggle_signup(event_id, user_id, GroupRole.DPS)
                for user_id in range(10, 15)
            )
        )

        signups = await database.signups(event_id)
        assert sum(signup.state is SignupState.ACTIVE for signup in signups) == 3
        assert sum(signup.state is SignupState.WAITLISTED for signup in signups) == 2
    finally:
        await database.close()


async def test_lifecycle_starts_and_archives_events(tmp_path: Path) -> None:
    database = Database(tmp_path / "aegis.db")
    await database.connect()
    try:
        now = datetime.now(UTC)
        event_id = await create_event(database, now - timedelta(hours=13))

        await database.advance_lifecycle(now)

        event = await database.require_event(event_id)
        assert event.status is EventStatus.ARCHIVED
    finally:
        await database.close()
