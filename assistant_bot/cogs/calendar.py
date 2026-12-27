"""Google Calendar reminders: DMs the owner and posts as events approach."""
import asyncio
import datetime

from assistant_bot.cogs.base import FeatureCog
from assistant_bot.services import calendar as calendar_service


class CalendarCog(FeatureCog):
    feature_name = "Calendar"

    async def run_check(self) -> None:
        # The Google client is blocking; run it off the event loop so Discord stays responsive.
        events = await asyncio.to_thread(calendar_service.get_upcoming_events, days_ahead=14)

        store = self.bot.store
        already_sent = set(await asyncio.to_thread(store.get, "calendar_sent", []))
        due = calendar_service.get_due_reminders(events, self.bot.settings.reminder_hours, already_sent)

        notified = set()
        for reminder in due:
            already_sent.add(reminder["key"])
            # An event first seen late can be due at several thresholds at
            # once; one message with the exact time left covers them all.
            if reminder["id"] in notified:
                continue
            notified.add(reminder["id"])

            if reminder.get("all_day"):
                when = reminder["start"].strftime("%a %b %d") + ", all day"
            else:
                when = reminder["start"].strftime("%a %b %d, %I:%M %p %Z").strip()
            time_left = reminder["start"] - datetime.datetime.now(datetime.timezone.utc)
            if time_left > datetime.timedelta(0):
                status = f"is coming up in {calendar_service.format_time_until(time_left)}"
            else:
                status = "has started"
            await self.bot.notifier.send(
                f"📅 **Reminder:** \"{reminder['summary']}\" {status} "
                f"(starts {when})"
            )

        await asyncio.to_thread(store.set, "calendar_sent", list(already_sent))
