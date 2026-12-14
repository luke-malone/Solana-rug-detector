"""Small SQLite cache so the same data is never paid for twice.

Confirmed transactions and block times never change, so they are cached forever.
This is what keeps a free Helius plan (1M credits/month) going a long way:
re-scoring a token only fetches what is new.
"""

import json
import sqlite3
from pathlib import Path


class Cache:
    def __init__(self, path: str | Path = ":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS rpc_cache (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self._db.commit()

    def get(self, key: str):
        row = self._db.execute("SELECT value FROM rpc_cache WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key: str, value) -> None:
        self._db.execute("INSERT OR REPLACE INTO rpc_cache (key, value) VALUES (?, ?)", (key, json.dumps(value)))
        self._db.commit()

    def __len__(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM rpc_cache").fetchone()[0]

    def close(self) -> None:
        self._db.close()
