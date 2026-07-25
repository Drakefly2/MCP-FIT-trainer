"""Tests for aggregates: period resolution, MMP, training load, volume, profile, records."""

from datetime import date, datetime, timedelta

import pytest

from mcp_fit_trainer.aggregates.mmp import mmp_for_period
from mcp_fit_trainer.aggregates.pedaling_evolution import pedaling_dynamics_series
from mcp_fit_trainer.aggregates.period import resolve_period
from mcp_fit_trainer.aggregates.profile import compute_rider_profile
from mcp_fit_trainer.aggregates.records import all_time_records, prs_set_by_activity
from mcp_fit_trainer.aggregates.training_load import compute_ctl_atl_tsb, daily_tss_series, monotony_strain
from mcp_fit_trainer.aggregates.volume import volume_by_period, volume_yoy
from mcp_fit_trainer.metrics.pedaling_dynamics import PedalingDynamics
from mcp_fit_trainer.parsing import ActivityDetail
from mcp_fit_trainer.storage.rider_history import RiderHistory


def make_activity(
    activity_id,
    start_time,
    power_curve=None,
    total_distance=30000.0,
    total_ascent=300.0,
    moving_time_s=3600.0,
    normalized_power=200.0,
    pedaling=None,
) -> ActivityDetail:
    return ActivityDetail(
        id=activity_id,
        file_path=f"/fake/{activity_id}.fit",
        sport="cycling",
        start_time=start_time,
        total_elapsed_time=moving_time_s,
        total_timer_time=moving_time_s,
        total_distance=total_distance,
        total_ascent=total_ascent,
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
        moving_time_s=moving_time_s,
        elapsed_time_s=moving_time_s,
        power_curve=power_curve or {},
        pedaling=pedaling,
    )


class TestResolvePeriod:
    def test_weeks(self):
        today = date(2024, 6, 15)
        start, end = resolve_period("2w", today)
        assert start == date(2024, 6, 1)
        assert end == today

    def test_ytd(self):
        today = date(2024, 6, 15)
        start, end = resolve_period("ytd", today)
        assert start == date(2024, 1, 1)

    def test_all_returns_no_lower_bound(self):
        start, end = resolve_period("all", date(2024, 6, 15))
        assert start is None

    def test_none_same_as_all(self):
        start, end = resolve_period(None, date(2024, 6, 15))
        assert start is None

    def test_season_before_start_month_uses_prior_year(self):
        start, end = resolve_period("season", date(2024, 1, 15))
        assert start.year == 2023

    def test_invalid_period_raises(self):
        with pytest.raises(ValueError):
            resolve_period("not-a-period")


class TestMmpForPeriod:
    def test_takes_max_across_activities(self):
        a1 = make_activity("a1", datetime(2024, 6, 1), power_curve={5: 300, 300: 250})
        a2 = make_activity("a2", datetime(2024, 6, 10), power_curve={5: 280, 300: 260})

        result = mmp_for_period([a1, a2], date(2024, 6, 1), date(2024, 6, 30))

        assert result[5] == {"watts": 300, "activity_id": "a1"}
        assert result[300] == {"watts": 260, "activity_id": "a2"}

    def test_out_of_range_excluded(self):
        a1 = make_activity("a1", datetime(2024, 1, 1), power_curve={5: 300})
        result = mmp_for_period([a1], date(2024, 6, 1), date(2024, 6, 30))
        assert result[5]["watts"] is None


