"""MCP server for cycling coach - exposes FIT file analysis tools."""

from __future__ import annotations

import json
import logging
import sys
from datetime import date
from typing import Optional

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from . import config
from .aggregates.mmp import mmp_for_period
from .aggregates.pedaling_evolution import pedaling_dynamics_series
from .aggregates.period import resolve_period
from .aggregates.profile import compute_rider_profile
from .aggregates.records import all_time_records, prs_set_by_activity
from .aggregates.training_load import compute_ctl_atl_tsb, daily_tss_series, monotony_strain
from .aggregates.volume import volume_by_period
from .metrics.efforts import detect_efforts
from .metrics.power import intensity_factor, tss as compute_tss
from .metrics.zones import build_hr_zones, build_power_zones, zone_time_distribution
from .parsing import ActivityDetail, parse_fit_file, scan_fit_directory
from .storage import ActivityCache
from .storage.garmin_metrics import VALID_METRICS as GARMIN_METRIC_NAMES, GarminMetricsHistory
from .storage.rider_history import RiderHistory

logging.basicConfig(level=logging.INFO, stream=sys.stderr)
logger = logging.getLogger(__name__)

FIT_DATA_DIR = config.FIT_DATA_DIR

_cache = ActivityCache(config.CACHE_DB_PATH)
_rider_history = RiderHistory(config.RIDER_HISTORY_DB_PATH, config.RIDER_HISTORY_YAML_PATH)
_garmin_metrics = GarminMetricsHistory(config.GARMIN_METRICS_DB_PATH)

_activities_cache: dict[str, ActivityDetail] = {}
_activities_loaded = False


def _ensure_activities_loaded() -> None:
    """Load activities into the in-memory index, parsing only new/changed files."""
    global _activities_cache, _activities_loaded

    if _activities_loaded:
        return

    fit_files = scan_fit_directory(FIT_DATA_DIR)

    for fit_path in fit_files:
        activity_id = fit_path.stem
        mtime = fit_path.stat().st_mtime

        cached_mtime = _cache.get_mtime(activity_id)
        if cached_mtime is not None and cached_mtime == mtime:
            cached_activity = _cache.get(activity_id)
            if cached_activity:
                _activities_cache[activity_id] = cached_activity
                continue

        activity = parse_fit_file(fit_path)
        if activity:
            _cache.upsert(activity, mtime)
            _activities_cache[activity.id] = activity

    _activities_loaded = True


def _all_activities() -> list[ActivityDetail]:
    _ensure_activities_loaded()
    return list(_activities_cache.values())


def _ftp_at(d: date) -> Optional[float]:
    return _rider_history.get_effective("ftp", d)


def _hr_max_at(d: date) -> Optional[float]:
    return _rider_history.get_effective("fc_max", d)


def _weight_at(d: date) -> Optional[float]:
    return _rider_history.get_effective("poids", d)


def _period_activities(activities: list[ActivityDetail], start_date, end_date) -> list[ActivityDetail]:
    return [
        a
        for a in activities
        if a.start_time
        and (start_date is None or a.start_time.date() >= start_date)
        and a.start_time.date() <= end_date
    ]


def _enrich_activity_dict(
    activity: ActivityDetail, all_activities: list[ActivityDetail], include_streams: bool = False
) -> dict:
    """Activity dict + query-time metrics depending on FTP/HR-max at that date."""
    result = activity.to_dict(include_streams=include_streams)

    activity_date = activity.start_time.date() if activity.start_time else None
    ftp = _ftp_at(activity_date) if activity_date else None
    hr_max = _hr_max_at(activity_date) if activity_date else None

    result["intensity_factor"] = (
        round(intensity_factor(activity.normalized_power, ftp), 2)
        if intensity_factor(activity.normalized_power, ftp) is not None
        else None
    )
    result["tss"] = round(compute_tss(activity.normalized_power, ftp, activity.moving_time_s), 1) if compute_tss(
        activity.normalized_power, ftp, activity.moving_time_s
    ) is not None else None

    result["power_zone_distribution"] = (
        zone_time_distribution(activity.power_stream, build_power_zones(ftp)) if ftp else None
    )
    result["hr_zone_distribution"] = (
        zone_time_distribution(activity.hr_stream, build_hr_zones(hr_max)) if hr_max else None
    )

    efforts = detect_efforts(activity.power_stream, ftp) if ftp else None
    result["efforts"] = [e.to_dict() for e in efforts] if efforts else None

    result["new_prs_duration_s"] = prs_set_by_activity(activity, all_activities)

    return result


