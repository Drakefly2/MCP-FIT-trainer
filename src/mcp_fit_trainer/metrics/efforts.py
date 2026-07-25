"""Effort/sprint detection.

Design assumption (specs.md leaves thresholds unspecified): a contiguous run
of power >= EFFORT_SURGE_FTP_RATIO * FTP is a "surge" if long enough, and
escalates to a "sprint" if peak power also crosses EFFORT_SPRINT_FTP_RATIO.
Runs separated by a dip shorter than EFFORT_MERGE_GAP_S are merged. Computed
at query time (depends on FTP-at-date), never cached.
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import mean
from typing import Dict, List, Optional

from .. import config


@dataclass
class EffortSegment:
    kind: str  # "surge" | "sprint"
    start_index: int
    duration_s: int
    avg_power_w: float
    peak_power_w: float

    def to_dict(self) -> Dict:
        return {
            "kind": self.kind,
            "start_index": self.start_index,
            "duration_s": self.duration_s,
            "avg_power_w": round(self.avg_power_w, 0),
            "peak_power_w": round(self.peak_power_w, 0),
        }


def detect_efforts(
    power_moving: List[Optional[float]],
    ftp_w: Optional[float],
    surge_ratio: float = config.EFFORT_SURGE_FTP_RATIO,
    surge_min_s: float = config.EFFORT_SURGE_MIN_DURATION_S,
    sprint_ratio: float = config.EFFORT_SPRINT_FTP_RATIO,
    sprint_min_s: float = config.EFFORT_SPRINT_MIN_DURATION_S,
    merge_gap_s: float = config.EFFORT_MERGE_GAP_S,
) -> Optional[List[EffortSegment]]:
    if ftp_w is None or ftp_w <= 0:
        return None

    valid = [(i, p) for i, p in enumerate(power_moving) if p is not None]
    if not valid:
        return None

    threshold = ftp_w * surge_ratio

    runs: List[List[tuple]] = []
    current: List[tuple] = []
    last_above_idx: Optional[int] = None

    for i, p in valid:
        if p >= threshold:
            if current and last_above_idx is not None and (i - last_above_idx) > merge_gap_s:
                runs.append(current)
                current = []
            current.append((i, p))
            last_above_idx = i

    if current:
        runs.append(current)

    segments = []
    for run in runs:
        duration = run[-1][0] - run[0][0] + 1
        powers = [p for _, p in run]
        avg_p = mean(powers)
        peak_p = max(powers)

        if peak_p >= ftp_w * sprint_ratio and duration >= sprint_min_s:
            kind = "sprint"
        elif duration >= surge_min_s:
            kind = "surge"
        else:
            continue

        segments.append(
            EffortSegment(kind=kind, start_index=run[0][0], duration_s=duration, avg_power_w=avg_p, peak_power_w=peak_p)
        )

    return segments
