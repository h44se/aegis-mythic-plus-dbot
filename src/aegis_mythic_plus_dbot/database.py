import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiosqlite

from aegis_mythic_plus_dbot.models import (
    ROLE_CAPACITY,
    Event,
    EventStatus,
    GroupRole,
    Signup,
    SignupState,
)

CURRENT_SCHEMA_VERSION = 1
MAX_WAITLISTED_PER_ROLE = 25

SCHEMA = f"""
BEGIN IMMEDIATE;

CREATE TABLE schema_version (
    version INTEGER NOT NULL
);
INSERT INTO schema_version(version) VALUES ({CURRENT_SCHEMA_VERSION});

CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER UNIQUE,
    creator_id INTEGER NOT NULL,
    dungeon_id TEXT NOT NULL,
    key_min INTEGER NOT NULL,
    key_max INTEGER NOT NULL,
    starts_at TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (key_min <= key_max)
);
CREATE INDEX events_status_starts_at
ON events(status, starts_at);

CREATE TABLE signups (
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    state TEXT NOT NULL,
    joined_at TEXT NOT NULL,
    PRIMARY KEY (event_id, user_id)
);
CREATE INDEX signups_queue
ON signups(event_id, role, state, joined_at);

COMMIT;
"""


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._connection: aiosqlite.Connection | None = None
        self._write_lock = asyncio.Lock()

    async def connect(self) -> None:
        is_new_database = not self.path.exists()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = await aiosqlite.connect(self.path)
        try:
            connection.row_factory = aiosqlite.Row
            await connection.execute("PRAGMA foreign_keys = ON")
            await connection.execute("PRAGMA journal_mode = WAL")
            await connection.execute("PRAGMA busy_timeout = 5000")
            if is_new_database:
                await connection.executescript(SCHEMA)
                await connection.commit()
            else:
                try:
                    cursor = await connection.execute(
                        "SELECT version FROM schema_version"
                    )
                    rows = await cursor.fetchall()
                except aiosqlite.Error as error:
                    raise ValueError(
                        "Existing database is missing a valid schema_version table"
                    ) from error
                validate_schema_version([row["version"] for row in rows])
        except BaseException:
            await connection.close()
            raise
        self._connection = connection

    async def close(self) -> None:
        if self._connection is not None:
            await self._connection.close()
            self._connection = None

    @property
    def connection(self) -> aiosqlite.Connection:
        if self._connection is None:
            raise RuntimeError("Database is not connected")
        return self._connection

    async def create_event(
        self,
        *,
        guild_id: int,
        channel_id: int,
        creator_id: int,
        dungeon_id: str,
        key_min: int,
        key_max: int,
        starts_at: datetime,
    ) -> Event:
        now = datetime.now(UTC)
        async with self._write_lock:
            cursor = await self.connection.execute(
                """
                INSERT INTO events(
                    guild_id, channel_id, creator_id, dungeon_id, key_min,
                    key_max, starts_at, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    guild_id,
                    channel_id,
                    creator_id,
                    dungeon_id,
                    key_min,
                    key_max,
                    _timestamp(starts_at),
                    EventStatus.SCHEDULED,
                    _timestamp(now),
                    _timestamp(now),
                ),
            )
            await self.connection.commit()
            event_id = cursor.lastrowid
        if event_id is None:
            raise RuntimeError("SQLite did not return an event id")
        event = await self.get_event(event_id)
        if event is None:
            raise RuntimeError("Created event could not be loaded")
        return event

    async def set_message_id(self, event_id: int, message_id: int) -> Event:
        await self._update(
            "UPDATE events SET message_id = ?, updated_at = ? WHERE id = ?",
            (message_id, _timestamp(datetime.now(UTC)), event_id),
        )
        return await self.require_event(event_id)

    async def delete_event(self, event_id: int) -> None:
        await self._update("DELETE FROM events WHERE id = ?", (event_id,))

    async def get_event(self, event_id: int) -> Event | None:
        cursor = await self.connection.execute(
            "SELECT * FROM events WHERE id = ?", (event_id,)
        )
        row = await cursor.fetchone()
        return None if row is None else _event(row)

    async def require_event(self, event_id: int) -> Event:
        event = await self.get_event(event_id)
        if event is None:
            raise LookupError("Event no longer exists")
        return event

    async def event_for_message(self, message_id: int) -> Event | None:
        cursor = await self.connection.execute(
            "SELECT * FROM events WHERE message_id = ?", (message_id,)
        )
        row = await cursor.fetchone()
        return None if row is None else _event(row)

    async def upcoming_events(
        self, guild_id: int, limit: int = 25, creator_id: int | None = None
    ) -> list[Event]:
        creator_clause = "" if creator_id is None else " AND creator_id = ?"
        parameters: tuple[object, ...] = (
            guild_id,
            EventStatus.SCHEDULED,
            _timestamp(datetime.now(UTC)),
        )
        if creator_id is not None:
            parameters += (creator_id,)
        parameters += (limit,)
        cursor = await self.connection.execute(
            f"""
            SELECT * FROM events
            WHERE guild_id = ? AND status = ? AND starts_at > ?{creator_clause}
            ORDER BY starts_at LIMIT ?
            """,
            parameters,
        )
        return [_event(row) for row in await cursor.fetchall()]

    async def signups(self, event_id: int) -> list[Signup]:
        cursor = await self.connection.execute(
            """
            SELECT * FROM signups WHERE event_id = ?
            ORDER BY role, state, joined_at
            """,
            (event_id,),
        )
        return [_signup(row) for row in await cursor.fetchall()]

    async def toggle_signup(
        self, event_id: int, user_id: int, role: GroupRole
    ) -> tuple[Event, list[Signup]]:
        async with self._write_lock:
            await self.connection.execute("BEGIN IMMEDIATE")
            try:
                event = await self.require_event(event_id)
                if event.status is not EventStatus.SCHEDULED:
                    raise ValueError("Signups are closed for this event")
                if event.starts_at <= datetime.now(UTC):
                    raise ValueError("This event has already started")

                cursor = await self.connection.execute(
                    "SELECT * FROM signups WHERE event_id = ? AND user_id = ?",
                    (event_id, user_id),
                )
                existing_row = await cursor.fetchone()
                if existing_row is not None:
                    existing = _signup(existing_row)
                    await self.connection.execute(
                        "DELETE FROM signups WHERE event_id = ? AND user_id = ?",
                        (event_id, user_id),
                    )
                    if existing.state is SignupState.ACTIVE:
                        await self._promote(event_id, existing.role)
                    if existing.role is role:
                        await self.connection.commit()
                        return event, await self.signups(event_id)

                cursor = await self.connection.execute(
                    """
                    SELECT COUNT(*) AS count FROM signups
                    WHERE event_id = ? AND role = ? AND state = ?
                    """,
                    (event_id, role, SignupState.ACTIVE),
                )
                row = await cursor.fetchone()
                active_count = 0 if row is None else int(row["count"])
                state = (
                    SignupState.ACTIVE
                    if active_count < ROLE_CAPACITY[role]
                    else SignupState.WAITLISTED
                )
                if state is SignupState.WAITLISTED:
                    cursor = await self.connection.execute(
                        """
                        SELECT COUNT(*) AS count FROM signups
                        WHERE event_id = ? AND role = ? AND state = ?
                        """,
                        (event_id, role, SignupState.WAITLISTED),
                    )
                    row = await cursor.fetchone()
                    waitlisted_count = 0 if row is None else int(row["count"])
                    if waitlisted_count >= MAX_WAITLISTED_PER_ROLE:
                        raise ValueError(
                            f"Waitlist for role {role.value} is full "
                            f"({MAX_WAITLISTED_PER_ROLE} users)"
                        )
                await self.connection.execute(
                    """
                    INSERT INTO signups(event_id, user_id, role, state, joined_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (event_id, user_id, role, state, _timestamp(datetime.now(UTC))),
                )
                await self.connection.commit()
            except BaseException:
                await self.connection.rollback()
                raise
        return event, await self.signups(event_id)

    async def add_creator_signup(
        self, event_id: int, user_id: int, role: GroupRole
    ) -> None:
        await self.toggle_signup(event_id, user_id, role)

    async def update_event(
        self,
        event_id: int,
        *,
        dungeon_id: str,
        key_min: int,
        key_max: int,
        starts_at: datetime,
    ) -> Event:
        event = await self.require_event(event_id)
        if event.status is not EventStatus.SCHEDULED:
            raise ValueError("Only scheduled events can be edited")
        await self._update(
            """
            UPDATE events SET dungeon_id = ?, key_min = ?, key_max = ?,
                starts_at = ?, updated_at = ? WHERE id = ?
            """,
            (
                dungeon_id,
                key_min,
                key_max,
                _timestamp(starts_at),
                _timestamp(datetime.now(UTC)),
                event_id,
            ),
        )
        return await self.require_event(event_id)

    async def cancel_event(self, event_id: int) -> Event:
        event = await self.require_event(event_id)
        if event.status is not EventStatus.SCHEDULED:
            raise ValueError("Only scheduled events can be cancelled")
        await self._set_status(event_id, EventStatus.CANCELLED)
        return await self.require_event(event_id)

    async def advance_lifecycle(self, now: datetime) -> list[Event]:
        changed: list[Event] = []
        cursor = await self.connection.execute(
            "SELECT id FROM events WHERE status = ? AND starts_at <= ?",
            (EventStatus.SCHEDULED, _timestamp(now)),
        )
        for row in await cursor.fetchall():
            event_id = int(row["id"])
            await self._set_status(event_id, EventStatus.STARTED)
            changed.append(await self.require_event(event_id))

        archive_before = now - timedelta(hours=12)
        cursor = await self.connection.execute(
            "SELECT id FROM events WHERE status = ? AND starts_at <= ?",
            (EventStatus.STARTED, _timestamp(archive_before)),
        )
        for row in await cursor.fetchall():
            event_id = int(row["id"])
            await self._set_status(event_id, EventStatus.ARCHIVED)
            changed.append(await self.require_event(event_id))
        return changed

    async def _promote(self, event_id: int, role: GroupRole) -> None:
        cursor = await self.connection.execute(
            """
            SELECT user_id FROM signups
            WHERE event_id = ? AND role = ? AND state = ?
            ORDER BY joined_at LIMIT 1
            """,
            (event_id, role, SignupState.WAITLISTED),
        )
        row = await cursor.fetchone()
        if row is not None:
            await self.connection.execute(
                """
                UPDATE signups SET state = ? WHERE event_id = ? AND user_id = ?
                """,
                (SignupState.ACTIVE, event_id, int(row["user_id"])),
            )

    async def _set_status(self, event_id: int, status: EventStatus) -> None:
        await self._update(
            "UPDATE events SET status = ?, updated_at = ? WHERE id = ?",
            (status, _timestamp(datetime.now(UTC)), event_id),
        )

    async def _update(self, query: str, parameters: tuple[object, ...]) -> None:
        async with self._write_lock:
            await self.connection.execute(query, parameters)
            await self.connection.commit()


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def validate_schema_version(versions: Sequence[object]) -> None:
    if len(versions) != 1:
        raise ValueError(
            "Database schema_version must contain exactly one row; "
            f"found {len(versions)}"
        )

    version = versions[0]
    if type(version) is not int:
        raise ValueError(
            "Database schema version is malformed; expected an integer, "
            f"got {version!r}"
        )
    if version > CURRENT_SCHEMA_VERSION:
        raise ValueError(
            f"Database schema version {version} is newer than supported version "
            f"{CURRENT_SCHEMA_VERSION}"
        )
    if version < CURRENT_SCHEMA_VERSION:
        raise ValueError(
            f"Database schema version {version} is older than supported version "
            f"{CURRENT_SCHEMA_VERSION}"
        )


def _datetime(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


def _event(row: aiosqlite.Row) -> Event:
    return Event(
        id=int(row["id"]),
        guild_id=int(row["guild_id"]),
        channel_id=int(row["channel_id"]),
        message_id=None if row["message_id"] is None else int(row["message_id"]),
        creator_id=int(row["creator_id"]),
        dungeon_id=str(row["dungeon_id"]),
        key_min=int(row["key_min"]),
        key_max=int(row["key_max"]),
        starts_at=_datetime(str(row["starts_at"])),
        status=EventStatus(str(row["status"])),
        created_at=_datetime(str(row["created_at"])),
        updated_at=_datetime(str(row["updated_at"])),
    )


def _signup(row: aiosqlite.Row) -> Signup:
    return Signup(
        event_id=int(row["event_id"]),
        user_id=int(row["user_id"]),
        role=GroupRole(str(row["role"])),
        state=SignupState(str(row["state"])),
        joined_at=_datetime(str(row["joined_at"])),
    )
