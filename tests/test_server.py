"""Tests for MCP server - using mocked data."""

import pytest
import json
from datetime import datetime
from pathlib import Path
from unittest.mock import patch, MagicMock

from mcp_fit_trainer.parsing import ActivityDetail, ActivitySummary
from mcp_fit_trainer.storage import ActivityCache
from mcp_fit_trainer.storage.rider_history import RiderHistory


def create_mock_activity(
    activity_id: str = "test_ride_001",
    sport: str = "cycling",
    start_time: datetime = None,
    distance: float = 50000,  # 50km
    duration: float = 7200,  # 2h
    avg_power: float = 200,
    np: float = 220,
    avg_hr: float = 145,
    indoor: bool = False,
) -> ActivityDetail:
    """Create a mock activity for testing."""
    return ActivityDetail(
        id=activity_id,
        file_path=f"/fake/path/{activity_id}.fit",
        sport=sport,
        start_time=start_time or datetime(2024, 1, 15, 9, 0, 0),
        total_elapsed_time=duration + 300,  # +5min breaks
        total_timer_time=duration,
        total_distance=distance,
        total_ascent=800,
        avg_speed=distance / duration,  # ~6.9 m/s = 25 km/h
        max_speed=15.0,
        avg_power=avg_power,
        max_power=650,
        normalized_power=np,
        avg_heart_rate=avg_hr,
        max_heart_rate=175,
        avg_cadence=85,
        total_calories=1500,
        indoor=indoor,
        power_stream=[200, 205, 198, 210, 195] * 100,
        hr_stream=[145, 148, 142, 150, 140] * 100,
        cadence_stream=[85, 88, 82, 90, 80] * 100,
        speed_stream=[7.0, 7.2, 6.8, 7.5, 6.5] * 100,
        altitude_stream=[100, 102, 105, 103, 100] * 100,
    )


class TestActivitySummary:
    """Tests for ActivitySummary class."""

    def test_to_dict_basic(self):
        """Test basic conversion to dict."""
        activity = create_mock_activity()
        d = activity.to_dict()

        assert d["id"] == "test_ride_001"
        assert d["sport"] == "cycling"
        assert d["distance_km"] == 50.0
        assert d["avg_power_w"] == 200
        assert d["normalized_power_w"] == 220
        assert d["indoor"] is False

    def test_to_dict_with_none_values(self):
        """Test conversion with None values."""
        activity = ActivityDetail(
            id="test",
            file_path="/test.fit",
            sport="cycling",
            start_time=None,
            total_elapsed_time=None,
            total_timer_time=None,
            total_distance=None,
            total_ascent=None,
            avg_speed=None,
            max_speed=None,
            avg_power=None,
            max_power=None,
            normalized_power=None,
            avg_heart_rate=None,
            max_heart_rate=None,
            avg_cadence=None,
            total_calories=None,
            indoor=False,
        )
        d = activity.to_dict()

        assert d["distance_km"] is None
        assert d["avg_power_w"] is None
        assert d["start_time"] is None


class TestActivityDetail:
    """Tests for ActivityDetail class."""

    def test_to_dict_without_streams(self):
        """Test conversion without streams (default)."""
        activity = create_mock_activity()
        d = activity.to_dict(include_streams=False)

        assert "streams" not in d

    def test_to_dict_with_streams(self):
        """Test conversion with streams."""
        activity = create_mock_activity()
        d = activity.to_dict(include_streams=True)

        assert "streams" in d
        assert d["streams"]["power"] is not None
        assert len(d["streams"]["power"]) == 500


@pytest.fixture
def reset_server_state(tmp_path):
    """Reset server module globals and point cache/rider-history at temp SQLite files."""
    import mcp_fit_trainer.server as server_module

    server_module._activities_cache = {}
    server_module._activities_loaded = False
    server_module._cache = ActivityCache(tmp_path / "activities.sqlite3")
    server_module._rider_history = RiderHistory(
        tmp_path / "rider_history.sqlite3", yaml_bulk_import_path=None
    )
    yield server_module
    server_module._cache.close()
    server_module._rider_history.close()


