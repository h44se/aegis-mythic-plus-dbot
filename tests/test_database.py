import asyncio
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aegis_mythic_plus_dbot.database import CURRENT_SCHEMA_VERSION, Database
from aegis_mythic_plus_dbot.models import EventStatus, GroupRole, SignupState


async def create_event(
    database: Database,
    starts_at: datetime | None = None,
    creator_id: int = 3,
) -> int:
    event = await database.create_event(
        guild_id=1,
        channel_id=2,
        creator_id=creator_id,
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


async def test_waitlist_rejects_twenty_sixth_member(tmp_path: Path) -> None:
    database = Database(tmp_path / "aegis.db")
    await database.connect()
    try:
        event_id = await create_event(database)
        for user_id in range(10, 38):
            await database.toggle_signup(event_id, user_id, GroupRole.DPS)

        signups = await database.signups(event_id)
        assert sum(signup.state is SignupState.WAITLISTED for signup in signups) == 25

        with pytest.raises(ValueError, match="Waitlist for role dps is full"):
            await database.toggle_signup(event_id, 38, GroupRole.DPS)

        assert len(await database.signups(event_id)) == 28
    finally:
        await database.close()


async def test_full_waitlist_role_switch_preserves_old_signup(tmp_path: Path) -> None:
    database = Database(tmp_path / "aegis.db")
    await database.connect()
    try:
        event_id = await create_event(database)
        await database.toggle_signup(event_id, 10, GroupRole.TANK)
        for user_id in range(100, 126):
            await database.toggle_signup(event_id, user_id, GroupRole.HEALER)

        with pytest.raises(ValueError, match="Waitlist for role healer is full"):
            await database.toggle_signup(event_id, 10, GroupRole.HEALER)

        signups = {
            signup.user_id: signup for signup in await database.signups(event_id)
        }
        assert signups[10].role is GroupRole.TANK
        assert signups[10].state is SignupState.ACTIVE
        assert len(signups) == 27
    finally:
        await database.close()


async def test_upcoming_events_filters_creator_before_limit(tmp_path: Path) -> None:
    database = Database(tmp_path / "aegis.db")
    await database.connect()
    try:
        now = datetime.now(UTC)
        await create_event(database, now + timedelta(hours=1), creator_id=10)
        expected_id = await create_event(
            database, now + timedelta(hours=2), creator_id=20
        )
        await create_event(database, now + timedelta(hours=3), creator_id=20)

        events = await database.upcoming_events(1, limit=1, creator_id=20)

        assert [event.id for event in events] == [expected_id]
    finally:
        await database.close()


async def test_new_database_initializes_and_reopens_schema(tmp_path: Path) -> None:
    path = tmp_path / "aegis.db"
    database = Database(path)
    await database.connect()
    await database.close()

    with closing(sqlite3.connect(path)) as connection:
        versions = connection.execute("SELECT version FROM schema_version").fetchall()
    assert versions == [(CURRENT_SCHEMA_VERSION,)]

    reopened = Database(path)
    await reopened.connect()
    await reopened.close()


@pytest.mark.parametrize(
    ("schema", "message"),
    [
        ("", "missing a valid schema_version table"),
        ("CREATE TABLE schema_version(version INTEGER)", "exactly one row"),
        (
            """
            CREATE TABLE schema_version(version INTEGER);
            INSERT INTO schema_version VALUES (1), (1);
            """,
            "exactly one row",
        ),
        (
            """
            CREATE TABLE schema_version(version);
            INSERT INTO schema_version VALUES ('one');
            """,
            "malformed",
        ),
    ],
)
async def test_existing_database_rejects_malformed_schema_version(
    tmp_path: Path, schema: str, message: str
) -> None:
    path = tmp_path / "aegis.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(schema)

    database = Database(path)
    with pytest.raises(ValueError, match=message):
        await database.connect()


@pytest.mark.parametrize(
    ("version", "direction"),
    [(CURRENT_SCHEMA_VERSION - 1, "older"), (CURRENT_SCHEMA_VERSION + 1, "newer")],
)
async def test_existing_database_rejects_unsupported_schema_version(
    tmp_path: Path, version: int, direction: str
) -> None:
    path = tmp_path / "aegis.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE schema_version(version INTEGER NOT NULL)")
        connection.execute("INSERT INTO schema_version VALUES (?)", (version,))
        connection.commit()

    database = Database(path)
    with pytest.raises(ValueError, match=direction):
        await database.connect()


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
