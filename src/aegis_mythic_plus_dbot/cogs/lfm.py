import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

import discord
from discord import app_commands
from discord.ext import commands, tasks

from aegis_mythic_plus_dbot.models import Event, EventStatus, GroupRole
from aegis_mythic_plus_dbot.rendering import event_embed, upcoming_embed
from aegis_mythic_plus_dbot.services.events import (
    next_whole_hour,
    parse_event_time,
    parse_key_level,
)

if TYPE_CHECKING:
    from aegis_mythic_plus_dbot.bot import AegisBot


logger = logging.getLogger(__name__)


@dataclass(slots=True)
class EventDraft:
    dungeon_id: str | None = None
    creator_role: GroupRole | None = None


class LfmCog(commands.Cog):
    def __init__(self, bot: "AegisBot") -> None:
        self.bot = bot
        self.failed_event_ids: set[int] = set()
        self.lifecycle.start()

    async def cog_unload(self) -> None:
        self.lifecycle.cancel()

    @app_commands.command(name="lfm", description="Create and manage Mythic+ events")
    async def lfm(self, interaction: discord.Interaction) -> None:
        if interaction.guild_id != self.bot.config.guild_id:
            await interaction.response.send_message(
                "This bot is not configured for this server.", ephemeral=True
            )
            return
        await interaction.response.send_message(
            "Create a group or manage an upcoming Mythic+ event.",
            view=LfmPanel(self.bot),
            ephemeral=True,
        )

    @tasks.loop(seconds=60)
    async def lifecycle(self) -> None:
        await self.retry_failed_refreshes()
        for event in await self.bot.database.advance_lifecycle(datetime.now(UTC)):
            await self.refresh_event(event)

    async def refresh_event(self, event: Event) -> bool:
        success = await refresh_event_message(self.bot, event)
        if success:
            self.failed_event_ids.discard(event.id)
        else:
            self.failed_event_ids.add(event.id)
        return success

    async def retry_failed_refreshes(self) -> None:
        for event_id in tuple(self.failed_event_ids):
            event = await self.bot.database.get_event(event_id)
            if event is None:
                self.failed_event_ids.discard(event_id)
                logger.info("Dropping refresh retry for missing event_id=%s", event_id)
                continue
            if event.message_id is None and event.status is not EventStatus.SCHEDULED:
                self.failed_event_ids.discard(event_id)
                logger.warning(
                    "Dropping refresh retry for terminal event without a message: "
                    "event_id=%s channel_id=%s message_id=None status=%s",
                    event.id,
                    event.channel_id,
                    event.status,
                )
                continue
            await self.refresh_event(event)

    @lifecycle.before_loop
    async def before_lifecycle(self) -> None:
        await self.bot.wait_until_ready()


class LfmPanel(discord.ui.View):
    def __init__(self, bot: "AegisBot") -> None:
        super().__init__(timeout=300)
        self.bot = bot

    @discord.ui.button(label="Create event", style=discord.ButtonStyle.primary)
    async def create(
        self, interaction: discord.Interaction, _button: discord.ui.Button["LfmPanel"]
    ) -> None:
        await interaction.response.edit_message(
            content="Choose a dungeon.",
            embed=None,
            view=DungeonView(self.bot, EventDraft()),
        )

    @discord.ui.button(label="Upcoming events", style=discord.ButtonStyle.secondary)
    async def upcoming(
        self, interaction: discord.Interaction, _button: discord.ui.Button["LfmPanel"]
    ) -> None:
        events = await self.bot.database.upcoming_events(self.bot.config.guild_id)
        await interaction.response.edit_message(
            content=None,
            embed=upcoming_embed(self.bot.config, events),
            view=LfmPanel(self.bot),
        )

    @discord.ui.button(label="Edit event", style=discord.ButtonStyle.secondary)
    async def edit(
        self, interaction: discord.Interaction, _button: discord.ui.Button["LfmPanel"]
    ) -> None:
        await show_manage_events(self.bot, interaction, "edit")

    @discord.ui.button(label="Cancel event", style=discord.ButtonStyle.danger)
    async def cancel(
        self, interaction: discord.Interaction, _button: discord.ui.Button["LfmPanel"]
    ) -> None:
        await show_manage_events(self.bot, interaction, "cancel")


class DungeonView(discord.ui.View):
    def __init__(self, bot: "AegisBot", draft: EventDraft) -> None:
        super().__init__(timeout=300)
        self.add_item(DungeonSelect(bot, draft))


