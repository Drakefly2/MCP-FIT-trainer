"""Training volume: hours/km/D+ over a period, with year-over-year comparison."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional

from ..parsing import ActivityDetail


def volume_by_period(activities: Iterable[ActivityDetail], start_date: Optional[date], end_date: date) -> Dict:
    filtered = [
        a
        for a in activities
        if a.start_time
        and (start_date is None or a.start_time.date() >= start_date)
        and a.start_time.date() <= end_date
    ]

    total_seconds = sum((a.moving_time_s if a.moving_time_s is not None else (a.total_timer_time or 0)) for a in filtered)
    total_km = sum((a.total_distance or 0) for a in filtered) / 1000
    total_elevation = sum((a.total_ascent or 0) for a in filtered)

    return {
        "activities_count": len(filtered),
        "hours": round(total_seconds / 3600, 1),
        "distance_km": round(total_km, 1),
        "elevation_gain_m": round(total_elevation, 0),
    }


def volume_yoy(activities: List[ActivityDetail], start_date: Optional[date], end_date: date) -> Dict:
    """Compare a period's volume against the same calendar window one year earlier."""
    prev_start = start_date - timedelta(days=365) if start_date else None
    prev_end = end_date - timedelta(days=365)

    return {
        "current": volume_by_period(activities, start_date, end_date),
        "previous_year": volume_by_period(activities, prev_start, prev_end),
    }
