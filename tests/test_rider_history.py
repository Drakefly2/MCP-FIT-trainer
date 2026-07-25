"""Tests for the durable rider_metrics_history store."""

from datetime import date

import pytest

from mcp_fit_trainer.storage.rider_history import RiderHistory


@pytest.fixture
def history(tmp_path):
    h = RiderHistory(tmp_path / "rider_history.sqlite3", yaml_bulk_import_path=None)
    yield h
    h.close()


class TestRiderHistory:
    def test_empty_returns_none(self, history):
        assert history.get_effective("ftp", date(2024, 1, 1)) is None
        assert history.get_series("ftp") == []

    def test_set_and_get_effective(self, history):
        history.set("ftp", 250, date(2024, 1, 1))
        assert history.get_effective("ftp", date(2024, 6, 1)) == 250

    def test_floor_lookup_before_first_entry_is_none(self, history):
        history.set("ftp", 250, date(2024, 6, 1))
        assert history.get_effective("ftp", date(2024, 1, 1)) is None

    def test_floor_lookup_picks_most_recent_prior_entry(self, history):
        history.set("ftp", 220, date(2024, 1, 1))
        history.set("ftp", 250, date(2024, 6, 1))
        history.set("ftp", 260, date(2024, 12, 1))

        assert history.get_effective("ftp", date(2024, 3, 1)) == 220
        assert history.get_effective("ftp", date(2024, 7, 1)) == 250
        assert history.get_effective("ftp", date(2025, 1, 1)) == 260

    def test_upsert_same_date_overwrites(self, history):
        history.set("ftp", 250, date(2024, 1, 1))
        history.set("ftp", 260, date(2024, 1, 1))

        assert history.get_effective("ftp", date(2024, 1, 1)) == 260
        assert len(history.get_series("ftp")) == 1

    def test_default_date_is_today(self, history):
        history.set("poids", 70)
        series = history.get_series("poids")
        assert series[0]["date"] == date.today().isoformat()

    def test_unknown_metric_raises(self, history):
        with pytest.raises(ValueError):
            history.set("unknown_metric", 1, date(2024, 1, 1))

    def test_persists_across_reopen(self, tmp_path):
        db_path = tmp_path / "rider_history.sqlite3"
        h1 = RiderHistory(db_path, yaml_bulk_import_path=None)
        h1.set("fc_max", 185, date(2024, 1, 1))
        h1.close()

        h2 = RiderHistory(db_path, yaml_bulk_import_path=None)
        try:
            assert h2.get_effective("fc_max", date(2024, 6, 1)) == 185
        finally:
            h2.close()


class TestYamlBulkImport:
    def test_imports_on_first_start_when_table_empty(self, tmp_path):
        yaml_path = tmp_path / "rider_history.yaml"
        yaml_path.write_text(
            """
ftp:
  - date: "2023-01-01"
    value: 200
  - date: "2024-01-01"
    value: 230
poids:
  - date: "2023-01-01"
    value: 68
"""
        )

        h = RiderHistory(tmp_path / "rider_history.sqlite3", yaml_bulk_import_path=yaml_path)
        try:
            assert h.get_effective("ftp", date(2023, 6, 1)) == 200
            assert h.get_effective("ftp", date(2024, 6, 1)) == 230
            assert h.get_effective("poids", date(2023, 6, 1)) == 68
        finally:
            h.close()

    def test_does_not_reimport_when_table_already_populated(self, tmp_path):
        db_path = tmp_path / "rider_history.sqlite3"
        yaml_path = tmp_path / "rider_history.yaml"
        yaml_path.write_text("ftp:\n  - date: '2023-01-01'\n    value: 200\n")

        h1 = RiderHistory(db_path, yaml_bulk_import_path=yaml_path)
        h1.set("ftp", 999, date(2024, 1, 1))
        h1.close()

        h2 = RiderHistory(db_path, yaml_bulk_import_path=yaml_path)
        try:
            # Table wasn't empty, so the YAML shouldn't be re-imported/overwrite.
            assert h2.get_effective("ftp", date(2024, 6, 1)) == 999
        finally:
            h2.close()

    def test_missing_yaml_file_is_ignored(self, tmp_path):
        h = RiderHistory(tmp_path / "rider_history.sqlite3", yaml_bulk_import_path=tmp_path / "missing.yaml")
        try:
            assert h.get_series("ftp") == []
        finally:
            h.close()
