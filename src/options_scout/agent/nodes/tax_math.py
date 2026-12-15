"""tax_math_node (Tax & Accounts, Phase 12 step 12.6): illustrative mechanics from the thread.

``core/tax.py`` on the screened put the question names by ticker, company name or strike (else
the top-ranked put; a named stock with no screened put gets no illustration): assignment
basis, what the premium would be if the put expires, the LEAPS long-term threshold, the wash-sale
window around today, and the Section 1256 status of the run's tickers. Never a liability, never a
rate; without a screen the reply explains mechanics without an illustration.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from options_scout.agent.deps import Deps
from options_scout.agent.state import AgentState
from options_scout.config import QualityUniverse
from options_scout.core import tax
from options_scout.core.models import OptionCandidate, TaxFacts

# a number in the question that could be a strike: "59", "$59", "59.5"; not "60,000" or "2026-01-15"
_NUMBER = re.compile(r"(?<![\d,.\-])\$?(\d+(?:\.\d+)?)(?![\d,\-])")


def _name_pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w&]){re.escape(name.lower())}(?![\w&])")


def _named_tickers(question: str, tickers: set[str], universe: QualityUniverse) -> set[str]:
    """Tickers the question names: the symbol in capitals (NKE), in any case right before
    "put" (nke put, nke 60 put), or the company's curated name or alias (Nike, Nike's)."""
    text = question.replace("\u2019", "'")
    low = text.lower()
    capitals = set(re.findall(r"\b[A-Z][A-Z.]{0,5}\b", text))
    named: set[str] = set()
    for t in tickers:
        if t in capitals or re.search(
            rf"\b{re.escape(t.lower())}\s+(?:\$?\d+(?:\.\d+)?\s+)?puts?\b", low
        ):
            named.add(t)
            continue
        curated = universe.get(t)
        if curated and any(_name_pattern(n).search(low) for n in (curated.name, *curated.aliases)):
            named.add(t)
    return named


def pick_put(
    state: AgentState, question: str, universe: QualityUniverse
) -> tuple[OptionCandidate | None, str | None]:
    """The screened put the question is about, best-ranked first, and a note when there is none.

    A question that names a stock is illustrated with that stock's put (the strike it quotes, if
    one was screened), never with another stock's; a named stock without a screened put gets the
    mechanics only. A question that names no stock gets the top-ranked put."""
    ranked = [r.candidate for r in state.get("ranked") or [] if r.candidate.strategy == "csp"]
    puts = ranked or [c for c in state.get("candidates") or [] if c.strategy == "csp"]
    if not puts:
        return None, "no screen on this thread: mechanics only, no candidate to illustrate"
    known = set(universe.symbols) | set(state.get("universe") or []) | {p.ticker for p in puts}
    named = _named_tickers(question, known, universe)
    pool = [p for p in puts if p.ticker in named] if named else puts
    if not pool:
        return None, (
            f"no screened put on {', '.join(sorted(named))} on this thread: mechanics only, "
            "no other stock's put is used as the illustration"
        )
    strikes = {float(m) for m in _NUMBER.findall(question)}
    return next((p for p in pool if p.strike in strikes), pool[0]), None


def make(deps: Deps) -> Callable[[AgentState], dict[str, Any]]:
    def tax_math_node(state: AgentState) -> dict[str, Any]:
        cfg = deps.cfg.tax
        today = deps.md.today()
        question = state.get("question") or state.get("tax_text") or ""
        profile = state.get("profile")
        notes: list[str] = []
        facts = TaxFacts(as_of=today, account_type=profile.account_type if profile else None)
        put, note = pick_put(state, question, deps.cfg.quality)
        if note:
            notes.append(note)
        if put is not None:
            basis = tax.assigned_share_basis(put.strike, put.mid, 1)
            expired = tax.short_put_outcome(put.mid, 1)
            facts = facts.model_copy(
                update={
                    "candidate_id": put.id,
                    "ticker": put.ticker,
                    "strike": put.strike,
                    "premium": round(put.mid, 2),
                    "assigned_basis_per_share": round(basis.basis_per_share, 2),
                    "assigned_total_basis": round(basis.total_basis, 2),
                    "cash_paid_at_assignment": round(basis.cash_paid, 2),
                    "premium_if_expired": round(expired.gain, 2),
                }
            )
        leaps = next((c for c in state.get("candidates") or [] if c.strategy == "leaps"), None)
        if leaps is not None:
            hp = tax.holding_period(today, today)
            facts = facts.model_copy(
                update={
                    "leaps_candidate_id": leaps.id,
                    "leaps_long_term_from": hp.long_term_from,
                    "leaps_days_to_long_term": hp.days_remaining,
                }
            )
        window = tax.wash_sale_window(today, cfg)
        tickers = sorted(set(state.get("universe") or []) | ({put.ticker} if put else set()))
        facts = facts.model_copy(
            update={
                "wash_sale_window_start": window.start,
                "wash_sale_window_end": window.end,
                "wash_sale_window_days": window.window_days,
                "section_1256": {t: tax.section_1256_status(t, cfg) for t in tickers},
                "notes": notes,
            }
        )
        return {"tax_facts": facts}

    return tax_math_node
