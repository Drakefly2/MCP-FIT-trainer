"""Tests for the extended MCP tool surface: rider history writes, power curve,
training load, profile, zones, comparisons, records.
"""

import json
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from mcp_fit_trainer.parsing import ActivityDetail
from mcp_fit_trainer.storage import ActivityCache
from mcp_fit_trainer.storage.garmin_metrics import GarminMetricsHistory
from mcp_fit_trainer.storage.rider_history import RiderHistory


def make_activity(activity_id="ride1", start_time=None, power_curve=None, normalized_power=200.0) -> ActivityDetail:
    return ActivityDetail(
        id=activity_id,
        file_path=f"/fake/{activity_id}.fit",
        sport="cycling",
        start_time=start_time or datetime(2024, 6, 1, 9, 0, 0),
        total_elapsed_time=3600,
        total_timer_time=3600,
        total_distance=30000,
        total_ascent=300,
        avg_speed=8.0,
        max_speed=15.0,
        avg_power=190,
        max_power=500,
        normalized_power=normalized_power,
        avg_heart_rate=145,
        max_heart_rate=175,
        avg_cadence=85,
        total_calories=800,
        indoor=False,
        moving_time_s=3600,
        elapsed_time_s=3600,
        power_curve=power_curve or {1: 500, 5: 400, 300: 250, 1200: 220, 3600: 200},
        power_stream=[200] * 3600,
        hr_stream=[145] * 3600,
    )


@pytest.fixture
def reset_server_state(tmp_path):
    import mcp_fit_trainer.server as server_module

    server_module._activities_cache = {}
    server_module._activities_loaded = False
    server_module._cache = ActivityCache(tmp_path / "activities.sqlite3")
    server_module._rider_history = RiderHistory(tmp_path / "rider_history.sqlite3", yaml_bulk_import_path=None)
    server_module._garmin_metrics = GarminMetricsHistory(tmp_path / "garmin_metrics.sqlite3")
    yield server_module
    server_module._cache.close()
    server_module._rider_history.close()
    server_module._garmin_metrics.close()


async def _call(name, args):
    import mcp_fit_trainer.server as server_module

    result = await server_module.call_tool(name, args)
    return json.loads(result[0].text)


@pytest.mark.anyio
class TestRiderHistoryTools:
    async def test_set_ftp_then_get_activity_populates_tss(self, reset_server_state, tmp_path):
        reset_server_state._activities_cache = {"ride1": make_activity(start_time=datetime(2024, 6, 1))}
        reset_server_state._activities_loaded = True

        await _call("set_ftp", {"value": 200, "date_effet": "2024-01-01"})
        result = await _call("get_activity", {"activity_id": "ride1"})

        assert result["tss"] == pytest.approx(100.0, abs=1)
        assert result["intensity_factor"] == pytest.approx(1.0, abs=0.01)

    async def test_get_activity_null_metrics_without_ftp(self, reset_server_state):
        reset_server_state._activities_cache = {"ride1": make_activity()}
        reset_server_state._activities_loaded = True

        result = await _call("get_activity", {"activity_id": "ride1"})
        assert result["tss"] is None
        assert result["intensity_factor"] is None
        assert result["power_zone_distribution"] is None

    async def test_get_activity_unknown_id_returns_error(self, reset_server_state):
        reset_server_state._activities_loaded = True
        result = await _call("get_activity", {"activity_id": "missing"})
        assert "error" in result

    async def test_set_weight_and_hr_max(self, reset_server_state):
        r1 = await _call("set_weight", {"value": 70, "date_effet": "2024-01-01"})
        r2 = await _call("set_hr_max", {"value": 185, "date_effet": "2024-01-01"})
        assert r1["metric"] == "poids"
        assert r2["metric"] == "fc_max"


@pytest.mark.anyio
class TestGarminMetricsTools:
    async def test_set_and_get_numeric_metric(self, reset_server_state):
        result = await _call("set_garmin_metric", {"metric": "vo2max", "value": 52, "date_effet": "2024-01-01"})
        assert result["metric"] == "vo2max"
        assert result["series"] == [{"date": "2024-01-01", "value": "52", "source": "garmin_connect"}]

    async def test_set_and_get_categorical_metric(self, reset_server_state):
        await _call("set_garmin_metric", {"metric": "statut_entrainement", "value": "Productive", "date_effet": "2024-06-01"})

        result = await _call("get_garmin_metrics", {"metric": "statut_entrainement"})
        assert result["statut_entrainement"]["latest"] == {"date": "2024-06-01", "value": "Productive", "source": "garmin_connect"}

    async def test_get_garmin_metrics_without_filter_returns_all(self, reset_server_state):
        await _call("set_garmin_metric", {"metric": "vo2max", "value": 50})
        result = await _call("get_garmin_metrics", {})
        assert set(result.keys()) == {
            "vo2max", "niveau_cyclisme", "statut_entrainement", "training_effect_aerobic", "training_effect_anaerobic",
        }
        assert result["vo2max"]["latest"]["value"] == "50"
        assert result["niveau_cyclisme"]["latest"] is None

    async def test_set_garmin_metric_unknown_metric_returns_error(self, reset_server_state):
        result = await _call("set_garmin_metric", {"metric": "not_a_metric", "value": 1})
        assert "error" in result

    async def test_set_garmin_metric_custom_source(self, reset_server_state):
        result = await _call(
            "set_garmin_metric",
            {"metric": "training_effect_aerobic", "value": 3.8, "date_effet": "2024-01-01", "source": "manual_csv_import"},
        )
        assert result["series"][0]["source"] == "manual_csv_import"


