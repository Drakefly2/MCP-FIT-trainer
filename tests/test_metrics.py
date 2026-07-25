"""Tests for per-activity metrics: power, HR decoupling, cadence, zones, efforts, pedaling dynamics."""

import pytest

from mcp_fit_trainer.metrics.cadence import cadence_distribution
from mcp_fit_trainer.metrics.efforts import detect_efforts
from mcp_fit_trainer.metrics.hr import hr_decoupling
from mcp_fit_trainer.metrics.pedaling_dynamics import compute_pedaling_dynamics
from mcp_fit_trainer.metrics.power import (
    best_average,
    intensity_factor,
    kilojoules,
    normalized_power,
    power_curve,
    tss,
)
from mcp_fit_trainer.metrics.zones import build_hr_zones, build_power_zones, zone_time_distribution


class TestBestAverage:
    def test_constant_power(self):
        assert best_average([200] * 60, 30) == 200

    def test_finds_best_window(self):
        values = [100] * 30 + [300] * 30 + [100] * 30
        assert best_average(values, 30) == 300

    def test_too_short_returns_none(self):
        assert best_average([100, 200], 30) is None

    def test_all_none_returns_none(self):
        assert best_average([None, None], 1) is None

    def test_none_treated_as_zero(self):
        values = [200, None, 200]
        assert best_average(values, 3) == pytest.approx(400 / 3)


class TestPowerCurve:
    def test_returns_all_durations(self):
        values = [200] * 3700
        curve = power_curve(values, durations_s=[1, 5, 3600])
        assert curve == {1: 200, 5: 200, 3600: 200}

    def test_missing_duration_is_none(self):
        curve = power_curve([200] * 10, durations_s=[1, 3600])
        assert curve[1] == 200
        assert curve[3600] is None


class TestNormalizedPower:
    def test_constant_power_equals_np(self):
        assert normalized_power([200] * 60) == pytest.approx(200)

    def test_too_short_returns_none(self):
        assert normalized_power([200] * 10) is None

    def test_variable_power_np_exceeds_average(self):
        values = [100] * 30 + [400] * 30
        np_value = normalized_power(values)
        avg = sum(values) / len(values)
        assert np_value > avg


class TestIntensityFactorAndTSS:
    def test_if_basic(self):
        assert intensity_factor(200, 250) == pytest.approx(0.8)

    def test_if_none_when_missing_inputs(self):
        assert intensity_factor(None, 250) is None
        assert intensity_factor(200, None) is None
        assert intensity_factor(200, 0) is None

    def test_tss_one_hour_at_ftp_equals_100(self):
        # By definition: 1h at exactly FTP = 100 TSS.
        assert tss(np_w=250, ftp_w=250, moving_time_s=3600) == pytest.approx(100)

    def test_tss_none_when_if_none(self):
        assert tss(None, 250, 3600) is None


class TestKilojoules:
    def test_basic(self):
        assert kilojoules([1000] * 10) == pytest.approx(10.0)

    def test_empty_returns_none(self):
        assert kilojoules([None, None]) is None


class TestHrDecoupling:
    def test_stable_ratio_near_zero_drift(self):
        power = [200] * 2400
        hr = [140] * 2400
        assert hr_decoupling(power, hr, min_duration_s=1200) == pytest.approx(0.0)

    def test_hr_climbing_gives_positive_drift(self):
        power = [200] * 2400
        hr = [130] * 1200 + [150] * 1200
        drift = hr_decoupling(power, hr, min_duration_s=1200)
        assert drift > 0

    def test_too_short_returns_none(self):
        assert hr_decoupling([200] * 10, [140] * 10, min_duration_s=1200) is None


class TestCadenceDistribution:
    def test_buckets_correctly(self):
        cadence = [85] * 5 + [95] * 5
        dist = cadence_distribution(cadence, bin_width=10)
        assert dist["80-89"] == 50.0
        assert dist["90-99"] == 50.0

    def test_empty_returns_none(self):
        assert cadence_distribution([None, None]) is None

    def test_zero_cadence_excluded(self):
        dist = cadence_distribution([0, 0, 85])
        assert dist == {"80-89": 100.0}


class TestZones:
    def test_build_power_zones_scales_to_ftp(self):
        zones = build_power_zones(200)
        name, lower, upper = zones[0]
        assert name == "Z1_recovery"
        assert lower == pytest.approx(0.0)
        assert upper == pytest.approx(110.0)

    def test_zone_time_distribution_sums_to_100(self):
        zones = build_power_zones(200)
        stream = [50, 150, 250, 350] * 10
        dist = zone_time_distribution(stream, zones)
        assert dist is not None
        assert sum(dist.values()) == pytest.approx(100.0, abs=0.5)

    def test_hr_zones(self):
        zones = build_hr_zones(180)
        stream = [100] * 10
        dist = zone_time_distribution(stream, zones)
        assert dist["Z1_recovery"] == 100.0

    def test_empty_stream_returns_none(self):
        assert zone_time_distribution([None, None], build_power_zones(200)) is None


class TestDetectEfforts:
    def test_no_ftp_returns_none(self):
        assert detect_efforts([300] * 60, ftp_w=None) is None

    def test_surge_detected(self):
        # 40s above 120% of a 200W FTP (240W threshold).
        power = [100] * 60 + [250] * 40 + [100] * 60
        segments = detect_efforts(power, ftp_w=200)
        assert segments
        assert any(s.kind == "surge" for s in segments)

    def test_sprint_detected(self):
        power = [100] * 60 + [400] * 10 + [100] * 60
        segments = detect_efforts(power, ftp_w=200)
        assert any(s.kind == "sprint" for s in segments)

    def test_no_effort_below_threshold(self):
        power = [150] * 100  # below 120% of 200 FTP (240W)
        segments = detect_efforts(power, ftp_w=200)
        assert segments == []


class TestPedalingDynamics:
    def test_absent_sensor_all_none(self):
        records = [{"power": 200}, {"power": 210}]
        dynamics = compute_pedaling_dynamics(records)
        assert dynamics.is_empty()

    def test_averages_present_fields(self):
        records = [
            {"left_right_balance": 48.0, "left_torque_effectiveness": 80.0},
            {"left_right_balance": 52.0, "left_torque_effectiveness": 90.0},
        ]
        dynamics = compute_pedaling_dynamics(records)
        assert dynamics.left_right_balance_pct == pytest.approx(50.0)
        assert dynamics.left_torque_effectiveness_pct == pytest.approx(85.0)
        assert not dynamics.is_empty()
