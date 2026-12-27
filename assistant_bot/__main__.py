"""Entry point: `python -m assistant_bot`."""
import sys

from assistant_bot.bot import AssistantBot
from assistant_bot.config import ConfigError, Settings


def main() -> None:  # pragma: no cover
    try:
        settings = Settings.from_env()
    except ConfigError as e:
        sys.exit(f"Config error: {e}")
    AssistantBot(settings).run(settings.bot_token)


if __name__ == "__main__":  # pragma: no cover
    main()
