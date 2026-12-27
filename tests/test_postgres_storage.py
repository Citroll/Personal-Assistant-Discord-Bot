"""Runs only when TEST_DATABASE_URL points at a throwaway database (it gets wiped)."""
import json
import os

import pytest

from assistant_bot import config, storage
from assistant_bot.bot import AssistantBot
from assistant_bot.services import steam as steam_service
from assistant_bot.storage import PostgresStore, migrate

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

STATE = {
    "calendar_sent": ["evt:24", "Evt:1"],
    "steam_state": {"10": {"discount_percent": 75, "final_price": 14.99}},
}
GAMES = [
    {"appid": 20, "name": "No owner key"},
    {"appid": 10, "name": "Owned", "added_by": 123456789012345678},
    {"appid": 30, "name": "Null owner", "added_by": None},
]


@pytest.fixture
def store():
    store = PostgresStore(URL)
    for key, empty in (("watchlist", []), ("calendar_sent", []), ("steam_state", {})):
        store.set(key, empty)
    return store


@pytest.fixture
def use_postgres(store, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setattr(storage, "_postgres", None)
    return store


@pytest.fixture
def json_files(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    (tmp_path / "state.json").write_text(json.dumps(STATE))
    (tmp_path / "games.json").write_text(json.dumps(GAMES))
    return tmp_path


def is_empty(store):
    return not any(store.get(key) for key in store.KEYS)


class TestPostgresStore:
    def test_watchlist_keeps_order_and_owner(self, store):
        games = [
            {"appid": 2, "name": "B", "added_by": 123456789012345678},
            {"appid": 1, "name": "A", "added_by": None},
        ]
        store.set("watchlist", games)
        assert store.get("watchlist") == games

    def test_state_round_trip(self, store):
        store.set("steam_state", STATE["steam_state"])
        store.set("calendar_sent", ["evt:24"])
        assert store.get("steam_state") == STATE["steam_state"]
        assert store.get("calendar_sent") == ["evt:24"]

    def test_empty_returns_default(self, store):
        assert store.get("steam_state", {}) == {}

    def test_failed_write_keeps_old_data(self, store):
        store.set("calendar_sent", ["keep"])
        with pytest.raises(Exception):
            store.set("calendar_sent", ["dup", "dup"])
        assert store.get("calendar_sent") == ["keep"]

    def test_unknown_key_is_an_error(self, store):
        with pytest.raises(KeyError):
            store.get("nope")
        with pytest.raises(KeyError):
            store.set("nope", [])


class TestBotUsesPostgres:
    def test_bot_and_watchlist_use_the_database(self, use_postgres, settings, isolated_games_file):
        bot = AssistantBot(settings)
        assert isinstance(bot.store, PostgresStore)

        assert steam_service.add_game(1, "A", added_by=5) is True
        assert steam_service.add_game(1, "A", added_by=6) is False
        assert use_postgres.get("watchlist") == [{"appid": 1, "name": "A", "added_by": 5}]
        assert steam_service.remove_game(1) == "A"
        assert steam_service.load_watchlist() == []
        assert not isolated_games_file.exists()


class TestMigrate:
    def test_copies_everything(self, use_postgres, json_files, capsys):
        migrate()

        assert [g["appid"] for g in use_postgres.get("watchlist")] == [20, 10, 30]
        assert use_postgres.get("watchlist")[1] == GAMES[1]
        assert set(use_postgres.get("calendar_sent")) == set(STATE["calendar_sent"])
        assert use_postgres.get("steam_state") == STATE["steam_state"]
        assert "watchlist: 3 rows" in capsys.readouterr().out

    def test_refuses_to_overwrite_existing_data(self, use_postgres, json_files):
        use_postgres.set("calendar_sent", ["already:1"])
        with pytest.raises(SystemExit, match="already has data"):
            migrate()
        assert use_postgres.get("calendar_sent") == ["already:1"]
        assert use_postgres.get("watchlist") is None

    def test_failure_part_way_copies_nothing(self, use_postgres, json_files):
        bad = {**STATE, "steam_state": {"10": {"discount_percent": None, "final_price": 1.0}}}
        (json_files / "state.json").write_text(json.dumps(bad))
        with pytest.raises(Exception):
            migrate()
        assert is_empty(use_postgres)

    def test_data_that_reads_back_differently_copies_nothing(self, use_postgres, json_files):
        # An extra field has no column, so storing it would silently lose it.
        odd = {**STATE, "steam_state": {"10": {"discount_percent": 0, "final_price": 1.0, "extra": 1}}}
        (json_files / "state.json").write_text(json.dumps(odd))
        with pytest.raises(SystemExit, match="read back differently"):
            migrate()
        assert is_empty(use_postgres)

    def test_missing_file_is_an_error(self, use_postgres, json_files):
        (json_files / "games.json").unlink()
        with pytest.raises(SystemExit, match="games.json not found"):
            migrate()
        assert is_empty(use_postgres)

    def test_missing_database_url_is_an_error(self, monkeypatch):
        monkeypatch.setenv("DATABASE_URL", "")
        with pytest.raises(SystemExit, match="DATABASE_URL is not set"):
            migrate()
