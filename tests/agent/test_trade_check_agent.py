"""W3: a pasted trade in chat returns correct, verified figures and no verdict (fixture mode)."""

from __future__ import annotations

from typing import Any

import pytest

from options_scout.agent.agents import trade_check
from options_scout.agent.chat import ChatSession
from options_scout.agent.deps import Deps
from options_scout.agent.graph import (
    ask_specialist,
    build_graph,
    initial_state,
    pending_interrupt,
    stream_resume,
    stream_run,
    thread_config,
)
from options_scout.config import get_config
from options_scout.core.compliance import check_trade_reply
from options_scout.core.models import Narrative, Paragraph, TradeCheck

HERO = "sell 1 NKE 60 put, 30 days, $1.20. 25k conservative cash account"


@pytest.fixture(scope="module")
def deps() -> Deps:
    return Deps.from_config(get_config())


@pytest.fixture(scope="module")
def session(deps: Deps) -> ChatSession:
    return ChatSession(deps)


def test_hero_trade_in_chat_is_computed_and_passes_compliance(session: ChatSession) -> None:
    r = session.send("t-trade-hero", HERO)
    assert r.status == "completed" and r.turn.intent == "trade_check"
    rep = r.turn.compliance
    assert rep is not None and rep.passed and rep.text_kind == "answer"
    assert {c.name: c.passed for c in rep.checks}["trade_reply"]
    text = r.turn.text
    # the figures worked by hand in tests/unit/test_trade_check.py, filled from slots
    for figure in ("$5,880", "$58.80", "$6,000", "$1,400", "5.6%", "2%", "24.83%"):
        assert figure in text, figure
    assert "above the limit" in text and text.startswith("**Trade as read:**")
    values = session.graph.get_state(thread_config("t-trade-hero")).values
    check: TradeCheck = values["trade_check"]
    assert check.spec.spot == 64 and check.realistic_loss == pytest.approx(1_400)
    assert any("simulated data" in a for a in check.assumptions)
    assert values["agents_visited"][-3:] == [
        "orchestrator_agent",
        trade_check.NAME,
        "compliance_agent",
    ]
    # every figure is a slot: each non-education paragraph keeps its template
    assert all(p.template is not None for p in values["answer"].paragraphs)


def test_incomplete_trade_gets_a_clarification_not_figures(session: ChatSession) -> None:
    r = session.send("t-trade-missing", "sell 1 NKE 60 put, 30 days out")
    assert r.turn.intent == "trade_check" and r.turn.compliance and r.turn.compliance.passed
    assert "premium" in r.turn.text and "$5,880" not in r.turn.text


@pytest.mark.parametrize(
    ("thread", "message", "reads_as"),
    [
        ("t-trade-longput", "BTO 3 KO 62P 1/22 @ 0.85", "buying a put"),
        ("t-trade-uncovered", "STO 1 AAPL 270C 2/19 @ 4.10 with no shares",
         "selling a call without owning the shares"),
    ],
)  # fmt: skip
def test_an_unsupported_trade_is_turned_away_with_no_figures(
    session: ChatSession, thread: str, message: str, reads_as: str
) -> None:
    r = session.send(thread, message)
    assert r.turn.intent == "trade_check" and r.turn.compliance and r.turn.compliance.passed
    assert reads_as in r.turn.text and "no figures are shown" in r.turn.text
    values = session.graph.get_state(thread_config(thread)).values
    assert values["trade_check"] is None and values["trade_spec"] is None


def test_a_sold_call_with_no_shares_stated_asks_about_them(session: ChatSession) -> None:
    r = session.send("t-trade-call-shares", "sell 1 KO 70 call jan 15 for .80")
    assert r.turn.compliance and r.turn.compliance.passed
    assert "own the shares" in r.turn.text and "$" not in r.turn.text.split("Education")[0]


def test_review_never_offers_a_form_for_an_unsupported_trade(deps: Deps) -> None:
    """The form would preselect a trade the user is not making; the reply turns it away."""
    graph = build_graph(deps)
    state = initial_state()
    state["trade_text"] = "BTO 3 KO 62P 1/22 @ 0.85"
    state["trade_review"] = True
    list(stream_run(graph, state, "t-trade-review-longput"))
    assert pending_interrupt(graph, "t-trade-review-longput") is None
    values = graph.get_state(thread_config("t-trade-review-longput")).values
    assert values["trade_check"] is None and "buying a put" in values["trade_clarification"]


