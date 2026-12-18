"""SecondRead-Options multi-tab app: the trade check first, then chat and setup, results, goals
and education, in six tabs (R1).

Run: make ui  (or: streamlit run ui/streamlit_app.py)

The page talks to the LangGraph pipeline in-process. Everything shown is computed by deterministic
Python; the LLM only writes explanations and every one of them passes the Compliance agent first.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import streamlit as st

_ROOT = Path(__file__).resolve().parents[1]
for p in (_ROOT, _ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

st.set_page_config(page_title="SecondRead-Options", layout="wide")

from options_scout.config import load_env  # noqa: E402
from options_scout.env import EnvConfigError, check_startup  # noqa: E402
from options_scout.rag.retriever import (  # noqa: E402
    KnowledgeBaseEmptyError,
    ensure_knowledge_base,
)

load_env()
try:  # W42: a bad setting or an empty knowledge base stops the app with the reason
    check_startup()
except EnvConfigError as exc:
    st.error(str(exc))
    st.stop()

from ui import session  # noqa: E402
from ui.tabs import (  # noqa: E402
    ask,
    candidates,
    goals,
    learn,
    portfolio,
    quality,
    setup,
    trade_check,
    trends,
    under_the_hood,
)


def _stacked(*renders: Any) -> Any:
    """One tab that renders several sections one after another, divided. A section that returns
    ``False`` drew nothing, so it gets no divider (no two dividers with a gap between them)."""

    def render(view: session.View) -> None:
        for i, r in enumerate(renders):
            gap = st.container() if i else None  # filled after the section, kept in place
            if r(view) is not False and gap is not None:
                gap.divider()

    return render


RENDERERS = (
    trade_check.render,
    _stacked(ask.render, setup.render),
    _stacked(quality.render, candidates.render, trends.render),
    _stacked(portfolio.render, goals.render),
    learn.render,
    under_the_hood.render,
)


@st.cache_resource(show_spinner=False)
def _knowledge_chunks() -> int:
    """W42: build or check the knowledge index once per process, on its own connection."""
    return ensure_knowledge_base(session.CFG)


try:
    _knowledge_chunks()
except KnowledgeBaseEmptyError as exc:
    st.error(str(exc))
    st.stop()

session.start_spend_scope()
session.banner()
st.title("SecondRead-Options")
# Every slot above the tabs is always created, filled or not: an element that appears or
# vanishes above st.tabs moves the tab bar, and Streamlit then resets it to the first tab.
with st.container():
    session.spend_notice()
session.show_flash()
view = session.current()
with st.container():
    session.context_line(view)  # which screen every tab shows, so no tab has to say it
with st.container():
    session.landing(view)  # a first visit only: the two ways to start
# The selected tab is session state (key + on_change="rerun"), so a button can open another tab
# and no rerun resets it. Every tab still renders on every run: the tabs read one View.
tabs = st.tabs(list(session.TABS), key=session.ACTIVE_TAB, on_change="rerun")
for tab, render in zip(tabs, RENDERERS, strict=True):
    with tab:
        render(view)
        st.divider()
        session.banner()
