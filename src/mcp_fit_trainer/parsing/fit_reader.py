"""FIT file parser - extracts activity data and per-activity metrics from .fit files."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import fitdecode

from .. import config
from ..metrics.cadence import cadence_distribution
from ..metrics.hr import hr_decoupling
from ..metrics.pedaling_dynamics import PedalingDynamics, compute_pedaling_dynamics
from ..metrics.power import kilojoules, normalized_power, power_curve
from .resample import resample_activity

logger = logging.getLogger(__name__)

_PEDALING_FIELDS = (
    "left_right_balance",
    "left_torque_effectiveness",
    "right_torque_effectiveness",
    "left_pedal_smoothness",
    "right_pedal_smoothness",
)

_RPE_CANDIDATE_NAMES = ("rpe", "perceived_exertion")


@dataclass
class ActivitySummary:
    """Summary of a cycling activity."""

    id: str
    file_path: str
    sport: str
    start_time: Optional[datetime]
    total_elapsed_time: Optional[float]  # seconds, raw session field (see elapsed_time_s for the reliable one)
    total_timer_time: Optional[float]  # seconds, raw session field (see moving_time_s for the reliable one)
    total_distance: Optional[float]  # meters
    total_ascent: Optional[float]  # meters
    avg_speed: Optional[float]  # m/s
    max_speed: Optional[float]  # m/s
    avg_power: Optional[float]  # watts
    max_power: Optional[float]  # watts
    normalized_power: Optional[float]  # watts
    avg_heart_rate: Optional[float]  # bpm
    max_heart_rate: Optional[float]  # bpm
    avg_cadence: Optional[float]  # rpm
    total_calories: Optional[float]
    indoor: bool = False

    # Computed from record timestamps directly (smart recording), preferred
    # over the raw session fields above for anything duration-sensitive.
    moving_time_s: Optional[float] = None
    elapsed_time_s: Optional[float] = None

    rpe: Optional[float] = None
    kilojoules: Optional[float] = None
    hr_decoupling_pct: Optional[float] = None
    cadence_distribution: Optional[Dict[str, float]] = None
    power_curve: Dict[int, Optional[float]] = field(default_factory=dict)
    pedaling: Optional[PedalingDynamics] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to JSON-serializable dict."""
        duration_s = self.elapsed_time_s if self.elapsed_time_s is not None else self.total_elapsed_time
        moving_s = self.moving_time_s if self.moving_time_s is not None else self.total_timer_time

        return {
            "id": self.id,
            "sport": self.sport,
            "start_time": self.start_time.isoformat() if self.start_time else None,
            "duration_seconds": duration_s,
            "moving_time_seconds": moving_s,
            "distance_km": round(self.total_distance / 1000, 2) if self.total_distance else None,
            "elevation_gain_m": round(self.total_ascent, 0) if self.total_ascent else None,
            "avg_speed_kmh": round(self.avg_speed * 3.6, 1) if self.avg_speed else None,
            "max_speed_kmh": round(self.max_speed * 3.6, 1) if self.max_speed else None,
            "avg_power_w": round(self.avg_power, 0) if self.avg_power else None,
            "max_power_w": round(self.max_power, 0) if self.max_power else None,
            "normalized_power_w": round(self.normalized_power, 0) if self.normalized_power else None,
            "avg_hr_bpm": round(self.avg_heart_rate, 0) if self.avg_heart_rate else None,
            "max_hr_bpm": round(self.max_heart_rate, 0) if self.max_heart_rate else None,
            "avg_cadence_rpm": round(self.avg_cadence, 0) if self.avg_cadence else None,
            "calories": round(self.total_calories, 0) if self.total_calories else None,
            "indoor": self.indoor,
            "rpe": self.rpe,
            "kilojoules": round(self.kilojoules, 0) if self.kilojoules is not None else None,
            "hr_decoupling_pct": round(self.hr_decoupling_pct, 1) if self.hr_decoupling_pct is not None else None,
            "cadence_distribution": self.cadence_distribution,
            "power_curve": {str(d): (round(w, 0) if w is not None else None) for d, w in self.power_curve.items()},
            "pedaling_dynamics": self.pedaling.to_dict() if self.pedaling and not self.pedaling.is_empty() else None,
        }


