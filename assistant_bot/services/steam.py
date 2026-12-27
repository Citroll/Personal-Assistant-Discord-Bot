"""
Steam price tracking via the public storefront API (no auth/API key required
for price lookups; an optional STEAM_API_KEY enables vanity-URL resolution
for wishlist imports).

Games to track live in PostgreSQL when DATABASE_URL is set, otherwise in
data/games.json, e.g.:
[
  {"appid": 271590, "name": "Grand Theft Auto V", "added_by": "123456789012345678"},
  {"appid": 1091500, "name": "Cyberpunk 2077", "added_by": null}
]

"added_by" is the Discord user ID of whoever added the game (via /addgame or
/wishlist import), or null for games added by hand. When set, that person
gets a personal ping when the game goes on sale, instead of the general
@everyone channel alert.

Find an App ID from a store URL: store.steampowered.com/app/<APPID>/Game_Name
"""
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field

import requests

from assistant_bot.config import DATA_DIR
from assistant_bot.storage import postgres_store

GAMES_FILE = str(DATA_DIR / "games.json")
STEAM_APPDETAILS_URL = "https://store.steampowered.com/api/appdetails"
# Replaced Steam's old store.steampowered.com/wishlist/.../wishlistdata/
# endpoint, which Valve retired (it now just redirects to the store homepage).
# Public wishlists need no API key here.
STEAM_WISHLIST_URL = "https://api.steampowered.com/IWishlistService/GetWishlist/v1/"
STEAM_GET_ITEMS_URL = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/"
NAMES_BATCH_SIZE = 100
STEAM_RESOLVE_VANITY_URL = "https://api.steampowered.com/ISteamUser/ResolveVanityURL/v1/"

# Steam's appdetails endpoint allows roughly 200 requests per 5 minutes, so
# price lookups are spaced at least this many seconds apart.
APPDETAILS_MIN_INTERVAL = 1.5
_appdetails_lock = threading.Lock()
_last_appdetails_request = 0.0

# Service functions run in worker threads (so they don't block Discord), and
# a slash command can run while a scheduled check does. Every read-modify-write
# of the watchlist holds this lock so concurrent changes aren't lost.
_watchlist_lock = threading.RLock()

APPID_PATTERN = re.compile(r"/app/(\d+)")
PROFILE_ID_PATTERN = re.compile(r"/profiles/(\d+)")
VANITY_PATTERN = re.compile(r"/id/([^/]+)")


def extract_appid(text: str) -> int | None:
    """Pulls an App ID out of a Steam store URL, or accepts a raw numeric ID directly."""
    text = text.strip()
    if text.isdigit():
        return int(text)
    match = APPID_PATTERN.search(text)
    if match:
        return int(match.group(1))
    return None


def extract_steamid64(text: str) -> tuple[str | None, str | None]:
    """Pulls a SteamID64 out of a profile URL or accepts one directly.
    Returns (steamid64, error_message). error_message is None on success.
    Vanity URLs (/id/<name>) require STEAM_API_KEY to resolve; without it,
    returns an error asking for the numeric profile link instead.
    """
    text = text.strip()

    if text.isdigit() and len(text) == 17:
        return text, None

    profile_match = PROFILE_ID_PATTERN.search(text)
    if profile_match:
        return profile_match.group(1), None

    vanity_match = VANITY_PATTERN.search(text)
    if vanity_match:
        api_key = os.environ.get("STEAM_API_KEY")
        if not api_key:
            return None, (
                "That looks like a custom profile URL (/id/...), which needs a "
                "STEAM_API_KEY to resolve. Either add one to .env, or use your "
                "numeric profile link instead (steamcommunity.com/profiles/<numbers>)."
            )
        resp = requests.get(
            STEAM_RESOLVE_VANITY_URL,
            params={"key": api_key, "vanityurl": vanity_match.group(1)},
            timeout=15,
        )
        resp.raise_for_status()
        result = resp.json().get("response", {})
        if result.get("success") == 1:
            return result["steamid"], None
        return None, "Couldn't resolve that custom Steam profile URL."

    return None, (
        "Couldn't find a Steam profile in that. Paste your profile URL "
        "(steamcommunity.com/profiles/<numbers>) or your raw SteamID64."
    )


def fetch_app_names(appids: list[int]) -> dict[int, str]:
    """Looks up store names for many App IDs at once via IStoreBrowseService,
    NAMES_BATCH_SIZE per request. Returns {appid: name} for the ones Steam
    knows; delisted/region-locked apps and failed requests are simply left
    out, so callers should fall back to a placeholder name.
    """
    names = {}
    for i in range(0, len(appids), NAMES_BATCH_SIZE):
        batch = appids[i:i + NAMES_BATCH_SIZE]
        input_json = json.dumps({
            "ids": [{"appid": appid} for appid in batch],
            "context": {"language": "english", "country_code": "CA"},
        })
        try:
            resp = requests.get(STEAM_GET_ITEMS_URL, params={"input_json": input_json}, timeout=15)
            resp.raise_for_status()
            items = resp.json().get("response", {}).get("store_items", [])
        except (requests.RequestException, ValueError) as e:
            print(f"Failed to look up Steam app names: {e}")
            continue
        for item in items:
            if item.get("success") == 1 and item.get("name"):
                names[item["id"]] = item["name"]
    return names


