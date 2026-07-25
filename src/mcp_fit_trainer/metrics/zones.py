"""Configurable power/HR zone boundaries and time-in-zone distribution."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .. import config

ZoneDefs = List[Tuple[str, float, Optional[float]]]  # (name, lower_fraction, upper_fraction)
Zones = List[Tuple[str, float, Optional[float]]]  # (name, lower_absolute, upper_absolute)


def build_zones(reference_value: float, zone_defs: ZoneDefs) -> Zones:
    """Turn fractional zone boundaries into absolute values for a given FTP/HRmax."""
    return [
        (name, lower * reference_value, (upper * reference_value if upper is not None else None))
        for name, lower, upper in zone_defs
    ]


def build_power_zones(ftp_w: float, zone_defs: ZoneDefs = config.DEFAULT_POWER_ZONES) -> Zones:
    return build_zones(ftp_w, zone_defs)


def build_hr_zones(hr_max_bpm: float, zone_defs: ZoneDefs = config.DEFAULT_HR_ZONES) -> Zones:
    return build_zones(hr_max_bpm, zone_defs)


def zone_time_distribution(
    stream_moving: List[Optional[float]], zones: Zones
) -> Optional[Dict[str, float]]:
    """% of moving time spent in each zone."""
    valid = [v for v in stream_moving if v is not None]
    if not valid:
        return None

    total = len(valid)
    counts = {name: 0 for name, _, _ in zones}

    for v in valid:
        for name, lower, upper in zones:
            if v >= lower and (upper is None or v < upper):
                counts[name] += 1
                break

    return {k: round(v / total * 100, 1) for k, v in counts.items()}
