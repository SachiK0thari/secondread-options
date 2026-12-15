"""trade_intake_node and trade_review_node (Trade check, W3): read the pasted trade, confirm it.

``trade_intake_node`` turns the chat turn into a ``TradeSpec`` with the LLM (``parse_trade``) or
the regex stand-in; account size, type and risk profile come from the thread's profile when the
message states none. A trade that cannot be checked as stated produces ``trade_clarification``
instead of a spec, which the explainer returns as a notice. Nothing is invented.

``trade_review_node`` shows the parsed trade back through a LangGraph ``interrupt`` when the
caller asked for it (``trade_review``, the Check-a-trade tab) and applies the user's corrections.
Chat, MCP and the eval run without it; their reply opens with the trade as read.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langgraph.types import interrupt
from pydantic import ValidationError

from options_scout.agent.deps import Deps
from options_scout.agent.state import AgentState
from options_scout.core.models import TradeParse, TradeSpec, UserProfile
from options_scout.core.trade_check import (
    UNSUPPORTED,
    TradeSpecError,
    missing_fields,
    settle,
    spec_from,
    unsupported_trade,
)
from options_scout.llm.rules import rule_parse_trade

EXAMPLE = (
    "'sell 1 NKE 60 put expiring Jan 15 for 1.20' or 'STO 2 KO 1/15 70C @ .80 against my shares'"
)
COVERED = (
    "The trade check covers three trades: selling a cash-secured put, selling a covered call "
    "against shares held, and buying a call."
)
EDITABLE = (
    "ticker",
    "strategy",
    "strike",
    "premium",
    "contracts",
    "expiry",
    "dte",
    "spot",
    "stock_cost",
    "account_size",
    "account_type",
    "risk_profile",
)


def with_profile(parsed: TradeParse, profile: UserProfile | None) -> TradeParse:
    """Account figures the message left out, from the thread's confirmed profile."""
    if profile is None:
        return parsed
    update: dict[str, Any] = {}
    if parsed.account_size is None:
        update["account_size"] = profile.account_value
    if parsed.account_type is None:
        update["account_type"] = profile.account_type
    if parsed.risk_profile is None:
        update["risk_profile"] = profile.risk_profile
    return parsed.model_copy(update=update)


def clarification_for(parsed: TradeParse) -> str | None:
    """What to say instead of figures: a trade the check does not cover is turned away by name
    (no figures are computed for a different trade), a sold call asks about the shares, and a
    trade missing a figure asks for it."""
    kind = unsupported_trade(parsed)
    if kind is not None:
        return (
            f"This reads as {UNSUPPORTED[kind]}, which the trade check does not cover, so no "
            "figures are shown. It covers three trades: selling a cash-secured put, selling a "
            "covered call against shares held, and buying a call. If the trade was misread, "
            f"state it again, for example {EXAMPLE}."
        )
    missing = missing_fields(parsed)
    if not missing:
        return None
    others = [f for f in missing if f != "strategy"]
    also = f" The check also needs its {', '.join(others)}." if others else ""
    if parsed.strategy is None and parsed.option_type == "call" and parsed.side == "sell":
        return (
            "A sold call is checked only as a covered call, with 100 shares held for each "
            "contract. Say whether you own the shares, for example by adding 'against my 100 "
            f"shares'.{also}"
        )
    if parsed.strategy is None and parsed.ticker and parsed.strike:
        return f"{COVERED} Say which one this is, for example {EXAMPLE}.{also}"
    return f"To check a trade I need its {', '.join(missing)}. For example {EXAMPLE}."


def make(deps: Deps) -> Callable[[AgentState], dict[str, Any]]:
    def trade_intake_node(state: AgentState) -> dict[str, Any]:
        text = (state.get("trade_text") or state.get("message") or "").strip()
        today = deps.md.today().isoformat()
        errors: list[str] = []
        usage_before = len(deps.llm.usage)
        rules = rule_parse_trade(f"Today: {today}\n<message>\n{text}\n</message>")
        try:
            parsed = settle(deps.llm.parse_trade(text, today), text, rules)
        except Exception as exc:
            errors.append(f"trade_intake: LLM parser failed ({exc}); using the rule-based parser")
            parsed = rules
        parsed = with_profile(parsed, state.get("profile"))
        clarification = clarification_for(parsed)
        spec: TradeSpec | None = None
        if clarification is None:
            try:
                spec = spec_from(parsed)
            except (TradeSpecError, ValidationError) as exc:
                clarification = f"I could not read that trade ({type(exc).__name__}). {EXAMPLE}."
                errors.append(f"trade_intake: invalid trade ({exc})")
        return {
            "trade_spec": spec,
            "trade_parse": parsed,
            "trade_clarification": clarification,
            "trade_check": None,
            "trade_reviewed": False,
            "token_usage": deps.llm.usage[usage_before:],
            "errors": errors,
        }

    return trade_intake_node


def review_payload(spec: TradeSpec | None, parsed: TradeParse | None) -> dict[str, Any]:
    shown = (spec or parsed or TradeParse()).model_dump(mode="json")
    return {
        "kind": "trade_review",
        "message": "Please confirm the trade as read, or correct any field.",
        "parsed": {k: shown.get(k) for k in EDITABLE},
        "needs_clarification": missing_fields(parsed) if parsed is not None else [],
        "editable": list(EDITABLE),
        "allowed": {
            "strategy": ["short_put", "covered_call", "long_call"],
            "account_type": ["cash", "margin", "ira", "portfolio_margin"],
            "risk_profile": ["conservative", "balanced", "aggressive"],
        },
    }


def make_review(deps: Deps) -> Callable[[AgentState], dict[str, Any]]:
    def trade_review_node(state: AgentState) -> dict[str, Any]:
        if not state.get("trade_review") or state.get("trade_reviewed"):
            return {}
        spec, parsed = state.get("trade_spec"), state.get("trade_parse")
        if parsed is not None and unsupported_trade(parsed) is not None:
            return {}  # turned away: a form would offer to check a different trade
        answer = interrupt(review_payload(spec, parsed))  # paused until Command(resume=...)
        fields = {
            k: v
            for k, v in (answer.items() if isinstance(answer, dict) else [])
            if k in EDITABLE and v not in (None, "")
        }
        if not fields:  # a bare confirmation keeps the trade as read
            return {"trade_reviewed": True}
        base = (parsed or TradeParse()).model_dump(exclude_none=True)
        if spec is not None:
            base.update(spec.model_dump(exclude_none=True))
        base = {k: v for k, v in base.items() if k in TradeParse.model_fields}
        if "strategy" in fields:  # the user's own choice of trade replaces the facts read
            for k in ("option_type", "side", "owns_shares"):
                base.pop(k, None)
        if "expiry" in fields:
            base.pop("dte", None)  # a corrected date wins over the day count it replaces
        try:
            merged = TradeParse.model_validate({**base, **fields})
        except ValidationError as exc:
            return {
                "trade_reviewed": True,
                "trade_spec": None,
                "trade_clarification": f"The corrected trade is not valid ({exc.error_count()} "
                "field(s)).",
                "errors": [f"trade_review: invalid correction ({exc})"],
            }
        clarification = clarification_for(merged)
        return {
            "trade_reviewed": True,
            "trade_parse": merged,
            "trade_spec": None if clarification else spec_from(merged),
            "trade_clarification": clarification,
        }

    return trade_review_node