@dataclass
class ActivityDetail(ActivitySummary):
    """Detailed activity with optional streams."""

    power_stream: List[Optional[int]] = field(default_factory=list)
    hr_stream: List[Optional[int]] = field(default_factory=list)
    cadence_stream: List[Optional[int]] = field(default_factory=list)
    speed_stream: List[Optional[float]] = field(default_factory=list)
    altitude_stream: List[Optional[float]] = field(default_factory=list)
    timestamp_stream: List[Optional[datetime]] = field(default_factory=list)

    def to_dict(self, include_streams: bool = False) -> Dict[str, Any]:
        """Convert to JSON-serializable dict."""
        result = super().to_dict()
        if include_streams:
            result["streams"] = {
                "power": self.power_stream if self.power_stream else None,
                "heart_rate": self.hr_stream if self.hr_stream else None,
                "cadence": self.cadence_stream if self.cadence_stream else None,
                "speed": self.speed_stream if self.speed_stream else None,
                "altitude": self.altitude_stream if self.altitude_stream else None,
                "timestamp": [t.isoformat() if t else None for t in self.timestamp_stream] or None,
            }
        return result

    def to_cache_dict(self) -> Dict[str, Any]:
        """Serialize with full precision / SI units, for SQLite cache storage.

        Distinct from to_dict(), which rounds and converts units for display.
        """
        return {
            "_schema_version": config.CACHE_SCHEMA_VERSION,
            "id": self.id,
            "file_path": self.file_path,
            "sport": self.sport,
            "start_time": self.start_time.isoformat() if self.start_time else None,
            "total_elapsed_time": self.total_elapsed_time,
            "total_timer_time": self.total_timer_time,
            "total_distance": self.total_distance,
            "total_ascent": self.total_ascent,
            "avg_speed": self.avg_speed,
            "max_speed": self.max_speed,
            "avg_power": self.avg_power,
            "max_power": self.max_power,
            "normalized_power": self.normalized_power,
            "avg_heart_rate": self.avg_heart_rate,
            "max_heart_rate": self.max_heart_rate,
            "avg_cadence": self.avg_cadence,
            "total_calories": self.total_calories,
            "indoor": self.indoor,
            "moving_time_s": self.moving_time_s,
            "elapsed_time_s": self.elapsed_time_s,
            "rpe": self.rpe,
            "kilojoules": self.kilojoules,
            "hr_decoupling_pct": self.hr_decoupling_pct,
            "cadence_distribution": self.cadence_distribution,
            "power_curve": {str(d): w for d, w in self.power_curve.items()},
            "pedaling": self.pedaling.to_dict() if self.pedaling else None,
            "power_stream": self.power_stream,
            "hr_stream": self.hr_stream,
            "cadence_stream": self.cadence_stream,
            "speed_stream": self.speed_stream,
            "altitude_stream": self.altitude_stream,
            "timestamp_stream": [t.isoformat() if t else None for t in self.timestamp_stream],
        }

    @classmethod
    def from_cache_dict(cls, d: Dict[str, Any]) -> "ActivityDetail":
        """Reconstruct an ActivityDetail from to_cache_dict() output.

        Raises ValueError if the cached schema version doesn't match the
        current one — callers should treat that as a cache miss.
        """
        if d.get("_schema_version") != config.CACHE_SCHEMA_VERSION:
            raise ValueError("stale cache schema version")

        start_time = datetime.fromisoformat(d["start_time"]) if d.get("start_time") else None
        pedaling_dict = d.get("pedaling")
        pedaling = PedalingDynamics(**pedaling_dict) if pedaling_dict else None
        power_curve_dict = {int(k): v for k, v in (d.get("power_curve") or {}).items()}
        timestamp_stream = [datetime.fromisoformat(t) if t else None for t in (d.get("timestamp_stream") or [])]

        return cls(
            id=d["id"],
            file_path=d["file_path"],
            sport=d["sport"],
            start_time=start_time,
            total_elapsed_time=d.get("total_elapsed_time"),
            total_timer_time=d.get("total_timer_time"),
            total_distance=d.get("total_distance"),
            total_ascent=d.get("total_ascent"),
            avg_speed=d.get("avg_speed"),
            max_speed=d.get("max_speed"),
            avg_power=d.get("avg_power"),
            max_power=d.get("max_power"),
            normalized_power=d.get("normalized_power"),
            avg_heart_rate=d.get("avg_heart_rate"),
            max_heart_rate=d.get("max_heart_rate"),
            avg_cadence=d.get("avg_cadence"),
            total_calories=d.get("total_calories"),
            indoor=d.get("indoor", False),
            moving_time_s=d.get("moving_time_s"),
            elapsed_time_s=d.get("elapsed_time_s"),
            rpe=d.get("rpe"),
            kilojoules=d.get("kilojoules"),
            hr_decoupling_pct=d.get("hr_decoupling_pct"),
            cadence_distribution=d.get("cadence_distribution"),
            power_curve=power_curve_dict,
            pedaling=pedaling,
            power_stream=d.get("power_stream") or [],
            hr_stream=d.get("hr_stream") or [],
            cadence_stream=d.get("cadence_stream") or [],
            speed_stream=d.get("speed_stream") or [],
            altitude_stream=d.get("altitude_stream") or [],
            timestamp_stream=timestamp_stream,
        )


