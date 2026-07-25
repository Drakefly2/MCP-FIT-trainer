"""Rolling-window Mean Maximal Power: max over already-cached per-activity curves.

Never re-touches raw streams after first parsing (see specs.md section C).
"""

from __future__ import annotations

from datetime import date
from typing import Dict, Iterable, Optional

from .. import config
from ..parsing import ActivityDetail


def mmp_for_period(
    activities: Iterable[ActivityDetail],
    start_date: Optional[date],
    end_date: Optional[date],
    durations_s=config.POWER_CURVE_DURATIONS_S,
) -> Dict[int, Dict]:
    result: Dict[int, Dict] = {}

    for duration in durations_s:
        best_w = None
        best_activity_id = None

        for activity in activities:
            if activity.start_time is None:
                continue
            activity_date = activity.start_time.date()
            if start_date and activity_date < start_date:
                continue
            if activity_date > end_date:
                continue

            w = activity.power_curve.get(duration)
            if w is not None and (best_w is None or w > best_w):
                best_w = w
                best_activity_id = activity.id

        result[duration] = {
            "watts": round(best_w, 0) if best_w is not None else None,
            "activity_id": best_activity_id,
        }

    return result
