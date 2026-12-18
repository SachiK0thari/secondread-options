"""Ask tab: the conversation. Every assistant turn carries a Compliance badge (PRD 10, 13.1).

One conversation at a time: typed messages, the Setup form below, and the buttons on other tabs
(Goals, Holdings, Learn, "Screen puts for this account") all add turns to it. The latest screen
reply carries the run summary; the latest reply ends with buttons that open the tab holding the
rest. "New conversation" shelves the current one under *Earlier conversations*.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from options_scout.agent.graph import AGENT_ORDER
from options_scout.agent.nodes.audit import FALLBACK_SENTENCE
from options_scout.core.models import ChatTurn
from ui import flow, session
from ui.compute import profile_from_interrupt

EXAMPLES = (
    "I have $50,000 in a cash account, conservative. Show me cash-secured puts.",
    "What is assignment?",
    "Why was NKE ranked where it is?",
    "What if I had $30,000 instead?",
)
# what the review form may fill from the saved profile, and how it names each field
REVIEW_GAPS = {
    "buying_power": "account_value",
    "account_type": "account_type",
    "risk_profile": "risk_profile",
    "knowledge_level": "knowledge_level",
}
GAP_NAMES = {
    "buying_power": "buying power",
    "account_type": "account type",
    "risk_profile": "risk appetite",
    "knowledge_level": "experience",
}


def _screen_summary(view: session.View) -> None:
    """The run's headline numbers, inside the reply that announced the screen."""
    report = view.report
    if report is None:
        return
    prof = report.profile
    kept = [q for q in report.quality if q.passed]
    data = "simulated" if report.metadata.data_mode == "fixture" else view.source_name
    st.caption(
        f"Run `{report.run_id}` · {session.money(prof.buying_power)} "
        f"{flow.ACCOUNT_LABEL.get(prof.account_type, prof.account_type)} · "
        f"{prof.risk_profile} · data: {data} · "
        f"verifier {'PASS' if report.verification.passed else 'FAIL'}"
    )
    m = st.columns(5)
    m[0].metric("Stocks passing quality gate", f"{len(kept)} / {len(report.quality)}")
    m[1].metric("CSP candidates", len(report.csp_candidates) if view.show_csp else "n/a")
    m[2].metric("LEAPS candidates", len(report.leaps_candidates) if view.show_leaps else "n/a")
    m[3].metric("Positions sized", len(report.portfolio.positions))
    m[4].metric(
        "Unused buying power" if prof.account_type != "cash" else "Cash kept in reserve",
        session.money(report.portfolio.totals.cash_reserve),
    )


def _next_steps(turn: ChatTurn, idx: int, asked: str) -> None:
    """Buttons that open the tab holding the rest of the reply (the latest reply only)."""
    steps = flow.next_steps(turn.intent)
    if not steps:
        return
    with st.container(horizontal=True):
        for n, (label, tab, page) in enumerate(steps):
            on_click: Any = session.open_tab
            args: tuple[Any, ...] = (tab, page)
            if tab == flow.TAB_NAMES[0] and asked:  # a trade pasted here: open it there
                on_click, args = session.open_trade_check, (asked,)
            st.button(
                label,
                key=f"next-{idx}-{n}",
                icon=":material/arrow_forward:",
                on_click=on_click,
                args=args,
                help=f"Opens the **{tab}** tab.",
            )


def _turn(turn: ChatTurn, idx: int, *, summary: bool, latest: bool, asked: str, view: Any) -> None:
    with st.chat_message(turn.role):
        released = turn.role != "assistant" or (
            turn.compliance is not None and turn.compliance.passed
        )
        # W12: an assistant turn's text is shown only when Compliance passed it
        st.markdown(session.md(turn.text) if released else FALLBACK_SENTENCE)
        if turn.role != "assistant":
            return
        if summary:
            _screen_summary(view)
        if latest:
            _next_steps(turn, idx, asked)
        # the routed intent and thread are for the curious: inside the Compliance expander
        trace = (
            f"intent: `{turn.intent}`"
            + (f" · ran on thread `{turn.new_thread_id}`" if turn.new_thread_id else "")
            if turn.intent
            else ""
        )
        session.compliance_badge(turn.compliance, f"badge-{idx}", trace)
        session.citations_expander(turn.citations, f"cites-{idx}")


def _history(view: session.View) -> None:
    turns = view.history
    assistant = [i for i, t in enumerate(turns) if t.role == "assistant"]
    screens = [i for i in assistant if turns[i].intent in flow.SCREEN_INTENTS]
    summary_at = screens[-1] if screens and view.report is not None else None
    latest = assistant[-1] if assistant and view.interrupt is None else None
    for i, turn in enumerate(turns):
        asked = turns[i - 1].text if i and turns[i - 1].role == "user" else ""
        _turn(turn, i, summary=i == summary_at, latest=i == latest, asked=asked, view=view)


