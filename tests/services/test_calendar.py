"""
Tests for assistant_bot/services/calendar.py. get_upcoming_events talks to the real Google
API so it isn't unit tested here beyond its auth error path - the reminder
math in get_due_reminders is the part with real logic to verify.
"""
import datetime
from unittest.mock import MagicMock

import pytest

from assistant_bot.services import calendar as calendar_service


def make_event(event_id: str, hours_from_now: float, summary: str = "Test event") -> dict:
    start = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours_from_now)
    return {"id": event_id, "summary": summary, "start": start, "all_day": False}


class TestFormatTimeUntil:
    @pytest.mark.parametrize("delta, expected", [
        ({"days": 1, "hours": 1, "minutes": 23}, "1d 1hr 23mins"),
        ({"minutes": 22}, "22mins"),
        ({"hours": 2, "minutes": 1}, "2hrs 1min"),
        ({"days": 2}, "2d"),
        ({"days": 1, "minutes": 5}, "1d 5mins"),
        ({"minutes": 59, "seconds": 45}, "1hr"),
        ({"seconds": 10}, "less than 1min"),
    ])
    def test_formats_to_the_nearest_minute(self, delta, expected):
        assert calendar_service.format_time_until(datetime.timedelta(**delta)) == expected


class TestGetDueReminders:
    def test_event_within_24h_window_fires_24h_reminder_only(self):
        events = [make_event("evt1", hours_from_now=2)]
        due = calendar_service.get_due_reminders(events, reminder_hours=[24, 1], already_sent=set())

        thresholds_fired = {r["threshold"] for r in due}
        assert thresholds_fired == {24}  # 2 hours away is within 24h but not within 1h

    def test_event_within_1h_window_fires_both_reminders(self):
        events = [make_event("evt1", hours_from_now=0.5)]
        due = calendar_service.get_due_reminders(events, reminder_hours=[24, 1], already_sent=set())

        thresholds_fired = {r["threshold"] for r in due}
        assert thresholds_fired == {24, 1}

    def test_event_far_in_future_fires_nothing(self):
        events = [make_event("evt1", hours_from_now=72)]
        due = calendar_service.get_due_reminders(events, reminder_hours=[24, 1], already_sent=set())
        assert due == []

    def test_past_event_fires_nothing(self):
        events = [make_event("evt1", hours_from_now=-5)]
        due = calendar_service.get_due_reminders(events, reminder_hours=[24, 1], already_sent=set())
        assert due == []

    def test_already_sent_reminder_is_not_repeated(self):
        events = [make_event("evt1", hours_from_now=0.5)]
        already_sent = {"evt1:24"}
        due = calendar_service.get_due_reminders(events, reminder_hours=[24, 1], already_sent=already_sent)

        thresholds_fired = {r["threshold"] for r in due}
        assert thresholds_fired == {1}  # 24h already sent, 1h still due

    def test_each_event_tracked_independently(self):
        events = [
            make_event("evt1", hours_from_now=0.5),
            make_event("evt2", hours_from_now=20),
        ]
        due = calendar_service.get_due_reminders(events, reminder_hours=[24, 1], already_sent=set())

        evt1_thresholds = {r["threshold"] for r in due if r["id"] == "evt1"}
        evt2_thresholds = {r["threshold"] for r in due if r["id"] == "evt2"}
        assert evt1_thresholds == {24, 1}
        assert evt2_thresholds == {24}

    def test_due_reminder_key_format(self):
        events = [make_event("evt1", hours_from_now=0.5)]
        due = calendar_service.get_due_reminders(events, reminder_hours=[1], already_sent=set())
        assert due[0]["key"] == "evt1:1"

    def test_zero_threshold_fires_once_event_has_started(self):
        events = [make_event("evt1", hours_from_now=-0.01)]  # started ~36 sec ago
        due = calendar_service.get_due_reminders(events, reminder_hours=[0], already_sent=set())
        assert len(due) == 1

    def test_zero_threshold_does_not_fire_before_event_starts(self):
        events = [make_event("evt1", hours_from_now=0.5)]
        due = calendar_service.get_due_reminders(events, reminder_hours=[0], already_sent=set())
        assert due == []

    def test_handles_naive_datetime_start_times(self):
        # All-day events parsed without a timezone attached should still work.
        # Must build this as a naive UTC time (not local time) since that's
        # what the code assumes for naive datetimes.
        naive_start = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(hours=0.5)
        events = [{"id": "evt1", "summary": "All-day event", "start": naive_start, "all_day": True}]
        due = calendar_service.get_due_reminders(events, reminder_hours=[1], already_sent=set())
        assert len(due) == 1


