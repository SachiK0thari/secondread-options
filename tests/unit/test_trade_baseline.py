"""T3 baseline pilot: gold answers (worked by hand), scoring and the committed dataset. No network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from evals.trade_baseline import (
    DATASET,
    FIELDS,
    FULL_SIZE,
    PILOT_SIZE,
    Trade,
    extract,
    gold,
    make_trades,
    matches,
    score,
    trade_text,
    write_dataset,
)

from options_scout.core import margin


def _t(**kw: object) -> Trade:
    base: dict[str, object] = dict(
        id="x",
        ticker="NKE",
        strategy="short_put",
        spot=64.5,
        strike=60.0,
        premium=0.6,
        contracts=2,
        dte=32,
        account_type="cash",
        account_size=25_000,
    )
    base.update(kw)
    return Trade(**base)  # type: ignore[arg-type]


def test_short_put_gold_worked_by_hand() -> None:
    # collateral (60 − 0.60) × 200 = 11,880; at −20% the stock is 51.60: (8.40 − 0.60) × 200
    g = gold(_t())
    assert g == {
        "max_loss": 11_880.0,
        "breakeven": 59.4,
        "capital": 11_880.0,
        "share_of_account_pct": 47.52,
        "loss_at_minus_20_pct": 1_560.0,
        "annualized_return_pct": 11.52,  # 0.60 / 59.40 × 365 / 32
        "basis_per_share": 59.4,
    }
    assert g["loss_at_minus_20_pct"] == pytest.approx(
        margin.csp_realistic_loss(64.5, 60.0, 0.6, 0.20, 2)
    )


def test_covered_call_gold_worked_by_hand() -> None:
    # 200 KO at 62 less 0.40 premium; at −20% (49.60): 12.40 − 0.40 = 12.00 a share
    g = gold(_t(ticker="KO", strategy="covered_call", spot=62.0, strike=65.0, premium=0.4))
    assert g == {
        "max_loss": 12_320.0,
        "breakeven": 61.6,
        "capital": 12_320.0,
        "share_of_account_pct": 49.28,
        "loss_at_minus_20_pct": 2_400.0,
        "annualized_return_pct": 7.41,  # 0.40 / 61.60 × 365 / 32 = 7.407%
        "basis_per_share": 65.4,  # called away: 65 + 0.40
    }


def test_long_call_gold_worked_by_hand() -> None:
    # deep in the money: at −20% (144) the 130 call is still worth 14, so the loss is 47.65 × 100
    g = gold(
        _t(
            ticker="GOOGL",
            strategy="long_call",
            spot=180.0,
            strike=130.0,
            premium=61.65,
            contracts=1,
            dte=547,
            account_size=40_000,
        )
    )
    assert g == {
        "max_loss": 6_165.0,
        "breakeven": 191.65,
        "capital": 6_165.0,
        "share_of_account_pct": 15.41,
        "loss_at_minus_20_pct": 4_765.0,
        "annualized_return_pct": None,
        "basis_per_share": 191.65,
    }


def test_matches_within_one_percent() -> None:
    assert matches(11_880.0, 11_880)
    assert matches(11_880.0, "$11,900")  # 0.17% off
    assert not matches(11_880.0, 12_000)  # 1.01% off
    assert matches(0.0, 0) and not matches(0.0, 5)
    assert not matches(59.4, None) and not matches(59.4, "about sixty")


def test_extract_takes_the_last_json_object() -> None:
    reply = 'Working: {"a": 1}\n```json\n{"max_loss": 100, "breakeven": null}\n```'
    assert extract(reply) == {"max_loss": 100, "breakeven": None}
    assert extract('{"max_loss": 5}') == {"max_loss": 5}
    assert extract("no figures") is None


def test_score_skips_figures_that_do_not_apply() -> None:
    want = gold(_t(strategy="long_call", strike=70.0, premium=0.75, contracts=5))
    right = score(want, {f: want[f] for f in FIELDS})
    assert "annualized_return_pct" not in right and all(right.values())
    assert not any(score(want, None).values())


def test_trades_are_varied_and_text_carries_every_input() -> None:
    pilot = make_trades(PILOT_SIZE)
    assert len(pilot) == 20  # the T3 pilot, unchanged by R3
    trades = make_trades()
    assert len(trades) == FULL_SIZE and trades[:20] == pilot  # R3: the pilot plus generated ones
    assert {t.strategy for t in trades} == {"short_put", "covered_call", "long_call"}
    assert {t.account_type for t in trades} == {"cash", "margin", "IRA"}
    for t in trades:
        text = trade_text(t)
        for v in (t.ticker, f"{t.strike:,.2f}", f"{t.premium:.2f}", f"{t.dte} days"):
            assert v in text
        g = gold(t)
        assert g["capital"] is not None and g["capital"] > 0
        assert 0 < t.premium < t.strike
    # the pilot's trades all fit their accounts; R3 keeps some oversized ones on purpose
    assert all(gold(t)["capital"] <= t.account_size for t in pilot)  # type: ignore[operator]


def test_committed_dataset_matches_the_generator(tmp_path: Path) -> None:
    fresh = write_dataset(tmp_path / "g.jsonl")
    committed = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]
    assert committed == fresh
