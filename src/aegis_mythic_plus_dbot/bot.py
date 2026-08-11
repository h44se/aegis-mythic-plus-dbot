import discord
from discord.ext import commands

from aegis_mythic_plus_dbot.cogs.lfm import LfmCog, SignupView
from aegis_mythic_plus_dbot.config import Config
from aegis_mythic_plus_dbot.database import Database


class AegisBot(commands.Bot):
    def __init__(self, config: Config) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(
            command_prefix=commands.when_mentioned_or("!"), intents=intents
        )
        self.config = config
        self.database = Database(config.database_path)

    async def setup_hook(self) -> None:
        await self.database.connect()
        self.add_view(SignupView(self))
        await self.add_cog(LfmCog(self))
        guild = discord.Object(id=self.config.guild_id)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)

    async def close(self) -> None:
        await super().close()
        await self.database.close()


def main() -> None:
    config = Config.from_environment()
    bot = AegisBot(config)
    bot.run(config.discord_token)
