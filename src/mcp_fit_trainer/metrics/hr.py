"""Heart rate metrics: Pw:HR decoupling (cardiac drift on steady endurance efforts)."""

from __future__ import annotations

from statistics import mean
from typing import List, Optional

from .. import config


def hr_decoupling(
    power_moving: List[Optional[float]],
    hr_moving: List[Optional[float]],
    min_duration_s: float = config.HR_DECOUPLING_MIN_DURATION_S,
) -> Optional[float]:
    """% drift in power:HR ratio between the first and second half of the activity.

    Positive = HR climbed relative to power in the second half (cardiac drift /
    fatigue signal). None if the activity is too short or power/HR are absent.
    """
    pairs = [(p, h) for p, h in zip(power_moving, hr_moving) if p is not None and h is not None]

    if len(pairs) < min_duration_s:
        return None

    half = len(pairs) // 2
    first, second = pairs[:half], pairs[half:]

    avg_p1, avg_h1 = mean(p for p, _ in first), mean(h for _, h in first)
    avg_p2, avg_h2 = mean(p for p, _ in second), mean(h for _, h in second)

    if avg_h1 <= 0 or avg_h2 <= 0:
        return None

    ratio1, ratio2 = avg_p1 / avg_h1, avg_p2 / avg_h2
    if ratio1 == 0:
        return None

    # Power:HR ratio falling in the second half means HR climbed relative to
    # power (cardiac drift) — report that as a positive number.
    return (ratio1 - ratio2) / ratio1 * 100.0