class DungeonSelect(discord.ui.Select[DungeonView]):
    def __init__(self, bot: "AegisBot", draft: EventDraft) -> None:
        self.bot = bot
        self.draft = draft
        super().__init__(
            placeholder="Select a dungeon",
            options=[
                discord.SelectOption(label=item.name, value=item.id)
                for item in bot.config.dungeons
            ],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        self.draft.dungeon_id = self.values[0]
        await interaction.response.edit_message(
            content="Will you join this group?",
            view=CreatorRoleView(self.bot, self.draft),
        )


class CreatorRoleView(discord.ui.View):
    def __init__(self, bot: "AegisBot", draft: EventDraft) -> None:
        super().__init__(timeout=300)
        self.add_item(CreatorRoleSelect(bot, draft))


class CreatorRoleSelect(discord.ui.Select[CreatorRoleView]):
    def __init__(self, bot: "AegisBot", draft: EventDraft) -> None:
        self.bot = bot
        self.draft = draft
        super().__init__(
            placeholder="Choose your role",
            options=[
                discord.SelectOption(label="Tank", value=GroupRole.TANK),
                discord.SelectOption(label="Healer", value=GroupRole.HEALER),
                discord.SelectOption(label="DPS", value=GroupRole.DPS),
                discord.SelectOption(label="Organizer only", value="organizer"),
            ],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        value = self.values[0]
        self.draft.creator_role = None if value == "organizer" else GroupRole(value)
        await interaction.response.send_modal(CreateEventModal(self.bot, self.draft))


class CreateEventModal(discord.ui.Modal, title="Mythic+ event details"):
    def __init__(self, bot: "AegisBot", draft: EventDraft) -> None:
        super().__init__()
        self.bot = bot
        self.draft = draft
        default_time = next_whole_hour(bot.config.timezone)
        self.key_level: discord.ui.TextInput[CreateEventModal] = discord.ui.TextInput(
            label="Key level or range", placeholder="+10 or +8-+10", max_length=20
        )
        self.date: discord.ui.TextInput[CreateEventModal] = discord.ui.TextInput(
            label="Date (DD.MM.YYYY)",
            default=default_time.strftime("%d.%m.%Y"),
            max_length=10,
        )
        self.time: discord.ui.TextInput[CreateEventModal] = discord.ui.TextInput(
            label="Time (HH:MM)",
            default=default_time.strftime("%H:%M"),
            max_length=5,
        )
        self.add_item(self.key_level)
        self.add_item(self.date)
        self.add_item(self.time)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            key_min, key_max = parse_key_level(
                str(self.key_level), self.bot.config.key_levels
            )
            starts_at = parse_event_time(
                str(self.date), str(self.time), self.bot.config.timezone
            )
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        if self.draft.dungeon_id is None:
            await interaction.response.send_message(
                "The creation session expired. Run /lfm again.", ephemeral=True
            )
            return
        timestamp = int(starts_at.timestamp())
        await interaction.response.edit_message(
            content=(
                f"Confirm event for <t:{timestamp}:F> with key "
                f"+{key_min}" + ("" if key_min == key_max else f" to +{key_max}")
            ),
            view=ConfirmCreateView(self.bot, self.draft, key_min, key_max, starts_at),
        )


class ConfirmCreateView(discord.ui.View):
    def __init__(
        self,
        bot: "AegisBot",
        draft: EventDraft,
        key_min: int,
        key_max: int,
        starts_at: datetime,
    ) -> None:
        super().__init__(timeout=300)
        self.bot = bot
        self.draft = draft
        self.key_min = key_min
        self.key_max = key_max
        self.starts_at = starts_at
        self.publishing = False

    @discord.ui.button(label="Publish", style=discord.ButtonStyle.success)
    async def publish(
        self,
        interaction: discord.Interaction,
        _button: discord.ui.Button["ConfirmCreateView"],
    ) -> None:
        if self.publishing:
            await interaction.response.send_message(
                "This event is already being published.", ephemeral=True
            )
            return
        if self.draft.dungeon_id is None:
            await interaction.response.send_message(
                "Creation session expired.", ephemeral=True
            )
            return
        self.publishing = True
        await interaction.response.defer(ephemeral=True)
        channel = self.bot.get_channel(self.bot.config.event_channel_id)
        if not isinstance(channel, discord.TextChannel):
            self.publishing = False
            await interaction.followup.send(
                "The configured event channel is unavailable.", ephemeral=True
            )
            return
        try:
            event = await self.bot.database.create_event(
                guild_id=self.bot.config.guild_id,
                channel_id=self.bot.config.event_channel_id,
                creator_id=interaction.user.id,
                dungeon_id=self.draft.dungeon_id,
                key_min=self.key_min,
                key_max=self.key_max,
                starts_at=self.starts_at,
            )
        except Exception:
            logger.exception(
                "Failed to create event for publication: guild_id=%s channel_id=%s "
                "creator_id=%s",
                self.bot.config.guild_id,
                self.bot.config.event_channel_id,
                interaction.user.id,
            )
            self.publishing = False
            await interaction.followup.send(
                "The event could not be created. Please try again.", ephemeral=True
            )
            return
        try:
            if self.draft.creator_role is not None:
                await self.bot.database.add_creator_signup(
                    event.id, interaction.user.id, self.draft.creator_role
                )
            signups = await self.bot.database.signups(event.id)
        except Exception:
            logger.exception(
                "Failed to prepare event publication: event_id=%s channel_id=%s "
                "message_id=None",
                event.id,
                event.channel_id,
            )
            await cleanup_failed_publication(self.bot, event.id)
            self.publishing = False
            await interaction.followup.send(
                "The event could not be prepared. Please try again.", ephemeral=True
            )
            return
        try:
            message = await channel.send(
                embed=event_embed(self.bot.config, event, signups),
                view=SignupView(self.bot),
            )
        except discord.HTTPException:
            logger.exception(
                "Discord rejected event publication: event_id=%s channel_id=%s "
                "message_id=None",
                event.id,
                event.channel_id,
            )
            await cleanup_failed_publication(self.bot, event.id)
            self.publishing = False
            await interaction.followup.send(
                "Discord rejected the event message. Check bot permissions.",
                ephemeral=True,
            )
            return
        except Exception:
            logger.exception(
                "Failed to build or send event publication: event_id=%s "
                "channel_id=%s message_id=None",
                event.id,
                event.channel_id,
            )
            await cleanup_failed_publication(self.bot, event.id)
            self.publishing = False
            await interaction.followup.send(
                "The event could not be published. Please try again.", ephemeral=True
            )
            return
        try:
            await self.bot.database.set_message_id(event.id, message.id)
        except Exception:
            logger.exception(
                "Failed to persist published message: event_id=%s channel_id=%s "
                "message_id=%s",
                event.id,
                event.channel_id,
                message.id,
            )
            await cleanup_failed_publication(self.bot, event.id, message)
            self.publishing = False
            await interaction.followup.send(
                "The event could not be published. Please try again.", ephemeral=True
            )
            return
        await interaction.edit_original_response(
            content=f"Event published: {message.jump_url}", view=None
        )

    @discord.ui.button(label="Back", style=discord.ButtonStyle.secondary)
    async def back(
        self,
        interaction: discord.Interaction,
        _button: discord.ui.Button["ConfirmCreateView"],
    ) -> None:
        await interaction.response.edit_message(
            content="Choose a dungeon.", view=DungeonView(self.bot, self.draft)
        )


class SignupView(discord.ui.View):
    def __init__(self, bot: "AegisBot") -> None:
        super().__init__(timeout=None)
        self.bot = bot

    async def toggle(self, interaction: discord.Interaction, role: GroupRole) -> None:
        if interaction.message is None:
            return
        event = await self.bot.database.event_for_message(interaction.message.id)
        if event is None:
            await interaction.response.send_message(
                "This event no longer exists.", ephemeral=True
            )
            return
        try:
            event, signups = await self.bot.database.toggle_signup(
                event.id, interaction.user.id, role
            )
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        try:
            await interaction.response.edit_message(
                embed=event_embed(self.bot.config, event, signups), view=self
            )
        except discord.HTTPException:
            queue_event_refresh(self.bot, event)
            logger.exception(
                "Failed to refresh signup message: event_id=%s channel_id=%s "
                "message_id=%s",
                event.id,
                event.channel_id,
                event.message_id,
            )
            raise

    @discord.ui.button(
        label="Tank", emoji="🛡️", style=discord.ButtonStyle.primary, custom_id="lfm:tank"
    )
    async def tank(
        self, interaction: discord.Interaction, _button: discord.ui.Button["SignupView"]
    ) -> None:
        await self.toggle(interaction, GroupRole.TANK)

    @discord.ui.button(
        label="Healer",
        emoji="💚",
        style=discord.ButtonStyle.success,
        custom_id="lfm:healer",
    )
    async def healer(
        self, interaction: discord.Interaction, _button: discord.ui.Button["SignupView"]
    ) -> None:
        await self.toggle(interaction, GroupRole.HEALER)

    @discord.ui.button(
        label="DPS", emoji="⚔️", style=discord.ButtonStyle.danger, custom_id="lfm:dps"
    )
    async def dps(
        self, interaction: discord.Interaction, _button: discord.ui.Button["SignupView"]
    ) -> None:
        await self.toggle(interaction, GroupRole.DPS)


class ManageEventView(discord.ui.View):
    def __init__(
        self,
        bot: "AegisBot",
        events: list[Event],
        mode: Literal["edit", "cancel"],
    ) -> None:
        super().__init__(timeout=300)
        self.add_item(ManageEventSelect(bot, events, mode))


class ManageEventSelect(discord.ui.Select[ManageEventView]):
    def __init__(
        self,
        bot: "AegisBot",
        events: list[Event],
        mode: Literal["edit", "cancel"],
    ) -> None:
        self.bot = bot
        self.mode = mode
        super().__init__(
            placeholder=f"Choose an event to {mode}",
            options=[
                discord.SelectOption(
                    label=f"Event #{event.id}: {event.dungeon_id}"[:100],
                    value=str(event.id),
                )
                for event in events
            ],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        event = await self.bot.database.require_event(int(self.values[0]))
        if not can_manage(self.bot, interaction, event):
            await interaction.response.send_message(
                "You cannot manage this event.", ephemeral=True
            )
            return
        if self.mode == "cancel":
            try:
                event = await self.bot.database.cancel_event(event.id)
            except ValueError as error:
                await interaction.response.edit_message(
                    content=str(error), view=LfmPanel(self.bot)
                )
                return
            await refresh_or_queue(self.bot, event)
            await interaction.response.edit_message(
                content=f"Event #{event.id} cancelled.", view=LfmPanel(self.bot)
            )
            return
        await interaction.response.edit_message(
            content="Choose the event's dungeon.", view=EditDungeonView(self.bot, event)
        )


class EditDungeonView(discord.ui.View):
    def __init__(self, bot: "AegisBot", event: Event) -> None:
        super().__init__(timeout=300)
        self.add_item(EditDungeonSelect(bot, event))


class EditDungeonSelect(discord.ui.Select[EditDungeonView]):
    def __init__(self, bot: "AegisBot", event: Event) -> None:
        self.bot = bot
        self.event = event
        super().__init__(
            placeholder="Select a dungeon",
            options=[
                discord.SelectOption(
                    label=item.name,
                    value=item.id,
                    default=item.id == event.dungeon_id,
                )
                for item in bot.config.dungeons
            ],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(
            EditEventModal(self.bot, self.event, self.values[0])
        )


class EditEventModal(discord.ui.Modal, title="Edit Mythic+ event"):
    def __init__(self, bot: "AegisBot", event: Event, dungeon_id: str) -> None:
        super().__init__()
        self.bot = bot
        self.event = event
        self.dungeon_id = dungeon_id
        local = event.starts_at.astimezone(bot.config.timezone)
        level = (
            f"+{event.key_min}"
            if event.key_min == event.key_max
            else f"+{event.key_min}-+{event.key_max}"
        )
        self.key_level: discord.ui.TextInput[EditEventModal] = discord.ui.TextInput(
            label="Key level or range", default=level, max_length=20
        )
        self.date: discord.ui.TextInput[EditEventModal] = discord.ui.TextInput(
            label="Date (DD.MM.YYYY)",
            default=local.strftime("%d.%m.%Y"),
            max_length=10,
        )
        self.time: discord.ui.TextInput[EditEventModal] = discord.ui.TextInput(
            label="Time (HH:MM)", default=local.strftime("%H:%M"), max_length=5
        )
        self.add_item(self.key_level)
        self.add_item(self.date)
        self.add_item(self.time)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not can_manage(self.bot, interaction, self.event):
            await interaction.response.send_message(
                "You cannot manage this event.", ephemeral=True
            )
            return
        try:
            key_min, key_max = parse_key_level(
                str(self.key_level), self.bot.config.key_levels
            )
            starts_at = parse_event_time(
                str(self.date), str(self.time), self.bot.config.timezone
            )
            event = await self.bot.database.update_event(
                self.event.id,
                dungeon_id=self.dungeon_id,
                key_min=key_min,
                key_max=key_max,
                starts_at=starts_at,
            )
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await refresh_or_queue(self.bot, event)
        await interaction.response.edit_message(
            content=f"Event #{event.id} updated.", view=LfmPanel(self.bot)
        )


async def show_manage_events(
    bot: "AegisBot",
    interaction: discord.Interaction,
    mode: Literal["edit", "cancel"],
) -> None:
    creator_id = None if can_manage_all(bot, interaction) else interaction.user.id
    events = [
        event
        for event in await bot.database.upcoming_events(
            bot.config.guild_id, creator_id=creator_id
        )
        if can_manage(bot, interaction, event)
    ]
    if not events:
        await interaction.response.edit_message(
            content="You have no upcoming events to manage.", view=LfmPanel(bot)
        )
        return
    await interaction.response.edit_message(
        content=f"Choose an event to {mode}.", view=ManageEventView(bot, events, mode)
    )


def can_manage(bot: "AegisBot", interaction: discord.Interaction, event: Event) -> bool:
    if interaction.user.id == event.creator_id:
        return True
    return can_manage_all(bot, interaction)


def can_manage_all(bot: "AegisBot", interaction: discord.Interaction) -> bool:
    if not isinstance(interaction.user, discord.Member):
        return False
    if interaction.user.guild_permissions.manage_guild:
        return True
    return any(
        role.id in bot.config.manager_role_ids for role in interaction.user.roles
    )


def queue_event_refresh(bot: "AegisBot", event: Event) -> None:
    cog = bot.get_cog("LfmCog")
    if isinstance(cog, LfmCog):
        cog.failed_event_ids.add(event.id)
        return
    logger.error(
        "Cannot queue event refresh because LfmCog is unavailable: "
        "event_id=%s channel_id=%s message_id=%s",
        event.id,
        event.channel_id,
        event.message_id,
    )


async def refresh_or_queue(bot: "AegisBot", event: Event) -> bool:
    cog = bot.get_cog("LfmCog")
    if isinstance(cog, LfmCog):
        return await cog.refresh_event(event)
    return await refresh_event_message(bot, event)


async def cleanup_failed_publication(
    bot: "AegisBot", event_id: int, message: discord.Message | None = None
) -> None:
    if message is not None:
        try:
            await message.delete()
        except Exception:
            logger.exception(
                "Failed to delete orphaned Discord message: event_id=%s "
                "channel_id=%s message_id=%s",
                event_id,
                message.channel.id,
                message.id,
            )
            logger.error(
                "Retaining failed publication in the database for manual cleanup: "
                "event_id=%s channel_id=%s message_id=%s",
                event_id,
                message.channel.id,
                message.id,
            )
            return
    try:
        await bot.database.delete_event(event_id)
    except Exception:
        logger.exception(
            "Failed to delete event after publication failure: event_id=%s "
            "channel_id=%s message_id=%s",
            event_id,
            None if message is None else message.channel.id,
            None if message is None else message.id,
        )


async def refresh_event_message(bot: "AegisBot", event: Event) -> bool:
    if event.message_id is None:
        logger.warning(
            "Cannot refresh event without a message: event_id=%s channel_id=%s "
            "message_id=None",
            event.id,
            event.channel_id,
        )
        return False
    channel = bot.get_channel(event.channel_id)
    if not isinstance(channel, discord.TextChannel):
        logger.error(
            "Cannot refresh event because channel is unavailable: event_id=%s "
            "channel_id=%s message_id=%s",
            event.id,
            event.channel_id,
            event.message_id,
        )
        return False
    try:
        message = await channel.fetch_message(event.message_id)
        signups = await bot.database.signups(event.id)
        view = SignupView(bot)
        if event.status is not EventStatus.SCHEDULED:
            for item in view.children:
                if isinstance(item, discord.ui.Button):
                    item.disabled = True
        await message.edit(embed=event_embed(bot.config, event, signups), view=view)
    except discord.NotFound:
        logger.warning(
            "Event message no longer exists; stopping refresh retries: event_id=%s "
            "channel_id=%s message_id=%s",
            event.id,
            event.channel_id,
            event.message_id,
        )
        return True
    except Exception:
        logger.exception(
            "Failed to refresh event message: event_id=%s channel_id=%s message_id=%s",
            event.id,
            event.channel_id,
            event.message_id,
        )
        return False
    return True
