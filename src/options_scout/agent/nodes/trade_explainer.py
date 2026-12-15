"""trade_explainer_node (Trade check, W3): the slot-mode reply for one computed ``TradeCheck``.

Retrieves the concept documents behind the trade (the strategy, probability OTM, assignment),
builds the payload of rounded figures with ``core.trade_check.trade_payload`` and asks the LLM
(``explain_trade``) or the rule-based stand-in to write paragraphs whose every figure is a
``{{trade.…}}`` slot; ``render_narrative`` fills the slots and keeps each template, so the
Compliance agent checks the reply in slot mode. A clarification comes back as a notice without
calling the LLM. The reply never carries a verdict (Compliance check 12).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from options_scout.agent.deps import Deps
from options_scout.agent.nodes.explainer import render_sources_block, rule_prompt, sources_payload
from options_scout.agent.state import AgentState
from options_scout.core.compliance import resolve_citations
from options_scout.core.grounding import render_narrative
from options_scout.core.models import Narrative, TradeCheck
from options_scout.core.trade_check import trade_payload
from options_scout.llm.rules import rule_explain_trade
from options_scout.rag.models import Chunk, RetrievalResult, citation_of

MAX_SOURCES = 2
_QUERIES = {
    "short_put": ["what a cash-secured put is and the obligation to buy at the strike"],
    "covered_call": ["what a covered call is and capped upside if called away"],
    "long_call": [
        "LEAPS long-dated call bought instead of shares, the premium paid is the maximum loss"
    ],
}
_QUERY_ALL = "probability of expiring out of the money from implied volatility"


def trade_sources(deps: Deps, check: TradeCheck) -> tuple[list[Chunk], list[RetrievalResult]]:
    retriever = deps.knowledge()
    chosen: list[Chunk] = []
    results: list[RetrievalResult] = []
    seen: set[str] = set()
    for q in [*_QUERIES[check.spec.strategy], _QUERY_ALL]:
        result = retriever.retrieve(q, kind="concepts", top_k=3)
        results.append(result)
        for hit in result.hits:
            if hit.chunk.doc_id not in seen:
                seen.add(hit.chunk.doc_id)
                chosen.append(hit.chunk)
                break
        if len(chosen) >= MAX_SOURCES:
            break
    return chosen, results


def clarification_payload(text: str, disclaimer: str) -> dict[str, Any]:
    return {"clarification": text, "disclaimer": disclaimer}


def make(deps: Deps) -> Callable[[AgentState], dict[str, Any]]:
    def trade_explainer_node(state: AgentState) -> dict[str, Any]:
        disclaimer = deps.cfg.settings.disclaimer
        check = state.get("trade_check")
        errors: list[str] = []
        usage_before = len(deps.llm.usage)
        if check is None:
            text = state.get("trade_clarification") or "I could not read a trade in that message."
            payload = clarification_payload(text, disclaimer)
            answer = render_narrative(rule_explain_trade(rule_prompt(payload, "")), payload)
            return {
                "answer": answer,
                "citations": [],
                "sources": [],
                "retrievals": [],
                "explain_payload": payload,
                "token_usage": [],
                "errors": errors,
            }
        try:
            sources, retrievals = trade_sources(deps, check)
        except Exception as exc:  # citations are a convenience, never a blocker
            errors.append(f"trade_explainer: retrieval failed ({exc})")
            sources, retrievals = [], []
        payload = trade_payload(check, disclaimer)
        payload["sources"] = sources_payload(sources)
        feedback = state.get("verifier_feedback")
        if feedback:
            payload["previous_attempt_problems"] = feedback
        block = render_sources_block(sources)
        try:
            narrative: Narrative = deps.llm.explain_trade(payload, block)
        except Exception as exc:
            errors.append(f"trade_explainer: LLM failed ({exc}); using the deterministic reply")
            narrative = rule_explain_trade(rule_prompt(payload, block))
        answer = render_narrative(narrative, payload)
        citations = resolve_citations(answer, [citation_of(c) for c in sources])
        return {
            "answer": answer,
            "citations": citations,
            "sources": sources,
            "retrievals": retrievals,
            "explain_payload": payload,
            "token_usage": deps.llm.usage[usage_before:],
            "errors": errors,
        }

    return trade_explainer_node
