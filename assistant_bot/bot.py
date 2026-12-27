"""
The Discord client: registers each feature's cog, syncs slash commands, and
runs every feature's scheduled check on an interval.
"""
import datetime

import discord
from discord import app_commands
from discord.ext import commands, tasks

from assistant_bot.cogs.base import FeatureCog
from assistant_bot.cogs.calendar import CalendarCog
from assistant_bot.cogs.status import StatusCog
from assistant_bot.cogs.steam import SteamCog
from assistant_bot.config import Settings
from assistant_bot.health import HealthTracker
from assistant_bot.notifier import Notifier
from assistant_bot.storage import JSONStore, PostgresStore, postgres_store

# Every cog the bot loads, in the order they're checked and listed in /status.
COGS = [CalendarCog, SteamCog, StatusCog]


class AssistantBot(commands.Bot):
    def __init__(self, settings: Settings):
        super().__init__(command_prefix="!", intents=discord.Intents.default())
        self.settings = settings
        self.store = postgres_store() or JSONStore(str(settings.state_file))
        # Logged so a missing DATABASE_URL can't silently fall back to old JSON files.
        print(f"Storage: {'PostgreSQL' if isinstance(self.store, PostgresStore) else 'JSON files'}")
        self.notifier = Notifier(self, settings.owner_id, settings.channel_id)
        self.health = HealthTracker()
        self.start_time = datetime.datetime.now(datetime.timezone.utc)

        self.scheduled_check = tasks.loop(minutes=settings.check_interval_minutes)(self.run_checks)
        self.scheduled_check.before_loop(self._wait_until_ready)
        self.tree.on_error = self.on_app_command_error

    def feature_cogs(self) -> list[FeatureCog]:
        return [cog for cog in self.cogs.values() if isinstance(cog, FeatureCog)]

    async def setup_hook(self) -> None:
        for cog_class in COGS:
            await self.add_cog(cog_class(self))
        await self.sync_commands()
        self.scheduled_check.start()

    async def sync_commands(self) -> None:
        try:
            if self.settings.guild_id:
                guild = discord.Object(id=self.settings.guild_id)
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
            else:
                synced = await self.tree.sync()
            print(f"Synced {len(synced)} slash command(s)")
        except Exception as e:
            print(f"Failed to sync slash commands: {e}")

    async def run_checks(self) -> None:
        """Runs every feature's check. A failure in one feature is recorded
        for /status and doesn't stop the rest.
        """
        for cog in self.feature_cogs():
            try:
                await cog.run_check()
            except Exception as e:
                print(f"{cog.feature_name} check failed: {e}")
                self.health.record(cog.feature_name, e)
            else:
                self.health.record(cog.feature_name, None)
        self.health.last_check = datetime.datetime.now(datetime.timezone.utc)

    async def _wait_until_ready(self) -> None:
        await self.wait_until_ready()

    async def on_ready(self) -> None:
        print(f"Logged in as {self.user}")

    async def on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        print(f"Slash command error: {error}")
        if interaction.response.is_done():
            await interaction.followup.send("Something went wrong running that command.", ephemeral=True)
        else:
            await interaction.response.send_message("Something went wrong running that command.", ephemeral=True)