def _filter_activities(
    sport: Optional[str] = None,
    period: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    min_duration_minutes: Optional[int] = None,
    indoor: Optional[bool] = None,
    min_normalized_power: Optional[float] = None,
    min_tss: Optional[float] = None,
    max_tss: Optional[float] = None,
    min_if: Optional[float] = None,
    max_if: Optional[float] = None,
    limit: int = 50,
) -> list[dict]:
    """Filter and return activity summaries, optionally by NP/TSS/IF thresholds."""
    activities = _all_activities()

    period_start, period_end = (None, None)
    if period:
        period_start, period_end = resolve_period(period)

    if start_date:
        period_start = date.fromisoformat(start_date)
    if end_date:
        period_end = date.fromisoformat(end_date)

    needs_query_time_metrics = any(
        v is not None for v in (min_tss, max_tss, min_if, max_if)
    )

    results = []

    for activity in activities:
        if sport and activity.sport.lower() != sport.lower():
            continue

        if activity.start_time:
            a_date = activity.start_time.date()
            if period_start and a_date < period_start:
                continue
            if period_end and a_date > period_end:
                continue

        if min_duration_minutes and activity.total_timer_time:
            if activity.total_timer_time < min_duration_minutes * 60:
                continue

        if indoor is not None and activity.indoor != indoor:
            continue

        if min_normalized_power and (activity.normalized_power or 0) < min_normalized_power:
            continue

        if needs_query_time_metrics:
            a_date = activity.start_time.date() if activity.start_time else None
            ftp = _ftp_at(a_date) if a_date else None
            activity_tss = compute_tss(activity.normalized_power, ftp, activity.moving_time_s)
            activity_if = intensity_factor(activity.normalized_power, ftp)

            if min_tss is not None and (activity_tss or 0) < min_tss:
                continue
            if max_tss is not None and (activity_tss if activity_tss is not None else float("inf")) > max_tss:
                continue
            if min_if is not None and (activity_if or 0) < min_if:
                continue
            if max_if is not None and (activity_if if activity_if is not None else float("inf")) > max_if:
                continue

        results.append(activity.to_dict())

        if len(results) >= limit:
            break

    results.sort(key=lambda x: x.get("start_time") or "", reverse=True)

    return results


# Create MCP server
server = Server("mcp-fit-trainer")

_PERIOD_PROPERTY = {
    "type": "string",
    "description": "Period shorthand: '<N>d'/'<N>w'/'<N>m' (e.g. '6w', '3m'), 'season', 'ytd', or 'all'.",
}


