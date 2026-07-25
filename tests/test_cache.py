"""Tests for the SQLite activity cache."""

import pytest
from datetime import datetime

from mcp_fit_trainer.parsing import ActivityDetail
from mcp_fit_trainer.storage import ActivityCache


def make_activity(activity_id: str = "ride_001") -> ActivityDetail:
    return ActivityDetail(
        id=activity_id,
        file_path=f"/data/{activity_id}.fit",
        sport="cycling",
        start_time=datetime(2024, 6, 1, 8, 30, 0),
        total_elapsed_time=3600.0,
        total_timer_time=3500.0,
        total_distance=30000.0,
        total_ascent=450.0,
        avg_speed=8.57,
        max_speed=15.2,
        avg_power=210.5,
        max_power=680.0,
        normalized_power=225.3,
        avg_heart_rate=148.0,
        max_heart_rate=178.0,
        avg_cadence=87.0,
        total_calories=900.0,
        indoor=False,
        power_stream=[200, 210, None, 220],
        hr_stream=[145, 148, 150, None],
        cadence_stream=[85, 87, 88, 86],
        speed_stream=[8.0, 8.5, 8.7, None],
        altitude_stream=[100.0, 105.0, None, 110.0],
    )


@pytest.fixture
def cache(tmp_path):
    c = ActivityCache(tmp_path / "activities.sqlite3")
    yield c
    c.close()


class TestActivityCache:
    def test_empty_cache_returns_none(self, cache):
        assert cache.get("missing") is None
        assert cache.get_mtime("missing") is None
        assert cache.count() == 0

    def test_upsert_and_get_roundtrip(self, cache):
        activity = make_activity()
        cache.upsert(activity, mtime=12345.678)

        loaded = cache.get("ride_001")
        assert loaded is not None
        assert loaded.id == activity.id
        assert loaded.start_time == activity.start_time
        assert loaded.avg_power == activity.avg_power
        assert loaded.power_stream == activity.power_stream
        assert cache.get_mtime("ride_001") == 12345.678

    def test_upsert_replaces_existing(self, cache):
        activity = make_activity()
        cache.upsert(activity, mtime=1.0)
        cache.upsert(activity, mtime=2.0)

        assert cache.count() == 1
        assert cache.get_mtime("ride_001") == 2.0

    def test_get_all(self, cache):
        cache.upsert(make_activity("ride_001"), mtime=1.0)
        cache.upsert(make_activity("ride_002"), mtime=2.0)

        all_activities = cache.get_all()
        assert set(all_activities.keys()) == {"ride_001", "ride_002"}

    def test_persists_across_reopen(self, tmp_path):
        db_path = tmp_path / "activities.sqlite3"
        cache1 = ActivityCache(db_path)
        cache1.upsert(make_activity(), mtime=1.0)
        cache1.close()

        cache2 = ActivityCache(db_path)
        try:
            assert cache2.count() == 1
            assert cache2.get("ride_001") is not None
        finally:
            cache2.close()

    def test_corrupted_row_treated_as_miss(self, cache):
        cache.upsert(make_activity(), mtime=1.0)
        cache._conn.execute("UPDATE activities SET data = 'not json' WHERE id = ?", ("ride_001",))
        cache._conn.commit()

        assert cache.get("ride_001") is None
        assert cache.get_all() == {}
