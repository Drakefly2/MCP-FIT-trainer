"""Power metrics: normalized power, power curve (MMP), IF/TSS, kilojoules.

IF/TSS are intentionally NOT cached anywhere — always computed from a cached
NP and the FTP effective at the activity's date, so correcting historical FTP
never requires cache invalidation (see specs.md section B).
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .. import config


def best_average(values: List[Optional[float]], window_s: int) -> Optional[float]:
    """Best average value sustained over a window of window_s samples (1Hz).

    Missing samples (None) within the window are treated as 0, a small
    conservative simplification for the rare case a gap survives resampling
    (e.g. the power sensor was absent for the whole recording).
    """
    if not values or all(v is None for v in values):
        return None

    n = len(values)
    if n < window_s:
        return None

    filled = [v if v is not None else 0.0 for v in values]

    window_sum = sum(filled[:window_s])
    best = window_sum
    for i in range(window_s, n):
        window_sum += filled[i] - filled[i - window_s]
        if window_sum > best:
            best = window_sum

    return best / window_s


def power_curve(
    power_moving: List[Optional[float]],
    durations_s: List[int] = config.POWER_CURVE_DURATIONS_S,
) -> Dict[int, Optional[float]]:
    """Best average power per standard duration (the MMP curve for one activity)."""
    return {d: best_average(power_moving, d) for d in durations_s}


def normalized_power(power_moving: List[Optional[float]]) -> Optional[float]:
    """Normalized Power: 30s rolling average, fourth-power mean, fourth root."""
    valid = [p for p in power_moving if p is not None]

    if len(valid) < 30:
        return None

    window = 30
    rolling_avg = [
        sum(valid[i : i + window]) / window for i in range(len(valid) - window + 1)
    ]

    if not rolling_avg:
        return None

    fourth_power_avg = sum(x**4 for x in rolling_avg) / len(rolling_avg)
    return fourth_power_avg**0.25


def intensity_factor(np_w: Optional[float], ftp_w: Optional[float]) -> Optional[float]:
    if np_w is None or ftp_w is None or ftp_w <= 0:
        return None
    return np_w / ftp_w


def tss(np_w: Optional[float], ftp_w: Optional[float], moving_time_s: Optional[float]) -> Optional[float]:
    if_ = intensity_factor(np_w, ftp_w)
    if if_ is None or moving_time_s is None:
        return None
    return (moving_time_s * np_w * if_) / (ftp_w * 3600) * 100


def kilojoules(power_moving: List[Optional[float]]) -> Optional[float]:
    """Work in kJ, assuming 1Hz samples (1 sample = 1 joule per watt)."""
    valid = [p for p in power_moving if p is not None]
    if not valid:
        return None
    return sum(valid) / 1000.0
