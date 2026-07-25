"""Durable rider metrics history: FTP / weight / HR max, historized by date.

Source of truth, NOT a cache — stored in a separate SQLite file from the
disposable activities cache so it's never lost on a cache reset (see
specs.md section F).
"""

from __future__ import annotations

import bisect
import logging
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .. import config

logger = logging.getLogger(__name__)

VALID_METRICS = {"ftp", "poids", "fc_max"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS rider_metrics_history (
    metric TEXT NOT NULL,
    date_effet TEXT NOT NULL,
    valeur REAL NOT NULL,
    source TEXT,
    PRIMARY KEY (metric, date_effet)
);
"""


def _parse_date(value) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(str(value))


class RiderHistory:
    """In-memory-indexed, SQLite-backed rider_metrics_history store."""

    def __init__(
        self,
        db_path: Path | str = config.RIDER_HISTORY_DB_PATH,
        yaml_bulk_import_path: Optional[Path | str] = config.RIDER_HISTORY_YAML_PATH,
    ):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute(_SCHEMA)
        self._conn.commit()

        if self._is_empty() and yaml_bulk_import_path:
            self._bulk_import_yaml(Path(yaml_bulk_import_path))

        self._index: Dict[str, List[Tuple[date, float, str]]] = {}
        self._reload_index()

    def _is_empty(self) -> bool:
        row = self._conn.execute("SELECT COUNT(*) FROM rider_metrics_history").fetchone()
        return row[0] == 0

    def _bulk_import_yaml(self, yaml_path: Path) -> None:
        if not yaml_path.exists():
            return

        import yaml

        try:
            data = yaml.safe_load(yaml_path.read_text()) or {}
        except (yaml.YAMLError, OSError) as e:
            logger.warning("Failed to read rider history YAML at %s: %s", yaml_path, e)
            return

        for metric, entries in data.items():
            if metric not in VALID_METRICS or not entries:
                continue
            for entry in entries:
                try:
                    date_effet = _parse_date(entry["date"])
                    valeur = float(entry["value"])
                    source = entry.get("source", "yaml_import")
                except (KeyError, TypeError, ValueError) as e:
                    logger.warning("Skipping malformed rider history entry %r: %s", entry, e)
                    continue
                self._conn.execute(
                    "INSERT OR REPLACE INTO rider_metrics_history (metric, date_effet, valeur, source) "
                    "VALUES (?, ?, ?, ?)",
                    (metric, date_effet.isoformat(), valeur, source),
                )
        self._conn.commit()

    def _reload_index(self) -> None:
        self._index = {metric: [] for metric in VALID_METRICS}
        rows = self._conn.execute(
            "SELECT metric, date_effet, valeur, source FROM rider_metrics_history ORDER BY metric, date_effet"
        ).fetchall()
        for metric, date_effet, valeur, source in rows:
            if metric not in self._index:
                self._index[metric] = []
            self._index[metric].append((_parse_date(date_effet), valeur, source or ""))

    def set(self, metric: str, valeur: float, date_effet: Optional[date] = None, source: str = "manual") -> None:
        if metric not in VALID_METRICS:
            raise ValueError(f"Unknown metric '{metric}', expected one of {sorted(VALID_METRICS)}")

        effective_date = date_effet or date.today()

        self._conn.execute(
            "INSERT OR REPLACE INTO rider_metrics_history (metric, date_effet, valeur, source) VALUES (?, ?, ?, ?)",
            (metric, effective_date.isoformat(), valeur, source),
        )
        self._conn.commit()
        self._reload_index()

    def get_effective(self, metric: str, as_of: date) -> Optional[float]:
        """Value effective at `as_of` (the most recent entry on/before that date)."""
        series = self._index.get(metric, [])
        if not series:
            return None

        dates = [d for d, _, _ in series]
        idx = bisect.bisect_right(dates, as_of) - 1
        if idx < 0:
            return None
        return series[idx][1]

    def get_series(self, metric: str) -> List[Dict]:
        return [
            {"date": d.isoformat(), "value": v, "source": s}
            for d, v, s in self._index.get(metric, [])
        ]

    def close(self) -> None:
        self._conn.close()
