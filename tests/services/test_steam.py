"""
Tests for assistant_bot/services/steam.py: App ID / SteamID parsing, watchlist CRUD,
price lookups, sale detection, and wishlist import - all with real network
calls mocked out.
"""
import json

import pytest

from assistant_bot.services import steam as steam_service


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

        alerts = steam_service.check_for_new_sales(fake_store).newly_on_sale
        assert len(alerts) == 1
        assert alerts[0]["name"] == "Cyberpunk 2077"
        assert alerts[0]["added_by"] == 42

    def test_no_alert_when_not_on_sale(self, isolated_games_file, fake_store, monkeypatch):
        steam_service.add_game(1091500, "Cyberpunk 2077")
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 0,
            "final_price": 59.99, "initial_price": 59.99, "currency": "CAD",
        })
        assert steam_service.check_for_new_sales(fake_store) == steam_service.SaleCheckResult()

    def test_does_not_repeat_alert_on_subsequent_checks(self, isolated_games_file, fake_store, monkeypatch):
        steam_service.add_game(1091500, "Cyberpunk 2077")
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Cyberpunk 2077", "discount_percent": 30,
            "final_price": 41.99, "initial_price": 59.99, "currency": "CAD",
        })

        first_pass = steam_service.check_for_new_sales(fake_store).newly_on_sale
        second_pass = steam_service.check_for_new_sales(fake_store).newly_on_sale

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
        third_pass = steam_service.check_for_new_sales(fake_store).newly_on_sale  # new sale

        assert len(third_pass) == 1

    def test_games_with_no_price_data_are_skipped_not_errored(self, isolated_games_file, fake_store, monkeypatch):
        steam_service.add_game(999999, "Delisted Game")
        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: None)
        assert steam_service.check_for_new_sales(fake_store) == steam_service.SaleCheckResult()

    def test_one_failed_lookup_does_not_stop_the_others(self, isolated_games_file, fake_store, monkeypatch):
        steam_service.add_game(1, "Flaky Game")
        steam_service.add_game(2, "Healthy Game", added_by=42)

        def fake_price(appid, **k):
            if appid == 1:
                raise steam_service.requests.HTTPError("429 Too Many Requests")
            return {"name": "Healthy Game", "discount_percent": 50,
                    "final_price": 10.0, "initial_price": 20.0, "currency": "CAD"}

        monkeypatch.setattr(steam_service, "get_price_info", fake_price)
        result = steam_service.check_for_new_sales(fake_store)

        assert result.failed == ["Flaky Game"]
        assert [g["name"] for g in result.newly_on_sale] == ["Healthy Game"]
        # The healthy game's state was saved; the failed one wasn't touched.
        assert set(fake_store.get("steam_state")) == {"2"}

    def test_failed_game_still_alerts_once_it_can_be_checked(self, isolated_games_file, fake_store, monkeypatch):
        steam_service.add_game(1, "Flaky Game")
        fake_store.set("steam_state", {"1": {"discount_percent": 0, "final_price": 20.0}})

        def down(appid, **k):
            raise ValueError("bad JSON")

        monkeypatch.setattr(steam_service, "get_price_info", down)
        steam_service.check_for_new_sales(fake_store)  # went on sale, but lookup failed
        assert fake_store.get("steam_state")["1"]["discount_percent"] == 0  # unchanged

        monkeypatch.setattr(steam_service, "get_price_info", lambda appid, **k: {
            "name": "Flaky Game", "discount_percent": 50,
            "final_price": 10.0, "initial_price": 20.0, "currency": "CAD",
        })
        result = steam_service.check_for_new_sales(fake_store)
        assert [g["name"] for g in result.newly_on_sale] == ["Flaky Game"]
        assert result.failed == []


# ---------------------------------------------------------------------------
# fetch_wishlist / import_wishlist
# ---------------------------------------------------------------------------

