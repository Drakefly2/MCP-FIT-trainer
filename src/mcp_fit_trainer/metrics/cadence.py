"""Cadence distribution: % of moving time spent in each rpm bucket."""

from __future__ import annotations

from typing import Dict, List, Optional


def cadence_distribution(
    cadence_moving: List[Optional[float]], bin_width: int = 10
) -> Optional[Dict[str, float]]:
    valid = [c for c in cadence_moving if c is not None and c > 0]
    if not valid:
        return None

    total = len(valid)
    buckets: Dict[str, int] = {}
    for c in valid:
        lower = int(c // bin_width) * bin_width
        key = f"{lower}-{lower + bin_width - 1}"
        buckets[key] = buckets.get(key, 0) + 1

    return {k: round(v / total * 100, 1) for k, v in sorted(buckets.items())}
