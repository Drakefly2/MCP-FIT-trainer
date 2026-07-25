"""CTL/ATL/TSB (Performance Management Chart) and monotony/strain (Foster)."""

from __future__ import annotations

from datetime import date, timedelta
from statistics import StatisticsError, mean, stdev
from typing import Dict, Iterable, List, Optional

from .. import config
from ..metrics.power import tss
from ..parsing import ActivityDetail
from ..storage.rider_history import RiderHistory


def daily_tss_series(activities: Iterable[ActivityDetail], rider_history: RiderHistory) -> Dict[date, float]:
    """Per-day total TSS. Days with no FTP known yet contribute 0 (see specs.md assumptions)."""
    daily: Dict[date, float] = {}

    for activity in activities:
        if activity.start_time is None:
            continue
        d = activity.start_time.date()
        ftp = rider_history.get_effective("ftp", d)
        activity_tss = tss(activity.normalized_power, ftp, activity.moving_time_s)
        daily[d] = daily.get(d, 0.0) + (activity_tss or 0.0)

    return daily


def compute_ctl_atl_tsb(
    daily_tss: Dict[date, float],
    start_date: Optional[date],
    end_date: date,
    ctl_days: int = config.CTL_DAYS,
    atl_days: int = config.ATL_DAYS,
) -> List[Dict]:
    """Day-by-day CTL/ATL/TSB. Seeded from 0 at the first day with any TSS data."""
    if not daily_tss:
        return []

    first_date = min(daily_tss.keys())
    ctl, atl = 0.0, 0.0
    points = []

    d = first_date
    while d <= end_date:
        tss_today = daily_tss.get(d, 0.0)
        ctl += (tss_today - ctl) / ctl_days
        atl += (tss_today - atl) / atl_days

        if start_date is None or d >= start_date:
            points.append(
                {
                    "date": d.isoformat(),
                    "tss": round(tss_today, 1),
                    "ctl": round(ctl, 1),
                    "atl": round(atl, 1),
                    "tsb": round(ctl - atl, 1),
                }
            )
        d += timedelta(days=1)

    return points


def monotony_strain(daily_tss: Dict[date, float], week_ending: date) -> Optional[Dict]:
    """Foster monotony/strain over the 7 days ending on week_ending (inclusive)."""
    days = [week_ending - timedelta(days=i) for i in range(7)]
    values = [daily_tss.get(d, 0.0) for d in days]

    weekly_total = sum(values)
    avg_daily = mean(values)
    try:
        sd = stdev(values)
    except StatisticsError:
        sd = 0.0

    monotony = avg_daily / sd if sd > 0 else None
    strain = weekly_total * monotony if monotony is not None else None

    return {
        "weekly_tss": round(weekly_total, 1),
        "avg_daily_tss": round(avg_daily, 1),
        "monotony": round(monotony, 2) if monotony is not None else None,
        "strain": round(strain, 1) if strain is not None else None,
    }
