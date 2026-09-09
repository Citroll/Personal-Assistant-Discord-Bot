# Discord Personal Assistant Bot

A self-hosted Discord bot that keeps you on top of two things:

- **📅 Google Calendar** — DMs and posts a reminder as your events/deadlines approach (e.g. 24h and 1h out).
- **🎮 Steam sales** — watches a list of games you choose and pings the channel (with `@everyone`) the moment one goes on sale.

Runs anywhere Python does — a Raspberry Pi, a spare PC, or a cheap VPS.

---

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Setup](#setup)
  - [1. Create the Discord bot](#1-create-the-discord-bot)
  - [2. Set up Google Calendar access](#2-set-up-google-calendar-access)
  - [3. Configure environment variables](#3-configure-environment-variables)
  - [4. Install and run](#4-install-and-run)
- [Slash commands](#slash-commands)
- [Running it 24/7](#running-it-247)
- [Project layout](#project-layout)
- [Configuration reference](#configuration-reference)
- [Troubleshooting](#troubleshooting)

---

## Features

- Calendar reminders at configurable thresholds (default: 24h and 1h before an event starts), each firing only once
- Steam sale detection — alerts only when a tracked game *newly* goes on sale, not on every check
- Personal ownership: games added via `/addgame` or `/wishlist import` are tagged to whoever added them, and that person gets a DM + channel ping when their specific game goes on sale. Games with no known owner fall back to an `@everyone` channel alert
- Import an entire public Steam wishlist in one command
- On-demand bot health check via `/status`
- Notifications go to both DMs and a channel where relevant
- Persists state to a local JSON file, so restarts don't cause duplicate reminders
- No database, no paid APIs — Google Calendar and Steam's storefront/wishlist endpoints are both free

## Requirements

- Python 3.10+
- A Discord account and server you can add a bot to
- A Google account (for Calendar access)
- Optionally, a free [Steam Web API key](https://steamcommunity.com/dev/apikey) if you want `/wishlist import` to work with custom profile URLs (steamcommunity.com/id/yourname) instead of numeric ones

## Setup

### 1. Create the Discord bot

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) → **New Application**.
2. Go to **Bot** → **Add Bot**. You don't need to enable any Privileged Gateway Intents — this bot doesn't read message content.
3. Click **Reset Token** to get your bot token. Save it — you'll need it for `.env`.
4. Go to **OAuth2 → URL Generator**:
   - Under **Scopes**, check `bot` and `applications.commands` (the second is required for slash commands to register).
   - Under **Bot Permissions**, check `Send Messages`, `View Channel`, and `Mention Everyone`.
   - Copy the generated URL, open it, and invite the bot to your server.
5. Enable **Developer Mode** in Discord (User Settings → Advanced), then:
   - Right-click your own name → **Copy User ID** → this is `DISCORD_OWNER_ID`
   - Right-click the channel for alerts → **Copy Channel ID** → this is `DISCORD_CHANNEL_ID`
   - Right-click your server icon → **Copy Server ID** → this is `DISCORD_GUILD_ID` (optional, see below)

### 2. Set up Google Calendar access

1. Go to [Google Cloud Console](https://console.cloud.google.com/) and create (or select) a project.
2. **APIs & Services → Library** → search "Google Calendar API" → **Enable**.
3. **APIs & Services → Credentials → Create Credentials → OAuth client ID**.
   - If prompted, set up the consent screen first: choose **External**, fill in the required fields, and add yourself as a **Test user** — this keeps the app private to you with no Google review needed.
   - Application type: **Desktop app**.
4. Download the resulting JSON and save it as `credentials.json` in the project folder.
5. On first run, the bot opens a browser window asking you to authorize read-only calendar access. This creates `token.json`, reused automatically after that.

### 3. Configure environment variables

```bash
cp .env.example .env
```

Fill in `.env` with the values from steps 1–2. See the [configuration reference](#configuration-reference) below for what each one does.

### 4. Install and run

```bash
python3 -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt

python bot.py
```

You should see `Logged in as YourBotName#1234` in the terminal. On first run it'll also prompt you to authorize Google Calendar in a browser.

## Slash commands

Available to anyone in the server:

| Command | Argument | What it does |
|---|---|---|
| `/addgame` | `link_or_id` | Adds a game by Steam store URL or App ID, tagged to you |
| `/removegame` | `link_or_id` | Removes a game by the same input |
| `/listgames` | — | Lists everything tracked, and who added each one |
| `/wishlist import` | `profile` | Imports every game from a public Steam wishlist, tagged to you |
| `/status` | — | Shows uptime, last check time, and calendar/Steam connection health |

**How ownership works:** any game added via `/addgame` or `/wishlist import` is tagged to whoever ran the command. When that game goes on sale, only that person gets DMed and @-mentioned in the channel — not the whole server. Games with no known owner (e.g. hand-edited into `games.json`) fall back to a general `@everyone` channel alert.

**Wishlist import:** point it at your Steam profile — `steamcommunity.com/profiles/<numbers>` works out of the box; a custom URL like `steamcommunity.com/id/yourname` needs `STEAM_API_KEY` set in `.env` (free, see [Requirements](#requirements)). Your wishlist must be set to **Public** in your Steam privacy settings for this to work.

If commands don't appear when you type `/` in Discord, set `DISCORD_GUILD_ID` in `.env` and restart — this syncs commands instantly to your server instead of waiting up to an hour for the global sync.

## Running it 24/7

The bot only checks for updates while it's running, so it needs to stay up. Options:

- **Raspberry Pi / Linux box (recommended)** — use the included `discord-bot.service` with systemd:
  ```bash
  sudo cp discord-bot.service /etc/systemd/system/
  sudo systemctl daemon-reload
  sudo systemctl enable --now discord-bot

  sudo systemctl status discord-bot   # check it's running
  journalctl -u discord-bot -f        # view logs
  ```
  Edit the `WorkingDirectory`, `ExecStart`, and `User` fields in the service file to match your setup first.

- **Windows PC** — disable sleep (Settings → Power & battery), then use Task Scheduler with a trigger of "At log on" running `venv\Scripts\pythonw.exe bot.py`.

- **Cloud hosting** — Railway, Render, or a small VPS work too if you'd rather not rely on hardware at home staying on.

## Running tests

The project has a pytest suite covering the watchlist logic, calendar reminder
math, Steam wishlist import, storage, and the slash commands themselves — all
with Discord/Google/Steam network calls mocked out, so tests never touch your
real `state.json`, `games.json`, or any live API.

```bash
pip install -r requirements-dev.txt
pytest
```

## Project layout

```
bot.py               # Entry point: Discord client, scheduler, slash commands
calendar_service.py  # Google Calendar OAuth + event/reminder logic
steam_service.py     # Steam price lookups + watchlist management
storage.py           # Tiny JSON key-value store for persisted state
tests/                # Pytest suite (see "Running tests" above)
games.json            # Steam watchlist (editable directly or via /addgame)
state.json            # Auto-generated: tracks sent reminders & last known prices
credentials.json      # Your Google OAuth client secret (you provide this)
token.json             # Auto-generated after first Google login
.env                   # Your local config (never commit this)
discord-bot.service    # systemd unit for running on Linux/Raspberry Pi
```

## Configuration reference

All settings live in `.env` (copy from `.env.example`):

| Variable | Required | Description |
|---|---|---|
| `DISCORD_BOT_TOKEN` | Yes | Your bot's token from the Developer Portal |
| `DISCORD_OWNER_ID` | Yes | Your Discord user ID — DMs go here |
| `DISCORD_CHANNEL_ID` | Yes | Channel ID for posted alerts |
| `DISCORD_GUILD_ID` | No | Your server ID, for instant slash-command sync |
| `STEAM_API_KEY` | No | Enables `/wishlist import` for custom (non-numeric) profile URLs |
| `CHECK_INTERVAL_MINUTES` | No (default `60`) | How often to check calendar + Steam |
| `CALENDAR_REMINDER_HOURS` | No (default `24,1`) | Comma-separated hours-before-event to remind at |

## Troubleshooting

- **"Access blocked: has not completed the Google verification process"** — you weren't added as a test user on the OAuth consent screen, or the app's Publishing status is stuck in a state that requires it. Go to **APIs & Services → OAuth consent screen**, confirm Publishing status is **Testing**, and add your Google account under **Test users**.
- **Slash commands don't show up** — set `DISCORD_GUILD_ID` in `.env` and restart for instant sync, or wait up to an hour for global sync.
- **`@everyone` isn't pinging** — check the bot's role has the **Mention @everyone, @here, and All Roles** permission (Server Settings → Roles), and that there's no channel-specific override denying it.
- **Bot appears offline in Discord** — confirm the process is actually running and check the terminal/logs for errors; a bad token is the most common cause.
- **Duplicate reminders on first run** — expected if events already fall within your reminder window when you first start the bot, since nothing's marked as sent yet. Only fires once per event/threshold after that.
