"""
Tests for steam_service.py: App ID / SteamID parsing, watchlist CRUD,
price lookups, sale detection, and wishlist import - all with real network
calls mocked out.
"""
import json

import pytest

import steam_service


# ---------------------------------------------------------------------------
# extract_appid
# ---------------------------------------------------------------------------

class TestExtractAppid:
    def test_raw_numeric_id(self):
        assert steam_service.extract_appid("1091500") == 1091500

    def test_full_store_url(self):
        url = "https://store.steampowered.com/app/1091500/Cyberpunk_2077/"
        assert steam_service.extract_appid(url) == 1091500

    def test_url_without_trailing_slash(self):
        assert steam_service.extract_appid("store.steampowered.com/app/271590") == 271590

    def test_no_id_present_returns_none(self):
        assert steam_service.extract_appid("not a steam link") is None

    def test_whitespace_is_trimmed(self):
        assert steam_service.extract_appid("  1091500  ") == 1091500


# ---------------------------------------------------------------------------
# extract_steamid64
# ---------------------------------------------------------------------------

class TestExtractSteamId64:
    def test_raw_steamid64(self):
        steamid, error = steam_service.extract_steamid64("76561197960287930")
        assert steamid == "76561197960287930"
        assert error is None

    def test_profile_url(self):
        url = "https://steamcommunity.com/profiles/76561197960287930/"
        steamid, error = steam_service.extract_steamid64(url)
        assert steamid == "76561197960287930"
        assert error is None

    def test_vanity_url_without_api_key_errors(self, monkeypatch):
        monkeypatch.delenv("STEAM_API_KEY", raising=False)
        steamid, error = steam_service.extract_steamid64("https://steamcommunity.com/id/someuser/")
        assert steamid is None
        assert "STEAM_API_KEY" in error

    def test_vanity_url_with_api_key_resolves(self, monkeypatch):
        monkeypatch.setenv("STEAM_API_KEY", "fake-key")

        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                return {"response": {"success": 1, "steamid": "76561197960287930"}}

        monkeypatch.setattr(steam_service.requests, "get", lambda *a, **k: FakeResponse())
        steamid, error = steam_service.extract_steamid64("https://steamcommunity.com/id/someuser/")
        assert steamid == "76561197960287930"
        assert error is None

    def test_vanity_url_resolution_failure_returns_error(self, monkeypatch):
        monkeypatch.setenv("STEAM_API_KEY", "fake-key")

        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                return {"response": {"success": 42}}  # not found

        monkeypatch.setattr(steam_service.requests, "get", lambda *a, **k: FakeResponse())
        steamid, error = steam_service.extract_steamid64("https://steamcommunity.com/id/nobody/")
        assert steamid is None
        assert "Couldn't resolve" in error

    def test_unrecognizable_input_errors(self):
        steamid, error = steam_service.extract_steamid64("not a profile at all")
        assert steamid is None
        assert error is not None


# ---------------------------------------------------------------------------
# Watchlist CRUD (load/save/add/remove)
# ---------------------------------------------------------------------------

class TestWatchlistCrud:
    def test_load_watchlist_missing_file_returns_empty(self, isolated_games_file):
        assert steam_service.load_watchlist() == []

    def test_add_game_persists_to_disk(self, isolated_games_file):
        added = steam_service.add_game(271590, "Grand Theft Auto V", added_by=999)
        assert added is True

        on_disk = json.loads(isolated_games_file.read_text())
        assert on_disk == [{"appid": 271590, "name": "Grand Theft Auto V", "added_by": 999}]

    def test_add_game_duplicate_returns_false(self, isolated_games_file):
        steam_service.add_game(271590, "Grand Theft Auto V", added_by=999)
        added_again = steam_service.add_game(271590, "GTA V (dup)", added_by=111)
        assert added_again is False
        # original entry should be untouched
        watchlist = steam_service.load_watchlist()
        assert len(watchlist) == 1
        assert watchlist[0]["added_by"] == 999

    def test_add_game_without_owner_defaults_to_none(self, isolated_games_file):
        steam_service.add_game(271590, "Grand Theft Auto V")
        watchlist = steam_service.load_watchlist()
        assert watchlist[0]["added_by"] is None

    def test_remove_game_returns_name(self, isolated_games_file):
        steam_service.add_game(271590, "Grand Theft Auto V", added_by=999)
        removed_name = steam_service.remove_game(271590)
        assert removed_name == "Grand Theft Auto V"
        assert steam_service.load_watchlist() == []

    def test_remove_game_not_found_returns_none(self, isolated_games_file):
        assert steam_service.remove_game(999999) is None


