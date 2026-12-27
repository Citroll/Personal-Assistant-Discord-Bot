"""/status: uptime, latency, last check time, and each feature's health."""
import asyncio
import datetime
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from assistant_bot.health import NOT_CHECKED
from assistant_bot.services import steam as steam_service

if TYPE_CHECKING:  # pragma: no cover
    from assistant_bot.bot import AssistantBot


class StatusCog(commands.Cog):
    def __init__(self, bot: "AssistantBot"):
        self.bot = bot

    @app_commands.command(name="status", description="Show the bot's health and last check times")
    async def status(self, interaction: discord.Interaction):
        bot = self.bot
        now = datetime.datetime.now(datetime.timezone.utc)
        hours, remainder = divmod(int((now - bot.start_time).total_seconds()), 3600)
        uptime_str = f"{hours}h {remainder // 60}m"

        if bot.health.last_check:
            minutes_ago = int((now - bot.health.last_check).total_seconds() // 60)
            last_check_str = f"{minutes_ago} minute(s) ago"
        else:
            last_check_str = "No check has run yet"

        lines = [
            "**Bot status**",
            f"Uptime: {uptime_str}",
            f"Latency: {round(bot.latency * 1000)}ms",
            f"Last check: {last_check_str} (every {bot.settings.check_interval_minutes} min)",
        ]
        for cog in bot.feature_cogs():
            state = bot.health.status_of(cog.feature_name)
            if state is NOT_CHECKED:
                label = "⏳ Not checked yet"
            elif state is None:
                label = "✅ OK"
            else:
                label = f"⚠️ {state}"
            lines.append(f"{cog.feature_name}: {label}")
        games = await asyncio.to_thread(steam_service.load_watchlist)
        lines.append(f"Games tracked: {len(games)}")

        await interaction.response.send_message("\n".join(lines), ephemeral=True)
