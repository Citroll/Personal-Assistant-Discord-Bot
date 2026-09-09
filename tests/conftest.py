"""
Shared test setup.

Critically, this sets required env vars and redirects the bot's state file
to a temp location BEFORE bot.py is ever imported by a test module - this
guarantees tests can never read or overwrite your real state.json.
"""
import os
import sys
import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest

# Make the project root importable (tests/ sits one level below bot.py etc.)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Dummy Discord config so bot.py's required os.environ[...] lookups don't
# raise KeyError on import. These are never used to make real API calls.
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")
os.environ.setdefault("DISCORD_OWNER_ID", "111111111111111111")
os.environ.setdefault("DISCORD_CHANNEL_ID", "222222222222222222")

# Redirect the bot's persisted state to an isolated temp file so tests never
# touch the real state.json sitting next to bot.py.
_TEST_STATE_DIR = tempfile.mkdtemp(prefix="discord-bot-tests-")
os.environ.setdefault("BOT_STATE_FILE", os.path.join(_TEST_STATE_DIR, "test_state.json"))


def make_interaction(user_id: int = 111111111111111111, mention: str | None = None) -> MagicMock:
    """Builds a fake discord.Interaction with just the attributes the bot's
    slash commands touch, with the async Discord API calls mocked out.
    """
    interaction = MagicMock()
    interaction.user.id = user_id
    interaction.user.mention = mention or f"<@{user_id}>"
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.followup.send = AsyncMock()
    return interaction


@pytest.fixture
def isolated_games_file(tmp_path, monkeypatch):
    """Points steam_service's watchlist file at a throwaway path for the
    duration of a test, so tests never read/write the project's real games.json.
    """
    import steam_service

    games_file = tmp_path / "games.json"
    monkeypatch.setattr(steam_service, "GAMES_FILE", str(games_file))
    return games_file


class FakeStore:
    """Minimal in-memory stand-in for storage.JSONStore, for tests that need
    a store without touching disk at all.
    """

    def __init__(self):
        self._data = {}

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self._data[key] = value

    def all(self):
        return dict(self._data)


@pytest.fixture
def fake_store():
    return FakeStore()
