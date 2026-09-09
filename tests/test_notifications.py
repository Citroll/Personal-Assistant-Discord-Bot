"""
Tests for bot.py's send_notification(), which decides who gets DMed and
whether a channel message pings a specific person or @everyone. This is the
piece connecting "who added this game" to "who gets notified".
"""
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import bot as bot_module


@pytest.fixture
def mock_discord_io(monkeypatch):
    """Replaces bot.fetch_user and bot.get_channel with mocks and returns
    them so tests can assert on what was sent.
    """
    fake_user = MagicMock()
    fake_user.send = AsyncMock()
    fetch_user = AsyncMock(return_value=fake_user)
    monkeypatch.setattr(bot_module.bot, "fetch_user", fetch_user)

    fake_channel = MagicMock()
    fake_channel.send = AsyncMock()
    monkeypatch.setattr(bot_module.bot, "get_channel", lambda channel_id: fake_channel)

    return {"fetch_user": fetch_user, "dm": fake_user.send, "channel": fake_channel.send}


class TestSendNotification:
    async def test_default_dm_goes_to_owner(self, mock_discord_io):
        await bot_module.send_notification("reminder text")

        mock_discord_io["fetch_user"].assert_awaited_once_with(bot_module.OWNER_ID)
        mock_discord_io["dm"].assert_awaited_once_with("reminder text")
        mock_discord_io["channel"].assert_awaited_once()

    async def test_plain_channel_message_pings_nobody(self, mock_discord_io):
        await bot_module.send_notification("reminder text")

        channel_message, kwargs = mock_discord_io["channel"].call_args[0][0], mock_discord_io["channel"].call_args.kwargs
        assert "@everyone" not in channel_message
        assert kwargs["allowed_mentions"].everyone is False

    async def test_ping_everyone_flag_pings_everyone_in_channel_only(self, mock_discord_io):
        await bot_module.send_notification("sale text", ping_everyone=True, dm=False)

        mock_discord_io["fetch_user"].assert_not_awaited()
        mock_discord_io["dm"].assert_not_awaited()

        channel_message, kwargs = mock_discord_io["channel"].call_args[0][0], mock_discord_io["channel"].call_args.kwargs
        assert channel_message.startswith("@everyone")
        assert kwargs["allowed_mentions"].everyone is True

    async def test_dm_user_id_pings_that_specific_person_not_everyone(self, mock_discord_io):
        await bot_module.send_notification("your game is on sale", dm_user_id=555)

        mock_discord_io["fetch_user"].assert_awaited_once_with(555)
        mock_discord_io["dm"].assert_awaited_once_with("your game is on sale")

        channel_message, kwargs = mock_discord_io["channel"].call_args[0][0], mock_discord_io["channel"].call_args.kwargs
        assert "<@555>" in channel_message
        assert "@everyone" not in channel_message
        assert kwargs["allowed_mentions"].everyone is False

    async def test_dm_false_skips_dm_entirely(self, mock_discord_io):
        await bot_module.send_notification("channel only", dm=False)

        mock_discord_io["fetch_user"].assert_not_awaited()
        mock_discord_io["dm"].assert_not_awaited()
        mock_discord_io["channel"].assert_awaited_once()

    async def test_missing_channel_does_not_raise(self, monkeypatch):
        fake_user = MagicMock()
        fake_user.send = AsyncMock()
        monkeypatch.setattr(bot_module.bot, "fetch_user", AsyncMock(return_value=fake_user))
        monkeypatch.setattr(bot_module.bot, "get_channel", lambda channel_id: None)

        # Should not raise even though the configured channel can't be found
        await bot_module.send_notification("reminder text")
        fake_user.send.assert_awaited_once()

    async def test_dm_failure_is_caught_not_raised(self, monkeypatch):
        monkeypatch.setattr(
            bot_module.bot, "fetch_user",
            AsyncMock(side_effect=discord.HTTPException(MagicMock(status=403), "forbidden")),
        )
        fake_channel = MagicMock()
        fake_channel.send = AsyncMock()
        monkeypatch.setattr(bot_module.bot, "get_channel", lambda channel_id: fake_channel)

        await bot_module.send_notification("reminder text")  # should not raise
        fake_channel.send.assert_awaited_once()

    async def test_dm_user_id_failure_is_caught_not_raised(self, monkeypatch):
        monkeypatch.setattr(
            bot_module.bot, "fetch_user",
            AsyncMock(side_effect=discord.HTTPException(MagicMock(status=403), "forbidden")),
        )
        fake_channel = MagicMock()
        fake_channel.send = AsyncMock()
        monkeypatch.setattr(bot_module.bot, "get_channel", lambda channel_id: fake_channel)

        await bot_module.send_notification("your game is on sale", dm_user_id=555)  # should not raise
        fake_channel.send.assert_awaited_once()

    async def test_channel_send_failure_is_caught_not_raised(self, mock_discord_io):
        mock_discord_io["channel"].side_effect = discord.HTTPException(MagicMock(status=403), "forbidden")
        await bot_module.send_notification("reminder text")  # should not raise
        mock_discord_io["dm"].assert_awaited_once()


