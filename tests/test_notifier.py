"""
Tests for Notifier.send(), which decides who gets DMed and whether a channel
message pings a specific person or @everyone.
"""
from unittest.mock import AsyncMock, MagicMock

import discord

from tests.conftest import OWNER_ID


def http_error():
    return discord.HTTPException(MagicMock(status=403), "forbidden")


class TestNotifier:
    async def test_default_dm_goes_to_owner(self, bot, mock_discord_io):
        await bot.notifier.send("reminder text")

        mock_discord_io["fetch_user"].assert_awaited_once_with(OWNER_ID)
        mock_discord_io["dm"].assert_awaited_once_with("reminder text")
        mock_discord_io["channel"].assert_awaited_once()

    async def test_plain_channel_message_pings_nobody(self, bot, mock_discord_io):
        await bot.notifier.send("reminder text")

        call = mock_discord_io["channel"].call_args
        assert "@everyone" not in call.args[0]
        assert call.kwargs["allowed_mentions"].everyone is False

    async def test_ping_everyone_flag_pings_everyone_in_channel_only(self, bot, mock_discord_io):
        await bot.notifier.send("sale text", ping_everyone=True, dm=False)

        mock_discord_io["fetch_user"].assert_not_awaited()
        call = mock_discord_io["channel"].call_args
        assert call.args[0].startswith("@everyone")
        assert call.kwargs["allowed_mentions"].everyone is True

    async def test_dm_user_id_pings_that_specific_person_not_everyone(self, bot, mock_discord_io):
        await bot.notifier.send("your game is on sale", dm_user_id=555)

        mock_discord_io["fetch_user"].assert_awaited_once_with(555)
        mock_discord_io["dm"].assert_awaited_once_with("your game is on sale")
        call = mock_discord_io["channel"].call_args
        assert "<@555>" in call.args[0]
        assert "@everyone" not in call.args[0]
        assert call.kwargs["allowed_mentions"].everyone is False

    async def test_dm_false_skips_dm_entirely(self, bot, mock_discord_io):
        await bot.notifier.send("channel only", dm=False)

        mock_discord_io["fetch_user"].assert_not_awaited()
        mock_discord_io["channel"].assert_awaited_once()

    async def test_missing_channel_does_not_raise(self, bot, mock_discord_io, monkeypatch):
        monkeypatch.setattr(bot, "get_channel", lambda channel_id: None)
        await bot.notifier.send("reminder text")  # should not raise
        mock_discord_io["dm"].assert_awaited_once()

    async def test_dm_failure_is_caught_not_raised(self, bot, mock_discord_io, monkeypatch):
        monkeypatch.setattr(bot, "fetch_user", AsyncMock(side_effect=http_error()))
        await bot.notifier.send("reminder text")  # should not raise
        mock_discord_io["channel"].assert_awaited_once()

    async def test_dm_user_id_failure_is_caught_not_raised(self, bot, mock_discord_io, monkeypatch):
        monkeypatch.setattr(bot, "fetch_user", AsyncMock(side_effect=http_error()))
        await bot.notifier.send("your game is on sale", dm_user_id=555)  # should not raise
        mock_discord_io["channel"].assert_awaited_once()

    async def test_channel_send_failure_is_caught_not_raised(self, bot, mock_discord_io):
        mock_discord_io["channel"].side_effect = http_error()
        await bot.notifier.send("reminder text")  # should not raise
        mock_discord_io["dm"].assert_awaited_once()
