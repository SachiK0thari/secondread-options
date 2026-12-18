"""Check a trade tab (R1): paste one options trade, confirm it as read, get its figures.

The trade runs on its own thread (``trade-<id>``) through the Trade check agent with
``trade_review`` on: the agent parses the text, pauses at an interrupt with the trade as read,
this tab shows it as an editable form, and the confirmed trade is computed and explained. The
reply is shown only when Compliance passed it (check 12: no verdict). Nothing here says whether
to place the trade.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

import pandas as pd
import streamlit as st

from options_scout.agent.graph import (
    initial_state,
    pending_interrupt,
    stream_resume,
    stream_run,
    thread_config,
)
from options_scout.agent.nodes.audit import FALLBACK_SENTENCE
from options_scout.core.models import TradeCheck
from options_scout.core.payoff import breakevens, payoff_curve
from options_scout.core.trade_check import legs_for
from ui import charts, flow, session

EXAMPLE = flow.TRADE_EXAMPLE
STRATEGIES = {
    "short_put": "Sell a cash-secured put",
    "covered_call": "Sell a covered call",
    "long_call": "Buy a call",
}
ACCOUNTS = ["(not stated)", "cash", "margin", "ira", "portfolio_margin"]
RISKS = ["(not stated)", "conservative", "balanced", "aggressive"]


def _thread() -> str | None:
    tid: str | None = st.session_state.get("trade_thread")
    return tid


def _values(graph: Any, tid: str) -> dict[str, Any]:
    return dict(getattr(graph.get_state(thread_config(tid)), "values", {}) or {})


def _read(text: str) -> None:
    graph = session.chat().graph
    tid = f"trade-{uuid.uuid4().hex[:10]}"
    state = initial_state()
    state["trade_text"] = text
    state["trade_review"] = True
    for _ in stream_run(graph, state, tid):
        pass
    st.session_state["trade_thread"] = tid


def _confirm(answer: dict[str, Any]) -> None:
    tid = _thread()
    if tid is None:
        return
    for _ in stream_resume(session.chat().graph, tid, answer or {"confirmed": True}):
        pass


def _num(v: Any, default: float = 0.0) -> float:
    return float(v) if isinstance(v, int | float) else default


# what the trade may leave out and the saved profile fills, and how each is named
PROFILE_GAPS = {
    "account_size": "account_value",
    "account_type": "account_type",
    "risk_profile": "risk_profile",
}
GAP_NAMES = {
    "account_size": "account size",
    "account_type": "account type",
    "risk_profile": "risk profile",
}


def _review_form(intr: dict[str, Any], today: date) -> None:
    p, filled = flow.fill_gaps(
        dict(intr.get("parsed") or {}), session.saved_profile(), PROFILE_GAPS
    )
    with st.form("tc_review", border=True):
        st.markdown("**Trade as read.** Correct anything that was misread, then check it.")
        missing = [m for m in intr.get("needs_clarification") or [] if m not in filled]
        if missing:
            st.caption("Still needed: " + ", ".join(map(str, missing)))
        if filled:
            st.caption(
                "Filled from your profile: "
                + ", ".join(GAP_NAMES[f] for f in filled)
                + ". Change them here if this trade is for another account."
            )
        c1, c2, c3 = st.columns(3)
        ticker = c1.text_input("Ticker", p.get("ticker") or "", key="tc_ticker")
        keys = list(STRATEGIES)
        strategy = c2.selectbox(
            "Trade",
            keys,
            # no trade preselected when none was read: a default would check a different trade
            index=keys.index(p["strategy"]) if p.get("strategy") in keys else None,
            format_func=STRATEGIES.__getitem__,
            placeholder="Choose the trade",
            key="tc_strategy",
        )
        contracts = c3.number_input(
            "Contracts", 1, 10_000, int(p.get("contracts") or 1), key="tc_contracts"
        )
        c4, c5, c6 = st.columns(3)
        strike = c4.number_input("Strike ($)", 0.0, 1e6, _num(p.get("strike")), key="tc_strike")
        premium = c5.number_input(
            "Premium per share ($)", 0.0, 1e6, _num(p.get("premium")), step=0.05, key="tc_premium"
        )
        if p.get("expiry"):
            exp_default = date.fromisoformat(str(p["expiry"]))
        else:
            exp_default = today + timedelta(days=int(p.get("dte") or 30))
        expiry = c6.date_input("Expiry", exp_default, min_value=today, key="tc_expiry")
        c7, c8, c9 = st.columns(3)
        spot = c7.number_input(
            "Stock price ($, 0 = from market data)", 0.0, 1e6, _num(p.get("spot")), key="tc_spot"
        )
        account = c8.number_input(
            "Account size ($, 0 = not stated)",
            0.0,
            1e9,
            _num(p.get("account_size")),
            step=1_000.0,
            key="tc_account",
        )
        acct = p.get("account_type") if p.get("account_type") in ACCOUNTS else ACCOUNTS[0]
        account_type = c9.selectbox(
            "Account type", ACCOUNTS, index=ACCOUNTS.index(acct), key="tc_account_type"
        )
        risk_default = p.get("risk_profile") if p.get("risk_profile") in RISKS else RISKS[0]
        risk = st.selectbox(
            "Risk profile (sets the limits shown)",
            RISKS,
            index=RISKS.index(risk_default),
            key="tc_risk",
        )
        stock_cost = 0.0
        if strategy == "covered_call":
            stock_cost = st.number_input(
                "Price paid per share ($, 0 = today's price)",
                0.0,
                1e6,
                _num(p.get("stock_cost")),
                key="tc_stock_cost",
            )
        if st.form_submit_button("Check this trade", type="primary"):
            answer: dict[str, Any] = {
                "ticker": ticker.strip().upper() or None,
                "strategy": strategy,
                "contracts": int(contracts),
                "strike": strike or None,
                "premium": premium if premium > 0 else None,
                "expiry": expiry.isoformat() if isinstance(expiry, date) else None,
                "spot": spot or None,
                "stock_cost": stock_cost or None,
                "account_size": account or None,
                "account_type": None if account_type == ACCOUNTS[0] else account_type,
                "risk_profile": None if risk == RISKS[0] else risk,
            }
            _confirm({k: v for k, v in answer.items() if v is not None})
            st.rerun()


def _figures(check: TradeCheck) -> None:
    s = check.spec
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Maximum loss", session.money(check.max_loss))
    c2.metric("Breakeven", f"${check.breakeven:,.2f}")
    c3.metric(
        f"Loss if the stock is {check.realistic_drop_pct:.0f}% lower",
        session.money(check.realistic_loss),
    )
    c4.metric(
        "Capital as share of account",
        "n/a" if check.share_of_account_pct is None else f"{check.share_of_account_pct:.1f}%",
    )
    rows = [
        {
            "Stock at expiry": f"-{r.drop_pct:.0f}% (${r.stock_price:,.2f})",
            "P&L": session.money(r.pnl),
            "Share of account": "n/a"
            if r.loss_pct_of_account is None
            else f"{r.loss_pct_of_account:.1f}%",
        }
        for r in check.stress
    ]
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    if check.limits:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Limit": lim.label,
                        "This trade": f"{lim.value:.1%}",
                        "Limit value": f"{lim.limit:.1%}",
                        "Status": "within" if lim.within else "above",
                    }
                    for lim in check.limits
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )
    legs = legs_for(s)
    hi = 2.0 * max(s.strike, s.spot or s.strike)
    points = payoff_curve(legs, [hi * i / 200 for i in range(201)])
    st.plotly_chart(
        charts.payoff_diagram(
            points, breakevens(legs, [x for x, _ in points]), s.spot or s.strike, "P&L at expiry"
        ),
        use_container_width=True,
        key="tc_payoff",
    )


def render(view: session.View) -> None:
    st.subheader("Check a trade")
    st.write(
        "Paste the options trade you are about to place: a cash-secured put, a covered call or a "
        "bought call. SecondRead reads it back for you to confirm, then computes what it can lose "
        "and earn: maximum loss, breakeven, the loss if the stock falls 10, 20 or 30%, the share "
        "of your account, the profile limit, the return and the probability the premium implies. "
        "Every figure is computed in Python and every sentence passes Compliance. It never tells "
        "you whether to place the trade."
    )
    session.education_label()
    st.caption(
        "This check stands apart from any screen. It reads the figures in your trade; anything "
        "the trade leaves out (account size, account type, risk profile) comes from your "
        "profile, and you can change it before checking."
    )
    text = st.text_area("Your trade", placeholder=EXAMPLE, key="tc_text", height=80)
    autoread = st.session_state.pop("tc_autoread", False)  # a put sent from Candidates
    if st.button("Read the trade", key="tc_read", type="primary") or autoread:
        if text.strip():
            _read(text.strip())
        else:
            st.error("Paste a trade first, for example: " + EXAMPLE)
    tid = _thread()
    if tid is None:
        st.info(f"Try: *{EXAMPLE}*")
        return
    graph = session.chat().graph
    intr = pending_interrupt(graph, tid)
    if intr is not None and intr.get("kind") == "trade_review":
        _review_form(intr, view.deps.md.today())
        return
    values = _values(graph, tid)
    answer = values.get("answer")
    report = values.get("compliance")
    if answer is None:
        return
    released = report is not None and report.passed
    st.markdown(session.md(answer.markdown) if released else FALLBACK_SENTENCE)
    session.compliance_badge(report, "tc-badge")
    session.citations_expander(list(values.get("citations") or []), "tc-cites")
    check: TradeCheck | None = values.get("trade_check")
    if check is not None and released:
        _figures(check)
        _screen_button(check)
        with st.expander("Under the hood: the payload the reply was written from"):
            st.json(values.get("explain_payload") or {})


def _screen_button(check: TradeCheck) -> None:
    """From one checked put to a screen of puts for the same account, in the Ask chat."""
    s = check.spec
    if s.strategy != "short_put":
        return
    if s.account_size is None:
        st.caption("State an account size to screen other puts for this account.")
        return
    st.button(
        "Screen puts for this account",
        key="tc_screen",
        icon=":material/manage_search:",
        on_click=session.queue_chat,
        args=(flow.screen_request_for(s.account_size, s.account_type, s.risk_profile),),
        help="Asks for a screen of cash-secured puts with this account's size, type and risk "
        f"profile, in the chat on the **{flow.SCREEN_TAB}** tab.",
    )
