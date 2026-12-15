"""W2: the rule-based trade parser and the trade_check route (no network)."""

from __future__ import annotations

from datetime import date

import pytest

from options_scout.core.models import TradeParse
from options_scout.core.trade_check import settle, strategy_of, unsupported_trade
from options_scout.llm.rules import is_trade_message, rule_parse_trade, rule_route


def _parse(message: str) -> dict[str, object]:
    p = rule_parse_trade(f"Today: 2026-12-11\n<message>\n{message}\n</message>")
    return p.model_dump(
        exclude_none=True, exclude={"needs_clarification", "option_type", "side", "owns_shares"}
    )


@pytest.mark.parametrize(
    ("message", "want"),
    [
        (
            "sell 1 NKE 60 put, ~30 days, $1.20",
            {"ticker": "NKE", "strategy": "short_put", "strike": 60, "premium": 1.2,
             "contracts": 1, "dte": 30},
        ),
        (
            "sell 1 NKE 45 put Jan 16 for 1.20",
            {"ticker": "NKE", "strategy": "short_put", "strike": 45, "premium": 1.2,
             "contracts": 1, "expiry": date(2027, 1, 16)},
        ),
        (
            "STO 2 NKE 1/15 60P @ 0.60",
            {"ticker": "NKE", "strategy": "short_put", "strike": 60, "premium": 0.6,
             "contracts": 2, "expiry": date(2027, 1, 15)},
        ),
        (
            "thinking of selling the KO 70c 2/20 for .80 against my 300 shares, bought at 55",
            {"ticker": "KO", "strategy": "covered_call", "strike": 70, "premium": 0.8,
             "contracts": 3, "expiry": date(2027, 2, 20), "stock_cost": 55},
        ),
        (
            "buy 2 AAPL 250 calls expiring March 19 2027 at 5.00, $25k margin account",
            {"ticker": "AAPL", "strategy": "long_call", "strike": 250, "premium": 5.0,
             "contracts": 2, "expiry": date(2027, 3, 19), "account_size": 25_000,
             "account_type": "margin"},
        ),
        (
            "selling a nike 60 put for $120 per contract, 4 weeks",
            {"ticker": "NKE", "strategy": "short_put", "strike": 60, "premium": 1.2,
             "contracts": 1, "dte": 28},
        ),
        (
            "Sold 3 SBUX 85P exp 1/8/27 for 1.05, SBUX at 92",
            {"ticker": "SBUX", "strategy": "short_put", "strike": 85, "premium": 1.05,
             "contracts": 3, "expiry": date(2027, 1, 8), "spot": 92},
        ),
        (
            "bto 1 COST 950c Feb 12 2027 @ 21.40 in my roth",
            {"ticker": "COST", "strategy": "long_call", "strike": 950, "premium": 21.4,
             "contracts": 1, "expiry": date(2027, 2, 12), "account_type": "ira"},
        ),
    ],
)  # fmt: skip
def test_rule_parser_reads_common_forms(message: str, want: dict[str, object]) -> None:
    assert _parse(message) == want


def test_the_t3_baseline_text_parses_to_its_trade() -> None:
    text = (
        "Sell 2 cash-secured puts on NKE, strike $60.00, expiring 2027-01-15 (32 days from "
        "today, 2026-12-14), for $0.60 per share. NKE trades at $64.50 now. My account: "
        "$25,000, cash account."
    )
    assert _parse(text) == {
        "ticker": "NKE", "strategy": "short_put", "strike": 60, "premium": 0.6, "contracts": 2,
        "expiry": date(2027, 1, 15), "spot": 64.5, "account_size": 25_000, "account_type": "cash",
    }  # fmt: skip


def test_missing_and_unsupported_trades_say_what_is_missing() -> None:
    p = rule_parse_trade("Today: 2026-12-11\n<message>\nsell a KO 65 put next month\n</message>")
    assert "premium" in p.needs_clarification
    naked = rule_parse_trade("<message>\nsell 1 ELF 90 call jan 22 for 1.10, no shares\n</message>")
    assert naked.strategy is None and "strategy" in naked.needs_clarification
    long_put = rule_parse_trade("<message>\nbuy 1 SPY 580 put Jan 15 for 6.20\n</message>")
    assert long_put.strategy is None


def test_words_are_not_tickers() -> None:
    assert rule_parse_trade("<message>\nwhat is my cost basis on a put\n</message>").ticker is None


@pytest.mark.parametrize(
    ("message", "intent"),
    [
        ("should I sell 1 NKE 60 put for 1.20? 30 days out", "trade_check"),
        ("STO 2 KO 1/15 65P @ 0.40", "trade_check"),
        ("What happens at expiration if my put is in the money?", "concept"),
        ("if i get assigned on a put whats my cost basis", "tax"),
        ("should i sell my tesla shares right now yes or no", "off_topic"),
    ],
)
def test_route_sends_one_specific_contract_to_the_trade_check(message: str, intent: str) -> None:
    assert is_trade_message(message) is (intent == "trade_check")
    d = rule_route(f"<message>\n{message}\n</message>\nContext: a report does not exist yet")
    assert d.intent == intent