def _get_field_value(frame: fitdecode.FitDataMessage, field_name: str, default=None):
    """Safely get a field value from a FIT data message."""
    try:
        field_ = frame.get_field(field_name)
        return field_.value if field_ else default
    except (KeyError, AttributeError):
        return default


def _find_rpe(session_data: Dict[str, Any], session_frame: fitdecode.FitDataMessage) -> Optional[float]:
    for name in _RPE_CANDIDATE_NAMES:
        if name in session_data and session_data[name] is not None:
            return session_data[name]
    # Fallback: some Garmin Connect-entered RPE values land in developer
    # fields with slightly different names — scan for anything RPE-shaped.
    for f in session_frame.fields:
        lname = f.name.lower()
        if ("rpe" in lname or "perceived_exertion" in lname) and f.value is not None:
            return f.value
    return None


def _is_indoor(session_data: Dict[str, Any], has_gps: bool) -> bool:
    """Determine if activity is indoor based on sport/sub_sport or GPS absence."""
    sub_sport = session_data.get("sub_sport", "")
    sport = session_data.get("sport", "")

    indoor_keywords = ["indoor", "virtual", "trainer", "stationary"]

    if sub_sport and any(kw in str(sub_sport).lower() for kw in indoor_keywords):
        return True
    if sport and any(kw in str(sport).lower() for kw in indoor_keywords):
        return True

    # Fallback: no GPS data suggests indoor
    return not has_gps


