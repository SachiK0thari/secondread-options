"""Setup form, below the chat on the Ask tab: for users who prefer not to chat.

The form is another way to type: its screen is a turn of the current conversation (the chat shows
the form's summary as the user turn), so nothing on screen is replaced behind the user's back.
Every field starts from the saved profile (``session.saved_profile``)."""

from __future__ import annotations

import streamlit as st

from options_scout.core.report import SIMULATED_DATA_LABEL
from options_scout.data.market import MarketDataError
from ui import flow, session
from ui.session import (
    CFG,
    DEPS,
    SOURCE_MARKETDATA,
    SOURCE_SAMPLE,
    SOURCE_TRADIER,
    STRATEGY_CHOICES,
)


def _form() -> tuple[dict[str, object] | None, str, str, bool]:
    # Every field starts from the saved profile. Defaults, not session-state writes: Streamlit
    # drops a widget's state on any run that does not draw it, and the form folds after every
    # screen, so a saved profile always reaches the form through these defaults.
    d = flow.setup_widget_values(session.saved_profile())
    accounts = ["cash", "margin", "portfolio_margin"]
    risks = ["conservative", "balanced", "aggressive"]
    levels = ["beginner", "intermediate", "advanced"]
    with st.container(border=True):
        c1, c2 = st.columns([1, 2])
        buying_power = c1.number_input(
            "Buying power ($)",
            min_value=1_000.0,
            max_value=50_000_000.0,
            value=float(d["bp"]),
            step=1_000.0,
            key="bp",
        )
        strategy_label = c2.radio(
            "What are you looking for?",
            list(STRATEGY_CHOICES),
            index=list(STRATEGY_CHOICES).index(d["strategy"]),
            horizontal=True,
            key="strategy",
            captions=[
                "Sell a put on a stock you'd be happy to own; collect premium.",
                "Buy a deep in-the-money call expiring in 1–2 years instead of shares.",
                "Screen both and size them together.",
            ],
        )
        with st.expander("More options"):
            a1, a2, a3 = st.columns(3)
            account_type = a1.selectbox(
                "Account type",
                accounts,
                index=accounts.index(d["acct"]),
                key="acct",
                help=(
                    "Cash: puts are fully cash-secured. Margin: puts are sized on the Reg T "
                    "requirement, which makes them naked puts. Portfolio margin is sized with "
                    "Reg T rules too; your broker's requirement will differ."
                ),
            )
            risk_profile = a2.selectbox(
                "Risk appetite", risks, index=risks.index(d["risk"]), key="risk"
            )
            max_positions = a3.number_input("Max positions", 1, 20, int(d["maxpos"]), key="maxpos")
            level = st.selectbox(
                "Your options experience",
                levels,
                index=levels.index(d["level"]),
                key="level",
                help=(
                    "Beginner: explanations define every term and retrieval prefers beginner and "
                    "intermediate documents; the Candidates table shows the plain-language columns."
                ),
            )
            b1, b2 = st.columns(2)
            watch = b1.text_input(
                "Also consider these tickers (comma separated)",
                str(d["watch"]),
                key="watch",
                help="They still have to pass the same quality gate as the curated list.",
            )
            excl = b2.text_input("Never show these tickers", str(d["excl"]), key="excl")
            pmcc = st.checkbox(
                "Pair LEAPS with short calls (poor man's covered call)",
                value=bool(d["pmcc"]),
                key="pmcc",
                disabled="leaps" not in STRATEGY_CHOICES[strategy_label],
            )
        with st.expander("Data source"):
            # A hosted demo offers synthetic data only: no provider is listed and no key field
            # is rendered, so a visitor cannot paste a token or reach the operator's.
            hosted = session.hosted_demo()
            sources = session.data_sources()
            default_idx = (
                0
                if (session.has_fixtures() and (hosted or CFG.settings.data_mode == "fixture"))
                else sources.index(SOURCE_MARKETDATA)
            )
            source_choice = (
                SOURCE_SAMPLE
                if hosted
                else st.radio(
                    "Where should prices come from?", sources, index=default_idx, key="ds_choice"
                )
            )
            api_key = ""
            sandbox = True
            if source_choice == SOURCE_TRADIER:
                api_key = st.text_input(
                    "Tradier API key",
                    type="password",
                    key="ds_key_tradier",
                    help="A free developer (sandbox) token works: 15-minute delayed quotes and chains.",
                )
                sandbox = st.checkbox(
                    "Sandbox key (developer account)", value=True, key="ds_sandbox"
                )
                st.caption(
                    "Your key is used for this run only. It is never written to disk, logged, "
                    "cached or shown in the report."
                )
            elif source_choice == SOURCE_MARKETDATA:
                api_key = st.text_input(
                    "MarketData.app API token",
                    type="password",
                    key="ds_key_md",
                    help="Delayed plans are a session behind. Leave empty to use MARKETDATA_TOKEN from .env.",
                )
                st.caption(
                    "Your token is used for this run only. It is never written to disk, logged, "
                    "cached or shown in the report. Each ticker's whole chain is one request for "
                    "the previous session's close, about one credit per 1,000 contracts; a run "
                    f"is cut to the tickers the credits left cover (about "
                    f"{CFG.settings.market_data.marketdata.credits_per_ticker} each)."
                )
            else:
                st.caption(
                    f"{SIMULATED_DATA_LABEL}: synthetic prices and option chains for ten "
                    f"tickers, dated {DEPS.md.now():%Y-%m-%d}. "
                    + (
                        "This demo runs on synthetic data only; run the app locally with your "
                        "own API key to screen live chains."
                        if hosted
                        else "Nothing leaves this machine."
                    )
                )
        run_clicked = st.button("Find candidates", type="primary", width="stretch", key="run")

    if not run_clicked:
        return None, source_choice, api_key, sandbox
    strategies = set(STRATEGY_CHOICES[strategy_label])
    if pmcc and "leaps" in strategies:
        strategies.add("pmcc")
    profile: dict[str, object] = {
        "buying_power": float(buying_power),
        "account_value": float(buying_power),
        "account_type": account_type,
        "risk_profile": risk_profile,
        "strategies": sorted(strategies),
        "watchlist": [t.strip().upper() for t in watch.split(",") if t.strip()],
        "exclude": [t.strip().upper() for t in excl.split(",") if t.strip()],
        "max_positions": int(max_positions),
        "knowledge_level": level,
    }
    return profile, source_choice, api_key, sandbox