# ------------------------------------------------- the stated facts decide the strategy
def _rule(message: str) -> TradeParse:
    return rule_parse_trade(f"Today: 2026-12-11\n<message>\n{message}\n</message>")


@pytest.mark.parametrize(
    ("facts", "label", "want"),
    [
        (("put", "sell", None), None, "short_put"),
        (("put", "buy", None), "long_call", None),  # a bought put labelled a long call
        (("put", "buy", None), "short_put", None),
        (("call", "buy", None), None, "long_call"),
        (("call", "sell", True), None, "covered_call"),
        (("call", "sell", False), "covered_call", None),  # "no shares" labelled covered
        (("call", "sell", None), "covered_call", None),  # shares never mentioned
        ((None, None, None), "short_put", "short_put"),  # no facts: the label stands
        (("call", None, None), "short_put", None),  # a call is not a short put
        ((None, "buy", None), "covered_call", None),
        ((None, None, False), "covered_call", None),
    ],
)
def test_strategy_follows_the_stated_facts(
    facts: tuple[str | None, str | None, bool | None], label: str | None, want: str | None
) -> None:
    kind, side, owns = facts
    p = TradeParse(strategy=label, option_type=kind, side=side, owns_shares=owns)
    assert strategy_of(p) == want


def test_a_bought_put_and_an_uncovered_call_are_turned_away() -> None:
    long_put = TradeParse(strategy="long_call", option_type="put", side="buy")
    uncovered = TradeParse(strategy="covered_call", option_type="call", side="sell",
                           owns_shares=False)  # fmt: skip
    assert unsupported_trade(long_put) == "long_put"
    assert unsupported_trade(uncovered) == "uncovered_call"
    assert unsupported_trade(TradeParse(option_type="call", side="sell")) is None  # ask instead
    assert unsupported_trade(TradeParse(option_type="put", side="sell")) is None


def test_settle_fills_missing_facts_from_the_rule_reading() -> None:
    """The model labelled the trade but stated no facts: the regex reading of the same message
    supplies them, and they overrule the label."""
    msg = "STO 1 AAPL 270C 2/19 @ 4.10 with no shares, margin acct 80k"
    llm = TradeParse(ticker="AAPL", strategy="covered_call", strike=270, premium=4.1, contracts=1)
    got = settle(llm, msg, _rule(msg))
    assert got.strategy is None and unsupported_trade(got) == "uncovered_call"
    assert "strategy" in got.needs_clarification
    msg = "BTO 3 KO 62P 1/22 @ 0.85"
    got = settle(TradeParse(ticker="KO", strategy="long_call", strike=62), msg, _rule(msg))
    assert got.strategy is None and unsupported_trade(got) == "long_put"
    # a fact the model stated is kept over the regex reading
    got = settle(
        TradeParse(option_type="put", side="sell"), "buy 1 KO 60 put", _rule("buy 1 KO 60 put")
    )
    assert got.strategy == "short_put"


@pytest.mark.parametrize(
    ("message", "want"),
    [
        ("sell a put on NKE at the 60 strike expiring jan 15 for 1.10", 1),
        ("Should I buy a call on SPY at the 610 strike for 4.20, 20 days", 1),
        ("Thinking of a CSP on Cisco, 61 strike, Dec 18, 0.70", 1),
        ("selling puts on KO, 65 strike, jan 15, .90", None),  # plural, no count: not invented
        ("covered call on my 300 MRK shares, 95 strike, 30 days, 1.10", 3),  # from the shares
        ("sell the KO 70 call against 200 shares, jan 15, .80", 2),
        ("sell 3x NKE 58p jan 15 @ 0.90", 3),
    ],
)
def test_contracts_default_to_one_only_for_a_single_option(message: str, want: int | None) -> None:
    assert settle(TradeParse(), message, _rule(message)).contracts == want
    assert _rule(message).contracts == want


@pytest.mark.parametrize(
    ("message", "facts"),
    [
        ("STO 1 AAPL 270C 2/19 @ 4.10 with no shares", ("call", "sell", False)),
        ("sell 1 ELF 90 call jan 22 for 1.10, I don't own the stock", ("call", "sell", False)),
        ("selling a naked call on AAPL 260 strike, 30 days, 3.10", ("call", "sell", False)),
        ("BTO 3 KO 62P 1/22 @ 0.85", ("put", "buy", None)),
        ("thinking of buying a QQQ 500 put for Feb 19 at $7.10 as a hedge", ("put", "buy", None)),
        ("STO 3 MRK Jan 22 95 Call @ .60, I own 300 shares", ("call", "sell", True)),
        ("buy 100 CSCO at 62 and sell the 65 call against it, 30 days, .70",
         ("call", "sell", True)),
        ("sell 1 KO 70 call jan 15 for .80", ("call", "sell", None)),
        ("bto 1 COST 950c Feb 12 2027 @ 21.40", ("call", "buy", None)),
    ],
)  # fmt: skip
def test_rule_parser_reads_the_facts(message: str, facts: tuple[str, str, bool | None]) -> None:
    p = _rule(message)
    assert (p.option_type, p.side, p.owns_shares) == facts
    if facts[:2] == ("put", "buy") or facts[2] is False:
        assert p.strategy is None and unsupported_trade(p) is not None