def parse_fit_file(file_path: Path) -> Optional[ActivityDetail]:
    """Parse a .fit file and return activity data with per-activity metrics."""
    try:
        session_data: Dict[str, Any] = {}
        session_frame: Optional[fitdecode.FitDataMessage] = None
        records: List[Dict[str, Any]] = []
        has_gps = False

        with fitdecode.FitReader(str(file_path)) as fit:
            for frame in fit:
                if not isinstance(frame, fitdecode.FitDataMessage):
                    continue

                if frame.name == "session":
                    session_frame = frame
                    for f in frame.fields:
                        session_data[f.name] = f.value

                elif frame.name == "record":
                    rec = {}
                    for f in frame.fields:
                        rec[f.name] = f.value
                        if f.name in ("position_lat", "position_long") and f.value:
                            has_gps = True
                    records.append(rec)

        if not session_data:
            return None

        # Raw, record-aligned streams (may contain gaps) — used for the
        # "include_streams" API output.
        power_stream = [r.get("power") for r in records]
        hr_stream = [r.get("heart_rate") for r in records]
        cadence_stream = [r.get("cadence") for r in records]
        speed_stream = [r.get("speed") for r in records]
        altitude_stream = [r.get("altitude") for r in records]
        timestamp_stream = [r.get("timestamp") for r in records]

        # Smart recording: resample to 1Hz over moving time only, excluding
        # long gaps (pauses) rather than interpolating them.
        moving_time_s: Optional[float] = None
        elapsed_time_s: Optional[float] = None
        power_moving: List[Optional[float]] = power_stream
        hr_moving: List[Optional[float]] = hr_stream
        cadence_moving: List[Optional[float]] = cadence_stream

        clean_timestamps = [t for t in timestamp_stream if t is not None]
        if len(clean_timestamps) == len(timestamp_stream) and len(clean_timestamps) >= 2:
            resampled = resample_activity(
                timestamp_stream,
                {"power": power_stream, "heart_rate": hr_stream, "cadence": cadence_stream},
            )
            moving_time_s = resampled.moving_time_s
            elapsed_time_s = resampled.elapsed_time_s
            power_moving = resampled.streams["power"]
            hr_moving = resampled.streams["heart_rate"]
            cadence_moving = resampled.streams["cadence"]

        np_value = normalized_power(power_moving)
        curve = power_curve(power_moving)
        kj = kilojoules(power_moving)
        decoupling = hr_decoupling(power_moving, hr_moving)
        cadence_dist = cadence_distribution(cadence_moving)
        pedaling = compute_pedaling_dynamics(records)
        rpe = _find_rpe(session_data, session_frame) if session_frame is not None else None

        activity_id = file_path.stem

        return ActivityDetail(
            id=activity_id,
            file_path=str(file_path),
            sport=str(session_data.get("sport", "unknown")),
            start_time=session_data.get("start_time"),
            total_elapsed_time=session_data.get("total_elapsed_time"),
            total_timer_time=session_data.get("total_timer_time"),
            total_distance=session_data.get("total_distance"),
            total_ascent=session_data.get("total_ascent"),
            avg_speed=session_data.get("avg_speed"),
            max_speed=session_data.get("max_speed"),
            avg_power=session_data.get("avg_power"),
            max_power=session_data.get("max_power"),
            normalized_power=np_value,
            avg_heart_rate=session_data.get("avg_heart_rate"),
            max_heart_rate=session_data.get("max_heart_rate"),
            avg_cadence=session_data.get("avg_cadence"),
            total_calories=session_data.get("total_calories"),
            indoor=_is_indoor(session_data, has_gps),
            moving_time_s=moving_time_s,
            elapsed_time_s=elapsed_time_s,
            rpe=rpe,
            kilojoules=kj,
            hr_decoupling_pct=decoupling,
            cadence_distribution=cadence_dist,
            power_curve=curve,
            pedaling=pedaling,
            power_stream=power_stream,
            hr_stream=hr_stream,
            cadence_stream=cadence_stream,
            speed_stream=speed_stream,
            altitude_stream=altitude_stream,
            timestamp_stream=timestamp_stream,
        )

    except Exception as e:
        # Robustness: corrupted files don't crash the server.
        logger.warning("Error parsing %s: %s", file_path, e)
        return None


def scan_fit_directory(directory: Path) -> List[Path]:
    """Recursively scan a directory for .fit files."""
    if not directory.exists():
        return []
    return sorted(directory.rglob("*.fit"), key=lambda p: p.stat().st_mtime, reverse=True)
