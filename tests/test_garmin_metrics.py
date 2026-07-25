"""Tests for the durable garmin_connect_metrics store."""

from datetime import date

import pytest

from mcp_fit_trainer.storage.garmin_metrics import GarminMetricsHistory


@pytest.fixture
def history(tmp_path):
    h = GarminMetricsHistory(tmp_path / "garmin_metrics.sqlite3")
    yield h
    h.close()


class TestGarminMetricsHistory:
    def test_empty_returns_none(self, history):
        assert history.get_effective("vo2max", date(2024, 1, 1)) is None
        assert history.get_series("vo2max") == []
        assert history.get_latest("vo2max") is None

    def test_set_and_get_effective(self, history):
        history.set("vo2max", "52", date(2024, 1, 1))
        assert history.get_effective("vo2max", date(2024, 6, 1)) == "52"

    def test_categorical_value_round_trips(self, history):
        history.set("statut_entrainement", "Productive", date(2024, 1, 1))
        assert history.get_effective("statut_entrainement", date(2024, 6, 1)) == "Productive"

    def test_floor_lookup_picks_most_recent_prior_entry(self, history):
        history.set("vo2max", "48", date(2024, 1, 1))
        history.set("vo2max", "52", date(2024, 6, 1))

        assert history.get_effective("vo2max", date(2024, 3, 1)) == "48"
        assert history.get_effective("vo2max", date(2024, 7, 1)) == "52"

    def test_floor_lookup_before_first_entry_is_none(self, history):
        history.set("vo2max", "52", date(2024, 6, 1))
        assert history.get_effective("vo2max", date(2024, 1, 1)) is None

    def test_upsert_same_date_overwrites(self, history):
        history.set("vo2max", "50", date(2024, 1, 1))
        history.set("vo2max", "52", date(2024, 1, 1))

        assert history.get_effective("vo2max", date(2024, 1, 1)) == "52"
        assert len(history.get_series("vo2max")) == 1

    def test_get_latest(self, history):
        history.set("niveau_cyclisme", "44", date(2024, 1, 1))
        history.set("niveau_cyclisme", "47", date(2024, 6, 1))

        assert history.get_latest("niveau_cyclisme") == {"date": "2024-06-01", "value": "47", "source": "garmin_connect"}

    def test_default_date_is_today(self, history):
        history.set("vo2max", "50")
        series = history.get_series("vo2max")
        assert series[0]["date"] == date.today().isoformat()

    def test_default_source_is_garmin_connect(self, history):
        history.set("vo2max", "50", date(2024, 1, 1))
        assert history.get_series("vo2max")[0]["source"] == "garmin_connect"

    def test_custom_source(self, history):
        history.set("vo2max", "50", date(2024, 1, 1), source="csv_import")
        assert history.get_series("vo2max")[0]["source"] == "csv_import"

    def test_unknown_metric_raises(self, history):
        with pytest.raises(ValueError):
            history.set("unknown_metric", "1", date(2024, 1, 1))

    def test_persists_across_reopen(self, tmp_path):
        db_path = tmp_path / "garmin_metrics.sqlite3"
        h1 = GarminMetricsHistory(db_path)
        h1.set("training_effect_aerobic", "3.8", date(2024, 1, 1))
        h1.close()

        h2 = GarminMetricsHistory(db_path)
        try:
            assert h2.get_effective("training_effect_aerobic", date(2024, 6, 1)) == "3.8"
        finally:
            h2.close()
