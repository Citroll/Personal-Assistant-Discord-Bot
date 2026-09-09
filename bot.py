"""
Personal Discord notification bot.

Checks on an interval:
  1. Your Google Calendar for events approaching their reminder window
     (e.g. 24 hours and 1 hour before), and DMs/posts a heads-up.
  2. A Steam watchlist (games.json) for games that just went on sale.
     Games added by a specific person (via /addgame or /wishlist import)
     personally ping that person; games with no known owner post an
     @everyone alert to the channel instead.

Slash commands:
  /addgame link_or_id     - track a game by store URL or App ID
  /removegame link_or_id  - stop tracking a game
  /listgames              - show what's currently tracked, and who added what
  /wishlist import profile - import your public Steam wishlist, tagged to you
  /status                 - bot health: uptime, last check times, errors

Setup instructions are in README.md.
"""
import datetime
import os

import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv

import calendar_service
import steam_service
from storage import JSONStore

load_dotenv()

BOT_TOKEN = os.environ["DISCORD_BOT_TOKEN"]
OWNER_ID = int(os.environ["DISCORD_OWNER_ID"])
CHANNEL_ID = int(os.environ["DISCORD_CHANNEL_ID"])
CHECK_INTERVAL_MINUTES = int(os.environ.get("CHECK_INTERVAL_MINUTES", "60"))
REMINDER_HOURS = [int(h) for h in os.environ.get("CALENDAR_REMINDER_HOURS", "24,1").split(",")]
# Optional: set this to your server's ID for instant slash-command sync while testing.
# Without it, commands still work but can take up to ~1 hour to appear the first time.
GUILD_ID = os.environ.get("DISCORD_GUILD_ID")

STATE_FILE_PATH = os.environ.get("BOT_STATE_FILE", os.path.join(os.path.dirname(__file__), "state.json"))
STORE = JSONStore(STATE_FILE_PATH)
BOT_START_TIME = datetime.datetime.now(datetime.timezone.utc)

# In-memory status tracking for /status — not persisted, resets on restart,
# which is fine since it's meant to reflect the bot's *current* running state.
LAST_CHECK = {
    "time": None,
    "calendar_error": None,
    "steam_error": None,
}

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


async def send_notification(
    message: str,
    ping_everyone: bool = False,
    dm: bool = True,
    dm_user_id: int | None = None,
):
    """Sends a channel message and, depending on the flags, a DM.
    - dm_user_id set: DMs that specific person AND @-mentions them in the channel
      message (used for games with a known added_by).
    - dm=True (default) with no dm_user_id: DMs the bot owner (used for calendar
      reminders).
    - ping_everyone: pings @everyone in the channel message instead (used for
      games with no known owner).
    """
    if dm_user_id is not None:
        try:
            user = await bot.fetch_user(dm_user_id)
            await user.send(message)
        except discord.HTTPException as e:
            print(f"Failed to DM user {dm_user_id}: {e}")
    elif dm:
        try:
            user = await bot.fetch_user(OWNER_ID)
            await user.send(message)
        except discord.HTTPException as e:
            print(f"Failed to DM owner: {e}")

    channel = bot.get_channel(CHANNEL_ID)
    if channel:
        try:
            if dm_user_id is not None:
                channel_message = f"<@{dm_user_id}> {message}"
                mentions = discord.AllowedMentions(users=True, everyone=False)
            elif ping_everyone:
                channel_message = f"@everyone {message}"
                mentions = discord.AllowedMentions(everyone=True)
            else:
                channel_message = message
                mentions = discord.AllowedMentions.none()
            await channel.send(channel_message, allowed_mentions=mentions)
        except discord.HTTPException as e:
            print(f"Failed to post to channel: {e}")
    else:
        print(f"Could not find channel with ID {CHANNEL_ID}")


async def check_calendar():
    try:
        events = calendar_service.get_upcoming_events(days_ahead=14)
    except FileNotFoundError as e:
        print(f"Calendar not configured yet: {e}")
        LAST_CHECK["calendar_error"] = str(e)
        return
    except Exception as e:
        print(f"Error fetching calendar events: {e}")
        LAST_CHECK["calendar_error"] = str(e)
        return

    LAST_CHECK["calendar_error"] = None
    already_sent = set(STORE.get("calendar_sent", []))
    due = calendar_service.get_due_reminders(events, REMINDER_HOURS, already_sent)

    for reminder in due:
        when = reminder["start"].strftime("%a %b %d, %I:%M %p %Z").strip()
        if reminder["threshold"] >= 24:
            window = f"{reminder['threshold'] // 24}d"
        else:
            window = f"{reminder['threshold']}h"
        await send_notification(
            f"📅 **Reminder:** \"{reminder['summary']}\" is coming up in ~{window} "
            f"(starts {when})"
        )
        already_sent.add(reminder["key"])

    STORE.set("calendar_sent", list(already_sent))


async def check_steam():
    try:
        newly_on_sale = steam_service.check_for_new_sales(STORE)
    except Exception as e:
        print(f"Error checking Steam prices: {e}")
        LAST_CHECK["steam_error"] = str(e)
        return

    LAST_CHECK["steam_error"] = None

    for game in newly_on_sale:
        message = (
            f"🎮 **Sale alert:** {game['name']} is now "
            f"{game['discount_percent']}% off — "
            f"${game['final_price']:.2f} (was ${game['initial_price']:.2f})"
        )
        added_by = game.get("added_by")
        if added_by:
            await send_notification(message, dm_user_id=int(added_by))
        else:
            await send_notification(message, ping_everyone=True, dm=False)


@tasks.loop(minutes=CHECK_INTERVAL_MINUTES)
async def scheduled_check():
    await check_calendar()
    await check_steam()
    LAST_CHECK["time"] = datetime.datetime.now(datetime.timezone.utc)


