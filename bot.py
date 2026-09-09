"""
Personal Discord notification bot.

Checks on an interval:
  1. Your Google Calendar for events approaching their reminder window
     (e.g. 24 hours and 1 hour before), and DMs/posts a heads-up.
  2. A Steam watchlist (games.json) for games that just went on sale,
     and posts the discount + price to the channel (pinging @everyone).

Slash commands let you manage the Steam watchlist without hand-editing JSON:
  /addgame link_or_id   - track a game by store URL or App ID
  /removegame link_or_id - stop tracking a game
  /listgames            - show what's currently tracked

Setup instructions are in README.md.
"""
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

STORE = JSONStore(os.path.join(os.path.dirname(__file__), "state.json"))

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


async def send_notification(message: str, ping_everyone: bool = False, dm: bool = True):
    """Sends to the owner's DMs (unless dm=False) and the configured channel.
    ping_everyone only affects the channel message (DMs can't ping @everyone).
    """
    if dm:
        try:
            user = await bot.fetch_user(OWNER_ID)
            await user.send(message)
        except discord.HTTPException as e:
            print(f"Failed to DM owner: {e}")

    channel = bot.get_channel(CHANNEL_ID)
    if channel:
        try:
            channel_message = f"@everyone {message}" if ping_everyone else message
            await channel.send(
                channel_message,
                allowed_mentions=discord.AllowedMentions(everyone=ping_everyone),
            )
        except discord.HTTPException as e:
            print(f"Failed to post to channel: {e}")
    else:
        print(f"Could not find channel with ID {CHANNEL_ID}")


async def check_calendar():
    try:
        events = calendar_service.get_upcoming_events(days_ahead=14)
    except FileNotFoundError as e:
        print(f"Calendar not configured yet: {e}")
        return
    except Exception as e:
        print(f"Error fetching calendar events: {e}")
        return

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
        return

    for game in newly_on_sale:
        await send_notification(
            f"🎮 **Sale alert:** {game['name']} is now "
            f"{game['discount_percent']}% off — "
            f"${game['final_price']:.2f} (was ${game['initial_price']:.2f})",
            ping_everyone=True,
            dm=False,
        )


@tasks.loop(minutes=CHECK_INTERVAL_MINUTES)
async def scheduled_check():
    await check_calendar()
    await check_steam()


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
    added = steam_service.add_game(appid, name)

    if added:
        await interaction.followup.send(f"✅ Added **{name}** (App ID `{appid}`) to the watchlist.")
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
    lines = [f"• {g['name']} (`{g['appid']}`)" for g in games]
    await interaction.response.send_message("**Steam watchlist:**\n" + "\n".join(lines), ephemeral=True)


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


if __name__ == "__main__":
    bot.run(BOT_TOKEN)