class TestCheckCalendarRouting:
    async def test_calendar_not_configured_records_error_without_raising(self, monkeypatch):
        monkeypatch.setattr(
            bot_module.calendar_service, "get_upcoming_events",
            MagicMock(side_effect=FileNotFoundError("credentials.json not found")),
        )
        await bot_module.check_calendar()  # should not raise
        assert "credentials.json not found" in bot_module.LAST_CHECK["calendar_error"]

    async def test_generic_calendar_error_is_recorded_not_raised(self, monkeypatch):
        monkeypatch.setattr(
            bot_module.calendar_service, "get_upcoming_events",
            MagicMock(side_effect=RuntimeError("Google API is down")),
        )
        await bot_module.check_calendar()  # should not raise
        assert "Google API is down" in bot_module.LAST_CHECK["calendar_error"]

    async def test_due_reminder_sends_notification_and_updates_store(self, monkeypatch, mock_discord_io):
        monkeypatch.setattr(bot_module.calendar_service, "get_upcoming_events", lambda **k: [])
        monkeypatch.setattr(
            bot_module.calendar_service, "get_due_reminders",
            lambda events, hours, sent: [{
                "id": "evt1", "summary": "Team standup", "threshold": 1,
                "key": "evt1:1", "start": __import__("datetime").datetime.now(),
            }],
        )
        bot_module.STORE.set("calendar_sent", [])

        await bot_module.check_calendar()

        mock_discord_io["dm"].assert_awaited_once()
        message = mock_discord_io["dm"].call_args[0][0]
        assert "Team standup" in message
        assert "evt1:1" in bot_module.STORE.get("calendar_sent", [])

    async def test_threshold_of_24_or_more_is_shown_in_days(self, monkeypatch, mock_discord_io):
        import datetime as dt
        monkeypatch.setattr(bot_module.calendar_service, "get_upcoming_events", lambda **k: [])
        monkeypatch.setattr(
            bot_module.calendar_service, "get_due_reminders",
            lambda events, hours, sent: [{
                "id": "evt1", "summary": "Deadline", "threshold": 48,
                "key": "evt1:48", "start": dt.datetime.now(),
            }],
        )
        bot_module.STORE.set("calendar_sent", [])

        await bot_module.check_calendar()

        message = mock_discord_io["dm"].call_args[0][0]
        assert "2d" in message


class TestScheduledCheck:
    async def test_scheduled_check_runs_both_checks_and_records_time(self, monkeypatch):
        calendar_mock = AsyncMock()
        steam_mock = AsyncMock()
        monkeypatch.setattr(bot_module, "check_calendar", calendar_mock)
        monkeypatch.setattr(bot_module, "check_steam", steam_mock)
        bot_module.LAST_CHECK["time"] = None

        await bot_module.scheduled_check.coro()

        calendar_mock.assert_awaited_once()
        steam_mock.assert_awaited_once()
        assert bot_module.LAST_CHECK["time"] is not None

    async def test_before_loop_waits_for_bot_ready(self, monkeypatch):
        wait_mock = AsyncMock()
        monkeypatch.setattr(bot_module.bot, "wait_until_ready", wait_mock)
        await bot_module.before_scheduled_check()
        wait_mock.assert_awaited_once()


class TestAppCommandErrorHandler:
    async def test_sends_followup_if_response_already_done(self):
        interaction = MagicMock()
        interaction.response.is_done = MagicMock(return_value=True)
        interaction.followup.send = AsyncMock()

        await bot_module.on_app_command_error(interaction, RuntimeError("boom"))
        interaction.followup.send.assert_awaited_once()

    async def test_sends_response_if_not_yet_responded(self):
        interaction = MagicMock()
        interaction.response.is_done = MagicMock(return_value=False)
        interaction.response.send_message = AsyncMock()

        await bot_module.on_app_command_error(interaction, RuntimeError("boom"))
        interaction.response.send_message.assert_awaited_once()


