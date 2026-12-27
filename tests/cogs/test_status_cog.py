"""Tests for /status."""
import datetime

import discord
import pytest

from assistant_bot.cogs.calendar import CalendarCog
from assistant_bot.cogs.status import StatusCog
from assistant_bot.cogs.steam import SteamCog
from tests.conftest import make_interaction


@pytest.fixture
async def cog(bot, monkeypatch, isolated_games_file):
    monkeypatch.setattr(discord.Client, "latency", property(lambda self: 0.05))
    await bot.add_cog(CalendarCog(bot))
    await bot.add_cog(SteamCog(bot))
    status = StatusCog(bot)
    await bot.add_cog(status)
    return status


async def run_status(cog) -> str:
    interaction = make_interaction()
    await cog.status.callback(cog, interaction)
    assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True
    return interaction.response.send_message.call_args[0][0]


class TestStatus:
    async def test_reports_ok_when_no_errors_recorded(self, cog, bot):
        bot.health.last_check = datetime.datetime.now(datetime.timezone.utc)
        bot.health.record("Calendar", None)
        bot.health.record("Steam", None)

        message = await run_status(cog)

        assert "Calendar: ✅ OK" in message
        assert "Steam: ✅ OK" in message
        assert "0 minute(s) ago" in message
        assert "Latency: 50ms" in message
        assert "Games tracked: 0" in message

    async def test_surfaces_recorded_errors(self, cog, bot):
        bot.health.record("Calendar", FileNotFoundError("credentials.json not found"))
        bot.health.record("Steam", None)

        message = await run_status(cog)

        assert "Calendar: ⚠️ credentials.json not found" in message
        assert "Steam: ✅ OK" in message

    async def test_before_any_check_has_run(self, cog):
        message = await run_status(cog)

        assert "No check has run yet" in message
        assert "Calendar: ⏳ Not checked yet" in message
        assert "Steam: ⏳ Not checked yet" in message
