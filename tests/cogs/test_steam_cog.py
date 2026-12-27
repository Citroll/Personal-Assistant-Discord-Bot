"""
Tests for SteamCog: the watchlist slash commands (called via .callback with a
mocked Interaction, so no real Discord connection is made) and sale-alert
routing. Each test that touches the watchlist uses isolated_games_file so the
real data/games.json is never read or written.
"""
import pytest

from assistant_bot.cogs.steam import SteamCheckError, SteamCog
from assistant_bot.services import steam as steam_service
from assistant_bot.services.steam import SaleCheckResult
from tests.conftest import make_interaction


@pytest.fixture
def cog(bot):
    return SteamCog(bot)


class TestAddGame:
    async def test_adds_game_and_tags_current_user(self, cog, isolated_games_file, monkeypatch):
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 0,
            "final_price": 59.99, "initial_price": 59.99, "currency": "CAD",
        })
        interaction = make_interaction(user_id=555)

        await cog.addgame.callback(cog, interaction, "1091500")

        watchlist = steam_service.load_watchlist()
        assert len(watchlist) == 1
        assert watchlist[0]["appid"] == 1091500
        assert watchlist[0]["added_by"] == 555
        interaction.followup.send.assert_awaited_once()
        assert "Cyberpunk 2077" in interaction.followup.send.call_args[0][0]

    async def test_invalid_input_sends_ephemeral_error_without_touching_watchlist(self, cog, isolated_games_file):
        interaction = make_interaction()
        await cog.addgame.callback(cog, interaction, "not a link or id")

        interaction.response.send_message.assert_awaited_once()
        assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True
        assert steam_service.load_watchlist() == []

    async def test_duplicate_game_reports_already_tracked(self, cog, isolated_games_file, monkeypatch):
        steam_service.add_game(1091500, "Cyberpunk 2077", added_by=1)
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 0,
            "final_price": 59.99, "initial_price": 59.99, "currency": "CAD",
        })
        interaction = make_interaction(user_id=999)

        await cog.addgame.callback(cog, interaction, "1091500")

        assert "already on the watchlist" in interaction.followup.send.call_args[0][0]
        # ownership should NOT change to the second caller
        assert steam_service.load_watchlist()[0]["added_by"] == 1


class TestRemoveGame:
    async def test_removes_existing_game(self, cog, isolated_games_file):
        steam_service.add_game(1091500, "Cyberpunk 2077", added_by=1)
        interaction = make_interaction()

        await cog.removegame.callback(cog, interaction, "1091500")

        assert steam_service.load_watchlist() == []
        interaction.response.send_message.assert_awaited_once()
        assert "Cyberpunk 2077" in interaction.response.send_message.call_args[0][0]

    async def test_invalid_input_sends_ephemeral_error(self, cog, isolated_games_file):
        interaction = make_interaction()
        await cog.removegame.callback(cog, interaction, "not a link or id")

        interaction.response.send_message.assert_awaited_once()
        assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True

    async def test_removing_untracked_game_sends_ephemeral_notice(self, cog, isolated_games_file):
        interaction = make_interaction()
        await cog.removegame.callback(cog, interaction, "1091500")

        assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True


class TestListGames:
    async def test_empty_watchlist_sends_ephemeral_notice(self, cog, isolated_games_file):
        interaction = make_interaction()
        await cog.listgames.callback(cog, interaction)

        interaction.response.send_message.assert_awaited_once()
        assert interaction.response.send_message.call_args.kwargs.get("ephemeral") is True

    async def test_lists_games_with_owner_tags(self, cog, isolated_games_file):
        steam_service.add_game(1091500, "Cyberpunk 2077", added_by=555)
        steam_service.add_game(271590, "Grand Theft Auto V")  # no owner
        interaction = make_interaction()

        await cog.listgames.callback(cog, interaction)

        message = interaction.response.send_message.call_args[0][0]
        assert "Cyberpunk 2077" in message
        assert "<@555>" in message
        assert "Grand Theft Auto V" in message


class TestWishlistImport:
    async def test_successful_import_reports_counts(self, cog, isolated_games_file, monkeypatch):
        monkeypatch.setattr(
            steam_service,
            "import_wishlist",
            lambda profile, added_by: (["Cyberpunk 2077"], ["Grand Theft Auto V"], None),
        )
        interaction = make_interaction(user_id=555)

        await cog.wishlist_import.callback(cog, interaction, "https://steamcommunity.com/profiles/123")

        message = interaction.followup.send.call_args[0][0]
        assert "1" in message  # 1 imported
        interaction.followup.send.assert_awaited_once()

    async def test_import_error_is_surfaced_to_user(self, cog, isolated_games_file, monkeypatch):
        monkeypatch.setattr(
            steam_service,
            "import_wishlist",
            lambda profile, added_by: ([], [], "That wishlist is private."),
        )
        interaction = make_interaction()

        await cog.wishlist_import.callback(cog, interaction, "garbage")

        message = interaction.followup.send.call_args[0][0]
        assert "private" in message


