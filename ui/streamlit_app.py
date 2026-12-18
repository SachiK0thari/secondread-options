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
    candidates,
    goals,
    learn,
    portfolio,
    quality,
    scout,
    setup,
    trade_check,
    trends,
    under_the_hood,
)


def _stacked(*renders: Any) -> Any:
    """One tab that renders several sections one after another, divided."""

    def render(view: session.View) -> None:
        for i, r in enumerate(renders):
            if i:
                st.divider()
            r(view)

    return render


RENDERERS = (
    trade_check.render,
    _stacked(scout.render, setup.render),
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
session.spend_notice()
view = session.current()
for tab, render in zip(st.tabs(list(session.TABS)), RENDERERS, strict=True):
    with tab:
        render(view)
        st.divider()
        session.banner()
