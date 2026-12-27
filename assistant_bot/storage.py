"""
Storage, so the bot remembers across restarts:
  - which calendar reminders it already sent (so it doesn't spam you)
  - the last known price/discount for each tracked Steam game
  - the Steam watchlist

Uses PostgreSQL when DATABASE_URL is set (as it is under Docker Compose), and
plain JSON files otherwise. To copy existing JSON files into PostgreSQL, run
`python -m assistant_bot.storage` once.
"""
import json
import os
from threading import Lock

import psycopg

_LOCK = Lock()


class JSONStore:
    def __init__(self, path: str):
        self.path = path
        if not os.path.exists(self.path):
            self._write({})

    def _read(self) -> dict:
        with open(self.path, "r") as f:
            return json.load(f)

    def _write(self, data: dict):
        tmp_path = self.path + ".tmp"
        with open(tmp_path, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, self.path)

    def get(self, key: str, default=None):
        with _LOCK:
            return self._read().get(key, default)

    def set(self, key: str, value):
        with _LOCK:
            data = self._read()
            data[key] = value
            self._write(data)

    def all(self) -> dict:
        with _LOCK:
            return self._read()


SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    position SERIAL,
    appid    BIGINT PRIMARY KEY,
    name     TEXT NOT NULL,
    added_by BIGINT
);
CREATE TABLE IF NOT EXISTS calendar_sent (
    reminder_key TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS steam_state (
    appid            BIGINT PRIMARY KEY,
    discount_percent INTEGER NOT NULL,
    final_price      DOUBLE PRECISION
);
"""


class PostgresStore:
    """Same get/set as JSONStore, backed by one table per kind of data.

    Each call opens its own connection, which commits on success, rolls back
    on error, and survives the database being restarted. That also makes it
    safe to use from several threads.
    """

    KEYS = ("watchlist", "calendar_sent", "steam_state")

    def __init__(self, url: str):
        self.url = url
        with self._connect() as conn:
            conn.execute(SCHEMA)

    def _connect(self):
        return psycopg.connect(self.url, connect_timeout=5)

    def get(self, key: str, default=None):
        with self._connect() as conn:
            return self._select(conn, key) or default

    def set(self, key: str, value):
        """Replaces everything stored under key, in a single transaction."""
        with self._connect() as conn:
            self._replace(conn, key, value)

    def import_all(self, data: dict) -> None:
        """Loads every key into an empty database in one transaction, reading
        it back to verify before committing. Any problem leaves it empty.
        """
        with self._connect() as conn:
            if any(self._select(conn, key) for key in self.KEYS):
                raise RuntimeError("The database already has data, so nothing was copied.")
            for key in self.KEYS:
                self._replace(conn, key, data[key])
                if self._select(conn, key) != data[key]:
                    raise RuntimeError(f"{key} read back differently than it was written; nothing was copied.")

    @staticmethod
    def _select(conn, key: str):
        if key == "watchlist":
            rows = conn.execute("SELECT appid, name, added_by FROM games ORDER BY position")
            return [{"appid": appid, "name": name, "added_by": by} for appid, name, by in rows]
        if key == "calendar_sent":
            return [row[0] for row in conn.execute("SELECT reminder_key FROM calendar_sent ORDER BY reminder_key COLLATE \"C\"")]
        if key == "steam_state":
            rows = conn.execute("SELECT appid, discount_percent, final_price FROM steam_state")
            return {
                str(appid): {"discount_percent": discount, "final_price": price}
                for appid, discount, price in rows
            }
        raise KeyError(key)

    @staticmethod
    def _replace(conn, key: str, value) -> None:
        if key == "watchlist":
            table = "games"
            insert = "INSERT INTO games (appid, name, added_by) VALUES (%s, %s, %s)"
            rows = [(g["appid"], g["name"], g.get("added_by")) for g in value]
        elif key == "calendar_sent":
            table = "calendar_sent"
            insert = "INSERT INTO calendar_sent (reminder_key) VALUES (%s)"
            rows = [(k,) for k in value]
        elif key == "steam_state":
            table = "steam_state"
            insert = "INSERT INTO steam_state (appid, discount_percent, final_price) VALUES (%s, %s, %s)"
            rows = [(int(a), v["discount_percent"], v["final_price"]) for a, v in value.items()]
        else:
            raise KeyError(key)
        conn.execute(f"DELETE FROM {table}")
        conn.cursor().executemany(insert, rows)


_postgres = None


def postgres_store() -> PostgresStore | None:
    """Returns a shared PostgresStore, or None if DATABASE_URL is not set."""
    global _postgres
    url = os.environ.get("DATABASE_URL")
    if not url:
        return None
    if _postgres is None:
        _postgres = PostgresStore(url)
    return _postgres


def migrate() -> None:
    """One-time copy of state.json and games.json into PostgreSQL. The JSON
    files are only read, never changed.
    """
    from assistant_bot.config import DATA_DIR

    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL is not set")

    state_file, games_file = DATA_DIR / "state.json", DATA_DIR / "games.json"
    for path in (state_file, games_file):
        if not path.exists():
            raise SystemExit(f"{path} not found, so nothing was copied")
    state = json.loads(state_file.read_text())
    games = json.loads(games_file.read_text())

    # Normalized to the shape the store returns, so the two can be compared.
    data = {
        "watchlist": [
            {"appid": g["appid"], "name": g["name"],
             "added_by": int(g["added_by"]) if g.get("added_by") else None}
            for g in games
        ],
        "calendar_sent": sorted(state.get("calendar_sent", [])),
        "steam_state": state.get("steam_state", {}),
    }
    try:
        PostgresStore(url).import_all(data)
    except RuntimeError as e:
        raise SystemExit(str(e)) from None

    for key in PostgresStore.KEYS:
        print(f"{key}: {len(data[key])} rows copied and verified")


if __name__ == "__main__":  # pragma: no cover
    migrate()
