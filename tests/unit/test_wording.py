"""W8: labels and wording that contradicted each other."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from ui import compute

from options_scout.config import AppConfig
from options_scout.core import grounding as g
from options_scout.core import screeners
from options_scout.core.models import OptionCandidate
from options_scout.llm.rules import rule_explain
from tests.unit import test_grounding as tg
from tests.unit import test_mutation_screeners as ms
from tests.unit.test_news import _cand


def _greeks(c: OptionCandidate) -> dict[str, str]:
    return {name: text for name, _, text in compute.greeks_explained(c)}


def test_delta_is_read_as_a_probability_for_puts_only() -> None:
    put = _greeks(_cand("csp", date(2026, 12, 18)))
    leaps = _greeks(_cand("leaps", date(2028, 1, 21)))
    short_call = _greeks(_cand("pmcc_short_call", date(2026, 12, 18)))
    assert "rough probability of finishing in the money: 20%" in put["Delta"]
    assert "probability" not in leaps["Delta"]
    assert "probability" not in short_call["Delta"]


def test_theta_favours_the_short_legs_and_works_against_the_leaps() -> None:
    assert "in favour of the position" in _greeks(_cand("csp", date(2026, 12, 18)))["Theta"]
    assert (
        "in favour of the position"
        in _greeks(_cand("pmcc_short_call", date(2026, 12, 18)))["Theta"]
    )
    assert "against the position" in _greeks(_cand("leaps", date(2028, 1, 21)))["Theta"]


def _leaps_payload(paired: bool, payoff: bool = True) -> dict[str, Any]:
    leaps = {
        "candidate_id": "LEAPS-NKE-2028-01-21-30C",
        "strategy": "leaps",
        "expiry": "2028-01-21",
        "ticker": "NKE",
        "contracts": 1,
        "strike": 30.0,
        "mid": 18.08,
        "capital_used": 1808,
        "margin_used": 0,
        "realistic_loss": 1808,
        "premium": -1808,
        "payoff": {"breakeven": 48.08, "max_loss": 1808, "max_gain": None} if payoff else {},
    }
    if paired:
        leaps["pmcc_short_call_id"] = "PMCC-NKE-2026-12-18-45C"
    return {
        **tg.PAYLOAD,
        "allocation": {
            **tg.PAYLOAD["allocation"],
            "leaps_dollars": 25000,
            "cash_dollars": 30000,
            "tilt": "none",
        },
        "positions": [*tg.PAYLOAD["positions"], leaps],
    }


def _positions_text(payload: dict[str, Any], config: AppConfig) -> str:
    n = g.render_narrative(rule_explain(f"<payload>\n{json.dumps(payload)}\n</payload>"), payload)
    assert g.ground_narrative(n, payload, cfg=config.compliance.grounding).problems == []
    (text,) = [p.text for p in n.paragraphs if p.text.startswith("**Sized positions.**")]
    return text


def test_a_leaps_is_described_by_its_premium_not_the_put_scenario(config: AppConfig) -> None:
    text = _positions_text(_leaps_payload(paired=False), config)
    put, leaps = text.split("LEAPS-NKE", 1)
    assert "realistic loss of $2,443 if the underlying falls 30%" in put
    assert "maximum loss of $1,808, the premium paid" in leaps
    assert "falls" not in leaps
    assert leaps.count("maximum loss") == 1  # not repeated beside the breakeven


def test_a_paired_leaps_names_the_net_premium(config: AppConfig) -> None:
    """The pair's short call is checked for its realistic loss, so that field is slotted."""
    text = _positions_text(_leaps_payload(paired=True), config)
    leaps = text.split("LEAPS-NKE", 1)[1]
    assert "realistic loss of $1,808, the net premium paid" in leaps
    assert "falls" not in leaps and "maximum loss" not in leaps


def test_a_leaps_without_a_payoff_keeps_the_premium_wording(config: AppConfig) -> None:
    text = _positions_text(_leaps_payload(paired=False, payoff=False), config)
    leaps = text.split("LEAPS-NKE", 1)[1]
    assert "realistic loss of $1,808, the premium paid" in leaps
    assert "falls" not in leaps


def test_pmcc_liquidity_limits_come_from_config(config: AppConfig) -> None:
    rules = config.rules.pmcc
    assert (rules.max_spread_pct, rules.min_open_interest) == (0.10, 100)
    lp = ms._pmcc_leaps()
    snap = ms._snap([ms._chain(38, calls=[ms._quote("call", 110, 38, oi=100)])])
    loose = ms.PMCC
    assert len(screeners.pair_pmcc([lp], snap, loose, today=ms.TODAY, r=ms.R)) == 1
    strict = loose.model_copy(update={"min_open_interest": 101})
    assert screeners.pair_pmcc([lp], snap, strict, today=ms.TODAY, r=ms.R) == []
