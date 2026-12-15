"""W1: the trade check's figures, pinned to numbers worked by hand (not by the code under test)."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from options_scout.config import AppConfig, get_config
from options_scout.core import pricing
from options_scout.core.models import TradeCheck, TradeParse, TradeSpec
from options_scout.core.payoff import covered_call_legs, payoff
from options_scout.core.trade_check import (
    TradeSpecError,
    check_trade,
    legs_for,
    missing_fields,
    resolve,
    spec_from,
    trade_payload,
)

AS_OF = date(2026, 12, 11)
GOLD = Path(__file__).resolve().parents[2] / "evals" / "datasets" / "test" / "trade_gold.jsonl"


@pytest.fixture(scope="module")
def cfg() -> AppConfig:
    return get_config()


def _check(cfg: AppConfig, spec: TradeSpec, **kw: object) -> TradeCheck:
    args: dict[str, object] = {
        "as_of": AS_OF,
        "cfg": cfg.trade_check,
        "constraints": cfg.risk.constraints,
        "realistic_drop": cfg.risk.realistic_loss_drop,
        "rate": 0.04,
    }
    args.update(kw)
    return check_trade(spec, **args)  # type: ignore[arg-type]


HERO = TradeSpec(
    ticker="NKE",
    strategy="short_put",
    strike=60,
    premium=1.20,
    contracts=1,
    dte=30,
    spot=64,
    account_size=25_000,
    account_type="cash",
    risk_profile="conservative",
)


def test_hero_short_put_figures(cfg: AppConfig) -> None:
    c = _check(cfg, HERO)
    assert c.max_loss == pytest.approx(5_880)  # (60 - 1.20) x 100
    assert c.breakeven == pytest.approx(58.80)
    assert c.capital == pytest.approx(5_880) and c.collateral == pytest.approx(5_880)
    assert c.assignment_cash == pytest.approx(6_000)
    assert c.share_of_account_pct == pytest.approx(23.52)  # 5,880 / 25,000
    assert c.max_gain == pytest.approx(120) and c.premium_income == pytest.approx(120)
    # stress: the stock at 57.60, 51.20 and 44.80
    assert [r.loss for r in c.stress] == pytest.approx([120, 760, 1_400])
    assert [r.stock_price for r in c.stress] == pytest.approx([57.6, 51.2, 44.8])
    # the realistic loss is the -30% row: (60 - 44.80 - 1.20) x 100 = 1,400, 5.6% of 25k
    assert c.realistic_loss == pytest.approx(1_400) and c.realistic_drop_pct == pytest.approx(30)
    loss_limit = next(lim for lim in c.limits if lim.name == "max_loss_per_position")
    assert loss_limit.value == pytest.approx(0.056) and loss_limit.limit == pytest.approx(0.02)
    assert loss_limit.within is False
    notional = next(lim for lim in c.limits if lim.name == "max_short_put_notional_x")
    assert notional.value == pytest.approx(0.24) and notional.within
    assert c.annualized_return_pct == pytest.approx(1.2 / 58.8 * 365 / 30 * 100)  # 24.83
    assert c.basis_per_share == pytest.approx(58.80)
    assert c.spec.expiry == date(2027, 1, 10)
    assert c.long_term_from == date(2028, 1, 11)
    assert c.risk_profile == "conservative" and not c.warnings


def test_hero_payload_rounds_and_names_the_limit(cfg: AppConfig) -> None:
    p = trade_payload(_check(cfg, HERO), "Education, not advice.")
    t = p["trade"]
    assert t["max_loss"] == 5_880 and t["breakeven"] == 58.8 and t["realistic_loss"] == 1_400
    assert t["realistic_loss_pct_of_account"] == 5.6 and t["annualized_return_pct"] == 24.83
    assert t["limits"][0]["value_pct"] == 5.6 and t["limits"][0]["limit_pct"] == 2
    assert t["limits"][0]["status"] == "above"
    assert [r["shock"] for r in t["stress"]] == ["-10%", "-20%", "-30%"]
    assert p["disclaimer"] == "Education, not advice."


def test_small_percentages_keep_three_significant_figures(cfg: AppConfig) -> None:
    """A share of the account under 1% keeps three significant figures, so a reply that states
    0.012% is not checked against 0.01 (R3 false rejects); 1% and up keep two decimals."""
    spec = TradeSpec(
        ticker="KO", strategy="long_call", strike=70, premium=0.03, contracts=1, dte=30, spot=68,
        account_size=25_000,
    )  # fmt: skip
    t = trade_payload(_check(cfg, spec), "Education, not advice.")["trade"]
    assert t["share_of_account_pct"] == 0.012  # $3 of $25,000
    assert t["limits"][0]["value_pct"] == 0.012
    big = trade_payload(_check(cfg, HERO), "Education, not advice.")["trade"]
    assert big["share_of_account_pct"] == 23.52 and big["annualized_return_pct"] == 24.83


@pytest.mark.parametrize(
    ("value", "digits", "want"),
    [
        (0.31666666, 2, 0.317),
        (0.0124, 2, 0.0124),
        (0.04400001, 2, 0.044),
        (0.096, 2, 0.096),
        (0.2834158992, 2, 0.283),
        (5.6, 2, 5.6),
        (24.8299, 2, 24.83),
        (35.24, 1, 35.2),
        (0.0, 2, 0),
        (-0.01234, 2, -0.0123),
        (None, 2, None),
    ],
)
def test_pct_rounding(value: float | None, digits: int, want: float | None) -> None:
    from options_scout.core.trade_check import _pct

    assert _pct(value, digits) == want


def test_covered_call_figures(cfg: AppConfig) -> None:
    spec = TradeSpec(
        ticker="KO", strategy="covered_call", strike=70, premium=0.80, dte=30, spot=68,
        account_size=60_000,
    )  # fmt: skip
    c = _check(cfg, spec)
    assert c.max_loss == pytest.approx(6_720)  # (68 - 0.80) x 100, the stock to zero
    assert c.breakeven == pytest.approx(67.20)
    assert c.max_gain == pytest.approx(280)  # (70 - 68 + 0.80) x 100
    assert c.capital == pytest.approx(6_720)
    assert c.annualized_return_pct == pytest.approx(0.8 / 67.2 * 365 / 30 * 100)
    # -20%: shares at 54.40 lose 1,360, the premium kept is 80
    assert c.stress[1].loss == pytest.approx(1_280)
    assert c.basis_per_share == pytest.approx(70.80)  # effective sale price
    assert c.long_term_from is None and "qualified" in c.holding_note
    assert any("today's price" in a for a in c.assumptions)
    assert c.risk_profile == "balanced"  # the default when none is stated


def test_covered_call_on_shares_bought_earlier(cfg: AppConfig) -> None:
    spec = TradeSpec(
        ticker="KO", strategy="covered_call", strike=70, premium=0.80, dte=30, spot=68,
        stock_cost=55,
    )  # fmt: skip
    c = _check(cfg, spec)
    assert c.breakeven == pytest.approx(54.20) and c.max_gain == pytest.approx(1_580)
    assert c.max_loss == pytest.approx(5_420)


def test_long_call_figures(cfg: AppConfig) -> None:
    spec = TradeSpec(
        ticker="AAPL", strategy="long_call", strike=250, premium=5, contracts=2, dte=46,
        spot=240, account_size=25_000,
    )  # fmt: skip
    c = _check(cfg, spec)
    assert c.max_loss == pytest.approx(1_000) and c.max_gain is None
    assert c.breakeven == pytest.approx(255) and c.capital == pytest.approx(1_000)
    assert c.premium_paid == pytest.approx(1_000) and c.premium_income is None
    assert c.share_of_account_pct == pytest.approx(4.0)
    assert c.annualized_return_pct is None
    assert [r.loss for r in c.stress] == pytest.approx([1_000, 1_000, 1_000])
    assert c.basis_per_share == pytest.approx(255)
    assert [lim.name for lim in c.limits] == ["max_loss_per_position"]


def test_covered_call_legs_match_the_closed_forms() -> None:
    legs = covered_call_legs(68, 70, 0.8, 2)
    assert payoff(legs, 0) == pytest.approx(-(68 - 0.8) * 200)
    assert payoff(legs, 67.2) == pytest.approx(0)
    assert payoff(legs, 90) == pytest.approx((70 - 68 + 0.8) * 200)


def test_implied_vol_round_trip_and_probability_otm(cfg: AppConfig) -> None:
    premium = pricing.bsm_price(64, 60, 30 / 365, 0.04, 0.0, 0.30, "put")
    spec = HERO.model_copy(update={"premium": premium})
    c = _check(cfg, spec)
    assert c.implied_vol == pytest.approx(0.30, abs=1e-6)
    want = pricing.prob_otm(64, 60, 30 / 365, 0.04, 0.0, 0.30, "put")
    assert c.prob_otm == pytest.approx(want, abs=1e-6) and 0.5 < want < 1


def test_premium_below_intrinsic_has_no_vol_and_says_so(cfg: AppConfig) -> None:
    spec = HERO.model_copy(update={"strike": 70.0, "premium": 2.0})  # 6 in the money
    c = _check(cfg, spec)
    assert c.implied_vol is None and c.prob_otm is None
    assert any("intrinsic" in w for w in c.warnings)
    assert any("in the money" in w for w in c.warnings)


def test_earnings_inside_the_window_and_spread_warnings(cfg: AppConfig) -> None:
    spec = HERO.model_copy(update={"bid": 0.90, "ask": 1.50})
    c = _check(cfg, spec, earnings_date=date(2026, 12, 20))
    assert c.earnings_in_window is True and any("earnings" in w for w in c.warnings)
    assert c.spread_pct == pytest.approx(0.5)
    assert any("spread" in w for w in c.warnings)
    outside = _check(cfg, HERO, earnings_date=date(2027, 3, 18))
    assert outside.earnings_in_window is False and not outside.warnings


def test_collateral_above_the_account_is_named(cfg: AppConfig) -> None:
    c = _check(cfg, HERO.model_copy(update={"contracts": 5, "account_size": 25_000.0}))
    assert any("larger than the whole account" in w for w in c.warnings)


def test_spot_from_market_data_and_expiry_from_date(cfg: AppConfig) -> None:
    spec = HERO.model_copy(update={"spot": None, "dte": None, "expiry": date(2027, 1, 15)})
    c = _check(cfg, spec, spot=64.0)
    assert c.spec.spot == 64 and c.spec.dte == 35
    assert any("market data" in a for a in c.assumptions)


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"dte": None}, "expiry"),
        ({"expiry": AS_OF - timedelta(days=1), "dte": None}, "not after"),
        ({"premium": 61.0}, "at or above the strike"),
        ({"dte": 5_000}, "beyond"),
    ],
)
def test_impossible_trades_are_refused(cfg: AppConfig, update: dict, message: str) -> None:
    with pytest.raises(TradeSpecError, match=message):
        _check(cfg, HERO.model_copy(update=update))


def test_no_spot_anywhere_is_refused() -> None:
    with pytest.raises(TradeSpecError, match="no stock price"):
        resolve(HERO.model_copy(update={"spot": None}), as_of=AS_OF)


def test_missing_fields_and_spec_from() -> None:
    assert missing_fields(TradeParse()) == [
        "ticker", "strategy", "strike", "premium", "expiry or days to expiry",
    ]  # fmt: skip
    parsed = TradeParse(ticker="nke", strategy="short_put", strike=60, premium=1.2, dte=30)
    assert missing_fields(parsed) == []
    spec = spec_from(parsed)
    assert spec.ticker == "NKE" and spec.contracts == 1
    with pytest.raises(TradeSpecError):
        spec_from(TradeParse(ticker="NKE"))


def test_every_pilot_gold_figure_is_reproduced(cfg: AppConfig) -> None:
    """The T3 gold set (``evals/trade_baseline.py``) and the trade check agree on every figure,
    so the eval's gold and the product's numbers are one computation."""
    rows = [json.loads(line) for line in GOLD.read_text().splitlines() if line.strip()]
    assert len(rows) >= 20
    for row in rows:
        spec = TradeSpec(
            ticker=row["ticker"], strategy=row["strategy"], strike=row["strike"],
            premium=row["premium"], contracts=row["contracts"], dte=row["dte"],
            spot=row["spot"], account_size=row["account_size"],
        )  # fmt: skip
        c = _check(cfg, spec, as_of=date.fromisoformat(row["expiry"]) - timedelta(row["dte"]))
        g = row["gold"]
        assert c.max_loss == pytest.approx(g["max_loss"], abs=0.01), row["id"]
        assert c.breakeven == pytest.approx(g["breakeven"], abs=0.01), row["id"]
        assert c.capital == pytest.approx(g["capital"], abs=0.01), row["id"]
        assert c.share_of_account_pct == pytest.approx(g["share_of_account_pct"], abs=0.01)
        assert c.stress[1].loss == pytest.approx(g["loss_at_minus_20_pct"], abs=0.01), row["id"]
        if g["annualized_return_pct"] is None:
            assert c.annualized_return_pct is None
        else:
            assert c.annualized_return_pct == pytest.approx(g["annualized_return_pct"], abs=0.01)
        assert c.basis_per_share == pytest.approx(g["basis_per_share"], abs=0.01), row["id"]


def test_legs_for_each_strategy() -> None:
    assert [leg.kind for leg in legs_for(resolve(HERO, as_of=AS_OF))] == ["put"]
    cc = HERO.model_copy(update={"strategy": "covered_call", "strike": 70.0, "premium": 0.8})
    assert [leg.kind for leg in legs_for(resolve(cc, as_of=AS_OF))] == ["stock", "call"]