class TestSaleAlerts:
    async def test_game_with_owner_routes_to_personal_ping(self, cog, monkeypatch, mock_discord_io):
        monkeypatch.setattr(steam_service, "check_for_new_sales", lambda store: SaleCheckResult([{
            "name": "Cyberpunk 2077", "discount_percent": 50,
            "final_price": 29.99, "initial_price": 59.99, "currency": "CAD",
            "added_by": 555,
        }]))

        await cog.run_check()

        mock_discord_io["fetch_user"].assert_awaited_once_with(555)
        channel_message = mock_discord_io["channel"].call_args[0][0]
        assert "<@555>" in channel_message
        assert "@everyone" not in channel_message
        assert "50% off" in channel_message and "$29.99" in channel_message

    async def test_game_without_owner_routes_to_everyone_ping(self, cog, monkeypatch, mock_discord_io):
        monkeypatch.setattr(steam_service, "check_for_new_sales", lambda store: SaleCheckResult([{
            "name": "Grand Theft Auto V", "discount_percent": 50,
            "final_price": 19.99, "initial_price": 39.99, "currency": "CAD",
            "added_by": None,
        }]))

        await cog.run_check()

        mock_discord_io["fetch_user"].assert_not_awaited()
        assert mock_discord_io["channel"].call_args[0][0].startswith("@everyone")

    async def test_check_passes_the_bot_store(self, cog, bot, monkeypatch):
        seen = []
        monkeypatch.setattr(steam_service, "check_for_new_sales", lambda store: seen.append(store) or SaleCheckResult())
        await cog.run_check()
        assert seen == [bot.store]

    async def test_errors_propagate_for_the_bot_to_record(self, cog, monkeypatch):
        def boom(store):
            raise RuntimeError("Steam API is down")

        monkeypatch.setattr(steam_service, "check_for_new_sales", boom)
        with pytest.raises(RuntimeError):
            await cog.run_check()

    async def test_partial_failure_sends_alerts_then_reports_failed_games(self, cog, monkeypatch, mock_discord_io):
        monkeypatch.setattr(steam_service, "check_for_new_sales", lambda store: SaleCheckResult(
            newly_on_sale=[{"name": "Healthy Game", "discount_percent": 50,
                            "final_price": 10.0, "initial_price": 20.0, "added_by": 555}],
            failed=["Flaky Game"],
        ))

        with pytest.raises(SteamCheckError, match="1 game\\(s\\): Flaky Game"):
            await cog.run_check()

        mock_discord_io["channel"].assert_awaited_once()  # the found sale still went out

    async def test_partial_failure_shows_in_status(self, bot, monkeypatch, mock_discord_io):
        await bot.add_cog(SteamCog(bot))
        monkeypatch.setattr(steam_service, "check_for_new_sales",
                            lambda store: SaleCheckResult(failed=["Flaky Game"]))

        await bot.run_checks()

        assert "Flaky Game" in bot.health.status_of("Steam")

    def test_long_failure_lists_are_truncated(self):
        message = str(SteamCheckError([f"Game {i}" for i in range(8)]))
        assert message.startswith("Couldn't fetch prices for 8 game(s): Game 0, Game 1")
        assert "Game 4 and 3 more." in message


class TestRunsOffEventLoop:
    """Every blocking service call must run in a worker thread, or a slow
    Steam response would freeze the whole bot.
    """

    @staticmethod
    def recorder(seen, result):
        import threading

        def fake(*args, **kwargs):
            seen.append(threading.current_thread() is threading.main_thread())
            return result

        return fake

    async def test_sale_check(self, cog, monkeypatch):
        seen = []
        monkeypatch.setattr(steam_service, "check_for_new_sales", self.recorder(seen, SaleCheckResult()))
        await cog.run_check()
        assert seen == [False]

    async def test_addgame(self, cog, isolated_games_file, monkeypatch):
        seen = []
        monkeypatch.setattr(steam_service, "get_price_info", self.recorder(seen, None))
        monkeypatch.setattr(steam_service, "add_game", self.recorder(seen, True))
        await cog.addgame.callback(cog, make_interaction(), "42")
        assert seen == [False, False]

    async def test_removegame(self, cog, isolated_games_file, monkeypatch):
        seen = []
        monkeypatch.setattr(steam_service, "remove_game", self.recorder(seen, None))
        await cog.removegame.callback(cog, make_interaction(), "42")
        assert seen == [False]

    async def test_wishlist_import(self, cog, isolated_games_file, monkeypatch):
        seen = []
        monkeypatch.setattr(steam_service, "import_wishlist", self.recorder(seen, ([], [], "nope")))
        await cog.wishlist_import.callback(cog, make_interaction(), "x")
        assert seen == [False]
