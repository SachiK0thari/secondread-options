"""M3: bundled data is labelled "Simulated data, not real quotes" wherever a price can be seen.

The bundled market (``tests/fixtures/market/``) is synthetic. The report header, the market
overview strip and the Setup tab's data-source choice must never let a reader take its prices for
real quotes. Live sources keep their delayed-data wording. No network.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ui import compute
from ui.session import SOURCE_SAMPLE

from options_scout.core.report import SIMULATED_DATA_LABEL, render_data_source

SESSION = datetime(2026, 11, 5, 14, 2, tzinfo=UTC)


def test_the_label_text() -> None:
    assert SIMULATED_DATA_LABEL == "Simulated data, not real quotes"


def test_report_header_labels_fixture_data_as_simulated() -> None:
    line = render_data_source("fixture")
    assert SIMULATED_DATA_LABEL in line
    assert "delayed" not in line and "fixture" not in line


def test_report_header_keeps_delayed_wording_for_live_data() -> None:
    line = render_data_source("live")
    assert SIMULATED_DATA_LABEL not in line
    assert line == "live market data · delayed data"


def test_strip_data_age_labels_fixture_data_as_simulated() -> None:
    age = compute.data_age(False, SESSION, SESSION + timedelta(minutes=5))
    assert age == f"{SIMULATED_DATA_LABEL} (dated 2026-11-05)"


def test_strip_data_age_live_is_unchanged() -> None:
    age = compute.data_age(True, SESSION, SESSION + timedelta(minutes=14, seconds=40))
    assert SIMULATED_DATA_LABEL not in age


def test_setup_radio_option_names_the_data_simulated() -> None:
    assert SOURCE_SAMPLE.startswith(SIMULATED_DATA_LABEL)
