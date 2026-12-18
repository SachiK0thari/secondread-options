"""Shared session state for the tabs: resources, the active thread, the chat session, run helpers.

Everything the tabs read comes through :class:`View`; everything that mutates the session goes
through the functions below, so no tab touches ``st.session_state`` keys directly.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import streamlit as st

from options_scout.agent.chat import ChatResult, ChatSession
from options_scout.agent.deps import Deps
from options_scout.agent.graph import (
    AGENT_ORDER,
    NODE_ORDER,
    build_graph,
    pending_interrupt,
    sqlite_checkpointer,
    thread_config,
)
from options_scout.config import AppConfig, get_config, load_env
from options_scout.core.models import ChatTurn, ScreeningReport, UserProfile
from options_scout.core.report import SIMULATED_DATA_LABEL
from options_scout.data.market import FixtureSource, MarketData
from options_scout.llm.spend import BudgetedProvider, current_scope, set_scope
from options_scout.rag.corpus import load_corpus
from options_scout.rag.models import Document
from ui import flow

load_env()
CFG: AppConfig = get_config()
DISCLAIMER: str = CFG.settings.disclaimer
DELAYED = "Market data is **delayed**, for education only."


def data_label(data_mode: str) -> str:
    """M3: the page banner names bundled data simulated; live data keeps the delayed wording."""
    return f"**{SIMULATED_DATA_LABEL}**, for education only." if data_mode == "fixture" else DELAYED


SOURCE_SAMPLE = f"{SIMULATED_DATA_LABEL} (offline)"
SOURCE_MARKETDATA = "MarketData.app (paste your API token)"
SOURCE_TRADIER = "Tradier (paste your API key)"
STRATEGY_CHOICES: dict[str, set[str]] = {
    "Cash-secured puts": {"csp"},
    "LEAPS calls": {"leaps"},
    "Both": {"csp", "leaps"},
}

# R1: six tabs, the trade check first. Ask holds the chat and the Setup form; Candidates holds
# the quality screen and the News / Bottleneck boards (signals that re-order candidates);
# Portfolio & Goals holds both. The consumer-trend board shows only with ui.show_consumer_trends.
TABS: tuple[str, ...] = flow.TAB_NAMES
ACTIVE_TAB = "active_tab"  # st.tabs key: the selected tab lives in session state, so code can
# switch it (next-step buttons, "Check this put") and a rerun never resets it


@st.cache_resource(show_spinner=False)
def _resources() -> tuple[Any, Deps, Any]:
    deps = Deps.from_config(CFG)
    ckpt = sqlite_checkpointer(
        CFG.paths.checkpoint_db, CFG.settings.agent.checkpoint_retention_days
    )
    return build_graph(deps, ckpt), deps, ckpt


@st.cache_resource(show_spinner=False)
def concepts() -> list[Document]:
    """The authored knowledge base, for the Learn tab's glossary (sorted by title)."""
    docs = load_corpus(CFG.rag.knowledge_dir, ("concepts",))
    return sorted(docs, key=lambda d: d.title.lower())


@st.cache_resource(show_spinner=False)
def documents(kind: str) -> list[Document]:
    """One collection of the knowledge base (``basics``, ``tax`` …), sorted by title (Phase 12)."""
    docs = load_corpus(CFG.rag.knowledge_dir, (kind,))
    return sorted(docs, key=lambda d: d.title.lower())


GRAPH, DEPS, CKPT = _resources()


# ------------------------------------------------------------------------------ chat session
def chat() -> ChatSession:
    """One ``ChatSession`` per browser session (it keeps the not-yet-written assistant turns)."""
    if "chat_session" not in st.session_state:
        st.session_state["chat_session"] = ChatSession(DEPS, CKPT, graph=GRAPH)
    session: ChatSession = st.session_state["chat_session"]
    return session


