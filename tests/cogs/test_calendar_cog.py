"""Tests for CalendarCog.run_check(): turning due reminders into notifications."""
import datetime
from unittest.mock import MagicMock

import pytest

from assistant_bot.cogs.calendar import CalendarCog
from assistant_bot.services import calendar as calendar_service


@pytest.fixture
def cog(bot):
    return CalendarCog(bot)


def due_reminder(threshold: int, summary: str = "Team standup",
                 starts_in: datetime.timedelta = datetime.timedelta(minutes=22)) -> dict:
    return {
        "id": "evt1", "summary": summary, "threshold": threshold,
        "key": f"evt1:{threshold}", "start": datetime.datetime.now(datetime.timezone.utc) + starts_in,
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
        assert "in 22mins (starts" in mock_discord_io["dm"].call_args[0][0]
        assert "evt1:1" in bot.store.get("calendar_sent", [])

    async def test_message_shows_exact_time_left(self, cog, monkeypatch, mock_discord_io):
        reminder = due_reminder(48, starts_in=datetime.timedelta(days=1, hours=1, minutes=23))
        monkeypatch.setattr(calendar_service, "get_upcoming_events", lambda **k: [])
        monkeypatch.setattr(calendar_service, "get_due_reminders", lambda events, hours, sent: [reminder])

        await cog.run_check()

        assert "is coming up in 1d 1hr 23mins (starts" in mock_discord_io["dm"].call_args[0][0]

    async def test_started_event_says_so(self, cog, monkeypatch, mock_discord_io):
        reminder = due_reminder(0, starts_in=datetime.timedelta(minutes=-3))
        monkeypatch.setattr(calendar_service, "get_upcoming_events", lambda **k: [])
        monkeypatch.setattr(calendar_service, "get_due_reminders", lambda events, hours, sent: [reminder])

        await cog.run_check()

        assert "has started" in mock_discord_io["dm"].call_args[0][0]

    async def test_thresholds_due_together_send_one_message(self, cog, bot, monkeypatch, mock_discord_io):
        monkeypatch.setattr(calendar_service, "get_upcoming_events", lambda **k: [])
        monkeypatch.setattr(
            calendar_service, "get_due_reminders",
            lambda events, hours, sent: [due_reminder(24), due_reminder(1)],
        )

        await cog.run_check()

        mock_discord_io["dm"].assert_awaited_once()
        assert set(bot.store.get("calendar_sent")) == {"evt1:24", "evt1:1"}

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

    async def test_all_day_reminder_shows_date_without_a_time(self, cog, monkeypatch, mock_discord_io):
        reminder = {**due_reminder(24, summary="Rent due"), "all_day": True,
                    "start": datetime.datetime(2026, 9, 20).astimezone()}
        monkeypatch.setattr(calendar_service, "get_upcoming_events", lambda **k: [])
        monkeypatch.setattr(calendar_service, "get_due_reminders", lambda events, hours, sent: [reminder])

        await cog.run_check()

        message = mock_discord_io["dm"].call_args[0][0]
        assert "(starts Sun Sep 20, all day)" in message

    async def test_google_api_runs_off_the_event_loop_thread(self, cog, monkeypatch, mock_discord_io):
        import threading

        seen = {}

        def fake_events(**k):
            seen["thread"] = threading.current_thread()
            return []

        monkeypatch.setattr(calendar_service, "get_upcoming_events", fake_events)
        await cog.run_check()
        assert seen["thread"] is not threading.main_thread()
