"""
Settings and file locations.

Everything configurable comes from environment variables (loaded from .env).
Runtime data - the Steam watchlist, persisted state, and Google OAuth files -
lives in data/ at the project root, or wherever BOT_DATA_DIR points.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("BOT_DATA_DIR", "").strip() or PROJECT_ROOT / "data")


class ConfigError(Exception):
    """Raised when a required setting is missing or malformed."""


def _require_int(name: str) -> int:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set. Add it to .env (see .env.example).")
    try:
        return int(value)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {value!r}.") from None


@dataclass(frozen=True)
class Settings:
    bot_token: str
    owner_id: int
    channel_id: int
    # Optional: set to your server's ID for instant slash-command sync.
    # Without it, commands still work but can take up to ~1 hour to appear.
    guild_id: int | None = None
    check_interval_minutes: int = 60
    reminder_hours: tuple[int, ...] = (24, 1)
    state_file: Path = field(default_factory=lambda: DATA_DIR / "state.json")

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
        if not token:
            raise ConfigError("DISCORD_BOT_TOKEN is not set. Add it to .env (see .env.example).")

        guild_id = os.environ.get("DISCORD_GUILD_ID", "").strip()
        reminder_hours = os.environ.get("CALENDAR_REMINDER_HOURS", "24,1")
        return cls(
            bot_token=token,
            owner_id=_require_int("DISCORD_OWNER_ID"),
            channel_id=_require_int("DISCORD_CHANNEL_ID"),
            guild_id=int(guild_id) if guild_id else None,
            check_interval_minutes=int(os.environ.get("CHECK_INTERVAL_MINUTES", "60")),
            reminder_hours=tuple(int(h) for h in reminder_hours.split(",") if h.strip()),
        )