class TestGetCredentialsErrorHandling:
    def test_missing_credentials_file_raises_clear_error(self, monkeypatch, tmp_path):
        monkeypatch.setattr(calendar_service, "TOKEN_FILE", str(tmp_path / "nonexistent_token.json"))
        monkeypatch.setattr(calendar_service, "CREDENTIALS_FILE", str(tmp_path / "nonexistent_credentials.json"))

        with pytest.raises(FileNotFoundError):
            calendar_service._get_credentials()

    def test_valid_cached_token_is_reused_without_refresh_or_flow(self, monkeypatch, tmp_path):
        token_file = tmp_path / "token.json"
        token_file.write_text("{}")  # content doesn't matter, from_authorized_user_file is mocked
        monkeypatch.setattr(calendar_service, "TOKEN_FILE", str(token_file))

        fake_creds = MagicMock(valid=True)
        monkeypatch.setattr(
            calendar_service.Credentials, "from_authorized_user_file", lambda *a, **k: fake_creds
        )

        result = calendar_service._get_credentials()
        assert result is fake_creds
        fake_creds.refresh.assert_not_called()

    def test_expired_token_with_refresh_token_is_refreshed(self, monkeypatch, tmp_path):
        token_file = tmp_path / "token.json"
        token_file.write_text("{}")
        monkeypatch.setattr(calendar_service, "TOKEN_FILE", str(token_file))

        fake_creds = MagicMock(valid=False, expired=True, refresh_token="a-refresh-token")
        fake_creds.to_json.return_value = '{"refreshed": true}'
        monkeypatch.setattr(
            calendar_service.Credentials, "from_authorized_user_file", lambda *a, **k: fake_creds
        )
        monkeypatch.setattr(calendar_service, "Request", MagicMock())

        result = calendar_service._get_credentials()

        fake_creds.refresh.assert_called_once()
        assert result is fake_creds
        assert token_file.read_text() == '{"refreshed": true}'

    def test_no_valid_token_runs_new_oauth_flow(self, monkeypatch, tmp_path):
        # No token.json at all, but credentials.json is present.
        monkeypatch.setattr(calendar_service, "TOKEN_FILE", str(tmp_path / "token.json"))
        creds_file = tmp_path / "credentials.json"
        creds_file.write_text("{}")
        monkeypatch.setattr(calendar_service, "CREDENTIALS_FILE", str(creds_file))

        fake_creds = MagicMock()
        fake_creds.to_json.return_value = '{"new": true}'
        fake_flow = MagicMock()
        fake_flow.run_local_server.return_value = fake_creds
        monkeypatch.setattr(
            calendar_service.InstalledAppFlow,
            "from_client_secrets_file",
            lambda *a, **k: fake_flow,
        )

        result = calendar_service._get_credentials()

        fake_flow.run_local_server.assert_called_once_with(port=0)
        assert result is fake_creds
        assert (tmp_path / "token.json").read_text() == '{"new": true}'


class TestGetUpcomingEvents:
    def test_parses_timed_and_all_day_events(self, monkeypatch):
        monkeypatch.setattr(calendar_service, "_get_credentials", lambda: MagicMock())

        fake_execute_result = {
            "timeZone": "America/Vancouver",
            "items": [
                {
                    "id": "evt1",
                    "summary": "Timed meeting",
                    "start": {"dateTime": "2026-09-15T14:00:00-07:00"},
                },
                {
                    "id": "evt2",
                    # no "summary" key at all - should default to "(no title)"
                    "start": {"date": "2026-09-20"},
                },
            ]
        }
        fake_service = MagicMock()
        fake_service.events.return_value.list.return_value.execute.return_value = fake_execute_result
        monkeypatch.setattr(calendar_service, "build", lambda *a, **k: fake_service)

        events = calendar_service.get_upcoming_events(days_ahead=14)

        assert len(events) == 2
        assert events[0]["id"] == "evt1"
        assert events[0]["summary"] == "Timed meeting"
        assert events[0]["all_day"] is False

        assert events[1]["id"] == "evt2"
        assert events[1]["summary"] == "(no title)"
        assert events[1]["all_day"] is True
        # All-day events start at midnight in the calendar's timezone, not UTC.
        assert events[1]["start"] == datetime.datetime(
            2026, 9, 20, tzinfo=datetime.timezone(datetime.timedelta(hours=-7))
        )

    @pytest.mark.parametrize("tz_name", [None, "Not/A_Zone"])
    def test_all_day_event_falls_back_to_system_timezone(self, monkeypatch, tz_name):
        monkeypatch.setattr(calendar_service, "_get_credentials", lambda: MagicMock())
        result = {"items": [{"id": "evt", "start": {"date": "2026-09-20"}}]}
        if tz_name:
            result["timeZone"] = tz_name
        fake_service = MagicMock()
        fake_service.events.return_value.list.return_value.execute.return_value = result
        monkeypatch.setattr(calendar_service, "build", lambda *a, **k: fake_service)

        start = calendar_service.get_upcoming_events()[0]["start"]

        local_midnight = datetime.datetime(2026, 9, 20).astimezone()
        assert start == local_midnight

    def test_no_events_returns_empty_list(self, monkeypatch):
        monkeypatch.setattr(calendar_service, "_get_credentials", lambda: MagicMock())
        fake_service = MagicMock()
        fake_service.events.return_value.list.return_value.execute.return_value = {}
        monkeypatch.setattr(calendar_service, "build", lambda *a, **k: fake_service)

        assert calendar_service.get_upcoming_events() == []

    def test_time_bounds_sent_to_api_are_valid_rfc3339(self, monkeypatch):
        # Regression check: a timezone-aware isoformat() already ends in
        # "+00:00" - appending "Z" on top of that produces an invalid
        # timestamp like "...+00:00Z", which the Calendar API would reject.
        monkeypatch.setattr(calendar_service, "_get_credentials", lambda: MagicMock())
        fake_service = MagicMock()
        fake_service.events.return_value.list.return_value.execute.return_value = {}
        monkeypatch.setattr(calendar_service, "build", lambda *a, **k: fake_service)

        calendar_service.get_upcoming_events(days_ahead=7)

        _, kwargs = fake_service.events.return_value.list.call_args
        # Should parse cleanly as a real timestamp with no stray trailing "Z".
        datetime.datetime.fromisoformat(kwargs["timeMin"])
        datetime.datetime.fromisoformat(kwargs["timeMax"])
        assert not kwargs["timeMin"].endswith("00Z")
