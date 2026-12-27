"""
Shared test setup.

Critically, this points BOT_DATA_DIR at a throwaway directory BEFORE any
assistant_bot module is imported, so tests can never read or overwrite the
real data/ folder (games.json, state.json, Google OAuth files).
"""
import os
import sys
import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest

# Make the project root importable (tests/ sits one level below assistant_bot/).
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Blank rather than unset: load_dotenv() doesn't override existing variables, so
# a DATABASE_URL in the real .env can't point tests at the real database.
os.environ["DATABASE_URL"] = ""
os.environ["BOT_DATA_DIR"] = tempfile.mkdtemp(prefix="discord-bot-tests-")

from assistant_bot.bot import AssistantBot  # noqa: E402
from assistant_bot.config import Settings  # noqa: E402
from assistant_bot.services import steam as steam_service  # noqa: E402

OWNER_ID = 111111111111111111
CHANNEL_ID = 222222222222222222


def make_interaction(user_id: int = OWNER_ID, mention: str | None = None) -> MagicMock:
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
def settings(tmp_path):
    return Settings(
        bot_token="test-token",
        owner_id=OWNER_ID,
        channel_id=CHANNEL_ID,
        state_file=tmp_path / "state.json",
    )


@pytest.fixture
def bot(settings):
    """A real AssistantBot with an isolated state file. It never connects to
    Discord; cogs aren't added until a test calls setup_hook or add_cog.
    """
    return AssistantBot(settings)


@pytest.fixture
def mock_discord_io(bot, monkeypatch):
    """Replaces the bot's fetch_user and get_channel with mocks and returns
    them so tests can assert on what was sent.
    """
    fake_user = MagicMock()
    fake_user.send = AsyncMock()
    fetch_user = AsyncMock(return_value=fake_user)
    monkeypatch.setattr(bot, "fetch_user", fetch_user)

    fake_channel = MagicMock()
    fake_channel.send = AsyncMock()
    monkeypatch.setattr(bot, "get_channel", lambda channel_id: fake_channel)

    return {"fetch_user": fetch_user, "dm": fake_user.send, "channel": fake_channel.send}


@pytest.fixture(autouse=True)
def no_steam_throttle(monkeypatch):
    """Steam price lookups are spaced out to respect rate limits; tests mock
    the network, so skip the waiting.
    """
    monkeypatch.setattr(steam_service, "APPDETAILS_MIN_INTERVAL", 0)


@pytest.fixture
def isolated_games_file(tmp_path, monkeypatch):
    """Points the Steam watchlist file at a throwaway path for one test."""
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
