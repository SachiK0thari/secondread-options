"""Trade check (W1): the figures of one pasted options trade, computed, never judged.

A ``TradeSpec`` (short put, covered call or long call) goes in; a ``TradeCheck`` comes out:

* max loss, max gain, breakeven, the capital the trade ties up and its share of the account;
* the P&L at expiry if the stock finishes 10, 20 or 30% lower (``config/trade_check.yaml``);
* the realistic loss (the risk profile's stress drop, ``realistic_loss_drop``) against the
  profile's per-position limit, and for a short put the notional against its notional limit;
* the annualised return of a premium received;
* the implied vol the stated premium implies (``pricing.implied_vol``) and the risk-neutral
  probability the option expires out of the money at that vol;
* the cost basis on assignment or exercise (``core/tax.py``) and when shares acquired at expiry
  would turn long-term;
* warnings: earnings inside the window, a wide or missed quote, an in-the-money short option,
  collateral larger than the account.

Pure functions: no I/O, no LLM. Every figure is for the whole position (all contracts, 100
shares each), at expiration, before commissions and dividends, with no early assignment.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from options_scout.config import Constraints, TradeCheckConfig
from options_scout.core import margin, tax
from options_scout.core.models import (
    LimitCheck,
    OptionKind,
    RiskProfile,
    StressRow,
    TradeCheck,
    TradeParse,
    TradeSpec,
)
from options_scout.core.payoff import (
    MULTIPLIER,
    Leg,
    covered_call_legs,
    csp_legs,
    long_call_legs,
    payoff,
)
from options_scout.core.pricing import implied_vol, mid_price, prob_otm, spread_pct

STRATEGY_TEXT = {
    "short_put": "cash-secured put (sold)",
    "covered_call": "covered call (shares held, call sold)",
    "long_call": "call (bought)",
}
REQUIRED = ("ticker", "strategy", "strike", "premium", "expiry or days to expiry")


class TradeSpecError(ValueError):
    """The trade cannot be checked as stated (a missing or contradictory figure)."""


# --------------------------------------------------------------------------- resolution
def missing_fields(parsed: TradeParse) -> list[str]:
    """What a check cannot do without, in ``REQUIRED`` order; spot and account are optional
    (spot comes from market data, the account only adds the share-of-account figures)."""
    out: list[str] = []
    if not parsed.ticker:
        out.append("ticker")
    if parsed.strategy is None:
        out.append("strategy")
    if parsed.strike is None:
        out.append("strike")
    if parsed.premium is None:
        out.append("premium")
    if parsed.expiry is None and parsed.dte is None:
        out.append("expiry or days to expiry")
    return out


def spec_from(parsed: TradeParse) -> TradeSpec:
    """A ``TradeSpec`` from a complete parse (``missing_fields`` is empty); raises otherwise."""
    missing = missing_fields(parsed)
    if missing:
        raise TradeSpecError(f"missing: {', '.join(missing)}")
    return TradeSpec(
        ticker=parsed.ticker or "",
        strategy=parsed.strategy or "short_put",
        strike=parsed.strike or 0.0,
        premium=parsed.premium if parsed.premium is not None else 0.0,
        contracts=parsed.contracts or 1,
        expiry=parsed.expiry,
        dte=parsed.dte,
        spot=parsed.spot,
        stock_cost=parsed.stock_cost,
        account_size=parsed.account_size,
        account_type=parsed.account_type,
        risk_profile=parsed.risk_profile,
    )


def resolve(
    spec: TradeSpec, *, as_of: date, spot: float | None = None, max_dte: int | None = None
) -> TradeSpec:
    """``spec`` with ``dte``, ``expiry`` and ``spot`` filled. The stated expiry wins over a
    stated day count; the stated spot wins over the ``spot`` argument (market data)."""
    expiry, dte = spec.expiry, spec.dte
    if expiry is not None:
        dte = (expiry - as_of).days
        if dte < 1:
            raise TradeSpecError(f"the expiry {expiry.isoformat()} is not after {as_of}")
    elif dte is not None:
        expiry = as_of + timedelta(days=dte)
    else:
        raise TradeSpecError("an expiry or a number of days to expiry is needed")
    if max_dte is not None and dte > max_dte:
        raise TradeSpecError(f"{dte} days to expiry is beyond the {max_dte} days checked")
    s = spec.spot if spec.spot is not None else spot
    if s is None:
        raise TradeSpecError(f"no stock price for {spec.ticker}: state it, e.g. 'NKE at 64'")
    if spec.strategy == "covered_call" and spec.premium >= (spec.stock_cost or s):
        raise TradeSpecError("a call premium at or above the share price is not a covered call")
    if spec.strategy == "short_put" and spec.premium >= spec.strike:
        raise TradeSpecError("a put premium at or above the strike cannot be right")
    return spec.model_copy(update={"expiry": expiry, "dte": dte, "spot": s})


def legs_for(spec: TradeSpec) -> list[Leg]:
    """Payoff legs of a resolved spec (``core/payoff.py``)."""
    if spec.strategy == "short_put":
        return csp_legs(spec.strike, spec.premium, spec.contracts)
    if spec.strategy == "covered_call":
        return covered_call_legs(_stock_cost(spec), spec.strike, spec.premium, spec.contracts)
    return long_call_legs(spec.strike, spec.premium, spec.contracts)


def _stock_cost(spec: TradeSpec) -> float:
    cost = spec.stock_cost if spec.stock_cost is not None else spec.spot
    if cost is None:
        raise TradeSpecError("resolve the spec first: no stock price")
    return cost


def _kind(spec: TradeSpec) -> OptionKind:
    return "put" if spec.strategy == "short_put" else "call"


# ------------------------------------------------------------------------------ figures
def max_loss(legs: list[Leg], strike: float, spot: float) -> float:
    """Worst P&L at expiry over the points where these payoffs bend or end: zero, the strike,
    today's price and three times the larger (a long call's worst case is any price below K)."""
    points = sorted({0.0, strike, spot, 3.0 * max(spot, strike)})
    return max(0.0, -min(payoff(legs, s) for s in points))


def breakeven(spec: TradeSpec) -> float:
    if spec.strategy == "short_put":
        return spec.strike - spec.premium
    if spec.strategy == "covered_call":
        return _stock_cost(spec) - spec.premium
    return spec.strike + spec.premium


def capital(spec: TradeSpec) -> tuple[float, str]:
    """Dollars the trade ties up, and what they are."""
    shares = spec.contracts * MULTIPLIER
    if spec.strategy == "short_put":
        return margin.csp_collateral(spec.strike, spec.premium) * spec.contracts, (
            "cash collateral net of the premium received"
        )
    if spec.strategy == "covered_call":
        return (_stock_cost(spec) - spec.premium) * shares, (
            "cost of the shares net of the premium received"
        )
    return spec.premium * shares, "premium paid"


def annualized_return_pct(spec: TradeSpec) -> float | None:
    """Premium received over the capital it ties up, annualised on a 365-day year; None for a
    bought call (no premium is received)."""
    dte = spec.dte or 0
    if spec.strategy == "short_put":
        return margin.csp_annualized_return(spec.strike, spec.premium, dte) * 100
    if spec.strategy == "covered_call":
        base = _stock_cost(spec) - spec.premium
        if dte <= 0 or base <= 0:
            raise TradeSpecError("days to expiry and the net share cost must be positive")
        return spec.premium / base * 365.0 / dte * 100
    return None


def stress_rows(
    legs: list[Leg], spot: float, drops: list[float], account: float | None
) -> list[StressRow]:
    rows = []
    for d in drops:
        price = spot * (1.0 - d)
        pnl = payoff(legs, price)
        loss = max(0.0, -pnl)
        rows.append(
            StressRow(
                drop_pct=round(d * 100, 6),
                stock_price=price,
                pnl=pnl,
                loss=loss,
                loss_pct_of_account=None if not account else loss / account * 100,
            )
        )
    return rows


def basis(spec: TradeSpec) -> tuple[float, str, date | None, str]:
    """Per-share basis (or sale price), its label, the long-term date of shares acquired at
    expiry, and the holding-period note (``core/tax.py``, ``knowledge/tax/``)."""
    expiry = spec.expiry
    if spec.strategy == "short_put":
        b = tax.assigned_share_basis(spec.strike, spec.premium, spec.contracts).basis_per_share
        lt = tax.long_term_threshold(expiry) if expiry else None
        note = (
            "If the put is assigned at expiry the premium is not taxed on its own: it lowers the "
            "cost basis of the shares, and their holding period starts the day after assignment"
        )
        if lt:
            note += f", so a sale would be long-term from {lt.isoformat()}"
        return b, "cost basis per share if assigned", lt, note + "."
    if spec.strategy == "covered_call":
        sale = spec.strike + spec.premium
        note = (
            "If the shares are called away the premium is added to the sale price. A call that "
            "is not 'qualified' (deep in the money, or too short-dated) can suspend the shares' "
            "holding period"
        )
        return sale, "effective sale price per share if called away", None, note + "."
    b = tax.exercise_basis(spec.strike, spec.premium, spec.contracts).basis_per_share
    lt = tax.long_term_threshold(expiry) if expiry else None
    note = (
        "If the call is exercised the shares' cost basis is the strike plus the premium paid, and "
        "their holding period starts the day after exercise; the option's own holding period does "
        "not carry over"
    )
    if lt:
        note += f", so shares from an exercise at expiry would be long-term from {lt.isoformat()}"
    return b, "cost basis per share if exercised", lt, note + "."


def _limits(
    spec: TradeSpec, realistic: float, profile: RiskProfile, c: Constraints | None
) -> list[LimitCheck]:
    account = spec.account_size
    if not account or c is None:
        return []
    out = [
        LimitCheck(
            name="max_loss_per_position",
            label=f"realistic loss as a share of the account ({profile} limit)",
            value=realistic / account,
            limit=c.max_loss_per_position,
            within=realistic / account <= c.max_loss_per_position + 1e-12,
        )
    ]
    if spec.strategy == "short_put":
        notional = margin.short_put_notional(spec.strike, spec.contracts) / account
        out.append(
            LimitCheck(
                name="max_short_put_notional_x",
                label=f"strike value as a multiple of the account ({profile} limit)",
                value=notional,
                limit=c.max_short_put_notional_x,
                within=notional <= c.max_short_put_notional_x + 1e-12,
            )
        )
    return out


def check_trade(
    spec: TradeSpec,
    *,
    as_of: date,
    cfg: TradeCheckConfig,
    constraints: Mapping[RiskProfile, Constraints],
    realistic_drop: float,
    rate: float,
    dividend_yield: float = 0.0,
    earnings_date: date | None = None,
    spot: float | None = None,
) -> TradeCheck:
    """Every figure of the trade check for one trade. ``spot`` (market data) is used when the
    spec states none. Raises ``TradeSpecError`` when the trade cannot be checked as stated."""
    s = resolve(spec, as_of=as_of, spot=spot, max_dte=cfg.max_dte)
    spot_now = s.spot or 0.0
    dte = s.dte or 0
    expiry = s.expiry or as_of
    legs = legs_for(s)
    shares = s.contracts * MULTIPLIER
    kind = _kind(s)
    worst = max_loss(legs, s.strike, spot_now)
    gain: float | None
    if s.strategy == "short_put":
        gain = s.premium * shares
    elif s.strategy == "covered_call":
        gain = (s.strike - _stock_cost(s) + s.premium) * shares
    else:
        gain = None
    cap, cap_label = capital(s)
    account = s.account_size
    profile: RiskProfile = s.risk_profile or cfg.default_risk_profile
    realistic = max(0.0, -payoff(legs, spot_now * (1.0 - realistic_drop)))
    years = dte / 365.0
    iv = implied_vol(s.premium, spot_now, s.strike, years, rate, dividend_yield, kind)
    p_otm = (
        None if iv is None else prob_otm(spot_now, s.strike, years, rate, dividend_yield, iv, kind)
    )
    b, b_label, lt, note = basis(s)
    warnings: list[str] = []
    assumptions = [
        "figures are at expiration, for all contracts (100 shares each), before commissions",
        "no early assignment and no dividends are assumed",
    ]
    if spec.spot is None:
        assumptions.append(
            f"the stock price {spot_now:.2f} comes from market data, not the message"
        )
    if s.strategy == "covered_call" and s.stock_cost is None:
        assumptions.append("the shares are valued at today's price (no purchase price was given)")
    if spec.risk_profile is None and account:
        assumptions.append(f"no risk profile was given: the {profile} limits are shown")
    in_window: bool | None = None
    if earnings_date is not None:
        in_window = as_of < earnings_date <= expiry
        if in_window:
            warnings.append(
                f"earnings on {earnings_date.isoformat()} fall before the expiry "
                f"{expiry.isoformat()}: the stock can gap on the report"
            )
    sp: float | None = None
    if s.bid is not None and s.ask is not None and s.ask >= s.bid:
        sp = spread_pct(s.bid, s.ask)
        if sp > cfg.max_spread_pct:
            warnings.append(
                f"the quoted spread is {sp:.0%} of the mid, wider than {cfg.max_spread_pct:.0%}: a "
                "fill at the stated premium is uncertain"
            )
        tol = cfg.premium_outside_quote_tolerance * mid_price(s.bid, s.ask)
        if not (s.bid - tol <= s.premium <= s.ask + tol):
            warnings.append("the stated premium is outside the quoted bid and ask")
    if iv is None:
        warnings.append(
            "the stated premium is outside what any volatility can produce (below the option's "
            "intrinsic value or above its ceiling): check the strike, the premium and the expiry"
        )
    if s.strategy == "short_put" and spot_now < s.strike:
        warnings.append("the put is in the money: the stock is already below the strike")
    if s.strategy == "covered_call" and spot_now > s.strike:
        warnings.append("the call is in the money: the stock is already above the strike")
    collateral = assign_cash = None
    if s.strategy == "short_put":
        collateral = cap
        assign_cash = s.strike * shares
        if account and assign_cash > account:
            warnings.append(
                "the cash needed at assignment is larger than the whole account: this is not "
                "cash-secured at this size"
            )
    if account and s.strategy == "covered_call" and cap > account:
        warnings.append("the shares cost more than the whole account")
    c = constraints.get(profile)
    return TradeCheck(
        spec=s,
        as_of=as_of,
        shares=shares,
        option_kind=kind,
        premium_income=s.premium * shares if s.strategy != "long_call" else None,
        premium_paid=s.premium * shares if s.strategy == "long_call" else None,
        max_loss=worst,
        max_gain=gain,
        breakeven=breakeven(s),
        capital=cap,
        capital_label=cap_label,
        collateral=collateral,
        assignment_cash=assign_cash,
        share_of_account_pct=None if not account else cap / account * 100,
        stress=stress_rows(legs, spot_now, cfg.stress_drops, account),
        realistic_drop_pct=realistic_drop * 100,
        realistic_loss=realistic,
        annualized_return_pct=annualized_return_pct(s),
        implied_vol=iv,
        prob_otm=p_otm,
        rate=rate,
        dividend_yield=dividend_yield,
        basis_per_share=b,
        basis_label=b_label,
        long_term_from=lt,
        holding_note=note,
        earnings_date=earnings_date,
        earnings_in_window=in_window,
        spread_pct=sp,
        risk_profile=profile,
        limits=_limits(s, realistic, profile, c),
        warnings=warnings,
        assumptions=assumptions,
    )


# ------------------------------------------------------------------------------ payload
def _r(x: float | None, digits: int = 2) -> float | None:
    if x is None:
        return None
    v = round(x, digits)
    return int(v) if float(v).is_integer() else v


def trade_payload(check: TradeCheck, disclaimer: str) -> dict[str, Any]:
    """Rounded figures the explainer may slot (``{{trade.max_loss|money}}``); every value here
    is computed above, so a slotted figure is grounded by construction. Percent fields end in
    ``_pct``; dollar fields are dollars for the whole position."""
    s = check.spec
    trade: dict[str, Any] = {
        "ticker": s.ticker,
        "strategy": s.strategy,
        "strategy_text": STRATEGY_TEXT[s.strategy],
        "contracts": s.contracts,
        "shares": check.shares,
        "strike": _r(s.strike),
        "premium": _r(s.premium),
        "expiry": (s.expiry or check.as_of).isoformat(),
        "dte": s.dte,
        "spot": _r(s.spot),
        "stock_cost": _r(s.stock_cost if s.stock_cost is not None else s.spot)
        if s.strategy == "covered_call"
        else None,
        "account_size": _r(s.account_size),
        "account_type": s.account_type,
        "risk_profile": check.risk_profile,
        "premium_income": _r(check.premium_income),
        "premium_paid": _r(check.premium_paid),
        "max_loss": _r(check.max_loss),
        "max_gain": _r(check.max_gain),
        "breakeven": _r(check.breakeven),
        "capital": _r(check.capital),
        "capital_label": check.capital_label,
        "collateral": _r(check.collateral),
        "assignment_cash": _r(check.assignment_cash),
        "share_of_account_pct": _r(check.share_of_account_pct),
        "realistic_drop_pct": _r(check.realistic_drop_pct, 0),
        "realistic_loss": _r(check.realistic_loss),
        "realistic_loss_pct_of_account": None
        if not s.account_size
        else _r(check.realistic_loss / s.account_size * 100),
        "annualized_return_pct": _r(check.annualized_return_pct),
        "implied_vol_pct": _r(None if check.implied_vol is None else check.implied_vol * 100, 1),
        "prob_otm_pct": _r(None if check.prob_otm is None else check.prob_otm * 100, 1),
        "basis_per_share": _r(check.basis_per_share),
        "basis_label": check.basis_label,
        "long_term_from": check.long_term_from.isoformat() if check.long_term_from else None,
        "holding_note": check.holding_note,
        "earnings_date": check.earnings_date.isoformat() if check.earnings_date else None,
        "earnings_in_window": check.earnings_in_window,
        "spread_pct": _r(None if check.spread_pct is None else check.spread_pct * 100, 1),
        "stress": [
            {
                "shock": f"-{_r(r.drop_pct, 0)}%",
                "drop_pct": _r(r.drop_pct, 0),
                "stock_price": _r(r.stock_price),
                "pnl": _r(r.pnl),
                "loss": _r(r.loss),
                "loss_pct_of_account": _r(r.loss_pct_of_account),
            }
            for r in check.stress
        ],
        "limits": [
            {
                "name": lim.name,
                "label": lim.label,
                "value_pct": _r(lim.value * 100),
                "limit_pct": _r(lim.limit * 100),
                "within": lim.within,
                "status": "within" if lim.within else "above",
            }
            for lim in check.limits
        ],
        "warnings": list(check.warnings),
        "assumptions": list(check.assumptions),
    }
    return {"trade": trade, "disclaimer": disclaimer}
