"""M3: bundled data is labelled "Simulated data, not real quotes" wherever a price can be seen.

The bundled market (``tests/fixtures/market/``) is synthetic. The report header, the market
overview strip, the Setup tab's data-source choice and the chat's screen summary must never let a
reader take its prices for real quotes. Live sources keep their delayed-data wording. No network.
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


def test_chat_screen_summary_names_fixture_data_simulated() -> None:
    from options_scout.agent.chat import _data_note

    assert _data_note("fixture") == f"{SIMULATED_DATA_LABEL}."
    assert "delayed" not in _data_note("fixture")
    assert _data_note("live") == "Market data is delayed."


def test_page_banner_names_fixture_data_simulated() -> None:
    from ui.session import data_label

    assert SIMULATED_DATA_LABEL in data_label("fixture") and "delayed" not in data_label("fixture")
    assert data_label("live") == "Market data is **delayed**, for education only."


def test_money_puts_the_sign_before_the_dollar() -> None:
    from ui.session import money

    assert money(-120) == "-$120" and money(1400.4) == "$1,400" and money(-0.2) == "$0"
    assert money(None) == "n/a"
