"""trade_math_node (Trade check, W3): ``core.trade_check.check_trade`` on the confirmed trade.

The stock price comes from the message, else from market data (simulated in fixture mode, and
the reply says so); earnings date, dividend yield and the risk-free rate come from market data
when they are available and are otherwise left out with a stated assumption. Nothing here calls
an LLM. A trade the arithmetic refuses (an expiry in the past, a premium above the strike)
becomes a clarification.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from options_scout.agent.deps import Deps
from options_scout.agent.state import AgentState
from options_scout.core.models import TradeSpec
from options_scout.core.report import SIMULATED_DATA_LABEL
from options_scout.core.trade_check import TradeSpecError, check_trade


def make(deps: Deps) -> Callable[[AgentState], dict[str, Any]]:
    def trade_math_node(state: AgentState) -> dict[str, Any]:
        spec: TradeSpec | None = state.get("trade_spec")
        if spec is None:
            return {}
        notes: list[str] = []
        errors: list[str] = []
        spot = None
        if spec.spot is None:
            try:
                spot = deps.md.get_spot(spec.ticker).price
                if deps.cfg.settings.data_mode == "fixture":
                    notes.append(f"the stock price is from {SIMULATED_DATA_LABEL.lower()}")
            except Exception as exc:
                errors.append(f"trade_math: no price for {spec.ticker} ({type(exc).__name__})")
        earnings = None
        try:
            earnings = deps.md.get_earnings_date(spec.ticker)
        except Exception:
            notes.append(f"no earnings date is known for {spec.ticker}: none is checked")
        if earnings is None and not any("earnings" in n for n in notes):
            notes.append(f"no earnings date is known for {spec.ticker}: none is checked")
        try:
            q = deps.md.get_dividend_yield(spec.ticker)
        except Exception:
            q = 0.0
        regime = state.get("regime")
        try:
            rate = regime.risk_free_rate if regime is not None else deps.md.get_risk_free_rate()
        except Exception as exc:
            rate = 0.0
            notes.append(f"risk-free rate unavailable ({type(exc).__name__}); 0% is used")
        try:
            check = check_trade(
                spec,
                as_of=deps.md.today(),
                cfg=deps.cfg.trade_check,
                constraints=deps.cfg.risk.constraints,
                realistic_drop=deps.cfg.risk.realistic_loss_drop,
                rate=rate,
                dividend_yield=q,
                earnings_date=earnings,
                spot=spot,
            )
        except TradeSpecError as exc:
            return {"trade_check": None, "trade_clarification": f"{exc}.", "errors": errors}
        if notes:
            check = check.model_copy(update={"assumptions": [*check.assumptions, *notes]})
        return {"trade_check": check, "trade_clarification": None, "errors": errors}

    return trade_math_node
