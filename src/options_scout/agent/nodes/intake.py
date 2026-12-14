"""intake_node: free text (or a UI-supplied profile) → UserProfile, or route to human review."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from options_scout.agent.deps import Deps
from options_scout.agent.state import AgentState
from options_scout.core.models import ProfileParse, UserProfile, invalid_tickers

REQUIRED = ("buying_power", "account_type", "risk_profile")


def profile_from_parse(
    parsed: ProfileParse, override: dict[str, Any] | None = None
) -> UserProfile | None:
    data: dict[str, Any] = {
        "buying_power": parsed.buying_power,
        "account_value": parsed.account_value or parsed.buying_power,
        "account_type": parsed.account_type,
        "risk_profile": parsed.risk_profile,
        "watchlist": parsed.watchlist,
        "exclude": parsed.exclude,
    }
    if parsed.strategies:
        data["strategies"] = set(parsed.strategies)
    if parsed.max_positions:
        data["max_positions"] = parsed.max_positions
    if parsed.knowledge_level:
        data["knowledge_level"] = parsed.knowledge_level
    for k, v in (override or {}).items():
        if v is not None:
            data[k] = v
    if any(data.get(k) is None for k in REQUIRED):
        return None
    try:
        return UserProfile.model_validate(data)
    except ValidationError:
        return None


def without_invalid_tickers(parsed: ProfileParse) -> tuple[ProfileParse, list[str]]:
    """W17 step 8: watchlist and exclusion entries that are not tickers are taken out of the
    parse, and the field is put to the user as a clarification instead of being dropped quietly
    or carried into the report. Returns the cleaned parse and the fields that had bad entries."""
    fields = [f for f in ("watchlist", "exclude") if invalid_tickers(getattr(parsed, f))]
    if not fields:
        return parsed, []
    update: dict[str, Any] = {
        f: [t for t in getattr(parsed, f) if not invalid_tickers([t])] for f in fields
    }
    update["needs_clarification"] = list(dict.fromkeys([*parsed.needs_clarification, *fields]))
    return parsed.model_copy(update=update), fields


def make(deps: Deps) -> Callable[[AgentState], dict[str, Any]]:
    def intake_node(state: AgentState) -> dict[str, Any]:
        override = state.get("profile_override") or None
        text = state.get("request_text", "") or ""
        parsed = state.get("parsed")
        usage_before = len(deps.llm.usage)
        errors: list[str] = []
        if parsed is None:
            if text.strip():
                try:
                    parsed = deps.llm.parse_profile(text)
                except Exception as exc:  # degrade: ask the human instead of failing the run
                    errors.append(
                        f"intake: profile parsing failed ({exc}); asking for confirmation"
                    )
                    parsed = ProfileParse(needs_clarification=list(REQUIRED))
            else:
                parsed = ProfileParse(needs_clarification=list(REQUIRED))
        parsed, bad_fields = without_invalid_tickers(parsed)
        profile = None if bad_fields else profile_from_parse(parsed, override)
        if bad_fields:
            errors.append(f"intake: {' and '.join(bad_fields)} held entries that are not tickers")
        out: dict[str, Any] = {
            "parsed": parsed,
            "profile": profile,
            "profile_complete": profile is not None,
            "token_usage": deps.llm.usage[usage_before:],
            "errors": errors,
        }
        return out

    return intake_node


def route_after_intake(state: AgentState) -> str:
    """Complete profile → the pipeline; incomplete, or a refinement the user should confirm
    (``review_requested``, step 10.5) → the human_review interrupt, once."""
    reviewed = int((state.get("retries") or {}).get("human_review", 0)) > 0
    if state.get("review_requested") and not reviewed:
        return "human_review"
    return "regime_node" if state.get("profile_complete") else "human_review"
