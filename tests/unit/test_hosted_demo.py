"""The hosted-demo guard: a deployment other people can open never reaches live market data.

MarketData.app's licence allows its data to the licensee only, so a public deployment must not
answer a visitor with the operator's token, must not let a visitor paste one, and must not fall
back to ``MARKETDATA_TOKEN`` in the environment. ``hosted_demo`` is the single switch; these
tests pin both layers of it (the sources the form offers, and ``market_for`` on the way in).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from options_scout.config import AppConfig, load_config

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def cfg() -> AppConfig:
    return load_config(ROOT)


def _hosted(cfg: AppConfig, on: bool) -> AppConfig:
    return cfg.model_copy(update={"settings": cfg.settings.model_copy(update={"hosted_demo": on})})


# ------------------------------------------------------------------ the setting itself
def test_hosted_demo_is_off_by_default(cfg: AppConfig) -> None:
    """Local runs are unaffected: the committed settings.yaml keeps live data available."""
    assert cfg.settings.hosted_demo is False


@pytest.mark.parametrize(
    "value,expected",
    [("1", True), ("true", True), ("yes", True), ("on", True), ("0", False), ("false", False)],
)
def test_env_var_sets_it(monkeypatch: pytest.MonkeyPatch, value: str, expected: bool) -> None:
    monkeypatch.setenv("OPTIONS_SCOUT_HOSTED_DEMO", value)
    assert load_config(ROOT).settings.hosted_demo is expected


def test_env_var_tolerates_case_and_spaces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPTIONS_SCOUT_HOSTED_DEMO", "  TRUE ")
    assert load_config(ROOT).settings.hosted_demo is True


# ------------------------------------------------------------------ the offered sources
def test_hosted_demo_offers_only_the_synthetic_source(
    monkeypatch: pytest.MonkeyPatch, cfg: AppConfig
) -> None:
    from ui import session

    monkeypatch.setattr(session, "CFG", _hosted(cfg, True))
    sources = session.data_sources()
    assert sources == [session.SOURCE_SAMPLE]
    assert session.SOURCE_MARKETDATA not in sources
    assert session.SOURCE_TRADIER not in sources


def test_local_run_still_offers_both_providers(
    monkeypatch: pytest.MonkeyPatch, cfg: AppConfig
) -> None:
    from ui import session

    monkeypatch.setattr(session, "CFG", _hosted(cfg, False))
    sources = session.data_sources()
    assert session.SOURCE_MARKETDATA in sources and session.SOURCE_TRADIER in sources


# ------------------------------------------------------------------ market_for enforces it again
@pytest.mark.parametrize("choice", ["SOURCE_MARKETDATA", "SOURCE_TRADIER"])
def test_market_for_refuses_a_live_source_in_a_hosted_demo(
    monkeypatch: pytest.MonkeyPatch, cfg: AppConfig, choice: str
) -> None:
    """Defence in depth: a stale widget value or a tampered session must not reach a provider."""
    from ui import session

    monkeypatch.setattr(session, "CFG", _hosted(cfg, True))
    with pytest.raises(ValueError, match="synthetic data only"):
        session.market_for(getattr(session, choice), "a-pasted-token", True)


def test_market_for_refuses_even_with_an_operator_token_in_the_environment(
    monkeypatch: pytest.MonkeyPatch, cfg: AppConfig
) -> None:
    """The empty-field fallback to MARKETDATA_TOKEN is closed, not merely hidden."""
    from ui import session

    monkeypatch.setenv("MARKETDATA_TOKEN", "operator-token-must-never-be-used")
    monkeypatch.setattr(session, "CFG", _hosted(cfg, True))
    with pytest.raises(ValueError, match="synthetic data only"):
        session.market_for(session.SOURCE_MARKETDATA, "", True)


def test_market_for_still_serves_the_synthetic_source_in_a_hosted_demo(
    monkeypatch: pytest.MonkeyPatch, cfg: AppConfig
) -> None:
    from ui import session

    monkeypatch.setattr(session, "CFG", _hosted(cfg, True))
    md: Any = session.market_for(session.SOURCE_SAMPLE, "", True)
    assert md is not None