@pytest.mark.anyio
class TestPeriodTools:
    async def test_get_power_curve(self, reset_server_state):
        reset_server_state._activities_cache = {"ride1": make_activity()}
        reset_server_state._activities_loaded = True

        result = await _call("get_power_curve", {"period": "all"})
        assert result["curve"]["5"]["watts"] == 400
        assert result["curve"]["5"]["activity_id"] == "ride1"

    async def test_get_training_load(self, reset_server_state):
        reset_server_state._activities_cache = {"ride1": make_activity(start_time=datetime(2024, 6, 1))}
        reset_server_state._activities_loaded = True
        await _call("set_ftp", {"value": 200, "date_effet": "2024-01-01"})

        result = await _call("get_training_load", {"period": "all"})
        assert result["latest"] is not None

    async def test_get_rider_profile(self, reset_server_state):
        reset_server_state._activities_cache = {"ride1": make_activity()}
        reset_server_state._activities_loaded = True
        await _call("set_ftp", {"value": 200, "date_effet": "2024-01-01"})
        await _call("set_weight", {"value": 70, "date_effet": "2024-01-01"})

        result = await _call("get_rider_profile", {})
        assert result["ftp_w"] == 200
        assert result["weight_kg"] == 70
        assert result["profile"]["classification"] is not None

    async def test_get_records(self, reset_server_state):
        reset_server_state._activities_cache = {"ride1": make_activity()}
        reset_server_state._activities_loaded = True

        result = await _call("get_records", {})
        assert result["power_curve"]["5"]["watts"] == 400

    async def test_get_power_zone_distribution_without_ftp_is_null(self, reset_server_state):
        reset_server_state._activities_cache = {"ride1": make_activity()}
        reset_server_state._activities_loaded = True

        result = await _call("get_power_zone_distribution", {"period": "all"})
        assert result["distribution_pct"] is None

    async def test_get_power_zone_distribution_with_ftp(self, reset_server_state):
        reset_server_state._activities_cache = {"ride1": make_activity(start_time=datetime(2024, 6, 1))}
        reset_server_state._activities_loaded = True
        await _call("set_ftp", {"value": 200, "date_effet": "2024-01-01"})

        result = await _call("get_power_zone_distribution", {"period": "all"})
        assert result["distribution_pct"] is not None
        assert sum(result["distribution_pct"].values()) == pytest.approx(100.0, abs=0.5)


@pytest.mark.anyio
class TestComparisonTools:
    async def test_compare_activities(self, reset_server_state):
        reset_server_state._activities_cache = {
            "ride1": make_activity("ride1", normalized_power=200),
            "ride2": make_activity("ride2", normalized_power=220),
        }
        reset_server_state._activities_loaded = True

        result = await _call("compare_activities", {"activity_id_1": "ride1", "activity_id_2": "ride2"})
        assert result["deltas_2_minus_1"]["normalized_power_w"] == pytest.approx(20.0)

    async def test_compare_activities_missing_id(self, reset_server_state):
        reset_server_state._activities_cache = {"ride1": make_activity()}
        reset_server_state._activities_loaded = True
        result = await _call("compare_activities", {"activity_id_1": "ride1", "activity_id_2": "missing"})
        assert "error" in result

    async def test_compare_periods(self, reset_server_state):
        reset_server_state._activities_cache = {"ride1": make_activity(start_time=datetime(2024, 6, 1))}
        reset_server_state._activities_loaded = True

        result = await _call("compare_periods", {"period_1": "ytd", "period_2": "season"})
        assert "period_1" in result and "period_2" in result


@pytest.mark.anyio
class TestSearchActivities:
    async def test_search_by_min_tss(self, reset_server_state):
        reset_server_state._activities_cache = {"ride1": make_activity(start_time=datetime(2024, 6, 1))}
        reset_server_state._activities_loaded = True
        await _call("set_ftp", {"value": 200, "date_effet": "2024-01-01"})

        result = await _call("search_activities", {"min_tss": 50})
        assert result["count"] == 1

        result = await _call("search_activities", {"min_tss": 500})
        assert result["count"] == 0


@pytest.mark.anyio
class TestErrorHandling:
    async def test_invalid_period_returns_error_not_crash(self, reset_server_state):
        reset_server_state._activities_loaded = True
        result = await _call("list_activities", {"period": "not-a-period"})
        assert "error" in result

    async def test_unknown_tool_returns_error(self, reset_server_state):
        result = await _call("nonexistent_tool", {})
        assert "error" in result
