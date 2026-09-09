"""
Tiny JSON-file storage so the bot remembers, across restarts:
  - which calendar reminders it already sent (so it doesn't spam you)
  - the last known price/discount for each tracked Steam game
No database needed for a personal single-user bot.
"""
import json
import os
from threading import Lock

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