def _touch_fit_files(tmp_path: Path, activity_ids: list[str]) -> list[Path]:
    """Create empty real files so fit_path.stat() works in _ensure_activities_loaded."""
    paths = []
    for activity_id in activity_ids:
        p = tmp_path / f"{activity_id}.fit"
        p.write_bytes(b"")
        paths.append(p)
    return paths


class TestServerTools:
    """Tests for MCP server tools."""

    @patch("mcp_fit_trainer.server.scan_fit_directory")
    @patch("mcp_fit_trainer.server.parse_fit_file")
    def test_list_activities_empty(self, mock_parse, mock_scan, reset_server_state):
        """Test listing activities when none exist."""
        mock_scan.return_value = []

        from mcp_fit_trainer.server import _filter_activities

        result = _filter_activities()
        assert result == []

    @patch("mcp_fit_trainer.server.scan_fit_directory")
    @patch("mcp_fit_trainer.server.parse_fit_file")
    def test_list_activities_with_data(self, mock_parse, mock_scan, reset_server_state, tmp_path):
        """Test listing activities with data."""
        mock_activity = create_mock_activity()
        mock_scan.return_value = _touch_fit_files(tmp_path, ["test_ride_001"])
        mock_parse.return_value = mock_activity

        from mcp_fit_trainer.server import _filter_activities

        result = _filter_activities()
        assert len(result) == 1
        assert result[0]["id"] == "test_ride_001"

    @patch("mcp_fit_trainer.server.scan_fit_directory")
    @patch("mcp_fit_trainer.server.parse_fit_file")
    def test_filter_by_sport(self, mock_parse, mock_scan, reset_server_state, tmp_path):
        """Test filtering by sport type."""
        activities = [
            create_mock_activity("ride1", sport="cycling"),
            create_mock_activity("run1", sport="running"),
        ]
        mock_scan.return_value = _touch_fit_files(tmp_path, [a.id for a in activities])
        mock_parse.side_effect = activities

        from mcp_fit_trainer.server import _filter_activities

        result = _filter_activities(sport="cycling")
        assert len(result) == 1
        assert result[0]["sport"] == "cycling"

    @patch("mcp_fit_trainer.server.scan_fit_directory")
    @patch("mcp_fit_trainer.server.parse_fit_file")
    def test_filter_indoor(self, mock_parse, mock_scan, reset_server_state, tmp_path):
        """Test filtering indoor activities."""
        activities = [
            create_mock_activity("outdoor1", indoor=False),
            create_mock_activity("indoor1", indoor=True),
        ]
        mock_scan.return_value = _touch_fit_files(tmp_path, [a.id for a in activities])
        mock_parse.side_effect = activities

        from mcp_fit_trainer.server import _filter_activities

        result = _filter_activities(indoor=True)
        assert len(result) == 1
        assert result[0]["indoor"] is True

    @patch("mcp_fit_trainer.server.scan_fit_directory")
    @patch("mcp_fit_trainer.server.parse_fit_file")
    def test_unchanged_file_not_reparsed(self, mock_parse, mock_scan, reset_server_state, tmp_path):
        """A file whose mtime matches the cache is served from SQLite, not re-parsed."""
        mock_activity = create_mock_activity()
        fit_path = _touch_fit_files(tmp_path, ["test_ride_001"])[0]
        mock_scan.return_value = [fit_path]
        mock_parse.return_value = mock_activity

        from mcp_fit_trainer.server import _ensure_activities_loaded
        import mcp_fit_trainer.server as server_module

        _ensure_activities_loaded()
        assert mock_parse.call_count == 1
        assert server_module._cache.count() == 1

        # Force a fresh load pass without touching the file's mtime.
        server_module._activities_cache = {}
        server_module._activities_loaded = False
        _ensure_activities_loaded()

        assert mock_parse.call_count == 1  # not re-parsed
        assert len(server_module._activities_cache) == 1
        assert server_module._activities_cache["test_ride_001"].id == "test_ride_001"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