def _review_form(view: session.View) -> None:
    intr = view.interrupt or {}
    parsed, filled = flow.fill_gaps(
        dict(intr.get("parsed") or {}), session.saved_profile(), REVIEW_GAPS
    )
    defaults = profile_from_interrupt({**intr, "parsed": parsed})
    allowed = intr.get("allowed") or {}
    with st.chat_message("assistant"), st.form("review", border=True):
        st.markdown("**Please confirm your profile before the screen runs.**")
        missing = [m for m in intr.get("needs_clarification") or [] if m not in filled]
        if missing:
            st.caption("Still needed: " + ", ".join(str(m).replace("_", " ") for m in missing))
        if filled:
            st.caption("Filled from your profile: " + ", ".join(GAP_NAMES[f] for f in filled) + ".")
        c1, c2, c3 = st.columns(3)
        bp = c1.number_input(
            "Buying power ($)",
            1_000.0,
            50_000_000.0,
            defaults["buying_power"],
            step=1_000.0,
            key="rv_bp",
        )
        accounts = allowed.get("account_type") or ["cash", "margin", "portfolio_margin"]
        acct = c2.selectbox(
            "Account type", accounts, index=accounts.index(defaults["account_type"]), key="rv_acct"
        )
        risks = allowed.get("risk_profile") or ["conservative", "balanced", "aggressive"]
        risk = c3.selectbox(
            "Risk appetite", risks, index=risks.index(defaults["risk_profile"]), key="rv_risk"
        )
        strategies = st.multiselect(
            "Strategies",
            allowed.get("strategies") or ["csp", "leaps", "pmcc"],
            default=defaults["strategies"],
            key="rv_strat",
        )
        levels = allowed.get("knowledge_level") or ["beginner", "intermediate", "advanced"]
        level = st.selectbox(
            "Your options experience",
            levels,
            index=levels.index(defaults["knowledge_level"]),
            key="rv_level",
        )
        confirmed = st.form_submit_button("Confirm and run", type="primary")
    if confirmed:
        answer: dict[str, Any] = {
            "buying_power": float(bp),
            "account_value": float(bp),
            "account_type": acct,
            "risk_profile": risk,
            "strategies": sorted(strategies) or ["csp"],
            "max_positions": defaults["max_positions"],
            "knowledge_level": level,
        }
        with st.chat_message("assistant"):
            status = st.status("Running the screen…", expanded=True)
            try:
                session.resume_message(answer, on_update=_status_writer(status))
            except Exception as exc:  # a live source failing must not crash the page
                status.update(label="The run failed", state="error")
                st.error(f"{type(exc).__name__}: {exc}")
            else:
                status.update(label="Done", state="complete", expanded=False)
                st.rerun()


def _status_writer(status: Any) -> session.ProgressFn:
    def on_update(node: str, _payload: dict[str, Any]) -> None:
        if node in AGENT_ORDER:
            status.write(f"● {node.replace('_', ' ')} finished")
        else:
            status.write(f"✓ {node}")

    return on_update


def _earlier() -> None:
    listed = session.conversations()
    if not listed:
        return
    with st.expander(f"Earlier conversations ({len(listed)})"):
        for i, entry in enumerate(listed):
            st.button(
                entry["label"],
                key=f"reopen-{i}",
                icon=":material/history:",
                on_click=session.reopen_conversation,
                args=(i,),
                type="tertiary",
            )


def _send(prompt: str) -> None:
    with st.chat_message("user"):
        st.markdown(session.md(prompt))
    with st.chat_message("assistant"):
        status = st.status("Working on it…", expanded=True)
        try:
            result = session.send_message(prompt, on_update=_status_writer(status))
        except Exception as exc:  # a live source failing must not crash the page
            status.update(label="The run failed", state="error")
            st.error(f"{type(exc).__name__}: {exc}")
        else:
            label = "Waiting for your confirmation" if result.status == "interrupted" else "Done"
            status.update(label=label, state="complete", expanded=False)
            st.rerun()


def render(view: session.View) -> None:
    st.subheader(f"{flow.SCREEN_TAB} SecondRead")
    st.write(
        "Describe your account in plain English and SecondRead reads it back, asks you to "
        "confirm, and runs the screen. Then ask *what is …*, *why was … excluded* or "
        "*what if …*. Every reply passes the Compliance agent before you see it."
    )
    with st.container(horizontal=True):
        if view.thread_id is not None:
            st.button(
                "New conversation",
                key="new_conversation",
                icon=":material/add_comment:",
                on_click=session.new_conversation,
                help="Starts afresh and moves this conversation to *Earlier conversations*. "
                "Your profile stays.",
            )
    _earlier()
    if not view.history and view.report is None:
        st.caption(session.md("Try: " + " · ".join(f"“{e}”" for e in EXAMPLES)))
    _history(view)
    if view.interrupt is not None:
        _review_form(view)

    prompt = st.chat_input(
        "Describe your buying power and account, or ask a question", key="chat_box"
    )
    queued = session.take_queued_chat()  # sent from another tab's button
    if prompt or queued:
        _send(prompt or queued or "")