class TestWishlistImport:
    @staticmethod
    def _fake_steam(monkeypatch, wishlist_payload, store_items=None, wishlist_status=200, items_fail=False):
        """Routes requests.get to canned GetWishlist / GetItems responses.
        Returns a list of (url, params) for every call made.
        """
        calls = []

        class FakeResponse:
            def __init__(self, payload, status=200):
                self._payload = payload
                self.status_code = status

            def raise_for_status(self):
                if self.status_code != 200:
                    raise steam_service.requests.HTTPError(f"{self.status_code} error")

            def json(self):
                if isinstance(self._payload, Exception):
                    raise self._payload
                return self._payload

        def fake_get(url, params=None, timeout=None):
            calls.append((url, params))
            if url == steam_service.STEAM_WISHLIST_URL:
                return FakeResponse(wishlist_payload, wishlist_status)
            if url == steam_service.STEAM_GET_ITEMS_URL:
                if items_fail:
                    raise steam_service.requests.ConnectionError("boom")
                requested = [i["appid"] for i in json.loads(params["input_json"])["ids"]]
                items = [it for it in (store_items or []) if it["id"] in requested]
                return FakeResponse({"response": {"store_items": items}})
            raise AssertionError(f"unexpected URL {url}")

        monkeypatch.setattr(steam_service.requests, "get", fake_get)
        return calls

    def test_fetch_wishlist_returns_named_games_in_priority_order(self, monkeypatch):
        calls = self._fake_steam(
            monkeypatch,
            {"response": {"items": [
                {"appid": 1091500, "priority": 2},
                {"appid": 271590, "priority": 1},
            ]}},
            store_items=[
                {"id": 271590, "success": 1, "name": "Grand Theft Auto V"},
                {"id": 1091500, "success": 1, "name": "Cyberpunk 2077"},
            ],
        )
        games, error = steam_service.fetch_wishlist("76561197960287930")

        assert error is None
        assert games == [
            {"appid": 271590, "name": "Grand Theft Auto V"},
            {"appid": 1091500, "name": "Cyberpunk 2077"},
        ]
        assert calls[0] == (steam_service.STEAM_WISHLIST_URL, {"steamid": "76561197960287930"})

    def test_fetch_wishlist_unknown_app_gets_placeholder_name(self, monkeypatch):
        # Delisted/region-locked apps come back from GetItems with success != 1.
        self._fake_steam(
            monkeypatch,
            {"response": {"items": [{"appid": 42, "priority": 0}]}},
            store_items=[{"id": 42, "success": 15, "name": ""}],
        )
        games, error = steam_service.fetch_wishlist("76561197960287930")
        assert error is None
        assert games == [{"appid": 42, "name": "App 42"}]

    def test_fetch_wishlist_name_lookup_failure_still_imports(self, monkeypatch):
        self._fake_steam(
            monkeypatch, {"response": {"items": [{"appid": 42, "priority": 0}]}}, items_fail=True
        )
        games, error = steam_service.fetch_wishlist("76561197960287930")
        assert error is None
        assert games == [{"appid": 42, "name": "App 42"}]

    def test_fetch_app_names_batches_requests(self, monkeypatch):
        monkeypatch.setattr(steam_service, "NAMES_BATCH_SIZE", 2)
        calls = self._fake_steam(
            monkeypatch,
            {},
            store_items=[{"id": i, "success": 1, "name": f"Game {i}"} for i in range(5)],
        )
        names = steam_service.fetch_app_names(list(range(5)))
        assert names == {i: f"Game {i}" for i in range(5)}
        assert len(calls) == 3

    def test_fetch_wishlist_private_or_missing_errors(self, monkeypatch):
        # Steam answers private/empty/nonexistent wishlists with an empty response.
        self._fake_steam(monkeypatch, {"response": {}})
        games, error = steam_service.fetch_wishlist("76561197960287930")
        assert games == []
        assert "private" in error

    def test_fetch_wishlist_http_error_returns_error(self, monkeypatch):
        self._fake_steam(monkeypatch, {}, wishlist_status=400)
        games, error = steam_service.fetch_wishlist("76561197960287930")
        assert games == []
        assert error is not None

    def test_fetch_wishlist_malformed_json_returns_error(self, monkeypatch):
        self._fake_steam(monkeypatch, ValueError("not valid JSON"))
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