@server.list_tools()
async def list_tools() -> list[Tool]:
    """List available tools."""
    return [
        Tool(
            name="list_activities",
            description="List cycling activities with optional filters. Returns summary data for each activity.",
            inputSchema={
                "type": "object",
                "properties": {
                    "sport": {"type": "string", "description": "Filter by sport type (e.g., 'cycling', 'running')"},
                    "period": _PERIOD_PROPERTY,
                    "start_date": {"type": "string", "description": "Filter activities after this date (YYYY-MM-DD)"},
                    "end_date": {"type": "string", "description": "Filter activities before this date (YYYY-MM-DD)"},
                    "min_duration_minutes": {"type": "integer", "description": "Minimum activity duration in minutes"},
                    "indoor": {"type": "boolean", "description": "Filter indoor (true) or outdoor (false) activities"},
                    "limit": {"type": "integer", "description": "Maximum number of activities to return (default: 50)", "default": 50},
                },
            },
        ),
        Tool(
            name="get_activity",
            description="Get detailed data for a specific activity: metrics, power curve, zones, IF/TSS, efforts. Optionally include raw streams.",
            inputSchema={
                "type": "object",
                "properties": {
                    "activity_id": {"type": "string", "description": "The activity ID (filename without .fit extension)"},
                    "include_streams": {"type": "boolean", "description": "Include raw data streams. Default: false", "default": False},
                },
                "required": ["activity_id"],
            },
        ),
        Tool(
            name="get_power_curve",
            description="Get the Mean Maximal Power (MMP) curve for a period: best average power per standard duration.",
            inputSchema={"type": "object", "properties": {"period": _PERIOD_PROPERTY}},
        ),
        Tool(
            name="get_training_load",
            description="Get CTL (fitness)/ATL (fatigue)/TSB (form) for a period, plus monotony/strain for the trailing week.",
            inputSchema={
                "type": "object",
                "properties": {
                    "period": _PERIOD_PROPERTY,
                    "include_daily_series": {"type": "boolean", "description": "Include the full daily CTL/ATL/TSB series. Default: false", "default": False},
                },
            },
        ),
        Tool(
            name="get_rider_profile",
            description="Get current FTP/weight/HR max, W/kg ratios, rider archetype classification, and FTP progression.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="get_power_zone_distribution",
            description="Get % of time spent in each power zone over a period (zones computed from FTP effective at each activity's date).",
            inputSchema={"type": "object", "properties": {"period": _PERIOD_PROPERTY}},
        ),
        Tool(
            name="get_hr_zone_distribution",
            description="Get % of time spent in each heart rate zone over a period.",
            inputSchema={"type": "object", "properties": {"period": _PERIOD_PROPERTY}},
        ),
        Tool(
            name="compare_activities",
            description="Compare two activities side by side, with deltas on key metrics.",
            inputSchema={
                "type": "object",
                "properties": {
                    "activity_id_1": {"type": "string"},
                    "activity_id_2": {"type": "string"},
                },
                "required": ["activity_id_1", "activity_id_2"],
            },
        ),
        Tool(
            name="compare_periods",
            description="Compare volume and training load between two periods.",
            inputSchema={
                "type": "object",
                "properties": {
                    "period_1": _PERIOD_PROPERTY,
                    "period_2": _PERIOD_PROPERTY,
                },
                "required": ["period_1", "period_2"],
            },
        ),
        Tool(
            name="search_activities",
            description="Search activities by rich criteria (sport, period, duration, indoor, normalized power, TSS, IF).",
            inputSchema={
                "type": "object",
                "properties": {
                    "sport": {"type": "string"},
                    "period": _PERIOD_PROPERTY,
                    "start_date": {"type": "string"},
                    "end_date": {"type": "string"},
                    "min_duration_minutes": {"type": "integer"},
                    "indoor": {"type": "boolean"},
                    "min_normalized_power": {"type": "number"},
                    "min_tss": {"type": "number"},
                    "max_tss": {"type": "number"},
                    "min_if": {"type": "number"},
                    "max_if": {"type": "number"},
                    "limit": {"type": "integer", "default": 50},
                },
            },
        ),
        Tool(
            name="get_records",
            description="Get all-time personal records: best power per standard duration, longest distance, most elevation.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="set_ftp",
            description="Set the rider's FTP (functional threshold power), historized by effective date.",
            inputSchema={
                "type": "object",
                "properties": {
                    "value": {"type": "number", "description": "FTP in watts"},
                    "date_effet": {"type": "string", "description": "Effective date (YYYY-MM-DD). Defaults to today."},
                },
                "required": ["value"],
            },
        ),
        Tool(
            name="set_weight",
            description="Set the rider's weight, historized by effective date.",
            inputSchema={
                "type": "object",
                "properties": {
                    "value": {"type": "number", "description": "Weight in kg"},
                    "date_effet": {"type": "string", "description": "Effective date (YYYY-MM-DD). Defaults to today."},
                },
                "required": ["value"],
            },
        ),
        Tool(
            name="set_hr_max",
            description="Set the rider's max heart rate, historized by effective date.",
            inputSchema={
                "type": "object",
                "properties": {
                    "value": {"type": "number", "description": "Max HR in bpm"},
                    "date_effet": {"type": "string", "description": "Effective date (YYYY-MM-DD). Defaults to today."},
                },
                "required": ["value"],
            },
        ),
        Tool(
            name="set_garmin_metric",
            description=(
                "Record a snapshot of a Garmin Connect-computed metric that cannot be derived from .fit parsing "
                "(VO2max, cycling ability level, training status, training effect). Historized by effective date, "
                "like set_ftp/set_weight/set_hr_max. Valid metrics: " + ", ".join(sorted(GARMIN_METRIC_NAMES))
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "metric": {"type": "string", "enum": sorted(GARMIN_METRIC_NAMES)},
                    "value": {
                        "type": ["number", "string"],
                        "description": "Numeric for vo2max/niveau_cyclisme/training_effect_*; text label for statut_entrainement (e.g. 'Productive').",
                    },
                    "date_effet": {"type": "string", "description": "Effective date (YYYY-MM-DD). Defaults to today."},
                    "source": {"type": "string", "description": "Where the value comes from. Default: 'garmin_connect'."},
                },
                "required": ["metric", "value"],
            },
        ),
        Tool(
            name="get_garmin_metrics",
            description="Get the latest value and full history for Garmin Connect-computed metrics (VO2max, training status, etc.).",
            inputSchema={
                "type": "object",
                "properties": {
                    "metric": {"type": "string", "enum": sorted(GARMIN_METRIC_NAMES), "description": "Limit to one metric. Omit for all."},
                },
            },
        ),
        Tool(
            name="get_stats",
            description="Get server statistics: number of activities loaded, data directory path, cache info.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


def _json_response(data) -> list[TextContent]:
    return [TextContent(type="text", text=json.dumps(data, indent=2, default=str))]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Handle tool calls, never letting a bad request crash the server."""
    try:
        return await _dispatch_tool(name, arguments)
    except (ValueError, KeyError) as e:
        logger.warning("Tool call '%s' failed: %s", name, e)
        return _json_response({"error": str(e)})


async def _dispatch_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "list_activities":
        activities = _filter_activities(
            sport=arguments.get("sport"),
            period=arguments.get("period"),
            start_date=arguments.get("start_date"),
            end_date=arguments.get("end_date"),
            min_duration_minutes=arguments.get("min_duration_minutes"),
            indoor=arguments.get("indoor"),
            limit=arguments.get("limit", 50),
        )
        return _json_response({"count": len(activities), "activities": activities})

    elif name == "search_activities":
        activities = _filter_activities(
            sport=arguments.get("sport"),
            period=arguments.get("period"),
            start_date=arguments.get("start_date"),
            end_date=arguments.get("end_date"),
            min_duration_minutes=arguments.get("min_duration_minutes"),
            indoor=arguments.get("indoor"),
            min_normalized_power=arguments.get("min_normalized_power"),
            min_tss=arguments.get("min_tss"),
            max_tss=arguments.get("max_tss"),
            min_if=arguments.get("min_if"),
            max_if=arguments.get("max_if"),
            limit=arguments.get("limit", 50),
        )
        return _json_response({"count": len(activities), "activities": activities})

    elif name == "get_activity":
        activity_id = arguments.get("activity_id")
        include_streams = arguments.get("include_streams", False)

        _ensure_activities_loaded()
        activity = _activities_cache.get(activity_id)

        if not activity:
            return _json_response({"error": f"Activity '{activity_id}' not found"})

        return _json_response(_enrich_activity_dict(activity, _all_activities(), include_streams=include_streams))

    elif name == "get_power_curve":
        activities = _all_activities()
        start_date, end_date = resolve_period(arguments.get("period"))
        mmp = mmp_for_period(activities, start_date, end_date)
        weight = _weight_at(end_date)
        result = {
            "period": {"start": start_date.isoformat() if start_date else None, "end": end_date.isoformat()},
            "curve": {
                str(d): {**entry, "w_per_kg": round(entry["watts"] / weight, 2) if entry["watts"] and weight else None}
                for d, entry in mmp.items()
            },
        }
        return _json_response(result)

    elif name == "get_training_load":
        activities = _all_activities()
        start_date, end_date = resolve_period(arguments.get("period"))
        daily = daily_tss_series(activities, _rider_history)
        series = compute_ctl_atl_tsb(daily, start_date, end_date)
        strain = monotony_strain(daily, end_date)

        result = {
            "period": {"start": start_date.isoformat() if start_date else None, "end": end_date.isoformat()},
            "latest": series[-1] if series else None,
            "monotony_strain_trailing_week": strain,
        }
        if arguments.get("include_daily_series"):
            result["daily_series"] = series

        return _json_response(result)

    elif name == "get_rider_profile":
        today = date.today()
        ftp = _ftp_at(today)
        weight = _weight_at(today)
        hr_max = _hr_max_at(today)

        activities = _all_activities()
        mmp = mmp_for_period(activities, None, today)
        profile = compute_rider_profile(mmp, ftp, weight)

        return _json_response(
            {
                "ftp_w": ftp,
                "weight_kg": weight,
                "hr_max_bpm": hr_max,
                "profile": profile,
                "ftp_history": _rider_history.get_series("ftp"),
                "pedaling_dynamics_evolution_by_week": pedaling_dynamics_series(activities, bucket="week"),
            }
        )

    elif name == "get_power_zone_distribution":
        activities = _all_activities()
        start_date, end_date = resolve_period(arguments.get("period"))
        period_activities = _period_activities(activities, start_date, end_date)

        zone_seconds: dict[str, float] = {}
        for activity in period_activities:
            a_date = activity.start_time.date()
            ftp = _ftp_at(a_date)
            if not ftp:
                continue
            dist_pct = zone_time_distribution(activity.power_stream, build_power_zones(ftp))
            if not dist_pct:
                continue
            valid_samples = len([p for p in activity.power_stream if p is not None])
            for zone_name, pct in dist_pct.items():
                zone_seconds[zone_name] = zone_seconds.get(zone_name, 0.0) + pct / 100 * valid_samples

        total = sum(zone_seconds.values())
        distribution = {k: round(v / total * 100, 1) for k, v in zone_seconds.items()} if total else None

        return _json_response(
            {
                "period": {"start": start_date.isoformat() if start_date else None, "end": end_date.isoformat()},
                "activities_included": len(period_activities),
                "distribution_pct": distribution,
                "total_hours": round(total / 3600, 1) if total else 0,
            }
        )

    elif name == "get_hr_zone_distribution":
        activities = _all_activities()
        start_date, end_date = resolve_period(arguments.get("period"))
        period_activities = _period_activities(activities, start_date, end_date)

        zone_seconds: dict[str, float] = {}
        for activity in period_activities:
            a_date = activity.start_time.date()
            hr_max = _hr_max_at(a_date)
            if not hr_max:
                continue
            dist_pct = zone_time_distribution(activity.hr_stream, build_hr_zones(hr_max))
            if not dist_pct:
                continue
            valid_samples = len([h for h in activity.hr_stream if h is not None])
            for zone_name, pct in dist_pct.items():
                zone_seconds[zone_name] = zone_seconds.get(zone_name, 0.0) + pct / 100 * valid_samples

        total = sum(zone_seconds.values())
        distribution = {k: round(v / total * 100, 1) for k, v in zone_seconds.items()} if total else None

        return _json_response(
            {
                "period": {"start": start_date.isoformat() if start_date else None, "end": end_date.isoformat()},
                "activities_included": len(period_activities),
                "distribution_pct": distribution,
                "total_hours": round(total / 3600, 1) if total else 0,
            }
        )

    elif name == "compare_activities":
        _ensure_activities_loaded()
        a1 = _activities_cache.get(arguments.get("activity_id_1"))
        a2 = _activities_cache.get(arguments.get("activity_id_2"))

        if not a1 or not a2:
            missing = arguments.get("activity_id_1") if not a1 else arguments.get("activity_id_2")
            return _json_response({"error": f"Activity '{missing}' not found"})

        all_activities = _all_activities()
        d1, d2 = _enrich_activity_dict(a1, all_activities), _enrich_activity_dict(a2, all_activities)
        numeric_keys = [
            "duration_seconds", "moving_time_seconds", "distance_km", "elevation_gain_m",
            "avg_power_w", "normalized_power_w", "avg_hr_bpm", "avg_cadence_rpm", "tss",
            "intensity_factor", "kilojoules",
        ]
        deltas = {
            k: round(d2[k] - d1[k], 2) for k in numeric_keys if d1.get(k) is not None and d2.get(k) is not None
        }

        return _json_response({"activity_1": d1, "activity_2": d2, "deltas_2_minus_1": deltas})

    elif name == "compare_periods":
        activities = _all_activities()
        s1, e1 = resolve_period(arguments.get("period_1"))
        s2, e2 = resolve_period(arguments.get("period_2"))

        vol1, vol2 = volume_by_period(activities, s1, e1), volume_by_period(activities, s2, e2)
        daily = daily_tss_series(activities, _rider_history)
        series1, series2 = compute_ctl_atl_tsb(daily, s1, e1), compute_ctl_atl_tsb(daily, s2, e2)

        return _json_response(
            {
                "period_1": {"range": {"start": s1.isoformat() if s1 else None, "end": e1.isoformat()}, "volume": vol1, "training_load": series1[-1] if series1 else None},
                "period_2": {"range": {"start": s2.isoformat() if s2 else None, "end": e2.isoformat()}, "volume": vol2, "training_load": series2[-1] if series2 else None},
            }
        )

    elif name == "get_records":
        activities = _all_activities()
        return _json_response(all_time_records(activities))

    elif name in ("set_ftp", "set_weight", "set_hr_max"):
        metric = {"set_ftp": "ftp", "set_weight": "poids", "set_hr_max": "fc_max"}[name]
        value = arguments.get("value")
        date_effet_str = arguments.get("date_effet")
        date_effet = date.fromisoformat(date_effet_str) if date_effet_str else None

        _rider_history.set(metric, value, date_effet, source="mcp_tool")

        return _json_response(
            {
                "metric": metric,
                "value": value,
                "date_effet": (date_effet or date.today()).isoformat(),
                "series": _rider_history.get_series(metric),
            }
        )

    elif name == "set_garmin_metric":
        metric = arguments.get("metric")
        value = arguments.get("value")
        date_effet_str = arguments.get("date_effet")
        date_effet = date.fromisoformat(date_effet_str) if date_effet_str else None
        source = arguments.get("source", "garmin_connect")

        _garmin_metrics.set(metric, value, date_effet, source=source)

        return _json_response(
            {
                "metric": metric,
                "value": value,
                "date_effet": (date_effet or date.today()).isoformat(),
                "series": _garmin_metrics.get_series(metric),
            }
        )

    elif name == "get_garmin_metrics":
        metric = arguments.get("metric")
        metrics = [metric] if metric else sorted(GARMIN_METRIC_NAMES)
        return _json_response(
            {m: {"latest": _garmin_metrics.get_latest(m), "series": _garmin_metrics.get_series(m)} for m in metrics}
        )

    elif name == "get_stats":
        _ensure_activities_loaded()
        return _json_response(
            {
                "data_directory": str(FIT_DATA_DIR),
                "directory_exists": FIT_DATA_DIR.exists(),
                "activities_loaded": len(_activities_cache),
                "fit_files_found": len(scan_fit_directory(FIT_DATA_DIR)),
                "cache_path": str(_cache.db_path),
                "activities_cached": _cache.count(),
                "rider_history_path": str(_rider_history.db_path),
                "garmin_metrics_path": str(_garmin_metrics.db_path),
            }
        )

    return _json_response({"error": f"Unknown tool: {name}"})


async def run_server():
    """Run the MCP server."""
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main():
    """Entry point."""
    import asyncio
    asyncio.run(run_server())


if __name__ == "__main__":
    main()