@scheduled_check.before_loop
async def before_scheduled_check():
    await bot.wait_until_ready()


# ---------------------------------------------------------------------------
# Slash commands for managing the Steam watchlist
# ---------------------------------------------------------------------------

@bot.tree.command(name="addgame", description="Track a Steam game's price by store link or App ID")
@app_commands.describe(link_or_id="Steam store URL (e.g. store.steampowered.com/app/1091500/...) or a raw App ID")
async def addgame(interaction: discord.Interaction, link_or_id: str):
    appid = steam_service.extract_appid(link_or_id)
    if appid is None:
        await interaction.response.send_message(
            "Couldn't find an App ID in that. Paste the full store page link, or just the numeric ID.",
            ephemeral=True,
        )
        return

    await interaction.response.defer()
    info = steam_service.get_price_info(appid)
    name = info["name"] if info else f"App {appid}"
    added = steam_service.add_game(appid, name, added_by=interaction.user.id)

    if added:
        await interaction.followup.send(
            f"✅ Added **{name}** (App ID `{appid}`) to the watchlist. "
            f"{interaction.user.mention} will be pinged personally when it goes on sale."
        )
    else:
        await interaction.followup.send(f"**{name}** is already on the watchlist.")


@bot.tree.command(name="removegame", description="Stop tracking a Steam game")
@app_commands.describe(link_or_id="Steam store URL or App ID")
async def removegame(interaction: discord.Interaction, link_or_id: str):
    appid = steam_service.extract_appid(link_or_id)
    if appid is None:
        await interaction.response.send_message(
            "Couldn't find an App ID in that.", ephemeral=True
        )
        return

    removed_name = steam_service.remove_game(appid)
    if removed_name:
        await interaction.response.send_message(f"🗑️ Removed **{removed_name}** from the watchlist.")
    else:
        await interaction.response.send_message("That game wasn't on the watchlist.", ephemeral=True)


@bot.tree.command(name="listgames", description="Show the current Steam watchlist")
async def listgames(interaction: discord.Interaction):
    games = steam_service.load_watchlist()
    if not games:
        await interaction.response.send_message("Watchlist is empty.", ephemeral=True)
        return

    lines = []
    for g in games:
        added_by = g.get("added_by")
        owner_tag = f" — <@{added_by}>" if added_by else ""
        lines.append(f"• {g['name']} (`{g['appid']}`){owner_tag}")

    await interaction.response.send_message(
        "**Steam watchlist:**\n" + "\n".join(lines),
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


wishlist_group = app_commands.Group(name="wishlist", description="Manage Steam wishlist imports")


@wishlist_group.command(name="import", description="Import your public Steam wishlist into the watchlist")
@app_commands.describe(
    profile="Your Steam profile URL (steamcommunity.com/profiles/<id> or /id/<vanity>) or raw SteamID64"
)
async def wishlist_import(interaction: discord.Interaction, profile: str):
    await interaction.response.defer()
    added, skipped, error = steam_service.import_wishlist(profile, added_by=interaction.user.id)

    if error:
        await interaction.followup.send(f"⚠️ {error}")
        return

    lines = [f"✅ Imported **{len(added)}** game(s) from {interaction.user.mention}'s wishlist."]
    if skipped:
        lines.append(f"({len(skipped)} were already on the watchlist and left untouched.)")
    lines.append(f"{interaction.user.mention} will be personally pinged when any of these go on sale.")

    await interaction.followup.send(
        "\n".join(lines),
        allowed_mentions=discord.AllowedMentions.none(),
    )


bot.tree.add_command(wishlist_group)


@bot.tree.command(name="status", description="Show the bot's health and last check times")
async def status(interaction: discord.Interaction):
    now = datetime.datetime.now(datetime.timezone.utc)
    uptime = now - BOT_START_TIME
    hours, remainder = divmod(int(uptime.total_seconds()), 3600)
    minutes = remainder // 60
    uptime_str = f"{hours}h {minutes}m"

    if LAST_CHECK["time"]:
        minutes_ago = int((now - LAST_CHECK["time"]).total_seconds() // 60)
        last_check_str = f"{minutes_ago} minute(s) ago"
    else:
        last_check_str = "No check has run yet"

    calendar_status = "✅ OK" if LAST_CHECK["calendar_error"] is None else f"⚠️ {LAST_CHECK['calendar_error']}"
    steam_status = "✅ OK" if LAST_CHECK["steam_error"] is None else f"⚠️ {LAST_CHECK['steam_error']}"
    games_tracked = len(steam_service.load_watchlist())

    lines = [
        "**Bot status**",
        f"Uptime: {uptime_str}",
        f"Latency: {round(bot.latency * 1000)}ms",
        f"Last check: {last_check_str} (every {CHECK_INTERVAL_MINUTES} min)",
        f"Calendar: {calendar_status}",
        f"Steam: {steam_status}",
        f"Games tracked: {games_tracked}",
    ]
    await interaction.response.send_message("\n".join(lines), ephemeral=True)


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    print(f"Slash command error: {error}")
    if interaction.response.is_done():
        await interaction.followup.send("Something went wrong running that command.", ephemeral=True)
    else:
        await interaction.response.send_message("Something went wrong running that command.", ephemeral=True)


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user}")

    try:
        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            bot.tree.copy_global_to(guild=guild)
            synced = await bot.tree.sync(guild=guild)
        else:
            synced = await bot.tree.sync()
        print(f"Synced {len(synced)} slash command(s)")
    except Exception as e:
        print(f"Failed to sync slash commands: {e}")

    if not scheduled_check.is_running():
        scheduled_check.start()


if __name__ == "__main__":  # pragma: no cover
    bot.run(BOT_TOKEN)
