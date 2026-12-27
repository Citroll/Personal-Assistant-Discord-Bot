"""Tests for Settings.from_env()."""
import pytest

from assistant_bot.config import ConfigError, Settings

ENV_VARS = [
    "DISCORD_BOT_TOKEN", "DISCORD_OWNER_ID", "DISCORD_CHANNEL_ID", "DISCORD_GUILD_ID",
    "CHECK_INTERVAL_MINUTES", "CALENDAR_REMINDER_HOURS",
]


@pytest.fixture
def env(monkeypatch):
    """Starts each test from a clean slate (ignoring any real .env values)
    with just the required variables set.
    """
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "abc")
    monkeypatch.setenv("DISCORD_OWNER_ID", "111")
    monkeypatch.setenv("DISCORD_CHANNEL_ID", "222")
    return monkeypatch


class TestSettingsFromEnv:
    def test_required_values_and_defaults(self, env):
        s = Settings.from_env()
        assert (s.bot_token, s.owner_id, s.channel_id) == ("abc", 111, 222)
        assert s.guild_id is None
        assert s.check_interval_minutes == 60
        assert s.reminder_hours == (24, 1)

    def test_optional_values(self, env):
        env.setenv("DISCORD_GUILD_ID", "333")
        env.setenv("CHECK_INTERVAL_MINUTES", "15")
        env.setenv("CALENDAR_REMINDER_HOURS", "48, 2,0")
        s = Settings.from_env()
        assert s.guild_id == 333
        assert s.check_interval_minutes == 15
        assert s.reminder_hours == (48, 2, 0)

    def test_missing_token_is_a_clear_error(self, env):
        env.delenv("DISCORD_BOT_TOKEN")
        with pytest.raises(ConfigError, match="DISCORD_BOT_TOKEN"):
            Settings.from_env()

    def test_missing_required_id_is_a_clear_error(self, env):
        env.delenv("DISCORD_CHANNEL_ID")
        with pytest.raises(ConfigError, match="DISCORD_CHANNEL_ID is not set"):
            Settings.from_env()

    def test_non_numeric_id_is_a_clear_error(self, env):
        env.setenv("DISCORD_OWNER_ID", "me")
        with pytest.raises(ConfigError, match="must be a number"):
            Settings.from_env()
