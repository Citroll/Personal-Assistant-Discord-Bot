"""Google Calendar reminders: DMs the owner and posts as events approach."""
import asyncio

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

        for reminder in due:
            if reminder.get("all_day"):
                when = reminder["start"].strftime("%a %b %d") + ", all day"
            else:
                when = reminder["start"].strftime("%a %b %d, %I:%M %p %Z").strip()
            if reminder["threshold"] >= 24:
                window = f"{reminder['threshold'] // 24}d"
            else:
                window = f"{reminder['threshold']}h"
            await self.bot.notifier.send(
                f"📅 **Reminder:** \"{reminder['summary']}\" is coming up in ~{window} "
                f"(starts {when})"
            )
            already_sent.add(reminder["key"])

        await asyncio.to_thread(store.set, "calendar_sent", list(already_sent))