# ---------------------------------------------------------------------------
# get_price_info
# ---------------------------------------------------------------------------

class TestGetPriceInfo:
    def _mock_response(self, monkeypatch, payload):
        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                return payload

        monkeypatch.setattr(steam_service.requests, "get", lambda *a, **k: FakeResponse())

    def test_parses_price_overview_correctly(self, monkeypatch):
        self._mock_response(monkeypatch, {
            "1091500": {
                "success": True,
                "data": {
                    "name": "Cyberpunk 2077",
                    "price_overview": {
                        "discount_percent": 50,
                        "final": 2999,
                        "initial": 5999,
                        "currency": "CAD",
                    },
                },
            }
        })
        info = steam_service.get_price_info(1091500)
        assert info == {
            "name": "Cyberpunk 2077",
            "discount_percent": 50,
            "final_price": 29.99,
            "initial_price": 59.99,
            "currency": "CAD",
        }

    def test_unsuccessful_lookup_returns_none(self, monkeypatch):
        self._mock_response(monkeypatch, {"999": {"success": False}})
        assert steam_service.get_price_info(999) is None

    def test_free_game_with_no_price_overview_returns_none(self, monkeypatch):
        self._mock_response(monkeypatch, {
            "570": {"success": True, "data": {"name": "Dota 2"}}
        })
        assert steam_service.get_price_info(570) is None


# ---------------------------------------------------------------------------
# check_for_new_sales
# ---------------------------------------------------------------------------

class TestCheckForNewSales:
    def test_first_sighting_of_a_discount_triggers_alert(self, isolated_games_file, fake_store, monkeypatch):
        steam_service.add_game(1091500, "Cyberpunk 2077", added_by=42)
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077",
            "discount_percent": 30,
            "final_price": 41.99,
            "initial_price": 59.99,
            "currency": "CAD",
        })

        alerts = steam_service.check_for_new_sales(fake_store)
        assert len(alerts) == 1
        assert alerts[0]["name"] == "Cyberpunk 2077"
        assert alerts[0]["added_by"] == 42

    def test_no_alert_when_not_on_sale(self, isolated_games_file, fake_store, monkeypatch):
        steam_service.add_game(1091500, "Cyberpunk 2077")
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 0,
            "final_price": 59.99, "initial_price": 59.99, "currency": "CAD",
        })
        assert steam_service.check_for_new_sales(fake_store) == []

    def test_does_not_repeat_alert_on_subsequent_checks(self, isolated_games_file, fake_store, monkeypatch):
        steam_service.add_game(1091500, "Cyberpunk 2077")
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 30,
            "final_price": 41.99, "initial_price": 59.99, "currency": "CAD",
        })

        first_pass = steam_service.check_for_new_sales(fake_store)
        second_pass = steam_service.check_for_new_sales(fake_store)

        assert len(first_pass) == 1
        assert second_pass == []  # already alerted, discount hasn't changed

    def test_alerts_again_if_price_returns_to_full_then_drops_again(self, isolated_games_file, fake_store, monkeypatch):
        steam_service.add_game(1091500, "Cyberpunk 2077")

        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 30,
            "final_price": 41.99, "initial_price": 59.99, "currency": "CAD",
        })
        steam_service.check_for_new_sales(fake_store)  # first alert

        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 0,
            "final_price": 59.99, "initial_price": 59.99, "currency": "CAD",
        })
        steam_service.check_for_new_sales(fake_store)  # sale ends, no alert

        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 60,
            "final_price": 23.99, "initial_price": 59.99, "currency": "CAD",
        })
        third_pass = steam_service.check_for_new_sales(fake_store)  # new sale

        assert len(third_pass) == 1

    def test_games_with_no_price_data_are_skipped_not_errored(self, isolated_games_file, fake_store, monkeypatch):
        steam_service.add_game(999999, "Delisted Game")
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: None)
        assert steam_service.check_for_new_sales(fake_store) == []