def select_market(md: MarketData) -> Any:
    """Point the session at a market-data source; returns the graph to run on. Keys live only in
    the ``MarketData`` object for this browser session and are never written anywhere."""
    graph = GRAPH if md is DEPS.md else build_graph(DEPS.with_market(md), CKPT)
    session = chat()
    session.graph = graph
    session.deps = DEPS if md is DEPS.md else DEPS.with_market(md)
    st.session_state["source_name"] = md.source.name
    return graph


def market_for(choice: str, api_key: str, sandbox: bool) -> MarketData:
    """Build the market-data facade the user asked for. Keys live only in this request."""
    if hosted_demo() and choice != SOURCE_SAMPLE:
        # Defence in depth: the hosted form offers only the sample source, so reaching this means
        # a stale widget value or a tampered session. Never fall back to the operator's token.
        raise ValueError(
            "This demo runs on synthetic data only; live market data is disabled here. "
            "Run the app locally with your own API key to use live chains."
        )
    if choice == SOURCE_SAMPLE:
        if isinstance(DEPS.md.source, FixtureSource):
            return DEPS.md
        return MarketData.from_config(CFG, mode="fixture")
    if choice == SOURCE_MARKETDATA:
        # an empty field falls back to MARKETDATA_TOKEN in the environment; neither -> clear error
        return MarketData.from_config(
            CFG, mode="live", provider="marketdata", api_key=api_key.strip() or None
        )
    cfg = CFG.model_copy(
        update={
            "settings": CFG.settings.model_copy(
                update={
                    "market_data": CFG.settings.market_data.model_copy(
                        update={
                            "tradier": CFG.settings.market_data.tradier.model_copy(
                                update={"sandbox": sandbox}
                            )
                        }
                    )
                }
            )
        }
    )
    return MarketData.from_config(cfg, mode="live", provider="tradier", api_key=api_key)


def has_fixtures() -> bool:
    return isinstance(DEPS.md.source, FixtureSource) or (CFG.paths.fixtures_dir / "market").exists()


def hosted_demo() -> bool:
    """True on a deployment other people can open (OPTIONS_SCOUT_HOSTED_DEMO=1)."""
    return bool(CFG.settings.hosted_demo)


def data_sources() -> list[str]:
    """The market-data sources the UI may offer.

    A hosted demo offers the synthetic fixtures and nothing else, so no visitor can paste a
    token, spend the operator's credits, or be shown a provider's live chains (the licence
    allows them to the licensee only). The single place that decides this; ``market_for``
    enforces it again on the way in.
    """
    sample = [SOURCE_SAMPLE] if has_fixtures() else []
    if hosted_demo():
        return sample
    return [*sample, SOURCE_MARKETDATA, SOURCE_TRADIER]


# ------------------------------------------------------------------------------ threads
def new_thread_id() -> str:
    # unguessable (W37: a timestamp id was found in 151 guesses); no "-<digits>" suffix, because
    # the chat session derives "<thread>-2" from it
    return f"ui{uuid.uuid4().hex}"


def thread_id() -> str | None:
    tid: str | None = st.session_state.get("thread_id")
    return tid


def set_thread(tid: str, *, interrupted: bool) -> None:
    st.session_state["thread_id"] = tid
    if interrupted:
        st.session_state["interrupted"] = True
    else:
        st.session_state.pop("interrupted", None)


def _first_user_text(tid: str) -> str:
    return next((t.text for t in chat().history(tid) if t.role == "user"), "")


def conversations() -> list[dict[str, str]]:
    """Earlier conversations of this browser session, newest first (never other sessions')."""
    listed: list[dict[str, str]] = st.session_state.setdefault("conversations", [])
    return listed


def _shelve_current() -> None:
    tid = thread_id()
    if tid and chat().history(tid):
        label = flow.conversation_label(_first_user_text(tid))
        conversations().insert(0, {"thread_id": tid, "label": label})


