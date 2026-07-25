"""Evolution of pedaling dynamics over time (weekly/monthly averages)."""

from __future__ import annotations

from datetime import date
from statistics import mean
from typing import Iterable, List

from ..parsing import ActivityDetail

_PEDALING_ATTRS = (
    "left_right_balance_pct",
    "left_torque_effectiveness_pct",
    "right_torque_effectiveness_pct",
    "left_pedal_smoothness_pct",
    "right_pedal_smoothness_pct",
)


def _bucket_key(d: date, bucket: str) -> str:
    if bucket == "month":
        return f"{d.year}-{d.month:02d}"
    iso_year, iso_week, _ = d.isocalendar()
    return f"{iso_year}-W{iso_week:02d}"


def pedaling_dynamics_series(activities: Iterable[ActivityDetail], bucket: str = "week") -> List[dict]:
    groups: dict[str, list] = {}
    for activity in activities:
        if activity.start_time is None or activity.pedaling is None or activity.pedaling.is_empty():
            continue
        key = _bucket_key(activity.start_time.date(), bucket)
        groups.setdefault(key, []).append(activity.pedaling)

    series = []
    for key in sorted(groups):
        items = groups[key]
        point = {"period": key}
        for attr in _PEDALING_ATTRS:
            values = [getattr(p, attr) for p in items if getattr(p, attr) is not None]
            point[attr] = round(mean(values), 1) if values else None
        series.append(point)

    return series
