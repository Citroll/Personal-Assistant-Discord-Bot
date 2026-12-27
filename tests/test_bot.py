"""
Tests for AssistantBot: cog registration, slash-command sync, the scheduled
check loop (including per-feature error isolation), and the command error
handler.
"""
from unittest.mock import AsyncMock, MagicMock

import pytest

from assistant_bot import bot as bot_module
from assistant_bot.cogs.base import FeatureCog
from assistant_bot.cogs.calendar import CalendarCog
from assistant_bot.cogs.status import StatusCog
from assistant_bot.cogs.steam import SteamCog


class FakeFeature(FeatureCog):
    def __init__(self, bot, name, error=None):
        super().__init__(bot)
        self.feature_name = name
        self.error = error
        self.calls = 0

    async def run_check(self):
        self.calls += 1
        if self.error:
            raise self.error


def make_feature(bot, name, error=None) -> FakeFeature:
    """discord.py keys cogs by class name, so each fake gets its own subclass."""
    return type(name, (FakeFeature,), {})(bot, name, error)


@pytest.fixture
def no_sync_or_loop(bot, monkeypatch):
    sync = AsyncMock(return_value=[])
    monkeypatch.setattr(bot.tree, "sync", sync)
    monkeypatch.setattr(bot.tree, "copy_global_to", MagicMock())
    start = MagicMock()
    monkeypatch.setattr(bot.scheduled_check, "start", start)
    return {"sync": sync, "start": start}


class TestSetupHook:
    async def test_registers_every_cog_and_starts_scheduler(self, bot, no_sync_or_loop):
        await bot.setup_hook()

        assert [type(c) for c in bot.cogs.values()] == [CalendarCog, SteamCog, StatusCog]
        assert [c.feature_name for c in bot.feature_cogs()] == ["Calendar", "Steam"]
        no_sync_or_loop["start"].assert_called_once()

    async def test_registers_all_slash_commands(self, bot, no_sync_or_loop):
        await bot.setup_hook()
        names = {c.name for c in bot.tree.get_commands()}
        assert names == {"addgame", "removegame", "listgames", "wishlist", "status"}

    async def test_syncs_globally_when_no_guild_id_set(self, bot, no_sync_or_loop):
        await bot.setup_hook()
        no_sync_or_loop["sync"].assert_awaited_once_with()

    async def test_syncs_to_guild_when_guild_id_set(self, settings, monkeypatch):
        from dataclasses import replace

        guild_bot = bot_module.AssistantBot(replace(settings, guild_id=123456))
        monkeypatch.setattr(guild_bot.tree, "copy_global_to", MagicMock())
        monkeypatch.setattr(guild_bot.tree, "sync", AsyncMock(return_value=[]))
        monkeypatch.setattr(guild_bot.scheduled_check, "start", MagicMock())

        await guild_bot.setup_hook()

        guild_bot.tree.copy_global_to.assert_called_once()
        assert guild_bot.tree.sync.call_args.kwargs["guild"].id == 123456

    async def test_sync_failure_does_not_prevent_scheduler_from_starting(self, bot, no_sync_or_loop):
        no_sync_or_loop["sync"].side_effect = RuntimeError("rate limited")
        await bot.setup_hook()  # should not raise
        no_sync_or_loop["start"].assert_called_once()


class TestRunChecks:
    async def test_runs_every_feature_and_records_time(self, bot):
        a, b = make_feature(bot, "A"), make_feature(bot, "B")
        await bot.add_cog(a)
        await bot.add_cog(b)

        await bot.run_checks()

        assert a.calls == b.calls == 1
        assert bot.health.status_of("A") is None
        assert bot.health.last_check is not None

    async def test_one_failing_feature_does_not_stop_the_others(self, bot):
        broken = make_feature(bot, "Broken", error=RuntimeError("API is down"))
        healthy = make_feature(bot, "Healthy")
        await bot.add_cog(broken)
        await bot.add_cog(healthy)

        await bot.run_checks()  # should not raise

        assert healthy.calls == 1
        assert bot.health.status_of("Broken") == "API is down"
        assert bot.health.status_of("Healthy") is None

    async def test_recovered_feature_clears_its_error(self, bot):
        feature = FakeFeature(bot, "Flaky", error=RuntimeError("blip"))
        await bot.add_cog(feature)
        await bot.run_checks()
        feature.error = None
        await bot.run_checks()
        assert bot.health.status_of("Flaky") is None

    async def test_scheduled_loop_runs_checks(self, bot):
        feature = FakeFeature(bot, "A")
        await bot.add_cog(feature)
        await bot.scheduled_check.coro()
        assert feature.calls == 1

    async def test_before_loop_waits_for_bot_ready(self, bot, monkeypatch):
        wait = AsyncMock()
        monkeypatch.setattr(bot, "wait_until_ready", wait)
        await bot._wait_until_ready()
        wait.assert_awaited_once()

    async def test_feature_base_class_requires_run_check(self, bot):
        with pytest.raises(NotImplementedError):
            await FeatureCog(bot).run_check()


class TestOnReady:
    async def test_logs_in_without_error(self, bot, capsys):
        await bot.on_ready()
        assert "Logged in as" in capsys.readouterr().out


class TestAppCommandErrorHandler:
    async def test_sends_followup_if_response_already_done(self, bot):
        interaction = MagicMock()
        interaction.response.is_done = MagicMock(return_value=True)
        interaction.followup.send = AsyncMock()

        await bot.on_app_command_error(interaction, RuntimeError("boom"))
        interaction.followup.send.assert_awaited_once()

    async def test_sends_response_if_not_yet_responded(self, bot):
        interaction = MagicMock()
        interaction.response.is_done = MagicMock(return_value=False)
        interaction.response.send_message = AsyncMock()

        await bot.on_app_command_error(interaction, RuntimeError("boom"))
        interaction.response.send_message.assert_awaited_once()

    def test_is_installed_on_the_command_tree(self, bot):
        assert bot.tree.on_error == bot.on_app_command_error
