"""User-flow helpers: what the user is looking at, where to go next, and the sentences one tab
sends to another (pure, no Streamlit).

* :func:`context_text` names the screen on view ("$60,000 cash account · balanced · …"), shown
  once above the tabs, so nobody has to remember which profile the tables belong to;
* :data:`NEXT_STEPS` ends each chat reply with buttons that open the tab holding the rest;
* :func:`needs_screen` is the one empty state for every section that needs a screen first;
* the saved profile (the last confirmed screen's, never a what-if's) seeds every form:
  :func:`setup_widget_values`, :func:`default_balance` and :func:`fill_gaps`;
* :func:`trade_text_for`, :func:`screen_request_for` and :func:`form_turn_text` are the
  sentences sent between tabs; each reads back through the same parsers as typed text.

The text here is returned raw; the caller escapes ``$`` for Markdown (``session.md``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from options_scout.core.models import UserProfile

SCREEN_TAB = "Ask"  # the tab with the chat and the Setup form
TAB_NAMES: tuple[str, ...] = (  # R1: six tabs, the trade check first
    "Check a trade",
    SCREEN_TAB,
    "Candidates",
    "Portfolio & Goals",
    "Learn",
    "Under the hood",
)
DEFAULT_BUYING_POWER = 50_000.0  # the Setup form's and the Goals form's starting amount
# the Goals, Holdings and Learn forms send a chat message, so the turn also lands in the
# conversation on another tab: the toast after the rerun says so
SENT_TO_CHAT = (
    f"Sent to your conversation on the **{SCREEN_TAB}** tab. The result is shown here too."
)

ACCOUNT_LABEL: dict[str, str] = {
    "cash": "cash account",
    "margin": "margin account",
    "portfolio_margin": "portfolio-margin account",
}
ACCOUNT_WORDS: dict[str, str] = {  # how a sentence names the account, for the parsers
    "cash": "cash",
    "margin": "margin",
    "portfolio_margin": "portfolio margin",
    "ira": "IRA",
}
STRATEGY_LABEL: dict[str, str] = {  # in this order
    "csp": "cash-secured puts",
    "leaps": "LEAPS calls",
    "pmcc": "poor man's covered calls",
}

# label, tab, Learn page (None: the tab as it is)
Step = tuple[str, str, str | None]
_SCREEN_STEPS: tuple[Step, ...] = (
    ("See the candidates", "Candidates", None),
    ("See sizing and risk", "Portfolio & Goals", None),
)
NEXT_STEPS: dict[str, tuple[Step, ...]] = {
    "new_screen": _SCREEN_STEPS,
    "refine_profile": _SCREEN_STEPS,
    "what_if": _SCREEN_STEPS,
    "why": (("See the candidates", "Candidates", None),),
    "concept": (("More in Learn", "Learn", "Concepts"),),
    "goal": (("See the goal projection", "Portfolio & Goals", None),),
    "holdings": (("See the holdings charts", "Portfolio & Goals", None),),
    "news": (("See the news desk", "Candidates", None),),
    "tax": (("More in Learn", "Learn", "Tax & Accounts"),),
    "trade_check": (("Open it on Check a trade", "Check a trade", None),),
    "off_topic": (),
}
SCREEN_INTENTS = ("new_screen", "refine_profile", "what_if")  # a reply that carries a screen

# the example trade, filled in by the trade card and shown as the trade check's placeholder
TRADE_EXAMPLE = "sell 1 NKE 60 put, 30 days, $1.20. 25k conservative cash account"


@dataclass(frozen=True)
class LandingCard:
    title: str
    body: str
    button: str  # the tab's own name, so the button says where it goes
    tab: str


# A first visit shows the two journeys side by side above the tabs; they go once anything starts.
LANDING_CARDS: tuple[LandingCard, ...] = (
    LandingCard(
        "I have a trade in mind",
        "Paste a trade you're about to place. SecondRead reads it back and shows what it can "
        "lose, its breakeven and how it fits your account.",
        TAB_NAMES[0],
        TAB_NAMES[0],
    ),
    LandingCard(
        "Help me find ideas",
        "Describe your account in plain English. SecondRead screens cash-secured puts on "
        "good-to-own stocks and sizes them to your limits.",
        SCREEN_TAB,
        SCREEN_TAB,
    ),
)


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _money(x: float) -> str:
    return f"${x:,.0f}"


# ------------------------------------------------------------------------- the line and labels
def context_text(profile: UserProfile) -> str:
    """The screen on view in plain words: amount, account, risk, experience, strategies."""
    parts = [
        f"{_money(profile.account_value)} "
        + ACCOUNT_LABEL.get(profile.account_type, profile.account_type),
        profile.risk_profile,
    ]
    if profile.knowledge_level:
        parts.append(profile.knowledge_level)
    strategies = [label for key, label in STRATEGY_LABEL.items() if key in profile.strategies]
    if strategies:
        parts.append(_join(strategies))
    return " · ".join(parts)


def same_profile(a: UserProfile, b: UserProfile) -> bool:
    """Whether two profiles screen the same account: amount, account type, risk and strategies.
    The experience level only shapes the wording, so a screen that did not state it is still
    the same account (no "what-if" note for it)."""

    def key(p: UserProfile) -> tuple[float, str, str, frozenset[str]]:
        return (p.account_value, p.account_type, p.risk_profile, frozenset(p.strategies))

    return key(a) == key(b)


def contract_label(ticker: str, strike: float, expiry: date, premium: float) -> str:
    """A put as a reader names it: ``NKE $60 put · 15 Jan 2027 · $1.21``."""
    k = f"${strike:,.0f}" if float(strike).is_integer() else f"${strike:,.2f}"
    return f"{ticker} {k} put · {expiry.day} {expiry:%b %Y} · ${premium:,.2f}"


def conversation_label(first_user_text: str, width: int = 60) -> str:
    """An earlier conversation, named by its first message."""
    text = " ".join(first_user_text.split())
    if not text:
        return "Conversation"
    return text if len(text) <= width else text[: width - 1].rstrip() + "…"


def next_steps(intent: str | None) -> tuple[Step, ...]:
    """Where the rest of a reply lives; empty when there is nowhere to send the reader."""
    return NEXT_STEPS.get(intent or "", ())


def needs_screen(what: str) -> str:
    """The one empty state for a section that is filled by a screen."""
    return (
        f"{what} appear after a screen. Start one on the **{SCREEN_TAB}** tab: describe your "
        "account in the chat, or use the form under it."
    )


# ------------------------------------------------------------------------- the saved profile
def default_balance(profile: UserProfile | None) -> float:
    """The Goals form's starting balance: the profile's account when there is one."""
    return float(profile.account_value) if profile is not None else DEFAULT_BUYING_POWER


def _strategy_choice(strategies: set[str]) -> str:
    csp, leaps = "csp" in strategies, bool({"leaps", "pmcc"} & strategies)
    if csp and leaps:
        return "Both"
    return "LEAPS calls" if leaps else "Cash-secured puts"


def setup_widget_values(profile: UserProfile | None) -> dict[str, Any]:
    """The Setup form's widget values (by key) for a profile; the defaults when there is none."""
    if profile is None:
        return {
            "bp": DEFAULT_BUYING_POWER,
            "strategy": "Both",
            "acct": "cash",
            "risk": "conservative",
            "maxpos": 6,
            "level": "intermediate",
            "watch": "",
            "excl": "",
            "pmcc": False,
        }
    return {
        "bp": float(profile.account_value),
        "strategy": _strategy_choice(set(profile.strategies)),
        "acct": profile.account_type,
        "risk": profile.risk_profile,
        "maxpos": int(profile.max_positions),
        "level": profile.knowledge_level or "intermediate",
        "watch": ", ".join(profile.watchlist),
        "excl": ", ".join(profile.exclude),
        "pmcc": "pmcc" in profile.strategies,
    }