def render(view: session.View) -> None:
    st.subheader("Setup form")
    # With nothing in the chat the form is open; afterwards it folds behind a toggle, and a run
    # from it is a turn of the same conversation. A toggle, not an expander: the form holds
    # expanders, and Streamlit does not nest them.
    started = bool(view.history) or view.report is not None
    form_open = not started or st.toggle(
        "Prefer a form? Fill in your account here instead",
        value=False,
        key="setup_form_open",
        help="The screen runs as a turn of this conversation, starting from your profile.",
    )
    profile: dict[str, object] | None = None
    if form_open:
        st.write(
            "Enter your buying power and pick a strategy. The screener only looks at "
            "**good-to-own** stocks (a curated list of large, profitable, dividend-paying "
            "companies and broad ETFs) and drops anything volatile or in a steep decline before "
            "it ever screens an option."
        )
        profile, source_choice, api_key, sandbox = _form()
    if profile is not None:
        if source_choice == SOURCE_TRADIER and not api_key.strip():
            st.error("Paste a Tradier API key, or pick another data source.")
        else:
            try:
                md = session.market_for(source_choice, api_key, sandbox)
            except MarketDataError as exc:
                st.error(str(exc))
            else:
                session.select_market(md)
                progress = st.progress(0.0, text="starting…")
                try:
                    session.run_form_screen(profile, session.node_progress(progress))
                except Exception as exc:  # a live source failing must not crash the page
                    st.error(f"The run failed: {type(exc).__name__}: {exc}")
                else:
                    progress.progress(1.0, text="done")
                    session.flash(
                        "Screen complete: it is in the chat above, and every tab shows it."
                    )
                    st.rerun()

    if view.report is None:
        if view.interrupt is not None:
            st.info("The screen is waiting for you to confirm your profile in the chat above.")
        else:
            st.info(
                "Results appear after a screen: describe your account in the chat above, or "
                "fill in the form."
            )
        st.caption(
            "Conversations are saved on this machine for 7 days after their last activity (see "
            "PRIVACY.md); a market-data key is never saved."
        )
