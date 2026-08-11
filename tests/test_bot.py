from pathlib import Path
from zoneinfo import ZoneInfo

import discord

from aegis_mythic_plus_dbot.bot import AegisBot
from aegis_mythic_plus_dbot.config import Config, Dungeon


def test_bot_uses_only_guild_intent() -> None:
    config = Config(
        discord_token="token",
        guild_id=1,
        event_channel_id=2,
        timezone=ZoneInfo("UTC"),
        manager_role_ids=(),
        dungeons=(Dungeon("test", "Test", "Test"),),
        key_levels=(2,),
        database_path=Path("unused.db"),
    )

    bot = AegisBot(config)
    expected = discord.Intents.none()
    expected.guilds = True

    assert bot.intents.value == expected.value
    assert not bot.intents.members
    assert not bot.intents.presences
    assert not bot.intents.message_content
