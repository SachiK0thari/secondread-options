"""Trade check (W3): a second opinion on ONE pasted options trade, with no verdict.

``trade_intake_node`` reads the trade → ``trade_review_node`` shows it back for confirmation
(an interrupt, only when the caller asks: the Check-a-trade tab) → ``trade_math_node`` computes
every figure with ``core/trade_check.py`` → ``trade_explainer_node`` writes the reply in slot
mode → Compliance (check 12 adds: no verdict, the maximum and realistic losses stated). Chat-only:
the agent never runs inside a screen. A Compliance retry re-enters at the writer.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from options_scout.agent.agents.base import CompiledGraph
from options_scout.agent.deps import Deps
from options_scout.agent.nodes import trade_explainer, trade_intake, trade_math
from options_scout.agent.state import AgentState
from options_scout.observability import timed_node

NAME = "trade_check_agent"
NODES = ("trade_intake_node", "trade_review_node", "trade_math_node", "trade_explainer_node")


def _entry(state: AgentState) -> str:
    if state.get("intent") != "trade_check":
        return END  # chat-only: never part of a screen
    retrying = int((state.get("retries") or {}).get("explainer", 0)) > 0
    if retrying and (state.get("trade_check") is not None or state.get("trade_clarification")):
        return "trade_explainer_node"
    return "trade_intake_node"


def build_trade_check_agent(deps: Deps) -> CompiledGraph:
    g: StateGraph[AgentState] = StateGraph(AgentState)
    g.add_node("trade_intake_node", timed_node("trade_intake_node", trade_intake.make(deps)))
    g.add_node("trade_review_node", timed_node("trade_review_node", trade_intake.make_review(deps)))
    g.add_node("trade_math_node", timed_node("trade_math_node", trade_math.make(deps)))
    g.add_node(
        "trade_explainer_node", timed_node("trade_explainer_node", trade_explainer.make(deps))
    )
    g.add_conditional_edges(START, _entry, ["trade_intake_node", "trade_explainer_node", END])
    g.add_edge("trade_intake_node", "trade_review_node")
    g.add_edge("trade_review_node", "trade_math_node")
    g.add_edge("trade_math_node", "trade_explainer_node")
    g.add_edge("trade_explainer_node", END)
    return g.compile()
