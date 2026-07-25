"""Durable history of Garmin Connect's own derived metrics (VO2max, training
status, etc.) — snapshots of values Garmin computes server-side and that
cannot be reproduced by parsing raw .fit streams, unlike NP/TSS/power curve
(see specs.md section B, which the server always computes itself).

Kept in a separate table from rider_metrics_history: these are external
snapshots imported as-is, not source-of-truth values the rider corrects.
Stored as TEXT since some metrics are numeric (vo2max) and others are
categorical labels (statut_entrainement, e.g. "Productive").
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

VALID_METRICS = {
    "vo2max",
    "niveau_cyclisme",
    "statut_entrainement",
    "training_effect_aerobic",
    "training_effect_anaerobic",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS garmin_connect_metrics (
    metric TEXT NOT NULL,
    date_effet TEXT NOT NULL,
    valeur TEXT NOT NULL,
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


class GarminMetricsHistory:
    """In-memory-indexed, SQLite-backed garmin_connect_metrics store."""

    def __init__(self, db_path: Path | str = config.GARMIN_METRICS_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute(_SCHEMA)
        self._conn.commit()

        self._index: Dict[str, List[Tuple[date, str, str]]] = {}
        self._reload_index()

    def _reload_index(self) -> None:
        self._index = {metric: [] for metric in VALID_METRICS}
        rows = self._conn.execute(
            "SELECT metric, date_effet, valeur, source FROM garmin_connect_metrics ORDER BY metric, date_effet"
        ).fetchall()
        for metric, date_effet, valeur, source in rows:
            if metric not in self._index:
                self._index[metric] = []
            self._index[metric].append((_parse_date(date_effet), valeur, source or ""))

    def set(
        self, metric: str, valeur: str, date_effet: Optional[date] = None, source: str = "garmin_connect"
    ) -> None:
        if metric not in VALID_METRICS:
            raise ValueError(f"Unknown metric '{metric}', expected one of {sorted(VALID_METRICS)}")

        effective_date = date_effet or date.today()

        self._conn.execute(
            "INSERT OR REPLACE INTO garmin_connect_metrics (metric, date_effet, valeur, source) VALUES (?, ?, ?, ?)",
            (metric, effective_date.isoformat(), str(valeur), source),
        )
        self._conn.commit()
        self._reload_index()

    def get_effective(self, metric: str, as_of: date) -> Optional[str]:
        """Value effective at `as_of` (the most recent entry on/before that date)."""
        series = self._index.get(metric, [])
        if not series:
            return None

        dates = [d for d, _, _ in series]
        idx = bisect.bisect_right(dates, as_of) - 1
        if idx < 0:
            return None
        return series[idx][1]

    def get_latest(self, metric: str) -> Optional[Dict]:
        series = self._index.get(metric, [])
        if not series:
            return None
        d, v, s = series[-1]
        return {"date": d.isoformat(), "value": v, "source": s}

    def get_series(self, metric: str) -> List[Dict]:
        return [
            {"date": d.isoformat(), "value": v, "source": s}
            for d, v, s in self._index.get(metric, [])
        ]

    def close(self) -> None:
        self._conn.close()
