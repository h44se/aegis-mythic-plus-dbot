from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import discord

from aegis_mythic_plus_dbot.bot import AegisBot
from aegis_mythic_plus_dbot.cogs.lfm import (
    ConfirmCreateView,
    EventDraft,
    LfmCog,
    ManageEventSelect,
    cleanup_failed_publication,
    show_manage_events,
)
from aegis_mythic_plus_dbot.config import Config, Dungeon
from aegis_mythic_plus_dbot.database import Database
from aegis_mythic_plus_dbot.models import Event, EventStatus


def config(tmp_path: Path) -> Config:
    return Config(
        discord_token="token",
        guild_id=1,
        event_channel_id=2,
        timezone=ZoneInfo("UTC"),
        manager_role_ids=(),
        dungeons=(Dungeon("test", "Test Dungeon", "Test"),),
        key_levels=(10,),
        database_path=tmp_path / "aegis.db",
    )


def event(
    event_id: int,
    *,
    message_id: int | None = 100,
    status: EventStatus = EventStatus.SCHEDULED,
) -> Event:
    now = datetime.now(UTC)
    return Event(
        id=event_id,
        guild_id=1,
        channel_id=2,
        message_id=message_id,
        creator_id=3,
        dungeon_id="test",
        key_min=10,
        key_max=10,
        starts_at=now + timedelta(days=1),
        status=status,
        created_at=now,
        updated_at=now,
    )


async def test_retry_queue_drops_resolved_missing_and_terminal_events() -> None:
    bot = cast(AegisBot, MagicMock(spec=AegisBot))
    database = MagicMock(spec=Database)
    bot.database = cast(Database, database)
    events = {
        1: None,
        2: event(2, message_id=None, status=EventStatus.CANCELLED),
        3: event(3),
        4: event(4),
    }

    async def get_event(event_id: int) -> Event | None:
        return events[event_id]

    database.get_event = AsyncMock(side_effect=get_event)
    cog = object.__new__(LfmCog)
    cog.bot = bot
    cog.failed_event_ids = set(events)

    async def refresh(_bot: AegisBot, current: Event) -> bool:
        return current.id == 3

    with patch(
        "aegis_mythic_plus_dbot.cogs.lfm.refresh_event_message",
        new=refresh,
    ):
        await cog.retry_failed_refreshes()

    assert cog.failed_event_ids == {4}


async def test_publication_compensates_when_message_id_persistence_fails(
    tmp_path: Path,
) -> None:
    bot = cast(AegisBot, MagicMock(spec=AegisBot))
    bot.config = config(tmp_path)
    database = MagicMock(spec=Database)
    bot.database = cast(Database, database)
    created = event(7, message_id=None)
    database.create_event = AsyncMock(return_value=created)
    database.signups = AsyncMock(return_value=[])
    database.set_message_id = AsyncMock(side_effect=RuntimeError("write failed"))
    database.delete_event = AsyncMock()

    channel = MagicMock(spec=discord.TextChannel)
    message = MagicMock(spec=discord.Message)
    message.id = 99
    message.channel = channel
    message.delete = AsyncMock()
    channel.send = AsyncMock(return_value=message)
    bot.get_channel = MagicMock(return_value=channel)

    interaction = MagicMock(spec=discord.Interaction)
    interaction.user.id = 3
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    view = ConfirmCreateView(
        bot,
        EventDraft(dungeon_id="test"),
        10,
        10,
        created.starts_at,
    )
    publish = cast(discord.ui.Button[ConfirmCreateView], view.children[0])

    await publish.callback(interaction)

    message.delete.assert_awaited_once_with()
    database.delete_event.assert_awaited_once_with(created.id)
    interaction.followup.send.assert_awaited_once_with(
        "The event could not be published. Please try again.", ephemeral=True
    )
    interaction.edit_original_response.assert_not_awaited()


async def test_publication_validates_channel_before_creating_event(
    tmp_path: Path,
) -> None:
    bot = cast(AegisBot, MagicMock(spec=AegisBot))
    bot.config = config(tmp_path)
    database = MagicMock(spec=Database)
    bot.database = cast(Database, database)
    database.create_event = AsyncMock()
    bot.get_channel = MagicMock(return_value=None)
    interaction = MagicMock(spec=discord.Interaction)
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    view = ConfirmCreateView(
        bot,
        EventDraft(dungeon_id="test"),
        10,
        10,
        datetime.now(UTC) + timedelta(days=1),
    )
    publish = cast(discord.ui.Button[ConfirmCreateView], view.children[0])

    await publish.callback(interaction)

    database.create_event.assert_not_awaited()
    interaction.followup.send.assert_awaited_once_with(
        "The configured event channel is unavailable.", ephemeral=True
    )


async def test_manage_events_filters_by_creator_before_database_limit(
    tmp_path: Path,
) -> None:
    bot = cast(AegisBot, MagicMock(spec=AegisBot))
    bot.config = config(tmp_path)
    database = MagicMock(spec=Database)
    database.upcoming_events = AsyncMock(return_value=[event(7)])
    bot.database = cast(Database, database)
    interaction = MagicMock(spec=discord.Interaction)
    interaction.user.id = 3
    interaction.response.edit_message = AsyncMock()

    await show_manage_events(bot, interaction, "edit")

    database.upcoming_events.assert_awaited_once_with(1, creator_id=3)


def test_manage_event_select_labels_fit_discord_limit(tmp_path: Path) -> None:
    bot = cast(AegisBot, MagicMock(spec=AegisBot))
    bot.config = config(tmp_path)
    long_id = "d" * 100
    current = event(7)
    current = Event(
        id=current.id,
        guild_id=current.guild_id,
        channel_id=current.channel_id,
        message_id=current.message_id,
        creator_id=current.creator_id,
        dungeon_id=long_id,
        key_min=current.key_min,
        key_max=current.key_max,
        starts_at=current.starts_at,
        status=current.status,
        created_at=current.created_at,
        updated_at=current.updated_at,
    )

    select = ManageEventSelect(bot, [current], "edit")

    assert len(select.options[0].label) == 100


async def test_cleanup_retains_event_when_orphan_message_cannot_be_deleted(
    tmp_path: Path,
) -> None:
    bot = cast(AegisBot, MagicMock(spec=AegisBot))
    bot.config = config(tmp_path)
    database = MagicMock(spec=Database)
    database.delete_event = AsyncMock()
    bot.database = cast(Database, database)
    message = MagicMock(spec=discord.Message)
    message.id = 99
    message.channel.id = 2
    message.delete = AsyncMock(side_effect=RuntimeError("delete failed"))

    await cleanup_failed_publication(bot, 7, message)

    database.delete_event.assert_not_awaited()
