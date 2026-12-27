"""
Google Calendar integration.

First-time setup:
  1. In Google Cloud Console, create a project, enable the "Google Calendar API",
     and create OAuth 2.0 credentials of type "Desktop app".
  2. Download the credentials JSON and save it as `data/credentials.json`.
  3. Start the bot - a browser window will open asking you to log in and grant
     read-only calendar access. This creates `data/token.json`, which is reused
     automatically after that.

The bot only ever reads your calendar (calendar.readonly scope) - it can't
create, edit, or delete anything.
"""
import datetime
import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from assistant_bot.config import DATA_DIR

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
CREDENTIALS_FILE = str(DATA_DIR / "credentials.json")
TOKEN_FILE = str(DATA_DIR / "token.json")


def _get_credentials() -> Credentials:
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CREDENTIALS_FILE):
                raise FileNotFoundError(
                    "credentials.json not found. Download OAuth credentials from "
                    f"Google Cloud Console and save them as {CREDENTIALS_FILE}."
                )
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w") as f:
            f.write(creds.to_json())

    return creds


def _calendar_timezone(tz_name: str | None) -> ZoneInfo | None:
    """The calendar's timezone (events.list reports it as an IANA name like
    "America/Vancouver"), or None if it's missing or unknown.
    """
    if tz_name:
        try:
            return ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            print(f"Unknown calendar timezone {tz_name!r}; using the system timezone instead.")
    return None


def get_upcoming_events(days_ahead: int = 14) -> list[dict]:
    """Return events starting between now and `days_ahead` days from now,
    sorted by start time. Each dict has: id, summary, start (datetime), all_day (bool).
    """
    creds = _get_credentials()
    service = build("calendar", "v3", credentials=creds)

    now = datetime.datetime.now(datetime.timezone.utc)
    time_min = now.isoformat()
    time_max = (now + datetime.timedelta(days=days_ahead)).isoformat()

    events_result = (
        service.events()
        .list(
            calendarId="primary",
            timeMin=time_min,
            timeMax=time_max,
            singleEvents=True,
            orderBy="startTime",
            maxResults=100,
        )
        .execute()
    )

    calendar_tz = _calendar_timezone(events_result.get("timeZone"))

    events = []
    for item in events_result.get("items", []):
        start_raw = item["start"].get("dateTime", item["start"].get("date"))
        all_day = "dateTime" not in item["start"]
        if all_day:
            # All-day events are bare dates ("2026-09-20"); they begin at
            # midnight in the calendar's own timezone, not midnight UTC.
            midnight = datetime.datetime.fromisoformat(start_raw)
            if calendar_tz:
                start_dt = midnight.replace(tzinfo=calendar_tz)
            else:
                # Fall back to this machine's timezone, applying its DST
                # rules for that date (not today's offset).
                start_dt = midnight.astimezone()
        else:
            start_dt = datetime.datetime.fromisoformat(start_raw)

        events.append(
            {
                "id": item["id"],
                "summary": item.get("summary", "(no title)"),
                "start": start_dt,
                "all_day": all_day,
            }
        )

    return events


def format_time_until(delta: datetime.timedelta) -> str:
    """Formats a positive duration to the nearest minute, skipping zero parts:
    "1d 1hr 23mins", "2hrs", "22mins".
    """
    minutes = round(delta.total_seconds() / 60)
    if minutes < 1:
        return "less than 1min"
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}hr" + ("s" if hours > 1 else ""))
    if minutes:
        parts.append(f"{minutes}min" + ("s" if minutes > 1 else ""))
    return " ".join(parts)


def get_due_reminders(events: list[dict], reminder_hours: list[int], already_sent: set) -> list[dict]:
    """Given upcoming events, figure out which (event, threshold) reminders are due now
    but haven't been sent yet. `already_sent` holds keys already notified, in the form
    "<event_id>:<threshold_hours>".
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    due = []

    for event in events:
        start = event["start"]
        if start.tzinfo is None:
            start = start.replace(tzinfo=datetime.timezone.utc)
        hours_until = (start - now).total_seconds() / 3600

        for threshold in sorted(reminder_hours, reverse=True):
            key = f"{event['id']}:{threshold}"
            if key in already_sent:
                continue
            if threshold == 0:
                # "0 hours before" means "the event has started" - fire once
                # hours_until crosses to zero or below, not only at the
                # infinitesimal instant hours_until == 0 (which periodic
                # polling would essentially never land on).
                due_now = hours_until <= 0
            else:
                # Fire once the event has come within the threshold window
                # (and hasn't already happened).
                due_now = 0 <= hours_until <= threshold
            if due_now:
                due.append({**event, "threshold": threshold, "key": key})

    return due
