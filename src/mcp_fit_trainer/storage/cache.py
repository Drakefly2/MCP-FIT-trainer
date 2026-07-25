"""SQLite cache for parsed activities.

Parsing a .fit file is costly; this cache avoids re-parsing on every server
startup. Cache freshness is checked via the source file's mtime (incremental
detection). This is a disposable cache: safe to delete, will be rebuilt from
the .fit files on next scan. It is separate from rider_metrics_history
(FTP/weight/HR max), which is a source of truth and must never live here.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Dict, Optional

from ..parsing import ActivityDetail

DEFAULT_CACHE_PATH = Path.home() / ".cache" / "mcp-fit-trainer" / "activities.sqlite3"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS activities (
    id TEXT PRIMARY KEY,
    file_path TEXT NOT NULL,
    mtime REAL NOT NULL,
    data TEXT NOT NULL
);
"""


class ActivityCache:
    """Persistent SQLite cache mapping activity id -> parsed ActivityDetail."""

    def __init__(self, db_path: Path | str = DEFAULT_CACHE_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute(_SCHEMA)
        self._conn.commit()

    def get_mtime(self, activity_id: str) -> Optional[float]:
        """Return the cached mtime for an activity id, or None if not cached."""
        row = self._conn.execute(
            "SELECT mtime FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()
        return row[0] if row else None

    def get(self, activity_id: str) -> Optional[ActivityDetail]:
        """Load a single cached activity, or None if absent/corrupted."""
        row = self._conn.execute(
            "SELECT data FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()
        if not row:
            return None
        try:
            return ActivityDetail.from_cache_dict(json.loads(row[0]))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return None

    def get_all(self) -> Dict[str, ActivityDetail]:
        """Load every cached activity, skipping any corrupted rows."""
        activities: Dict[str, ActivityDetail] = {}
        for activity_id, data in self._conn.execute("SELECT id, data FROM activities"):
            try:
                activities[activity_id] = ActivityDetail.from_cache_dict(json.loads(data))
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                continue
        return activities

    def upsert(self, activity: ActivityDetail, mtime: float) -> None:
        """Insert or replace a parsed activity in the cache."""
        self._conn.execute(
            "INSERT OR REPLACE INTO activities (id, file_path, mtime, data) VALUES (?, ?, ?, ?)",
            (activity.id, activity.file_path, mtime, json.dumps(activity.to_cache_dict())),
        )
        self._conn.commit()

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0]

    def close(self) -> None:
        self._conn.close()
