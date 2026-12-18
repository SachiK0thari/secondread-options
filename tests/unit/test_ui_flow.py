"""User-flow helpers (ui/flow.py): the profile line, next steps after a reply, the empty state,
the saved profile and the sentences one tab sends to another.

Pure Python, no Streamlit run and no network. The composed sentences are checked against the
rule-based parsers, the ones the offline app uses.
"""

from __future__ import annotations

from datetime import date

import pytest
from ui import flow

from options_scout.core.models import INTENTS, UserProfile
from options_scout.llm.rules import rule_parse_profile, rule_parse_trade


def _profile(**kw: object) -> UserProfile:
    base: dict[str, object] = {
        "buying_power": 60_000.0,
        "account_value": 60_000.0,
        "account_type": "cash",
        "risk_profile": "balanced",
        "strategies": {"csp"},
        "knowledge_level": "beginner",
    }
    base.update(kw)
    return UserProfile.model_validate(base)


# ------------------------------------------------------------------------- names and the line
def test_the_chat_tab_is_called_ask() -> None:
    assert flow.SCREEN_TAB == "Ask"
    assert flow.TAB_NAMES == (
        "Check a trade",
        "Ask",
        "Candidates",
        "Portfolio & Goals",
        "Learn",
        "Under the hood",
    )


def test_context_text_names_every_part_of_the_profile_in_plain_words() -> None:
    assert flow.context_text(_profile()) == (
        "$60,000 cash account · balanced · beginner · cash-secured puts"
    )


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        ({"account_type": "portfolio_margin"}, "portfolio-margin account"),
        ({"account_type": "margin"}, "margin account"),
        ({"strategies": {"leaps", "csp"}}, "cash-secured puts and LEAPS calls"),
        (
            {"strategies": {"pmcc", "leaps", "csp"}},
            "cash-secured puts, LEAPS calls and poor man's covered calls",
        ),
    ],
)
def test_context_text_uses_labels_not_raw_values(kw: dict[str, object], expected: str) -> None:
    text = flow.context_text(_profile(**kw))
    assert expected in text
    assert "_" not in text and "csp" not in text and "pmcc" not in text


def test_context_text_leaves_out_an_unstated_experience_level() -> None:
    assert flow.context_text(_profile(knowledge_level=None)) == (
        "$60,000 cash account · balanced · cash-secured puts"
    )


def test_same_profile_ignores_fields_the_line_does_not_show() -> None:
    a = _profile()
    assert flow.same_profile(a, _profile(max_positions=3, watchlist=["NKE"]))
    assert not flow.same_profile(a, _profile(account_value=30_000.0, buying_power=30_000.0))
    assert not flow.same_profile(a, _profile(risk_profile="aggressive"))
    assert not flow.same_profile(a, _profile(strategies={"csp", "leaps"}))
    # the experience level only shapes wording: an unstated one is the same account
    assert flow.same_profile(a, _profile(knowledge_level=None))


# ------------------------------------------------------------------------------- next steps
def test_every_intent_has_next_steps_and_each_opens_a_real_tab() -> None:
    assert set(flow.NEXT_STEPS) == set(INTENTS)
    for intent, steps in flow.NEXT_STEPS.items():
        if intent == "off_topic":
            assert steps == ()
            continue
        assert steps, intent
        for label, tab, page in steps:
            assert label and tab in flow.TAB_NAMES, (intent, label, tab)
            assert page is None or tab == "Learn"
    assert flow.next_steps(None) == ()
    assert flow.next_steps("not-an-intent") == ()


def test_the_empty_state_says_where_to_start_a_screen() -> None:
    text = flow.needs_screen("Option candidates")
    assert text.startswith("Option candidates appear after a screen.")
    assert "**Ask**" in text and "chat" in text and "form" in text


# ------------------------------------------------------------------------- the saved profile
def test_goal_balance_starts_from_the_profile() -> None:
    assert flow.default_balance(None) == flow.DEFAULT_BUYING_POWER
    assert flow.default_balance(_profile(account_value=82_500.0)) == 82_500.0


