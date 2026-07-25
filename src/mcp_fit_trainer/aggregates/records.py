"""Personal records: derived on demand from cached per-activity power curves.

No separate "PR event" persistence — always consistent even if activities
are re-imported out of order.
"""

from __future__ import annotations

from typing import Dict, Iterable, List

from ..parsing import ActivityDetail


def all_time_records(activities: Iterable[ActivityDetail]) -> Dict:
    activities = list(activities)

    best_power: Dict[int, float] = {}
    holder: Dict[int, str] = {}
    for activity in activities:
        for duration, watts in activity.power_curve.items():
            if watts is not None and (duration not in best_power or watts > best_power[duration]):
                best_power[duration] = watts
                holder[duration] = activity.id

    def _best_by(key):
        candidates = [a for a in activities if key(a)]
        return max(candidates, key=key, default=None)

    best_distance = _best_by(lambda a: a.total_distance or 0)
    best_elevation = _best_by(lambda a: a.total_ascent or 0)

    return {
        "power_curve": {
            str(d): {"watts": round(w, 0), "activity_id": holder[d]} for d, w in sorted(best_power.items())
        },
        "longest_distance_km": (
            {"value": round(best_distance.total_distance / 1000, 1), "activity_id": best_distance.id}
            if best_distance
            else None
        ),
        "most_elevation_m": (
            {"value": round(best_elevation.total_ascent, 0), "activity_id": best_elevation.id}
            if best_elevation
            else None
        ),
    }


def prs_set_by_activity(activity: ActivityDetail, prior_activities: Iterable[ActivityDetail]) -> List[int]:
    """Durations for which `activity` sets a new all-time best, given prior history."""
    prior_best: Dict[int, float] = {}
    for other in prior_activities:
        if other.id == activity.id:
            continue
        for duration, watts in other.power_curve.items():
            if watts is not None and (duration not in prior_best or watts > prior_best[duration]):
                prior_best[duration] = watts

    return sorted(
        duration
        for duration, watts in activity.power_curve.items()
        if watts is not None and (duration not in prior_best or watts > prior_best[duration])
    )
