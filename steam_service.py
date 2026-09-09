"""
Steam price tracking via the public storefront API (no auth/API key required).

Games to track live in games.json, e.g.:
[
  {"appid": 271590, "name": "Grand Theft Auto V"},
  {"appid": 1091500, "name": "Cyberpunk 2077"}
]

Find an App ID from a store URL: store.steampowered.com/app/<APPID>/Game_Name
"""
import json
import os
import re

import requests

GAMES_FILE = os.path.join(os.path.dirname(__file__), "games.json")
STEAM_API_URL = "https://store.steampowered.com/api/appdetails"

APPID_PATTERN = re.compile(r"/app/(\d+)")


def extract_appid(text: str) -> int | None:
    """Pulls an App ID out of a Steam store URL, or accepts a raw numeric ID directly."""
    text = text.strip()
    if text.isdigit():
        return int(text)
    match = APPID_PATTERN.search(text)
    if match:
        return int(match.group(1))
    return None


def load_watchlist() -> list[dict]:
    if not os.path.exists(GAMES_FILE):
        return []
    with open(GAMES_FILE, "r") as f:
        return json.load(f)


def save_watchlist(games: list[dict]):
    with open(GAMES_FILE, "w") as f:
        json.dump(games, f, indent=2)


def add_game(appid: int, name: str) -> bool:
    """Adds a game to the watchlist if it isn't already there. Returns False if it's a duplicate."""
    games = load_watchlist()
    if any(g["appid"] == appid for g in games):
        return False
    games.append({"appid": appid, "name": name})
    save_watchlist(games)
    return True


def remove_game(appid: int) -> str | None:
    """Removes a game by App ID. Returns its stored name if found, else None."""
    games = load_watchlist()
    match = next((g for g in games if g["appid"] == appid), None)
    if not match:
        return None
    save_watchlist([g for g in games if g["appid"] != appid])
    return match["name"]


def get_price_info(appid: int, country: str = "CA") -> dict | None:
    """Returns dict with: name, discount_percent, final_price, initial_price, currency.
    Returns None if the app has no price data (e.g. free game, delisted, region-locked).
    """
    resp = requests.get(
        STEAM_API_URL,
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


def check_for_new_sales(store) -> list[dict]:
    """Compares current Steam prices to last-seen state. Returns games that have
    JUST gone on sale (discount > 0 now, and either weren't tracked before or
    weren't on sale last check). Updates the store with the latest state either way.
    """
    watchlist = load_watchlist()
    newly_on_sale = []
    steam_state = store.get("steam_state", {})

    for game in watchlist:
        appid = game["appid"]
        info = get_price_info(appid)
        if info is None:
            continue

        key = str(appid)
        previous = steam_state.get(key, {"discount_percent": 0})

        if info["discount_percent"] > 0 and previous.get("discount_percent", 0) == 0:
            newly_on_sale.append(info)

        steam_state[key] = {
            "discount_percent": info["discount_percent"],
            "final_price": info["final_price"],
        }

    store.set("steam_state", steam_state)
    return newly_on_sale
