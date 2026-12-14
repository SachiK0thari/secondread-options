"""M1: the synthetic market that replaces the licensed fixtures.

``scripts/make_synthetic_market.py`` writes ``tests/fixtures/market/``. These tests pin what the
demo relies on: the data is reproducible, every quote is internally consistent, and the two demo
personas get the outcomes the README and the video describe. No network.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from options_scout.cli import run_deterministic_pipeline
from options_scout.config import AppConfig
from options_scout.core import pricing
from options_scout.core.models import UserProfile
from options_scout.core.report import render_portfolio
from options_scout.data.fixtures import DEMO_TICKERS, FixtureStore, TickerFixture
from options_scout.data.market import MarketData

ROOT = Path(__file__).resolve().parents[2]


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "make_synthetic_market", ROOT / "scripts" / "make_synthetic_market.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses look their module up while the file runs
    spec.loader.exec_module(mod)
    return mod


gen = _load_generator()


def _fixtures(config: AppConfig) -> Iterator[TickerFixture]:
    store = FixtureStore(config.paths.fixtures_dir)
    for t in DEMO_TICKERS:
        yield store.load(t)


# ------------------------------------------------------------------------- reproducibility
def test_demo_tickers_are_the_synthetic_set() -> None:
    assert set(DEMO_TICKERS) == set(gen.TICKERS)
    assert len(DEMO_TICKERS) == 10


def test_same_seed_gives_identical_bytes(tmp_path: Path) -> None:
    a = gen.write_all(FixtureStore(tmp_path / "a"), seed=gen.SEED)
    b = gen.write_all(FixtureStore(tmp_path / "b"), seed=gen.SEED)
    assert [p.name for p in a] == [p.name for p in b]
    for pa, pb in zip(a, b, strict=True):
        assert pa.read_bytes() == pb.read_bytes(), pa.name


def test_another_seed_gives_other_data(tmp_path: Path) -> None:
    a = gen.write_all(FixtureStore(tmp_path / "a"), seed=gen.SEED)
    b = gen.write_all(FixtureStore(tmp_path / "b"), seed=gen.SEED + 1)
    assert any(pa.read_bytes() != pb.read_bytes() for pa, pb in zip(a, b, strict=True))


def test_committed_fixtures_are_the_generator_output(config: AppConfig, tmp_path: Path) -> None:
    """A hand edit to a fixture (or a stale one) fails here: re-run the script instead."""
    fresh = gen.write_all(FixtureStore(tmp_path), seed=gen.SEED)
    committed = FixtureStore(config.paths.fixtures_dir).root
    for p in fresh:
        assert (committed / p.name).read_bytes() == p.read_bytes(), (
            f"{p.name} differs from the generator: run scripts/make_synthetic_market.py"
        )


def test_everything_is_marked_synthetic(config: AppConfig) -> None:
    for fx in _fixtures(config):
        assert fx.recorded_with == "synthetic"
        assert fx.snapshot.spot.price == gen.TICKERS[fx.snapshot.ticker].price
    idx = FixtureStore(config.paths.fixtures_dir).load_indices()
    assert idx.recorded_with == "synthetic"
    assert idx.vix_source is None  # no third-party series, so nothing to cite


# -------------------------------------------------------------------------- chain validity
def test_every_chain_is_internally_consistent(config: AppConfig) -> None:
    session = gen.SESSION.date()
    r = gen.RISK_FREE_PERCENT / 100.0
    for fx in _fixtures(config):
        snap = fx.snapshot
        S = snap.spot.price
        q = snap.dividend_yield
        assert fx.close_history[-1] == S
        assert len(fx.close_history) == 90 and min(fx.close_history) > 0
        symbols: set[str] = set()
        dtes = sorted((c.expiry - session).days for c in snap.chains)
        assert any(20 <= d <= 60 for d in dtes), f"{snap.ticker}: no near-term chain"
        assert any(30 <= d <= 45 for d in dtes), f"{snap.ticker}: nothing in the CSP window"
        assert any(d >= 365 for d in dtes), f"{snap.ticker}: no LEAPS chain"
        assert max(dtes) <= 800
        for chain in snap.chains:
            assert chain.ticker == snap.ticker and chain.as_of == gen.SESSION
            T = pricing.years_to_expiry((chain.expiry - session).days)
            for side, rows in (("call", chain.calls), ("put", chain.puts)):
                assert len(rows) >= 20, f"{snap.ticker} {chain.expiry} {side}: thin chain"
                strikes = [x.strike for x in rows]
                assert strikes == sorted(strikes) and len(set(strikes)) == len(strikes)
                mids = [x.mid for x in rows]
                # no-arbitrage: calls cheapen and puts dearen as the strike rises
                pairs = list(pairwise(mids))
                if side == "call":
                    assert all(a >= b for a, b in pairs), f"{snap.ticker} {chain.expiry} calls"
                else:
                    assert all(a <= b for a, b in pairs), f"{snap.ticker} {chain.expiry} puts"
                for x in rows:
                    assert x.kind == side and x.expiry == chain.expiry
                    assert x.contract_symbol not in symbols
                    symbols.add(x.contract_symbol)
                    assert 0 <= x.bid < x.ask, x.contract_symbol
                    assert x.mid >= pricing.intrinsic(S, x.strike, x.kind) - 1e-9
                    assert 0.05 <= x.iv <= 1.5
                    if x.bid > 0:
                        solved = pricing.implied_vol(x.mid, S, x.strike, T, r, q, x.kind)
                        assert solved is not None, x.contract_symbol


@pytest.mark.parametrize("ticker", DEMO_TICKERS)
def test_snapshot_builds_cleanly_from_the_synthetic_data(config: AppConfig, ticker: str) -> None:
    md = MarketData.from_config(config, mode="fixture")
    snap = md.build_snapshot(ticker)
    assert not snap.source_errors
    assert snap.hv30 is not None and snap.atm_iv is not None
    assert snap.iv_rank_source == "hv_proxy"


def test_regime_inputs(config: AppConfig) -> None:
    md = MarketData.from_config(config, mode="fixture")
    vix, pct = md.get_vix_percentile()
    assert 10 <= vix <= 40 and 0 <= pct <= 100
    assert md.get_risk_free_rate() == pytest.approx(gen.RISK_FREE_PERCENT / 100.0)
    assert md.now() == gen.SESSION


# ------------------------------------------------------------------------- demo personas
def _run(config: AppConfig, account: float, risk: str) -> dict[str, Any]:
    profile = UserProfile(
        buying_power=account,
        account_value=account,
        account_type="cash",
        risk_profile=risk,  # type: ignore[arg-type]
    )
    md = MarketData.from_config(config, mode="fixture")
    out = run_deterministic_pipeline(config, profile, list(DEMO_TICKERS), md=md)
    out["profile"] = profile
    return out


@pytest.fixture(scope="module")
def balanced_60k() -> dict[str, Any]:
    from options_scout.config import load_config

    return _run(load_config(ROOT), 60_000.0, "balanced")


@pytest.fixture(scope="module")
def conservative_25k() -> dict[str, Any]:
    from options_scout.config import load_config

    return _run(load_config(ROOT), 25_000.0, "conservative")


def test_balanced_60k_gets_a_put_and_a_leaps(balanced_60k: dict[str, Any]) -> None:
    port = balanced_60k["portfolio"]
    assert not port.account_too_small
    strategies = {p.strategy for p in port.positions}
    assert {"csp", "leaps"} <= strategies, port.skipped[:10]
    # the affordable quality names are the ones that produce candidates
    csp_tickers = {c.ticker for c in balanced_60k["csp"]}
    assert {"KO", "CSCO", "NKE"} <= csp_tickers
    sized = {p.ticker for p in port.positions}
    assert sized & {"KO", "CSCO", "NKE"}


def test_conservative_25k_sizes_no_put_and_says_why(conservative_25k: dict[str, Any]) -> None:
    port = conservative_25k["portfolio"]
    assert not [p for p in port.positions if p.strategy == "csp"]
    cheap = [d for d in port.skipped_detail if d.ticker in {"KO", "CSCO", "NKE"}]
    csp_cheap = [d for d in cheap if d.candidate_id.startswith("CSP-")]
    assert csp_cheap, "the affordable names must reach the sizer"
    # the binding limit is the 2% realistic-loss rule, not a missing candidate
    assert all(d.reason == "max loss per position" for d in csp_cheap)
    assert all(d.min_account_value and d.min_account_value > 25_000 for d in csp_cheap)
    text = render_portfolio(port, conservative_25k["ranked"], account_type="cash")
    assert "max loss per position" in text


def test_elf_fails_the_quality_gate_and_the_rest_pass(balanced_60k: dict[str, Any]) -> None:
    checks = {q.ticker: q for q in balanced_60k["quality"]}
    assert set(checks) == set(DEMO_TICKERS)
    elf = checks["ELF"]
    assert not elf.passed
    assert any("implied volatility" in reason for reason in elf.reasons)
    assert [t for t, q in checks.items() if not q.passed] == ["ELF"]


def test_earnings_inside_the_put_window_shows(balanced_60k: dict[str, Any]) -> None:
    lines = balanced_60k["csp_exclusions"]
    for t in gen.EARNINGS_IN_PUT_WINDOW:
        assert any(line.startswith(f"{t}:") and "earnings" in line for line in lines), lines


def test_trade_check_hero_numbers(config: AppConfig) -> None:
    """The video's pasted trade: sell 1 NKE 60 put, about 30 days, $1.20, on $25k."""
    store = FixtureStore(config.paths.fixtures_dir)
    nke = store.load("NKE").snapshot
    assert nke.spot.price == 64.0
    session = gen.SESSION.date()
    near = [c for c in nke.chains if 28 <= (c.expiry - session).days <= 45]
    puts = [p for c in near for p in c.puts if p.strike == 60.0]
    assert puts, "an NKE 60 put about 30 days out"
    # the quoted premium is near the $1.20 the script pastes, so the scene reads true
    assert any(math.isclose(p.mid, 1.20, abs_tol=0.25) for p in puts), [p.mid for p in puts]


def test_session_is_a_weekday_close() -> None:
    assert gen.SESSION.weekday() < 5
    assert (gen.SESSION.hour, gen.SESSION.minute) == (21, 0)  # 16:00 in New York