def new_conversation() -> None:
    """Start afresh: the current conversation moves to *Earlier conversations*, the next chat
    message or form run opens a new thread. The saved profile stays."""
    _shelve_current()
    for key in ("thread_id", "interrupted", "market_strip"):
        st.session_state.pop(key, None)
    flash("Started a new conversation. Describe your account, or use the form.")


def reopen_conversation(index: int) -> None:
    """Bring an earlier conversation back; the current one takes its place in the list."""
    listed = conversations()
    if not 0 <= index < len(listed):
        return
    entry = listed.pop(index)
    _shelve_current()
    tid = entry["thread_id"]
    set_thread(tid, interrupted=pending_interrupt(chat().graph, tid) is not None)
    st.session_state.pop("market_strip", None)
    flash(f"Reopened: {entry['label']}")


# ------------------------------------------------------------------------------ navigation
def open_tab(tab: str, learn_page: str | None = None) -> None:
    """Switch the selected tab (a button callback); optionally open a page of Learn."""
    st.session_state[ACTIVE_TAB] = tab
    if learn_page is not None:
        st.session_state["learn_page"] = learn_page


def queue_chat(message: str) -> None:
    """Send ``message`` as if typed on Ask (a button callback): the Ask tab opens and its chat
    handler runs it on this rerun, with the same progress, badge and reply as a typed one."""
    st.session_state["queued_chat"] = message
    open_tab(flow.SCREEN_TAB)


def take_queued_chat() -> str | None:
    message: str | None = st.session_state.pop("queued_chat", None)
    return message


def open_trade_check(text: str) -> None:
    """Put a trade on Check a trade and read it back there (a button callback)."""
    st.session_state["tc_text"] = text
    st.session_state["tc_autoread"] = True
    st.session_state.pop("trade_thread", None)
    open_tab(flow.TAB_NAMES[0])


def first_visit(view: View) -> bool:
    """Nothing started yet: no saved profile, no conversation, no checked trade, no card used."""
    return not (
        st.session_state.get("landing_done")
        or saved_profile() is not None
        or view.thread_id is not None
        or st.session_state.get("trade_thread")
    )


def start_journey(tab: str) -> None:
    """A landing card's button (a callback): open its tab; the trade card fills the example in."""
    st.session_state["landing_done"] = True
    if tab == flow.TAB_NAMES[0] and not st.session_state.get("tc_text"):
        st.session_state["tc_text"] = flow.TRADE_EXAMPLE
    open_tab(tab)


def landing(view: View) -> None:
    """Two ways to start, side by side above the tabs, on a first visit only."""
    if not first_visit(view):
        return
    st.markdown("**Two ways to start**")
    for i, (col, card) in enumerate(zip(st.columns(2), flow.LANDING_CARDS, strict=True)):
        with col, st.container(border=True, height="stretch"):
            st.markdown(f"**{card.title}**")
            st.write(card.body)
            st.button(
                card.button,
                key=f"start-{i}",
                icon=":material/arrow_forward:",
                on_click=start_journey,
                args=(card.tab,),
            )


# ------------------------------------------------------------------------------ the saved profile
def saved_profile() -> UserProfile | None:
    """The session's profile: the last confirmed screen's, never a what-if's. Every form starts
    from it; a new conversation keeps it."""
    profile: UserProfile | None = st.session_state.get("profile")
    return profile


def remember_profile(profile: UserProfile) -> None:
    previous = saved_profile()
    if profile.knowledge_level is None and previous is not None:
        # experience does not change between screens: a request that does not state it keeps it
        profile = profile.model_copy(update={"knowledge_level": previous.knowledge_level})
    st.session_state["profile"] = profile


def _remember_from(result: ChatResult) -> None:
    """Save the profile of a confirmed new or refined screen (a what-if never replaces it)."""
    if result.status != "completed" or result.turn.intent not in ("new_screen", "refine_profile"):
        return
    rep = chat().graph.get_state(thread_config(result.thread_id)).values.get("report")
    if rep is not None:
        remember_profile(rep.profile)


