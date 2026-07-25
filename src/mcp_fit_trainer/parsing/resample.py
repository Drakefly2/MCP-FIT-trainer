"""Smart recording: never assume a uniform sample rate.

Short gaps between consecutive timestamps are linearly interpolated; long
gaps are treated as a pause (device stopped/auto-paused) and excluded from
moving time rather than interpolated. See specs.md section A.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional

from .. import config


@dataclass
class ResampledActivity:
    """1Hz streams covering moving time only, plus timing summary."""

    streams: Dict[str, List[Optional[float]]]
    moving_time_s: float
    elapsed_time_s: float


def detect_intervals(timestamps: List[datetime]) -> List[float]:
    """Return the gap in seconds between each pair of consecutive timestamps."""
    return [
        (timestamps[i + 1] - timestamps[i]).total_seconds()
        for i in range(len(timestamps) - 1)
    ]


def resample_activity(
    timestamps: List[datetime],
    streams: Dict[str, List[Optional[float]]],
    short_gap_max_s: float = config.GAP_INTERPOLATION_MAX_S,
) -> ResampledActivity:
    """Resample streams to 1Hz over moving time, excluding long pauses.

    Gaps <= short_gap_max_s are linearly interpolated at 1s steps. Gaps
    longer than that are treated as a pause: not interpolated, and their
    duration is excluded from moving_time_s (but still counted in
    elapsed_time_s, which spans the whole recording).
    """
    if not timestamps:
        return ResampledActivity(streams={name: [] for name in streams}, moving_time_s=0.0, elapsed_time_s=0.0)

    stream_names = list(streams.keys())
    out: Dict[str, List[Optional[float]]] = {name: [streams[name][0]] for name in stream_names}
    moving_time_s = 0.0
    n = len(timestamps)

    for i in range(n - 1):
        delta = (timestamps[i + 1] - timestamps[i]).total_seconds()

        if delta <= 0:
            # Duplicate or out-of-order timestamp: ignore, keep prior sample.
            continue

        if delta <= short_gap_max_s:
            steps = max(round(delta), 1)
            for step in range(1, steps + 1):
                frac = step / steps
                for name in stream_names:
                    v0 = streams[name][i]
                    v1 = streams[name][i + 1]
                    if v0 is None or v1 is None:
                        out[name].append(v1 if step == steps else None)
                    else:
                        out[name].append(v0 + (v1 - v0) * frac)
            moving_time_s += delta
        else:
            # Pause: resume fresh from the next raw sample, no interpolation,
            # not counted as moving time.
            for name in stream_names:
                out[name].append(streams[name][i + 1])

    elapsed_time_s = (timestamps[-1] - timestamps[0]).total_seconds()

    return ResampledActivity(streams=out, moving_time_s=moving_time_s, elapsed_time_s=elapsed_time_s)