def test_review_choice_of_trade_replaces_the_facts_read(deps: Deps) -> None:
    graph = build_graph(deps)
    state = initial_state()
    state["trade_text"] = "sell 1 KO 70 call jan 15 for .80, KO at 68"
    state["trade_review"] = True
    list(stream_run(graph, state, "t-trade-review-cc"))
    intr = pending_interrupt(graph, "t-trade-review-cc")
    assert intr is not None and intr["parsed"]["strategy"] is None
    list(stream_resume(graph, "t-trade-review-cc", {"strategy": "covered_call"}))
    check: TradeCheck = graph.get_state(thread_config("t-trade-review-cc")).values["trade_check"]
    assert check.spec.strategy == "covered_call" and check.spec.contracts == 1


def test_unknown_ticker_without_a_price_asks_for_it(session: ChatSession) -> None:
    r = session.send("t-trade-noprice", "sell 1 ZZZZ 50 put Jan 15 for 1.00")
    assert r.turn.intent == "trade_check" and "no stock price" in r.turn.text.lower()


def test_review_interrupt_shows_the_trade_and_applies_a_correction(deps: Deps) -> None:
    graph = build_graph(deps)
    state = initial_state()
    state["trade_text"] = "sell 1 NKE 60 put, 30 days, $1.20"
    state["trade_review"] = True
    list(stream_run(graph, state, "t-trade-review"))
    intr = pending_interrupt(graph, "t-trade-review")
    assert intr is not None and intr["kind"] == "trade_review"
    assert intr["parsed"]["strike"] == 60 and intr["parsed"]["premium"] == 1.2
    list(stream_resume(graph, "t-trade-review", {"premium": 1.5, "contracts": 2}))
    values = graph.get_state(thread_config("t-trade-review")).values
    assert pending_interrupt(graph, "t-trade-review") is None
    check: TradeCheck = values["trade_check"]
    assert check.spec.premium == 1.5 and check.spec.contracts == 2
    assert check.max_loss == pytest.approx((60 - 1.5) * 200)
    assert values["compliance"].passed


def test_ask_specialist_pins_the_trade_check_without_a_pause(deps: Deps) -> None:
    graph = build_graph(deps)
    values = ask_specialist(graph, "trade_check", "STO 2 KO 1/15 65P @ 0.40")
    assert values["intent"] == "trade_check" and values["compliance"].passed
    assert values["trade_check"].spec.contracts == 2


def _payload(**trade: Any) -> dict[str, Any]:
    base = {"max_loss": 5880, "limits": []}
    return {"trade": {**base, **trade}, "disclaimer": "D."}


@pytest.mark.parametrize(
    "sentence",
    [
        "This is a good trade at a maximum loss of $5,880.",
        "I would not place it; the maximum loss is $5,880.",
        "You should size it down. Maximum loss $5,880.",
        "The maximum loss is $5,880, which is too risky for this account.",
        "Yes, the maximum loss is $5,880.",
    ],
)
def test_check_12_blocks_a_verdict(sentence: str) -> None:
    cfg = get_config().compliance
    n = Narrative(paragraphs=[Paragraph(mode="screen_result", text=sentence)])
    assert not check_trade_reply(n, _payload(), cfg).passed


def test_check_12_requires_the_max_loss_and_an_exceeded_limit() -> None:
    cfg = get_config().compliance
    quiet = Narrative(paragraphs=[Paragraph(mode="screen_result", text="Breakeven $58.80.")])
    assert "maximum loss" in check_trade_reply(quiet, _payload(), cfg).detail
    lim = {"name": "max_loss_per_position", "limit_pct": 2, "status": "above"}
    stated = Narrative(
        paragraphs=[Paragraph(mode="screen_result", text="Maximum loss $5,880; 5.6% against 2%.")]
    )
    assert not check_trade_reply(stated, _payload(limits=[lim]), cfg).passed  # no "above"
    ok = Narrative(
        paragraphs=[
            Paragraph(
                mode="screen_result", text="Maximum loss $5,880; 5.6% against 2%, above the limit."
            )
        ]
    )
    assert check_trade_reply(ok, _payload(limits=[lim]), cfg).passed
    # a clarification (no computed trade) has nothing to state
    assert check_trade_reply(quiet, {"clarification": "x"}, cfg).passed
