"""audit_node (Compliance, step 10.4): persist every ComplianceReport and apply the chat fallback.

Appends the current ``ComplianceReport`` to the run's ``audit_log`` (one entry per evaluation,
pass or fail). When a **question** run has exhausted its retries without passing, the same writer
answers again with the rule-based client and the result is re-checked (W-T4: as a report falls
back to its template narrative, so a reader is not left with no answer); if that fails too, or
the failure is about the screen's facts, the answer is the fixed sentence from section 13.1,
also re-checked. The text the user sees always carries a passing audit entry. Report runs fall
back in ``report_node`` instead.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from options_scout.agent.deps import Deps
from options_scout.agent.nodes import (
    concept_answer,
    goal_explainer,
    holdings_reply,
    news_brief,
    tax_answer,
    trade_explainer,
)
from options_scout.agent.nodes.compliance import evaluate, text_kind
from options_scout.agent.state import AgentState
from options_scout.core.compliance import fact_suitability_codes
from options_scout.core.models import ComplianceReport, Narrative, Paragraph
from options_scout.llm.client import LLMClient

FALLBACK_SENTENCE = (
    "I can show the computed results but could not produce an explanation that passes compliance."
)


def fallback_answer(disclaimer: str) -> Narrative:
    return Narrative(
        paragraphs=[
            Paragraph(mode="notice", text=FALLBACK_SENTENCE),
            Paragraph(mode="notice", text=disclaimer),
        ]
    )


# the node that writes each intent's answer; ``what_if`` and ``off_topic`` have no writer to rerun
_WRITERS: dict[str, Callable[[Deps], Callable[[AgentState], dict[str, Any]]]] = {
    "concept": concept_answer.make,
    "why": concept_answer.make,
    "goal": goal_explainer.make,
    "holdings": holdings_reply.make,
    "news": news_brief.make,
    "tax": tax_answer.make,
    "trade_check": trade_explainer.make,
}
_REWRITTEN = ("answer", "citations", "explain_payload")


def deterministic_answer(
    deps: Deps, state: AgentState, *, attempts: int
) -> tuple[dict[str, Any], ComplianceReport] | None:
    """The intent's own writer run again with the rule-based client, and its check.

    The rule-based writers build the answer from the same sources and computed facts, quoting
    excerpts rather than paraphrasing them, so they pass where a model's paraphrase did not.
    ``None`` when the intent has no writer."""
    make_writer = _WRITERS.get(str(state.get("intent") or "concept"))
    if make_writer is None:
        return None
    rules = replace(deps, llm=LLMClient.from_config(deps.cfg, mode="none"))
    written = make_writer(rules)({**state, "verifier_feedback": None})
    rewritten = {k: written[k] for k in _REWRITTEN if k in written}
    report = evaluate(deps, {**state, **rewritten}, attempts=attempts)  # type: ignore[typeddict-item]
    return rewritten, report


def make(deps: Deps) -> Callable[[AgentState], dict[str, Any]]:
    def audit_node(state: AgentState) -> dict[str, Any]:
        report = state.get("compliance")
        if report is None:  # defensive: the agent always runs compliance_node first
            return {}
        out: dict[str, Any] = {"audit_log": [report]}
        attempts = int((state.get("retries") or {}).get("explainer", 0))
        exhausted = attempts >= deps.cfg.settings.agent.max_explainer_retries + 1
        # W17 step 1: an answer that describes a screen whose sized portfolio does not suit the
        # account cannot be fixed by a rewrite either, so it gets the fixed sentence at once
        unfixable = bool(fact_suitability_codes(report))
        if text_kind(state) == "answer" and not report.passed and (exhausted or unfixable):
            tried: list[ComplianceReport] = []
            if not unfixable:
                rewrite = deterministic_answer(deps, state, attempts=attempts)
                if rewrite is not None and rewrite[1].passed:
                    rewritten, recheck = rewrite
                    out.update(
                        {
                            **rewritten,
                            "compliance": recheck,
                            "verification": recheck.verification,
                            "audit_log": [report, recheck],
                            "errors": [
                                "compliance: model answer failed after the retries; "
                                "deterministic answer used (passed=True)"
                            ],
                        }
                    )
                    return out
                if rewrite is not None:
                    tried.append(rewrite[1])
            fallback_state: dict[str, Any] = {
                **state,
                "answer": fallback_answer(deps.cfg.settings.disclaimer),
                "sources": [],
                "explain_payload": {},
            }
            recheck = evaluate(deps, fallback_state, attempts=attempts)  # type: ignore[arg-type]
            out.update(
                {
                    "answer": fallback_state["answer"],
                    "citations": [],
                    "compliance": recheck,
                    "verification": recheck.verification,
                    "audit_log": [report, *tried, recheck],
                    "errors": ["compliance: answer replaced by the fixed fallback sentence"],
                }
            )
        return out

    return audit_node