def fill_gaps(
    values: Mapping[str, Any], saved: UserProfile | None, fields: Mapping[str, str]
) -> tuple[dict[str, Any], list[str]]:
    """Fill the empty ``values`` from the saved profile. ``fields`` maps a value's key to the
    profile attribute it comes from; returns the filled values and the keys that were filled."""
    filled: dict[str, Any] = dict(values)
    used: list[str] = []
    if saved is None:
        return filled, used
    for key, attr in fields.items():
        value = getattr(saved, attr)
        if filled.get(key) is None and value is not None:
            filled[key] = value
            used.append(key)
    return filled, used


# ----------------------------------------------------------------- sentences sent between tabs
def _account_clause(size: float | None, account_type: str | None, risk: str | None) -> str:
    words = [w for w in (risk, ACCOUNT_WORDS.get(account_type or "", account_type)) if w]
    if size is None and not words:
        return ""
    return " ".join([*([_money(size)] if size is not None else []), *words, "account"])


def trade_text_for(
    ticker: str, strike: float, dte: int, premium: float, profile: UserProfile | None
) -> str:
    """A screened put as the sentence the trade check reads: ``sell 1 NKE 60 put, 35 days,
    $1.21. $60,000 balanced cash account``."""
    text = f"sell 1 {ticker} {strike:g} put, {dte} days, ${premium:.2f}"
    if profile is None:
        return text
    clause = _account_clause(profile.account_value, profile.account_type, profile.risk_profile)
    return f"{text}. {clause}"


def screen_request_for(size: float, account_type: str | None, risk: str | None) -> str:
    """A checked trade's account as a request to screen cash-secured puts for it."""
    account = ACCOUNT_WORDS.get(account_type or "", account_type)
    where = f"in a {account} account" if account else "in my account"
    return (
        f"I have {_money(size)} {where}"
        + (f", {risk}" if risk else "")
        + ". Show me cash-secured puts."
    )


def form_turn_text(profile: UserProfile) -> str:
    """The user turn the chat shows for a screen run from the Setup form."""
    return f"Screen from the form: {context_text(profile)}."