# ------------------------------------------------------------------------------ running
ProgressFn = Callable[[str, dict[str, Any]], None]


def node_progress(progress: Any) -> ProgressFn:
    """An ``on_update`` callback that drives a ``st.progress`` bar through ``NODE_ORDER``."""

    def on_update(node: str, _payload: dict[str, Any]) -> None:
        if node in NODE_ORDER:
            idx = NODE_ORDER.index(node) + 1
            progress.progress(min(idx / len(NODE_ORDER), 1.0), text=f"{node} ✓")
        elif node in AGENT_ORDER:
            progress.progress(progress_value(node), text=f"{node.replace('_', ' ')} finished")

    return on_update


def progress_value(agent: str) -> float:
    return (AGENT_ORDER.index(agent) + 1) / len(AGENT_ORDER)


def run_form_screen(profile: dict[str, Any], on_update: ProgressFn) -> ChatResult:
    """A screen from the Setup form, as a turn of the current conversation (a new one when the
    chat is empty): the chat shows the form's summary as the user turn and the screen's reply."""
    tid = thread_id() or new_thread_id()
    model = UserProfile.model_validate(profile)
    result = chat().send_profile(tid, flow.form_turn_text(model), profile, on_update=on_update)
    set_thread(result.thread_id, interrupted=result.status == "interrupted")
    _remember_from(result)
    return result


def send_message(text: str, on_update: ProgressFn | None = None) -> ChatResult:
    """One chat turn on the active thread (a new one when the conversation is empty)."""
    tid = thread_id() or new_thread_id()
    result = chat().send(tid, text, on_update=on_update)
    set_thread(result.thread_id, interrupted=result.status == "interrupted")
    _remember_from(result)
    return result


def resume_message(answer: dict[str, Any], on_update: ProgressFn | None = None) -> ChatResult:
    tid = thread_id()
    assert tid is not None
    result = chat().resume(tid, answer, on_update=on_update)
    set_thread(result.thread_id, interrupted=result.status == "interrupted")
    _remember_from(result)
    return result


# ------------------------------------------------------------------------------ the view
@dataclass
class View:
    """Read-only snapshot of the session that every tab renders from."""

    cfg: AppConfig
    deps: Deps
    thread_id: str | None
    state: dict[str, Any]
    report: ScreeningReport | None
    history: list[ChatTurn]
    interrupt: dict[str, Any] | None

    @property
    def markdown(self) -> str:
        md: str = self.state.get("report_markdown") or ""
        return md

    @property
    def show_csp(self) -> bool:
        return self.report is not None and "csp" in self.report.profile.strategies

    @property
    def show_leaps(self) -> bool:
        return self.report is not None and bool({"leaps", "pmcc"} & self.report.profile.strategies)

    @property
    def source_name(self) -> str:
        name: str = st.session_state.get("source_name") or DEPS.md.source.name
        return name


def current() -> View:
    tid = thread_id()
    state: dict[str, Any] = {}
    interrupt: dict[str, Any] | None = None
    history: list[ChatTurn] = []
    graph = chat().graph
    if tid:
        snap = graph.get_state(thread_config(tid))
        state = dict(getattr(snap, "values", {}) or {})
        history = chat().history(tid)
        if st.session_state.get("interrupted"):
            interrupt = pending_interrupt(graph, tid)
            if interrupt is None:
                st.session_state.pop("interrupted", None)
    return View(
        cfg=CFG,
        deps=chat().deps,
        thread_id=tid,
        state=state,
        report=state.get("report"),
        history=history,
        interrupt=interrupt,
    )


# ------------------------------------------------------------------------------ formatting
def banner() -> None:
    st.warning(f"⚠️ {DISCLAIMER}  {data_label(CFG.settings.data_mode)}")