class TestOnReady:
    async def test_syncs_globally_when_no_guild_id_set(self, monkeypatch):
        monkeypatch.setattr(bot_module, "GUILD_ID", None)
        monkeypatch.setattr(bot_module.bot.tree, "sync", AsyncMock(return_value=[]))
        monkeypatch.setattr(bot_module.scheduled_check, "is_running", lambda: False)
        monkeypatch.setattr(bot_module.scheduled_check, "start", MagicMock())

        await bot_module.on_ready()

        bot_module.bot.tree.sync.assert_awaited_once_with()
        bot_module.scheduled_check.start.assert_called_once()

    async def test_syncs_to_guild_when_guild_id_set(self, monkeypatch):
        monkeypatch.setattr(bot_module, "GUILD_ID", "123456")
        monkeypatch.setattr(bot_module.bot.tree, "copy_global_to", MagicMock())
        monkeypatch.setattr(bot_module.bot.tree, "sync", AsyncMock(return_value=[]))
        monkeypatch.setattr(bot_module.scheduled_check, "is_running", lambda: False)
        monkeypatch.setattr(bot_module.scheduled_check, "start", MagicMock())

        await bot_module.on_ready()

        bot_module.bot.tree.copy_global_to.assert_called_once()
        bot_module.bot.tree.sync.assert_awaited_once()

    async def test_sync_failure_does_not_prevent_scheduler_from_starting(self, monkeypatch):
        monkeypatch.setattr(bot_module, "GUILD_ID", None)
        monkeypatch.setattr(bot_module.bot.tree, "sync", AsyncMock(side_effect=RuntimeError("rate limited")))
        monkeypatch.setattr(bot_module.scheduled_check, "is_running", lambda: False)
        monkeypatch.setattr(bot_module.scheduled_check, "start", MagicMock())

        await bot_module.on_ready()  # should not raise

        bot_module.scheduled_check.start.assert_called_once()

    async def test_does_not_restart_already_running_scheduler(self, monkeypatch):
        monkeypatch.setattr(bot_module, "GUILD_ID", None)
        monkeypatch.setattr(bot_module.bot.tree, "sync", AsyncMock(return_value=[]))
        monkeypatch.setattr(bot_module.scheduled_check, "is_running", lambda: True)
        monkeypatch.setattr(bot_module.scheduled_check, "start", MagicMock())

        await bot_module.on_ready()

        bot_module.scheduled_check.start.assert_not_called()
    async def test_game_with_owner_routes_to_personal_ping(self, monkeypatch, mock_discord_io):
        monkeypatch.setattr(bot_module.steam_service, "check_for_new_sales", lambda store: [{
            "name": "Cyberpunk 2077", "discount_percent": 50,
            "final_price": 29.99, "initial_price": 59.99, "currency": "CAD",
            "added_by": 555,
        }])

        await bot_module.check_steam()

        mock_discord_io["fetch_user"].assert_awaited_once_with(555)
        channel_message = mock_discord_io["channel"].call_args[0][0]
        assert "<@555>" in channel_message
        assert "@everyone" not in channel_message

    async def test_game_without_owner_routes_to_everyone_ping(self, monkeypatch, mock_discord_io):
        monkeypatch.setattr(bot_module.steam_service, "check_for_new_sales", lambda store: [{
            "name": "Grand Theft Auto V", "discount_percent": 50,
            "final_price": 19.99, "initial_price": 39.99, "currency": "CAD",
            "added_by": None,
        }])

        await bot_module.check_steam()

        mock_discord_io["fetch_user"].assert_not_awaited()
        channel_message = mock_discord_io["channel"].call_args[0][0]
        assert channel_message.startswith("@everyone")

    async def test_steam_check_error_is_recorded_not_raised(self, monkeypatch):
        def boom(store):
            raise RuntimeError("Steam API is down")

        monkeypatch.setattr(bot_module.steam_service, "check_for_new_sales", boom)

        await bot_module.check_steam()  # should not raise

        assert "Steam API is down" in bot_module.LAST_CHECK["steam_error"]
