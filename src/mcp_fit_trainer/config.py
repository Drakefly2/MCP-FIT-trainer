"""Central configuration: paths, zones, thresholds. All overridable via env vars."""

from __future__ import annotations

import os
from pathlib import Path

# --- Paths -------------------------------------------------------------

FIT_DATA_DIR = Path(os.environ.get("FIT_DATA_DIR", Path.home() / "Documents" / "fit_files"))

CACHE_DB_PATH = Path(
    os.environ.get("FIT_CACHE_PATH", Path.home() / ".cache" / "mcp-fit-trainer" / "activities.sqlite3")
)

# Durable store (rider_metrics_history): deliberately NOT under ~/.cache, so a
# reset of the disposable activities cache can never touch it.
RIDER_HISTORY_DB_PATH = Path(
    os.environ.get(
        "RIDER_HISTORY_DB_PATH",
        Path.home() / ".local" / "share" / "mcp-fit-trainer" / "rider_history.sqlite3",
    )
)

RIDER_HISTORY_YAML_PATH = Path(
    os.environ.get("RIDER_HISTORY_YAML_PATH", Path.home() / ".config" / "mcp-fit-trainer" / "rider_history.yaml")
)

# Durable store for Garmin Connect's own derived metrics (VO2max, training
# status, etc.) — separate from rider_metrics_history since these are
# external snapshots, not rider-owned source-of-truth values.
GARMIN_METRICS_DB_PATH = Path(
    os.environ.get(
        "GARMIN_METRICS_DB_PATH",
        Path.home() / ".local" / "share" / "mcp-fit-trainer" / "garmin_metrics.sqlite3",
    )
)

# --- Power curve ---------------------------------------------------------

# Standard durations (seconds) for the per-activity / aggregate power curve.
POWER_CURVE_DURATIONS_S = [1, 5, 15, 60, 300, 1200, 3600]

# --- Smart recording / resampling ----------------------------------------

# Gaps <= this many seconds are linearly interpolated; longer gaps are
# treated as a pause and excluded from moving time (not interpolated).
GAP_INTERPOLATION_MAX_S = 15.0

# --- Power / HR zones (defaults, configurable) ----------------------------

# 7-zone Coggan-style model, as fractions of FTP. Each tuple is (lower, upper);
# upper=None means unbounded.
DEFAULT_POWER_ZONES = [
    ("Z1_recovery", 0.0, 0.55),
    ("Z2_endurance", 0.55, 0.75),
    ("Z3_tempo", 0.75, 0.90),
    ("Z4_threshold", 0.90, 1.05),
    ("Z5_vo2max", 1.05, 1.20),
    ("Z6_anaerobic", 1.20, 1.50),
    ("Z7_neuromuscular", 1.50, None),
]

# 5-zone model, as fractions of HR max.
DEFAULT_HR_ZONES = [
    ("Z1_recovery", 0.0, 0.68),
    ("Z2_endurance", 0.68, 0.83),
    ("Z3_tempo", 0.83, 0.94),
    ("Z4_threshold", 0.94, 1.05),
    ("Z5_vo2max", 1.05, None),
]

# --- Training load (CTL/ATL/TSB) -----------------------------------------

CTL_DAYS = 42
ATL_DAYS = 7

# --- HR decoupling (Pw:HR drift) ------------------------------------------

HR_DECOUPLING_MIN_DURATION_S = 1200.0  # 20 minutes

# --- Effort / sprint detection (design assumption, see specs.md) ----------

EFFORT_SURGE_FTP_RATIO = 1.20
EFFORT_SURGE_MIN_DURATION_S = 30.0
EFFORT_SPRINT_FTP_RATIO = 1.50
EFFORT_SPRINT_MIN_DURATION_S = 5.0
EFFORT_MERGE_GAP_S = 5.0

# --- Rider profile classification (design assumption, see specs.md) -------

# Reference W/kg per duration, used as a denominator to compare a rider's
# relative dominance across sprint/punch/rouleur/climber axes. Rough
# trained-amateur benchmarks, not a validated power-profile chart.
RIDER_PROFILE_REFERENCE_WKG = {
    "sprint_5s": 14.0,
    "puncheur_1min": 7.0,
    "rouleur_5min": 5.5,
    "grimpeur_ftp": 4.0,
}

# --- Period resolution ------------------------------------------------

SEASON_START_MONTH = 3  # March (northern hemisphere cycling season)

# --- Cache schema version ---------------------------------------------

# Bump whenever ActivityDetail.to_cache_dict()'s shape changes; older cached
# rows are treated as a cache miss and re-parsed.
CACHE_SCHEMA_VERSION = 2
