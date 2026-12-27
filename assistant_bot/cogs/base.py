"""
Base class for features the bot checks on a schedule (calendar, Steam, ...).

To add a feature:
  1. Put its plain logic (API calls, parsing, no Discord code) in
     assistant_bot/services/<feature>.py.
  2. Subclass FeatureCog in assistant_bot/cogs/<feature>.py: set
     feature_name, implement run_check(), and add any slash commands.
  3. Add the cog class to COGS in assistant_bot/bot.py.

Service functions are blocking (requests, file I/O), so call them with
`await asyncio.to_thread(service.fn, ...)` or they'll freeze the whole bot.

The bot calls run_check() every CHECK_INTERVAL_MINUTES. Let errors propagate:
the bot catches them per feature and shows them in /status, so one broken
feature never stops the others from running.
"""
from typing import TYPE_CHECKING

from discord.ext import commands

if TYPE_CHECKING:  # pragma: no cover
    from assistant_bot.bot import AssistantBot


class FeatureCog(commands.Cog):
    feature_name: str = ""  # shown in /status

    def __init__(self, bot: "AssistantBot"):
        self.bot = bot

    async def run_check(self) -> None:
        raise NotImplementedError
