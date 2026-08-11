from collections.abc import Iterable

import discord

from aegis_mythic_plus_dbot.config import Config
from aegis_mythic_plus_dbot.models import Event, GroupRole, Signup, SignupState


def event_embed(
    config: Config, event: Event, signups: Iterable[Signup]
) -> discord.Embed:
    dungeon = next(
        (item for item in config.dungeons if item.id == event.dungeon_id), None
    )
    dungeon_name = event.dungeon_id if dungeon is None else dungeon.name
    level = (
        f"+{event.key_min}"
        if event.key_min == event.key_max
        else f"+{event.key_min} to +{event.key_max}"
    )
    timestamp = int(event.starts_at.timestamp())
    embed = discord.Embed(
        title=f"{dungeon_name} {level}",
        description=f"<t:{timestamp}:F> (<t:{timestamp}:R>)",
        color=_status_color(event.status.value),
    )
    embed.add_field(name="Organizer", value=f"<@{event.creator_id}>", inline=False)

    all_signups = list(signups)
    for role, title, capacity in (
        (GroupRole.TANK, "Tank", 1),
        (GroupRole.HEALER, "Healer", 1),
        (GroupRole.DPS, "DPS", 3),
    ):
        active = [
            signup
            for signup in all_signups
            if signup.role is role and signup.state is SignupState.ACTIVE
        ]
        waiting = [
            signup
            for signup in all_signups
            if signup.role is role and signup.state is SignupState.WAITLISTED
        ]
        value = _mentions(active) or "Open"
        if waiting:
            value += f"\nWaitlist: {_mentions(waiting)}"
        embed.add_field(
            name=f"{title} ({len(active)}/{capacity})", value=value, inline=False
        )

    embed.set_footer(text=f"Event #{event.id} | {event.status.value.title()}")
    return embed


def upcoming_embed(config: Config, events: list[Event]) -> discord.Embed:
    embed = discord.Embed(title="Upcoming Mythic+ events", color=discord.Color.blue())
    if not events:
        embed.description = "No upcoming events."
        return embed
    for event in events[:10]:
        dungeon = next(
            (item for item in config.dungeons if item.id == event.dungeon_id), None
        )
        name = event.dungeon_id if dungeon is None else dungeon.short_name
        level = (
            f"+{event.key_min}"
            if event.key_min == event.key_max
            else f"+{event.key_min}-+{event.key_max}"
        )
        timestamp = int(event.starts_at.timestamp())
        link = (
            f"https://discord.com/channels/{event.guild_id}/{event.channel_id}/"
            f"{event.message_id}"
            if event.message_id is not None
            else ""
        )
        embed.add_field(
            name=f"#{event.id} {name} {level}",
            value=f"<t:{timestamp}:F> [Open event]({link})",
            inline=False,
        )
    return embed


def _mentions(signups: list[Signup]) -> str:
    return ", ".join(f"<@{signup.user_id}>" for signup in signups)


def _status_color(status: str) -> discord.Color:
    if status == "scheduled":
        return discord.Color.green()
    if status == "started":
        return discord.Color.gold()
    return discord.Color.dark_grey()
