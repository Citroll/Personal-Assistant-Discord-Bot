# Discord Personal Assistant Bot

A self-hosted Discord bot that keeps you on top of two things:

- **📅 Google Calendar** — DMs and posts a reminder as your events/deadlines approach (e.g. 24h and 1h out).
- **🎮 Steam sales** — watches a list of games and pings whoever added a game (or `@everyone`) the moment it goes on sale.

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
- [Upgrading an existing install](#upgrading-an-existing-install)
- [Running tests](#running-tests)
- [Project layout](#project-layout)
- [Configuration reference](#configuration-reference)
- [Troubleshooting](#troubleshooting)

---

## Features

- Calendar reminders at configurable thresholds (default: 24h and 1h before an event starts), each firing only once and showing the exact time left (e.g. `1d 1hr 23mins`). All-day events are timed from midnight in your Google Calendar's own timezone
- Steam sale detection — alerts only when a tracked game *newly* goes on sale, not on every check
- Personal ownership: games added via `/addgame` or `/wishlist import` are tagged to whoever added them, and that person gets a DM + channel ping when their specific game goes on sale. Games with no known owner fall back to an `@everyone` channel alert
- Import an entire public Steam wishlist in one command
- Steam price lookups are spaced ~1.5s apart to stay within Steam's rate limits, and all network calls run in the background so the bot stays responsive during checks
- On-demand health check via `/status`; one feature failing (e.g. Google being down) doesn't stop the others
- Notifications go to both DMs and a channel where relevant
- Persists state to PostgreSQL (with Docker Compose) or local JSON files, so restarts don't cause duplicate reminders
- No paid APIs — Google Calendar and Steam's storefront/wishlist endpoints are both free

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
4. Download the resulting JSON and save it as `data/credentials.json`.
5. On first run, the bot opens a browser window asking you to authorize read-only calendar access. This creates `data/token.json`, reused automatically after that.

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

python -m assistant_bot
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
| `/status` | — | Shows uptime, last check time, and each feature's health |

**How ownership works:** any game added via `/addgame` or `/wishlist import` is tagged to whoever ran the command. When that game goes on sale, only that person gets DMed and @-mentioned in the channel — not the whole server. Games with no known owner (e.g. hand-edited into `data/games.json` when using JSON storage) fall back to a general `@everyone` channel alert.

**Wishlist import:** point it at your Steam profile — `steamcommunity.com/profiles/<numbers>` works out of the box; a custom URL like `steamcommunity.com/id/yourname` needs `STEAM_API_KEY` set in `.env` (free, see [Requirements](#requirements)). Your wishlist must be public: in Steam, go to **Edit Profile → Privacy Settings** and set **Game details** to **Public** (that setting controls wishlist visibility).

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

- **Docker Compose (bot + PostgreSQL)** — put `credentials.json` and `token.json` in `data/`, set `POSTGRES_PASSWORD` in `.env`, then:
  ```bash
  docker compose up -d --build
  docker compose logs -f bot   # should say "Storage: PostgreSQL"
  ```
  To bring over existing `data/state.json` and `data/games.json`, run this once before the first start (it only copies into an empty database, and leaves the JSON files alone):
  ```bash
  docker compose run --rm bot python -m assistant_bot.storage
  ```
  To update to the latest code later:
  ```bash
  git pull
  docker compose up -d --build
  ```
  Never run `docker compose down -v`: it deletes the database.

  **Nightly backups:** `scripts/backup-db.sh` saves a checked backup to `~/backups/discord-bot-db` and deletes ones older than 14 days (change with `BACKUP_DIR` and `KEEP_DAYS`). To run it at 3:30 every night, create the folder with `mkdir -p ~/backups/discord-bot-db`, then add this with `crontab -e`, adjusting the project path:
  ```
  30 3 * * * $HOME/projects/discord-bot/scripts/backup-db.sh >> $HOME/backups/discord-bot-db/backup.log 2>&1
  ```
  **To restore a backup** (this replaces the current data):
  ```bash
  docker compose stop bot
  docker compose exec -T db pg_restore -U bot -d bot --clean --if-exists --single-transaction < ~/backups/discord-bot-db/bot-YYYYMMDD-HHMMSS.dump
  docker compose start bot
  ```

- **Windows PC** — disable sleep (Settings → Power & battery), then use Task Scheduler with a trigger of "At log on" running `venv\Scripts\pythonw.exe -m assistant_bot` with the project folder as the "Start in" directory.

- **Cloud hosting** — Railway, Render, or a small VPS work too if you'd rather not rely on hardware at home staying on.

## Upgrading an existing install

Older versions kept everything in the project root and started with
`python bot.py`. After pulling the new code:

1. Move your runtime files into `data/`:
   ```bash
   mkdir -p data
   mv credentials.json token.json state.json data/ 2>/dev/null
   ```
   Keeping `state.json` means already-sent reminders won't be sent again.
2. Start the bot with `python -m assistant_bot` instead of `python bot.py`.
3. On systemd, re-copy the unit (its `ExecStart` changed) and reload:
   ```bash
   sudo cp discord-bot.service /etc/systemd/system/   # re-apply your path/user edits
   sudo systemctl daemon-reload
   sudo systemctl restart discord-bot
   ```
4. Re-run `pip install -r requirements.txt` to pick up any new dependencies.

## Running tests

The project has a pytest suite covering each feature's service logic (calendar
reminder math and timezones, Steam prices, wishlist import, rate limiting, and
watchlist thread safety), the slash commands, notifications, config, and the
scheduler. Discord/Google/Steam network calls are all mocked out, so tests
never touch your real `data/` folder or any live API.

```bash
pip install -r requirements-dev.txt
pytest
```

The PostgreSQL tests are skipped unless `TEST_DATABASE_URL` is set. Only point
it at a throwaway database, because they wipe it.

## Project layout

```
assistant_bot/
  __main__.py          # Entry point: `python -m assistant_bot`
  bot.py               # Discord client: loads cogs, syncs commands, runs scheduled checks
  config.py            # Settings from .env, and the data/ folder location
  notifier.py          # Shared DM + channel alert logic
  health.py            # Per-feature health tracking for /status
  storage.py           # PostgreSQL or JSON storage, and the JSON-to-PostgreSQL migration
  services/            # Plain logic and API calls, no Discord code
    calendar.py        #   Google Calendar OAuth + reminder math
    steam.py           #   Steam prices, watchlist, wishlist import
  cogs/                # Discord-facing features: slash commands + scheduled checks
    base.py            #   FeatureCog base class (read this to add a feature)
    calendar.py        #   Calendar reminders
    steam.py           #   /addgame, /removegame, /listgames, /wishlist import, sale alerts
    status.py          #   /status
data/
  games.json           # Steam watchlist (not used with PostgreSQL)
  state.json           # Sent reminders & last known prices (not used with PostgreSQL)
  credentials.json     # Your Google OAuth client secret (you provide this)
  token.json           # Auto-generated after first Google login
tests/                 # Pytest suite, mirroring the package layout
.env                   # Your local config (never commit this)
Dockerfile             # Image for the bot
compose.yaml           # The bot service
compose.override.yaml  # Adds PostgreSQL (merged automatically)
scripts/backup-db.sh   # Nightly PostgreSQL backup (run from cron)
discord-bot.service    # systemd unit for running on Linux/Raspberry Pi
```

### Adding a feature

Each feature is a **service** (plain Python: API calls, parsing, persistence)
plus a **cog** (Discord: slash commands and the scheduled check). To add one,
say an Amazon price tracker:

1. Write `assistant_bot/services/amazon.py` with no Discord imports, so it's easy to unit test.
2. Write `assistant_bot/cogs/amazon.py` with a `FeatureCog` subclass: set `feature_name`, implement `run_check()`, and add its slash commands. Send alerts with `self.bot.notifier.send(...)` and persist state with `self.bot.store`. Call blocking service functions (network requests, file locks) with `await asyncio.to_thread(...)` so they don't freeze the bot.
3. If it saves data, add a table for it to `SCHEMA` in `assistant_bot/storage.py`, plus a branch for its key in both `_select` and `_replace`. The JSON store accepts any key, but PostgreSQL raises `KeyError` for one it doesn't know. Leave `KEYS` alone: it lists what the one-time JSON migration copies.
4. Add the cog class to `COGS` in `assistant_bot/bot.py`.

The bot calls every feature's `run_check()` each interval. If one raises, the
error is shown in `/status` and the other features still run.

## Configuration reference

All settings live in `.env` (copy from `.env.example`):

| Variable | Required | Description |
|---|---|---|
| `DISCORD_BOT_TOKEN` | Yes | Your bot's token from the Developer Portal |
| `DISCORD_OWNER_ID` | Yes | Your Discord user ID — DMs go here |
| `DISCORD_CHANNEL_ID` | Yes | Channel ID for posted alerts |
| `DISCORD_GUILD_ID` | No | Your server ID, for instant slash-command sync |
| `STEAM_API_KEY` | No | Enables `/wishlist import` for custom (non-numeric) profile URLs |
| `CHECK_INTERVAL_MINUTES` | No (default `60`) | How often to run every feature's check |
| `CALENDAR_REMINDER_HOURS` | No (default `24,1`) | Comma-separated hours-before-event to remind at |
| `BOT_DATA_DIR` | No (default `data/`) | Where the Google OAuth files and JSON data live |
| `POSTGRES_PASSWORD` | With Docker Compose | Password for the PostgreSQL container; letters and digits only |
| `DATABASE_URL` | No | PostgreSQL connection URL; set automatically by Docker Compose. Unset means JSON files |

## Troubleshooting

- **"Access blocked: has not completed the Google verification process"** — you weren't added as a test user on the OAuth consent screen, or the app's Publishing status is stuck in a state that requires it. Go to **APIs & Services → OAuth consent screen**, confirm Publishing status is **Testing**, and add your Google account under **Test users**.
- **Slash commands don't show up** — set `DISCORD_GUILD_ID` in `.env` and restart for instant sync, or wait up to an hour for global sync.
- **`@everyone` isn't pinging** — check the bot's role has the **Mention @everyone, @here, and All Roles** permission (Server Settings → Roles), and that there's no channel-specific override denying it.
- **Bot appears offline in Discord** — confirm the process is actually running and check the terminal/logs for errors; a bad token is the most common cause.
- **All-day event reminders arrive at the wrong time** — all-day events are timed from midnight in your Google Calendar's timezone. Check it under Google Calendar **Settings → General → Time zone**.
- **Bot didn't start: "Config error: ..."** — a required `.env` value is missing or isn't a number. The message names the variable to fix.
- **`/status` says "Couldn't fetch prices for N game(s)"** — Steam timed out or rate-limited those lookups. The rest of the check still ran and its alerts went out; the listed games are retried next check, and if one went on sale in the meantime you'll still get the alert then.
- **Steam checks take a while** — price lookups are spaced ~1.5s apart to avoid Steam rate limits, so a check takes about 1.5s per tracked game (300 games ≈ 7.5 minutes). The bot stays responsive meanwhile. If checks take longer than `CHECK_INTERVAL_MINUTES`, they simply run back-to-back.
- **`/wishlist import` says the wishlist is private or empty** — Steam gives the same answer for private wishlists, empty ones, and wrong profiles. Check the profile link, and that **Game details** is set to **Public** in your Steam privacy settings.
- **Duplicate reminders on first run** — expected if events already fall within your reminder window when you first start the bot, since nothing's marked as sent yet. Only fires once per event/threshold after that.
