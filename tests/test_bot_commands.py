"""
Tests for bot.py's slash command callbacks. Calls each command's underlying
.callback(...) directly (bypassing Discord's decorator machinery) with a
mocked Interaction, so no real Discord/Google/Steam connection is ever made.

conftest.py guarantees bot.py's persisted state points at an isolated temp
file before this module is imported, so these tests never touch real
state.json. Each test that touches the watchlist uses isolated_games_file
to do the same for games.json.
"""
import datetime

import discord
import pytest

import bot as bot_module
import steam_service
from tests.conftest import make_interaction


class TestAddGame:
    async def test_adds_game_and_tags_current_user(self, isolated_games_file, monkeypatch):
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 0,
            "final_price": 59.99, "initial_price": 59.99, "currency": "CAD",
        })
        interaction = make_interaction(user_id=555)

        await bot_module.addgame.callback(interaction, "1091500")

        watchlist = steam_service.load_watchlist()
        assert len(watchlist) == 1
        assert watchlist[0]["appid"] == 1091500
        assert watchlist[0]["added_by"] == 555
        interaction.followup.send.assert_awaited_once()
        assert "Cyberpunk 2077" in interaction.followup.send.call_args[0][0]

    async def test_invalid_input_sends_ephemeral_error_without_touching_watchlist(self, isolated_games_file):
        interaction = make_interaction()
        await bot_module.addgame.callback(interaction, "not a link or id")

        interaction.response.send_message.assert_awaited_once()
        assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True
        assert steam_service.load_watchlist() == []

    async def test_duplicate_game_reports_already_tracked(self, isolated_games_file, monkeypatch):
        steam_service.add_game(1091500, "Cyberpunk 2077", added_by=1)
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 0,
            "final_price": 59.99, "initial_price": 59.99, "currency": "CAD",
        })
        interaction = make_interaction(user_id=999)

        await bot_module.addgame.callback(interaction, "1091500")

        assert "already on the watchlist" in interaction.followup.send.call_args[0][0]
        # ownership should NOT change to the second caller
        assert steam_service.load_watchlist()[0]["added_by"] == 1


class TestRemoveGame:
    async def test_removes_existing_game(self, isolated_games_file):
        steam_service.add_game(1091500, "Cyberpunk 2077", added_by=1)
        interaction = make_interaction()

        await bot_module.removegame.callback(interaction, "1091500")

        assert steam_service.load_watchlist() == []
        interaction.response.send_message.assert_awaited_once()
        assert "Cyberpunk 2077" in interaction.response.send_message.call_args[0][0]

    async def test_invalid_input_sends_ephemeral_error(self, isolated_games_file):
        interaction = make_interaction()
        await bot_module.removegame.callback(interaction, "not a link or id")

        interaction.response.send_message.assert_awaited_once()
        assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True

    async def test_removing_untracked_game_sends_ephemeral_notice(self, isolated_games_file):
        interaction = make_interaction()
        await bot_module.removegame.callback(interaction, "1091500")

        assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


class TestListGames:
    async def test_empty_watchlist_sends_ephemeral_notice(self, isolated_games_file):
        interaction = make_interaction()
        await bot_module.listgames.callback(interaction)

        interaction.response.send_message.assert_awaited_once()
        assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True

    async def test_lists_games_with_owner_tags(self, isolated_games_file):
        steam_service.add_game(1091500, "Cyberpunk 2077", added_by=555)
        steam_service.add_game(271590, "Grand Theft Auto V")  # no owner
        interaction = make_interaction()

        await bot_module.listgames.callback(interaction)

        message = interaction.response.send_message.call_args[0][0]
        assert "Cyberpunk 2077" in message
        assert "<@555>" in message
        assert "Grand Theft Auto V" in message


class TestWishlistImport:
    async def test_successful_import_reports_counts(self, isolated_games_file, monkeypatch):
        monkeypatch.setattr(
            steam_service,
            "import_wishlist",
            lambda profile, added_by: (["Cyberpunk 2077"], ["Grand Theft Auto V"], None),
        )
        interaction = make_interaction(user_id=555)

        await bot_module.wishlist_import.callback(interaction, "https://steamcommunity.com/profiles/123")

        message = interaction.followup.send.call_args[0][0]
        assert "1" in message  # 1 imported
        interaction.followup.send.assert_awaited_once()

    async def test_import_error_is_surfaced_to_user(self, isolated_games_file, monkeypatch):
        monkeypatch.setattr(
            steam_service,
            "import_wishlist",
            lambda profile, added_by: ([], [], "That wishlist is private."),
        )
        interaction = make_interaction()

        await bot_module.wishlist_import.callback(interaction, "garbage")

        message = interaction.followup.send.call_args[0][0]
        assert "private" in message


class TestStatus:
    async def test_status_reports_ok_when_no_errors_recorded(self, monkeypatch):
        monkeypatch.setattr(discord.Client, "latency", property(lambda self: 0.05))
        bot_module.LAST_CHECK["time"] = datetime.datetime.now(datetime.timezone.utc)
        bot_module.LAST_CHECK["calendar_error"] = None
        bot_module.LAST_CHECK["steam_error"] = None

        interaction = make_interaction()
        await bot_module.status.callback(interaction)

        message = interaction.response.send_message.call_args[0][0]
        assert "Calendar: ✅ OK" in message
        assert "Steam: ✅ OK" in message

    async def test_status_surfaces_recorded_errors(self, monkeypatch):
        monkeypatch.setattr(discord.Client, "latency", property(lambda self: 0.05))
        bot_module.LAST_CHECK["time"] = datetime.datetime.now(datetime.timezone.utc)
        bot_module.LAST_CHECK["calendar_error"] = "credentials.json not found"
        bot_module.LAST_CHECK["steam_error"] = None

        interaction = make_interaction()
        await bot_module.status.callback(interaction)

        message = interaction.response.send_message.call_args[0][0]
        assert "credentials.json not found" in message

    async def test_status_before_any_check_has_run(self, monkeypatch):
        monkeypatch.setattr(discord.Client, "latency", property(lambda self: 0.05))
        bot_module.LAST_CHECK["time"] = None

        interaction = make_interaction()
        await bot_module.status.callback(interaction)

        message = interaction.response.send_message.call_args[0][0]
        assert "No check has run yet" in message