def fetch_wishlist(steamid64: str) -> tuple[list[dict], str | None]:
    """Fetches a public wishlist. Returns (games, error_message).
    games is a list of {"appid": int, "name": str}, in the user's wishlist
    priority order.
    """
    try:
        resp = requests.get(STEAM_WISHLIST_URL, params={"steamid": steamid64}, timeout=15)
        resp.raise_for_status()
        items = resp.json().get("response", {}).get("items", [])
    except (requests.RequestException, ValueError):
        return [], "Steam couldn't fetch that wishlist. Check the profile link, or try again in a bit."

    if not items:
        # Steam returns an empty response for private wishlists, empty ones,
        # and nonexistent profiles alike, so we can't tell them apart.
        return [], "That wishlist is private, empty, or the profile couldn't be found."

    items.sort(key=lambda item: item.get("priority", 0))
    appids = [item["appid"] for item in items]
    names = fetch_app_names(appids)
    return [{"appid": appid, "name": names.get(appid, f"App {appid}")} for appid in appids], None


def load_watchlist() -> list[dict]:
    db = postgres_store()
    if db:
        return db.get("watchlist", [])
    if not os.path.exists(GAMES_FILE):
        return []
    with open(GAMES_FILE, "r") as f:
        return json.load(f)


def save_watchlist(games: list[dict]):
    db = postgres_store()
    if db:
        db.set("watchlist", games)
        return
    # Write to a temp file and swap it in, so a concurrent reader never sees
    # a half-written file.
    tmp_path = GAMES_FILE + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(games, f, indent=2)
    os.replace(tmp_path, GAMES_FILE)


def add_game(appid: int, name: str, added_by: int | None = None) -> bool:
    """Adds a game to the watchlist if it isn't already there. Returns False if it's a duplicate."""
    with _watchlist_lock:
        games = load_watchlist()
        if any(g["appid"] == appid for g in games):
            return False
        games.append({"appid": appid, "name": name, "added_by": added_by})
        save_watchlist(games)
        return True


def remove_game(appid: int) -> str | None:
    """Removes a game by App ID. Returns its stored name if found, else None."""
    with _watchlist_lock:
        games = load_watchlist()
        match = next((g for g in games if g["appid"] == appid), None)
        if not match:
            return None
        save_watchlist([g for g in games if g["appid"] != appid])
        return match["name"]


def import_wishlist(profile_input: str, added_by: int) -> tuple[list[str], list[str], str | None]:
    """Imports every game from a public Steam wishlist into the watchlist,
    tagging each with the Discord user who ran the import.
    Returns (added_names, skipped_names, error_message).
    """
    steamid64, error = extract_steamid64(profile_input)
    if error:
        return [], [], error

    wishlist_games, error = fetch_wishlist(steamid64)
    if error:
        return [], [], error

    added, skipped = [], []
    with _watchlist_lock:  # one read and one write for the whole import
        games = load_watchlist()
        tracked = {g["appid"] for g in games}
        for game in wishlist_games:
            if game["appid"] in tracked:
                skipped.append(game["name"])
                continue
            games.append({"appid": game["appid"], "name": game["name"], "added_by": added_by})
            tracked.add(game["appid"])
            added.append(game["name"])
        if added:
            save_watchlist(games)

    return added, skipped, None


def _wait_for_appdetails_slot() -> None:
    """Blocks until APPDETAILS_MIN_INTERVAL has passed since the previous
    appdetails request, across all threads.
    """
    global _last_appdetails_request
    with _appdetails_lock:
        wait = _last_appdetails_request + APPDETAILS_MIN_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_appdetails_request = time.monotonic()


def get_price_info(appid: int, country: str = "CA") -> dict | None:
    """Returns dict with: name, discount_percent, final_price, initial_price, currency.
    Returns None if the app has no price data (e.g. free game, delisted, region-locked).
    """
    _wait_for_appdetails_slot()
    resp = requests.get(
        STEAM_APPDETAILS_URL,
        params={"appids": appid, "cc": country, "filters": "price_overview,basic"},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()

    entry = data.get(str(appid))
    if not entry or not entry.get("success"):
        return None

    app_data = entry["data"]
    price_overview = app_data.get("price_overview")
    if not price_overview:
        return None  # free-to-play or no price data

    return {
        "name": app_data.get("name", f"App {appid}"),
        "discount_percent": price_overview.get("discount_percent", 0),
        "final_price": price_overview.get("final") / 100,
        "initial_price": price_overview.get("initial") / 100,
        "currency": price_overview.get("currency", "USD"),
    }


@dataclass
class SaleCheckResult:
    newly_on_sale: list[dict] = field(default_factory=list)
    # Names of games whose price lookup failed this check (e.g. Steam timed
    # out or rate-limited us). Their saved state is left untouched.
    failed: list[str] = field(default_factory=list)


def check_for_new_sales(store) -> SaleCheckResult:
    """Compares current Steam prices to last-seen state. Reports games that
    have JUST gone on sale (discount > 0 now, and either weren't tracked
    before or weren't on sale last check); each includes "added_by" from the
    watchlist entry.

    One game's lookup failing doesn't stop the rest: it's listed in
    `failed`, and its previous state is kept, so if it went on sale in the
    meantime the next successful check still alerts. State for every game
    that was checked is saved either way.
    """
    watchlist = load_watchlist()
    result = SaleCheckResult()
    steam_state = store.get("steam_state", {})

    for game in watchlist:
        appid = game["appid"]
        try:
            info = get_price_info(appid)
        except Exception as e:  # any one bad response shouldn't sink the whole check
            print(f"Failed to check price for {game.get('name', appid)} ({appid}): {e}")
            result.failed.append(game.get("name", f"App {appid}"))
            continue
        if info is None:
            continue

        key = str(appid)
        previous = steam_state.get(key, {"discount_percent": 0})

        if info["discount_percent"] > 0 and previous.get("discount_percent", 0) == 0:
            result.newly_on_sale.append({**info, "added_by": game.get("added_by")})

        steam_state[key] = {
            "discount_percent": info["discount_percent"],
            "final_price": info["final_price"],
        }

    store.set("steam_state", steam_state)
    return result