def context_line(view: View) -> None:
    """Above the tabs: which screen every tab is showing (or that one is waiting to run), and the
    saved profile when the screen on view is a what-if that differs from it."""
    saved = saved_profile()
    if view.report is not None:
        on_view = view.report.profile
        note = ""
        if saved is not None and not flow.same_profile(saved, on_view):
            note = f" (a what-if; your profile is {flow.context_text(saved)})"
        st.caption(
            md(
                f"**Screen on view:** {flow.context_text(on_view)}{note}. Every tab shows this "
                "screen except **Check a trade**, which checks one trade."
            )
        )
    elif view.interrupt is not None:
        st.caption(f"**A screen is waiting** for you to confirm your profile on **{TABS[1]}**.")
    elif saved is not None:
        st.caption(md(f"**Your profile:** {flow.context_text(saved)}. No screen on view yet."))


# ------------------------------------------------------------------------------ flash messages
def flash(message: str) -> None:
    """Queue a toast for the next script run: a toast raised just before ``st.rerun()`` is lost."""
    st.session_state["flash"] = message


def show_flash() -> None:
    message = st.session_state.pop("flash", None)
    if message:
        st.toast(message)


# ------------------------------------------------------------------------------ spend guard (D6)
def start_spend_scope() -> None:
    """Charge this script run's model calls to this browser session's budget (hosted demo).

    Called once at the top of every run; LangGraph carries the id into its worker threads. The
    id is random and per browser session, kept only in ``st.session_state`` and the spend ledger.
    """
    if "spend_scope" not in st.session_state:
        st.session_state["spend_scope"] = uuid.uuid4().hex
    set_scope(st.session_state["spend_scope"])


def spend_notice() -> None:
    """Say so when this session's answers come from the rule-based writer because the budget is
    spent; nothing otherwise, and nothing outside a hosted demo."""
    provider = DEPS.llm.provider
    if isinstance(provider, BudgetedProvider):
        message = provider.notice(current_scope())
        if message:
            st.info(message)


def education_label() -> None:
    st.caption(
        "📘 **Education, not advice.** Definitions come from the cited knowledge base; "
        "numbers come from the deterministic screeners."
    )


def money(x: float | None) -> str:
    """Whole dollars with the sign before the dollar sign: -$120, not $-120."""
    if x is None:
        return "n/a"
    return ("-" if round(x) < 0 else "") + f"${abs(x):,.0f}"


def md(text: str) -> str:
    """Escape dollar signs for Markdown/captions, where ``$…$`` would be rendered as LaTeX."""
    return text.replace("$", r"\$")


def pct(x: float | None, d: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:.{d}f}%"


def compliance_badge(report: Any, key: str, trace: str = "") -> None:
    """The small Compliance ✓ badge with an expander listing the checks that ran (13.1).

    ``trace`` (the routed intent and thread, for a chat turn) is shown inside the expander, so
    the reply itself carries no internal ids."""
    if report is None:
        st.caption("Compliance: no report attached")
        if trace:
            st.caption(trace)
        return
    mark = "✓" if report.passed else "✗"
    with st.expander(
        f"Compliance {mark} · {len(report.checks)} checks · audit {report.audit_id}", expanded=False
    ):
        for c in report.checks:
            m = "✓" if c.passed else ("⚠" if c.severity == "warn" else "✗")
            st.markdown(f"{m} `{c.name}`: {c.detail}")
        v = report.verification
        st.caption(
            f"{v.numbers_checked} numbers checked, {len(v.ungrounded_numbers)} ungrounded · "
            f"{v.citations_checked} citation tag(s) checked · attempt {report.attempts}"
        )
        if trace:
            st.caption(trace)


def citations_expander(citations: list[Any], key: str) -> None:
    if not citations:
        return
    with st.expander(f"Sources ({len(citations)})"):
        for c in citations:
            tag = f"**[{c.tag}]** " if c.tag else ""
            st.markdown(f"{tag}[{c.title}]({c.url}) — {c.kind}  \n> {c.quote}")