class TestTrainingLoad:
    def test_daily_tss_zero_without_ftp(self, tmp_path):
        history = RiderHistory(tmp_path / "rh.sqlite3", yaml_bulk_import_path=None)
        a1 = make_activity("a1", datetime(2024, 6, 1), normalized_power=200, moving_time_s=3600)
        daily = daily_tss_series([a1], history)
        assert daily[date(2024, 6, 1)] == 0.0
        history.close()

    def test_daily_tss_with_ftp(self, tmp_path):
        history = RiderHistory(tmp_path / "rh.sqlite3", yaml_bulk_import_path=None)
        history.set("ftp", 200, date(2024, 1, 1))
        a1 = make_activity("a1", datetime(2024, 6, 1), normalized_power=200, moving_time_s=3600)
        daily = daily_tss_series([a1], history)
        assert daily[date(2024, 6, 1)] == pytest.approx(100.0)
        history.close()

    def test_ctl_atl_ramps_up_with_sustained_load(self):
        daily = {date(2024, 6, 1) + timedelta(days=i): 100.0 for i in range(60)}
        series = compute_ctl_atl_tsb(daily, date(2024, 6, 1), date(2024, 7, 30))
        # After 60 days of constant TSS=100 with a 42-day EMA, CTL should be
        # climbing steadily towards (but not yet at) 100.
        assert series[-1]["ctl"] > series[0]["ctl"]
        assert series[-1]["ctl"] == pytest.approx(100 * (1 - (41 / 42) ** 60), abs=1)

    def test_empty_daily_tss_returns_empty_series(self):
        assert compute_ctl_atl_tsb({}, None, date(2024, 6, 1)) == []

    def test_monotony_strain_constant_load_is_maximally_monotonous(self):
        daily = {date(2024, 6, 1) + timedelta(days=i): 50.0 for i in range(7)}
        result = monotony_strain(daily, date(2024, 6, 7))
        assert result["weekly_tss"] == pytest.approx(350.0)
        assert result["monotony"] is None or result["monotony"] > 0

    def test_monotony_strain_no_variance_returns_none_monotony(self):
        daily = {date(2024, 6, 1) + timedelta(days=i): 0.0 for i in range(7)}
        result = monotony_strain(daily, date(2024, 6, 7))
        assert result["monotony"] is None


class TestVolume:
    def test_volume_by_period_sums_correctly(self):
        a1 = make_activity("a1", datetime(2024, 6, 1), total_distance=30000, total_ascent=300, moving_time_s=3600)
        a2 = make_activity("a2", datetime(2024, 6, 5), total_distance=20000, total_ascent=200, moving_time_s=1800)

        result = volume_by_period([a1, a2], date(2024, 6, 1), date(2024, 6, 30))
        assert result["activities_count"] == 2
        assert result["distance_km"] == pytest.approx(50.0)
        assert result["hours"] == pytest.approx(1.5)

    def test_volume_yoy_shifts_by_one_year(self):
        a_this_year = make_activity("a1", datetime(2024, 6, 1))
        a_last_year = make_activity("a2", datetime(2023, 6, 1))

        result = volume_yoy([a_this_year, a_last_year], date(2024, 5, 1), date(2024, 6, 30))
        assert result["current"]["activities_count"] == 1
        assert result["previous_year"]["activities_count"] == 1


class TestRiderProfile:
    def test_no_weight_returns_none_profile(self):
        result = compute_rider_profile({}, ftp_w=250, weight_kg=None)
        assert result["classification"] is None

    def test_classification_picks_dominant_ratio(self):
        mmp = {5: {"watts": 1400, "activity_id": "a1"}}
        result = compute_rider_profile(mmp, ftp_w=200, weight_kg=70)
        assert result["classification"] == "sprinteur"
        assert result["wkg"]["5s"] == pytest.approx(20.0)


class TestRecords:
    def test_all_time_records_finds_holder(self):
        a1 = make_activity("a1", datetime(2024, 1, 1), power_curve={5: 300}, total_distance=40000, total_ascent=500)
        a2 = make_activity("a2", datetime(2024, 2, 1), power_curve={5: 350}, total_distance=20000, total_ascent=200)

        result = all_time_records([a1, a2])
        assert result["power_curve"]["5"]["watts"] == 350
        assert result["power_curve"]["5"]["activity_id"] == "a2"
        assert result["longest_distance_km"]["activity_id"] == "a1"

    def test_prs_set_by_activity(self):
        a1 = make_activity("a1", datetime(2024, 1, 1), power_curve={5: 300, 60: 250})
        a2 = make_activity("a2", datetime(2024, 2, 1), power_curve={5: 350, 60: 200})

        prs = prs_set_by_activity(a2, [a1, a2])
        assert prs == [5]  # only duration 5 improved on a1's prior best

    def test_no_activities_returns_empty_records(self):
        result = all_time_records([])
        assert result["power_curve"] == {}
        assert result["longest_distance_km"] is None


class TestPedalingEvolution:
    def test_skips_activities_without_sensor(self):
        a1 = make_activity("a1", datetime(2024, 6, 3), pedaling=None)
        assert pedaling_dynamics_series([a1]) == []

    def test_buckets_by_week(self):
        pedaling = PedalingDynamics(50.0, 80.0, 82.0, 90.0, 91.0)
        a1 = make_activity("a1", datetime(2024, 6, 3), pedaling=pedaling)
        series = pedaling_dynamics_series([a1], bucket="week")
        assert len(series) == 1
        assert series[0]["left_right_balance_pct"] == 50.0