# ---------------------------------------------------------------------------
# fetch_wishlist / import_wishlist
# ---------------------------------------------------------------------------

class TestWishlistImport:
    def test_fetch_wishlist_parses_pages_until_empty(self, monkeypatch):
        page0 = {
            "271590": {"name": "Grand Theft Auto V"},
            "1091500": {"name": "Cyberpunk 2077"},
        }
        calls = {"count": 0}

        class FakeResponse:
            def __init__(self, payload, status=200):
                self._payload = payload
                self.status_code = status

            def json(self):
                return self._payload

        def fake_get(url, params=None, timeout=None):
            calls["count"] += 1
            if params["p"] == 0:
                return FakeResponse(page0)
            return FakeResponse({"success": 2})  # signals end of pages

        monkeypatch.setattr(steam_service.requests, "get", fake_get)
        games, error = steam_service.fetch_wishlist("76561197960287930")

        assert error is None
        assert len(games) == 2
        assert {"appid": 271590, "name": "Grand Theft Auto V"} in games

    def test_fetch_wishlist_private_or_missing_errors(self, monkeypatch):
        class FakeResponse:
            status_code = 200

            def json(self):
                return {"success": 2}

        monkeypatch.setattr(steam_service.requests, "get", lambda *a, **k: FakeResponse())
        games, error = steam_service.fetch_wishlist("76561197960287930")
        assert games == []
        assert error is not None

    def test_fetch_wishlist_non_200_status_treated_as_empty(self, monkeypatch):
        class FakeResponse:
            status_code = 404

            def json(self):
                return {}

        monkeypatch.setattr(steam_service.requests, "get", lambda *a, **k: FakeResponse())
        games, error = steam_service.fetch_wishlist("76561197960287930")
        assert games == []
        assert error is not None

    def test_fetch_wishlist_malformed_json_treated_as_empty(self, monkeypatch):
        class FakeResponse:
            status_code = 200

            def json(self):
                raise ValueError("not valid JSON")

        monkeypatch.setattr(steam_service.requests, "get", lambda *a, **k: FakeResponse())
        games, error = steam_service.fetch_wishlist("76561197960287930")
        assert games == []
        assert error is not None

    def test_import_wishlist_tags_added_by_and_skips_duplicates(self, isolated_games_file, monkeypatch):
        # Pre-existing game already on the watchlist, to verify it's reported as skipped.
        steam_service.add_game(271590, "Grand Theft Auto V", added_by=1)

        monkeypatch.setattr(
            steam_service, "extract_steamid64", lambda profile: ("76561197960287930", None)
        )
        monkeypatch.setattr(
            steam_service,
            "fetch_wishlist",
            lambda steamid: (
                [
                    {"appid": 271590, "name": "Grand Theft Auto V"},  # duplicate
                    {"appid": 1091500, "name": "Cyberpunk 2077"},      # new
                ],
                None,
            ),
        )

        added, skipped, error = steam_service.import_wishlist("some-profile-input", added_by=777)

        assert error is None
        assert added == ["Cyberpunk 2077"]
        assert skipped == ["Grand Theft Auto V"]

        watchlist = steam_service.load_watchlist()
        new_entry = next(g for g in watchlist if g["appid"] == 1091500)
        assert new_entry["added_by"] == 777

    def test_import_wishlist_propagates_steamid_resolution_error(self, isolated_games_file, monkeypatch):
        monkeypatch.setattr(
            steam_service, "extract_steamid64", lambda profile: (None, "couldn't resolve profile")
        )
        added, skipped, error = steam_service.import_wishlist("garbage input", added_by=777)
        assert added == []
        assert skipped == []
        assert error == "couldn't resolve profile"

    def test_import_wishlist_propagates_fetch_wishlist_error(self, isolated_games_file, monkeypatch):
        monkeypatch.setattr(
            steam_service, "extract_steamid64", lambda profile: ("76561197960287930", None)
        )
        monkeypatch.setattr(
            steam_service, "fetch_wishlist", lambda steamid: ([], "That wishlist is private.")
        )
        added, skipped, error = steam_service.import_wishlist("some-profile", added_by=777)
        assert added == []
        assert skipped == []
        assert error == "That wishlist is private."