@pytest.mark.parametrize(
    ("strategies", "choice", "pmcc"),
    [
        ({"csp"}, "Cash-secured puts", False),
        ({"leaps"}, "LEAPS calls", False),
        ({"leaps", "pmcc"}, "LEAPS calls", True),
        ({"csp", "leaps"}, "Both", False),
        ({"csp", "leaps", "pmcc"}, "Both", True),
    ],
)
def test_the_setup_form_starts_from_the_saved_profile(
    strategies: set[str], choice: str, pmcc: bool
) -> None:
    values = flow.setup_widget_values(
        _profile(
            strategies=strategies,
            account_value=82_500.0,
            buying_power=82_500.0,
            account_type="margin",
            max_positions=4,
            watchlist=["NKE", "COST"],
            exclude=["ELF"],
        )
    )
    assert values == {
        "bp": 82_500.0,
        "strategy": choice,
        "acct": "margin",
        "risk": "balanced",
        "maxpos": 4,
        "level": "beginner",
        "watch": "COST, NKE",  # the profile keeps tickers sorted
        "excl": "ELF",
        "pmcc": pmcc,
    }
    defaults = flow.setup_widget_values(None)
    assert defaults["bp"] == flow.DEFAULT_BUYING_POWER and defaults["strategy"] == "Both"
    assert defaults["level"] == "intermediate" and defaults["risk"] == "conservative"


def test_gaps_are_filled_from_the_saved_profile_and_named() -> None:
    saved = _profile(account_value=70_000.0, buying_power=70_000.0, risk_profile="aggressive")
    fields = {
        "account_size": "account_value",
        "account_type": "account_type",
        "risk": "risk_profile",
    }
    filled, used = flow.fill_gaps(
        {"account_size": 25_000.0, "account_type": None, "risk": None}, saved, fields
    )
    assert filled == {"account_size": 25_000.0, "account_type": "cash", "risk": "aggressive"}
    assert used == ["account_type", "risk"]
    # nothing saved: the gaps stay gaps
    assert flow.fill_gaps({"risk": None}, None, {"risk": "risk_profile"}) == ({"risk": None}, [])


# ----------------------------------------------------------------- sentences sent between tabs
def test_a_screened_put_reads_back_as_the_same_trade() -> None:
    text = flow.trade_text_for("CSCO", 59.5, 35, 0.97, _profile(account_type="portfolio_margin"))
    parsed = rule_parse_trade(text)
    assert (parsed.ticker, parsed.strategy, parsed.strike, parsed.premium, parsed.dte) == (
        "CSCO",
        "short_put",
        59.5,
        0.97,
        35,
    )
    assert parsed.account_size == 60_000.0
    assert parsed.account_type == "portfolio_margin" and parsed.risk_profile == "balanced"
    bare = rule_parse_trade(flow.trade_text_for("NKE", 60.0, 30, 1.2, None))
    assert bare.ticker == "NKE" and bare.account_size is None and bare.risk_profile is None


@pytest.mark.parametrize(
    ("size", "account", "risk"),
    [(25_000.0, "cash", "conservative"), (60_000.0, "portfolio_margin", "aggressive")],
)
def test_a_checked_trade_asks_for_a_screen_of_the_same_account(
    size: float, account: str, risk: str
) -> None:
    parsed = rule_parse_profile(flow.screen_request_for(size, account, risk))
    assert (parsed.buying_power, parsed.account_type, parsed.risk_profile) == (size, account, risk)
    assert parsed.strategies == ["csp"] and not parsed.needs_clarification
    # an unstated risk profile is left for the review form to ask
    assert "risk" not in flow.screen_request_for(25_000.0, "cash", None)


def test_labels_for_contracts_forms_and_conversations() -> None:
    assert flow.contract_label("NKE", 60.0, date(2027, 1, 15), 1.21) == (
        "NKE $60 put · 15 Jan 2027 · $1.21"
    )
    assert flow.contract_label("CSCO", 59.5, date(2027, 1, 8), 0.97).startswith("CSCO $59.50 put")
    assert flow.form_turn_text(_profile()) == (
        "Screen from the form: $60,000 cash account · balanced · beginner · cash-secured puts."
    )
    assert flow.conversation_label("What is assignment?") == "What is assignment?"
    long = flow.conversation_label("x" * 100)
    assert len(long) == 60 and long.endswith("…")
    assert flow.conversation_label("") == "Conversation"


def test_the_landing_cards_offer_the_two_journeys() -> None:
    assert [c.tab for c in flow.LANDING_CARDS] == [flow.TAB_NAMES[0], flow.SCREEN_TAB]
    for card in flow.LANDING_CARDS:
        assert card.title and card.body and card.button
        assert card.tab in flow.TAB_NAMES
    # the example the trade card fills in reads back as a whole trade
    parsed = rule_parse_trade(flow.TRADE_EXAMPLE)
    assert parsed.ticker == "NKE" and parsed.strike == 60.0 and not parsed.needs_clarification
