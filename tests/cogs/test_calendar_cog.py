"""Tests for CalendarCog.run_check(): turning due reminders into notifications."""
import datetime
from unittest.mock import MagicMock

import pytest

from assistant_bot.cogs.calendar import CalendarCog
from assistant_bot.services import calendar as calendar_service


@pytest.fixture
def cog(bot):
    return CalendarCog(bot)


def due_reminder(threshold: int, summary: str = "Team standup") -> dict:
    return {
        "id": "evt1", "summary": summary, "threshold": threshold,
        "key": f"evt1:{threshold}", "start": datetime.datetime.now(),
    }


class TestCalendarCheck:
    async def test_errors_propagate_for_the_bot_to_record(self, cog, monkeypatch):
        monkeypatch.setattr(
            calendar_service, "get_upcoming_events",
            MagicMock(side_effect=FileNotFoundError("credentials.json not found")),
        )
        with pytest.raises(FileNotFoundError):
            await cog.run_check()

    async def test_due_reminder_sends_notification_and_updates_store(self, cog, bot, monkeypatch, mock_discord_io):
        monkeypatch.setattr(calendar_service, "get_upcoming_events", lambda **k: [])
        monkeypatch.setattr(calendar_service, "get_due_reminders", lambda events, hours, sent: [due_reminder(1)])

        await cog.run_check()

        mock_discord_io["dm"].assert_awaited_once()
        assert "Team standup" in mock_discord_io["dm"].call_args[0][0]
        assert "~1h" in mock_discord_io["dm"].call_args[0][0]
        assert "evt1:1" in bot.store.get("calendar_sent", [])

    async def test_threshold_of_24_or_more_is_shown_in_days(self, cog, monkeypatch, mock_discord_io):
        monkeypatch.setattr(calendar_service, "get_upcoming_events", lambda **k: [])
        monkeypatch.setattr(calendar_service, "get_due_reminders", lambda events, hours, sent: [due_reminder(48)])

        await cog.run_check()

        assert "2d" in mock_discord_io["dm"].call_args[0][0]

    async def test_uses_configured_reminder_hours_and_sent_keys(self, cog, bot, monkeypatch, mock_discord_io):
        bot.store.set("calendar_sent", ["old:24"])
        seen = {}

        def fake_due(events, hours, sent):
            seen["hours"], seen["sent"] = hours, set(sent)
            return []

        monkeypatch.setattr(calendar_service, "get_upcoming_events", lambda **k: [])
        monkeypatch.setattr(calendar_service, "get_due_reminders", fake_due)

        await cog.run_check()

        assert seen == {"hours": bot.settings.reminder_hours, "sent": {"old:24"}}
        mock_discord_io["dm"].assert_not_awaited()