# ---------------------------------------------------------------------------
# Thread safety and rate limiting (service calls run in worker threads)
# ---------------------------------------------------------------------------

class TestConcurrencyAndThrottling:
    def test_concurrent_adds_are_not_lost(self, isolated_games_file):
        import threading

        threads = [
            threading.Thread(target=steam_service.add_game, args=(appid, f"Game {appid}"))
            for appid in range(40)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert sorted(g["appid"] for g in steam_service.load_watchlist()) == list(range(40))

    def test_save_is_atomic_and_leaves_no_temp_file(self, isolated_games_file):
        steam_service.save_watchlist([{"appid": 1, "name": "A"}])
        assert json.loads(isolated_games_file.read_text()) == [{"appid": 1, "name": "A"}]
        assert not (isolated_games_file.parent / "games.json.tmp").exists()

    def test_import_merges_in_one_write(self, isolated_games_file, monkeypatch):
        steam_service.add_game(1, "Already tracked", added_by=1)
        monkeypatch.setattr(steam_service, "extract_steamid64", lambda text: ("765", None))
        monkeypatch.setattr(steam_service, "fetch_wishlist", lambda steamid: ([
            {"appid": 1, "name": "Already tracked"},
            {"appid": 2, "name": "New"},
            {"appid": 2, "name": "New"},  # duplicate within the wishlist itself
        ], None))
        saves = []
        real_save = steam_service.save_watchlist
        monkeypatch.setattr(steam_service, "save_watchlist", lambda games: saves.append(1) or real_save(games))

        added, skipped, error = steam_service.import_wishlist("x", added_by=7)

        assert (added, skipped, error) == (["New"], ["Already tracked", "New"], None)
        assert len(saves) == 1
        assert [g["appid"] for g in steam_service.load_watchlist()] == [1, 2]

    def test_import_with_nothing_new_does_not_rewrite_file(self, isolated_games_file, monkeypatch):
        steam_service.add_game(1, "Already tracked")
        monkeypatch.setattr(steam_service, "extract_steamid64", lambda text: ("765", None))
        monkeypatch.setattr(steam_service, "fetch_wishlist", lambda steamid: ([{"appid": 1, "name": "x"}], None))
        monkeypatch.setattr(steam_service, "save_watchlist", lambda games: pytest.fail("should not save"))

        assert steam_service.import_wishlist("x", added_by=7) == ([], ["x"], None)

    def test_price_lookups_are_spaced_out(self, monkeypatch):
        clock = {"now": 100.0}
        sleeps = []
        monkeypatch.setattr(steam_service.time, "monotonic", lambda: clock["now"])
        monkeypatch.setattr(steam_service.time, "sleep", lambda s: sleeps.append(s) or clock.update(now=clock["now"] + s))
        monkeypatch.setattr(steam_service, "APPDETAILS_MIN_INTERVAL", 1.5)
        monkeypatch.setattr(steam_service, "_last_appdetails_request", 0.0)

        steam_service._wait_for_appdetails_slot()  # long since the last request: no wait
        clock["now"] += 0.5
        steam_service._wait_for_appdetails_slot()  # 0.5s later: waits the remaining 1.0s

        assert sleeps == [pytest.approx(1.0)]

    def test_get_price_info_is_throttled(self, monkeypatch):
        calls = []
        monkeypatch.setattr(steam_service, "_wait_for_appdetails_slot", lambda: calls.append("wait"))

        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                calls.append("request")
                return {}

        monkeypatch.setattr(steam_service.requests, "get", lambda *a, **k: FakeResponse())
        steam_service.get_price_info(42)
        assert calls == ["wait", "request"]
