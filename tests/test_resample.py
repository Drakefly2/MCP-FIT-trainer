"""Tests for smart-recording resampling."""

from datetime import datetime, timedelta

from mcp_fit_trainer.parsing.resample import detect_intervals, resample_activity


def _ts(seconds_offsets):
    base = datetime(2024, 1, 1, 9, 0, 0)
    return [base + timedelta(seconds=s) for s in seconds_offsets]


class TestDetectIntervals:
    def test_uniform_1hz(self):
        timestamps = _ts([0, 1, 2, 3])
        assert detect_intervals(timestamps) == [1.0, 1.0, 1.0]

    def test_empty(self):
        assert detect_intervals([]) == []


class TestResampleActivity:
    def test_uniform_1hz_passthrough(self):
        timestamps = _ts([0, 1, 2, 3, 4])
        streams = {"power": [100, 110, 120, 130, 140]}
        result = resample_activity(timestamps, streams, short_gap_max_s=15)

        assert result.streams["power"] == [100, 110, 120, 130, 140]
        assert result.moving_time_s == 4.0
        assert result.elapsed_time_s == 4.0

    def test_short_gap_is_interpolated(self):
        # 5s gap between two samples, within the 15s threshold.
        timestamps = _ts([0, 5])
        streams = {"power": [100, 150]}
        result = resample_activity(timestamps, streams, short_gap_max_s=15)

        # 5 interpolated steps appended after the initial sample.
        assert result.streams["power"] == [100, 110, 120, 130, 140, 150]
        assert result.moving_time_s == 5.0
        assert result.elapsed_time_s == 5.0

    def test_long_gap_is_excluded_not_interpolated(self):
        # 300s gap (a pause) should not be interpolated and shouldn't count
        # towards moving time.
        timestamps = _ts([0, 300])
        streams = {"power": [100, 999]}
        result = resample_activity(timestamps, streams, short_gap_max_s=15)

        assert result.streams["power"] == [100, 999]
        assert result.moving_time_s == 0.0
        assert result.elapsed_time_s == 300.0

    def test_mixed_moving_and_paused(self):
        timestamps = _ts([0, 1, 2, 302, 303])  # pause of 300s between idx 2 and 3
        streams = {"power": [100, 100, 100, 100, 100]}
        result = resample_activity(timestamps, streams, short_gap_max_s=15)

        assert result.moving_time_s == 3.0  # 0->1->2 (2s) + 302->303 (1s)
        assert result.elapsed_time_s == 303.0

    def test_none_values_not_interpolated(self):
        timestamps = _ts([0, 5])
        streams = {"power": [None, 150]}
        result = resample_activity(timestamps, streams, short_gap_max_s=15)

        # Can't interpolate without both endpoints; only the final point is filled.
        assert result.streams["power"][-1] == 150
        assert all(v is None for v in result.streams["power"][:-1])

    def test_empty_timestamps(self):
        result = resample_activity([], {"power": []})
        assert result.streams == {"power": []}
        assert result.moving_time_s == 0.0
        assert result.elapsed_time_s == 0.0

    def test_out_of_order_duplicate_timestamp_ignored(self):
        timestamps = _ts([0, 0, 1])
        streams = {"power": [100, 100, 110]}
        result = resample_activity(timestamps, streams, short_gap_max_s=15)
        # Duplicate (delta<=0) is skipped without raising.
        assert result.streams["power"][0] == 100
        assert result.streams["power"][-1] == 110
