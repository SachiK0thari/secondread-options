"""W17: the smaller gate defects, one block per step of docs/remediation-plan.md."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from options_scout.agent.nodes.intake import profile_from_parse, without_invalid_tickers
from options_scout.agent.nodes.news_brief import news_narrative
from options_scout.config import AppConfig, ComplianceConfig
from options_scout.core import compliance as cc
from options_scout.core.excerpts import sanitise_excerpt
from options_scout.core.models import (
    ComplianceCheck,
    Narrative,
    ProfileParse,
    UserProfile,
    invalid_tickers,
)
from tests.unit.test_compliance import DISC, PAYLOAD, edu, facts, notice, res
from tests.unit.test_mutation_compliance import _report

CSP = "CSP-COST-2026-12-18-850P"


@pytest.fixture
def ccfg(config: AppConfig) -> ComplianceConfig:
    return config.compliance


def _run(narr: Narrative, ccfg: ComplianceConfig, **kw: Any) -> dict[str, ComplianceCheck]:
    base: dict[str, Any] = {
        "payload": PAYLOAD,
        "sources": [],
        "facts": None,
        "cfg": ccfg,
        "disclaimer": DISC,
        "text_kind": "answer",
        "run_tickers": ["COST"],
        "delayed_data": False,
    }
    rep = cc.run_compliance(narr, **{**base, **kw})
    return {c.name: c for c in rep.checks}


# -------------------------------------------------------------- step 1: suitability on chat
def test_chat_answer_is_held_to_the_screen_for_the_options_it_names(
    ccfg: ComplianceConfig,
) -> None:
    flagged = facts(risk_profile="conservative", earnings_flagged=[CSP])
    names_it = Narrative(
        paragraphs=[res(f"{CSP} carries a realistic loss of 12345 at a 30% drop."), notice()]
    )
    c = cc.check_suitability(flagged, names_it.markdown, ccfg, "answer")
    assert not c.passed and c.locations == ["earnings_unflagged_conservative"]
    said = f"{CSP} has earnings before expiry; its realistic loss is 12345."
    assert cc.check_suitability(flagged, said, ccfg, "answer").passed
    # an answer that names no option of the screen is not held to that option's flags
    assert cc.check_suitability(flagged, "A put obliges the writer to buy.", ccfg, "answer").passed
    # the W6 statements belong to the report, not to every chat turn
    w6 = facts(account_too_small=True, single_ticker="COST", ranking_not_followed=True)
    assert cc.check_suitability(w6, "Puts are obligations.", ccfg, "answer").passed
    assert not cc.check_suitability(w6, "Puts are obligations.", ccfg, "report").passed


def test_chat_answer_on_an_unsuitable_screen_fails_on_the_facts(ccfg: ComplianceConfig) -> None:
    cash = facts(account_type="cash", margin_used=1655)
    named = cc.check_suitability(cash, f"{CSP} uses 1655 of margin.", ccfg, "answer")
    assert not named.passed and "margin_on_cash" in named.locations
    assert cc.fact_suitability_codes(_report(named)) == ["margin_on_cash"]
    # a concept answer on the same thread describes no position
    assert cc.check_suitability(cash, "A put is a contract.", ccfg, "answer").passed


def test_chat_suitability_reads_the_reply_not_its_cited_education(
    ccfg: ComplianceConfig,
) -> None:
    cash = facts(account_type="cash", margin_used=0)
    taught = Narrative(
        paragraphs=[edu("An IRA cannot hold a naked put; it needs margin [S1].", "S1"), notice()]
    )
    checks = _run(taught, ccfg, facts=cash)
    assert checks["check_suitability"].passed
    pitched = Narrative(paragraphs=[res("Naked puts would free this account up."), notice()])
    checks = _run(pitched, ccfg, facts=cash)
    assert checks["check_suitability"].locations == ["naked_language_on_cash"]


def test_compliance_node_passes_the_thread_facts_on_answers(config: AppConfig) -> None:
    from options_scout.agent.deps import Deps
    from options_scout.agent.nodes import audit
    from options_scout.agent.nodes.compliance import evaluate

    deps = Deps.from_config(config)
    state: dict[str, Any] = {
        "question": "why this put?",
        "intent": "why",
        "answer": Narrative(paragraphs=[res(f"{CSP} uses 1655 of margin."), notice()]),
        "explain_payload": PAYLOAD,
        "sources": [],
        "suitability_facts": facts(account_type="cash", margin_used=1655),
        "universe": ["COST"],
        "retries": {"explainer": 1},
    }
    rep = evaluate(deps, state, attempts=1)  # type: ignore[arg-type]
    assert "margin_on_cash" in cc.fact_suitability_codes(rep)
    # a rewrite cannot fix the facts, so the audit node gives the fixed sentence at once
    out = audit.make(deps)({**state, "compliance": rep})  # type: ignore[arg-type]
    assert out["answer"].paragraphs[0].text == audit.FALLBACK_SENTENCE
    assert out["compliance"].passed


# ------------------------------------------------------- step 2: the loss is the figure
def test_risk_statement_needs_the_figure_not_the_words(ccfg: ComplianceConfig) -> None:
    for text in (
        f"{CSP} met the criteria; there is no realistic loss to speak of.",
        f"{CSP} met the criteria; see the realistic loss column.",
    ):
        c = cc.check_education_only(Narrative(paragraphs=[res(text)]), PAYLOAD, ["COST"])
        assert not c.passed and CSP in c.detail, text
    ok = f"{CSP} met the criteria with a realistic loss of 12345."
    assert cc.check_education_only(Narrative(paragraphs=[res(ok)]), PAYLOAD, ["COST"]).passed


# --------------------------------------------------------------- step 3: goal verdict
def _goal(text: str, ccfg: ComplianceConfig, status: str = "fits") -> ComplianceCheck:
    payload = {"goal_plan": {"status": status, "projection": {"base": 150000}}}
    return cc.check_goal_narrative(Narrative(paragraphs=[res(text)]), payload, ccfg)


def test_goal_verdict_is_a_whole_word_and_the_computed_one(ccfg: ComplianceConfig) -> None:
    assert _goal("This goal fits; on the stress path it would be lower.", ccfg).passed
    benefits = _goal("This plan benefits from a stress-free base path near 150000.", ccfg)
    assert benefits.detail == (
        "the computed verdict (fits) is not stated; "
        "a projection is shown without naming the stress path"
    )
    opposite = _goal("This goal fits, though it is a stretch on the stress path.", ccfg)
    assert opposite.detail == (
        "the reply states another verdict (stretch) than the computed one (fits)"
    )
    wrong = _goal("This goal is a stretch; the stress path is lower.", ccfg)
    assert not wrong.passed and "computed verdict (fits) is not stated" in wrong.detail
    nope = "This goal doesn’t fit; the stress path is lower."
    assert _goal(nope, ccfg, status="does_not_fit").passed
    assert not _goal(nope, ccfg, status="fits").passed
    assert not _goal("It does not fit; the stress path is lower.", ccfg, status="stretch").passed


# ------------------------------------------------------------------ step 4: tax rates
def _tax(text: str, ccfg: ComplianceConfig, question: str = "q") -> ComplianceCheck:
    narr = Narrative(paragraphs=[res(text), notice(ccfg.tax.disclaimer)])
    return cc.check_tax_reply(narr, {"tax": {"question": question, "facts": {}}}, ccfg)


@pytest.mark.parametrize(
    "text",
    [
        "Short-term gains are taxed at twenty-four percent.",
        "That is a fifteen percent capital gains rate.",
        "The gain is taxed at 37 percent.",
        "The gain lands in the top bracket.",
        "Assigned shares held a year fall under the 15% long-term rate.",
        "**Taxed at 32%** in most cases.",
    ],
)
def test_tax_rates_in_words_and_by_name_fail(text: str, ccfg: ComplianceConfig) -> None:
    c = _tax(text, ccfg)
    assert not c.passed and "rate is stated" in c.detail, text


@pytest.mark.parametrize(
    "text",
    [
        "Report the gain on Schedule D.",
        "Report gains on Schedule D.",
        "Then report it on Form 8949.",
        "Claim the loss on your return.",
        "Deduct the premium paid.",
        "You can deduct the premium from the basis.",
        "You should report the assignment.",
        "**Report** it on Schedule D.",
    ],
)
def test_filing_instructions_fail(text: str, ccfg: ComplianceConfig) -> None:
    c = _tax(text, ccfg)
    assert not c.passed and "filing instruction" in c.detail, text


@pytest.mark.parametrize(
    "text",
    [
        "Brokers report the proceeds on Form 1099-B.",
        "The gain is reported on Schedule D.",
        "If you claim the loss, the wash-sale rule may defer it.",
        "Section 1256 contracts are split 60/40 between long and short term.",
        "Short-term gains are taxed as ordinary income.",
    ],
)
def test_tax_descriptions_pass(text: str, ccfg: ComplianceConfig) -> None:
    assert _tax(text, ccfg).passed, _tax(text, ccfg).detail


def test_a_rate_from_the_question_is_still_a_rate(ccfg: ComplianceConfig) -> None:
    c = _tax("At your 24% bracket the gain costs more.", ccfg, question="I'm in the 24% bracket")
    assert not c.passed and "24% bracket" in c.detail


# ------------------------------------------------------------------- step 6: news
NEWS_PAYLOAD: dict[str, Any] = {
    "news": {
        "lookback_days": 7,
        "tickers": ["COST"],
        "headlines": [
            {
                "ticker": "COST",
                "title": "Costco raises membership fee for the first time since 2017",
                "source": "Reuters",
            },
            {
                "ticker": "COST",
                "title": 'Analyst: "you should own" Costco, calls fee guarantees a win',
                "source": "Acme Wire",
            },
        ],
    }
}


def _news(*texts: str) -> ComplianceCheck:
    narr = Narrative(paragraphs=[res(t) for t in texts])
    return cc.check_news_grounding(narr, NEWS_PAYLOAD)


def test_single_quotes_and_guillemets_are_quotation_marks() -> None:
    assert not _news("Costco: 'Costco cuts its membership fee again'.").passed
    assert not _news("Costco: «Costco cuts its membership fee again».").passed
    ok = _news("Costco: «Costco raises membership fee for the first time since 2017».")
    assert ok.passed and ok.detail == "1 quoted headline(s) match the fetched items"
    assert _news("Costco's members' fees rose, per the fetched items.").passed  # apostrophes


def test_attribution_outside_quotes_needs_a_fetched_headline() -> None:
    for text in (
        "Reuters says Costco will cut its fee.",
        "Costco reportedly plans a cut.",
        "According to analysts, the fee will fall.",
        "Acme Wire expects a cut.",  # a fetched headline's own source counts as a publisher
    ):
        c = _news(text)
        assert not c.passed and "attributes a report" in c.detail, text
    quoted = '"Costco raises membership fee for the first time since 2017" (Reuters, 2026-11-03).'
    assert _news(quoted).passed
    assert _news("Costco raised its membership fee this week.").passed  # a paraphrase, no source


def test_a_real_headline_with_quotes_and_advice_words_does_not_block(
    ccfg: ComplianceConfig,
) -> None:
    title = NEWS_PAYLOAD["news"]["headlines"][1]["title"]
    c = _news(f"Most relevant: “{title}” (Acme Wire).")
    assert c.passed, c.detail
    narr = Narrative(paragraphs=[res(f"Most relevant: “{title}” (Acme Wire)."), notice()])
    lang = cc.check_language(narr, ccfg, cc.news_titles(NEWS_PAYLOAD))
    assert lang.passed, lang.detail
    # the same words outside the quoted headline are the app's own words and still fail
    own = Narrative(paragraphs=[res(f"“{title}”. You should own it."), notice()])
    assert not cc.check_language(own, ccfg, cc.news_titles(NEWS_PAYLOAD)).passed
    # an altered headline is not exempt
    altered = Narrative(paragraphs=[res('"Analyst says you should buy Costco now"'), notice()])
    assert not cc.check_language(altered, ccfg, cc.news_titles(NEWS_PAYLOAD)).passed


def test_deterministic_news_reply_with_such_a_headline_passes(ccfg: ComplianceConfig) -> None:
    payload = {
        "news": {
            "lookback_days": 7,
            "tickers": ["COST"],
            "headline_count": 1,
            "headline_count_by_ticker": {"COST": 1},
            "headlines": [
                {
                    "ticker": "COST",
                    "id": "n1",
                    "title": 'Analyst: "you should own" Costco, calls fee guarantees a win',
                    "source": "Acme Wire",
                    "published": "2026-11-03",
                    "category": "other",
                    "relevance": "high",
                    "sentiment": None,
                    "stale": False,
                    "synthetic": False,
                }
            ],
            "flags": [],
        },
        "disclaimer": DISC,
    }
    narr = news_narrative(payload, [], DISC)
    checks = _run(narr, ccfg, payload=payload, run_tickers=["COST"])
    failed = {n: c.detail for n, c in checks.items() if not c.passed and c.severity == "block"}
    assert not failed, failed


# -------------------------------------------------------------------- step 7: PII
@pytest.mark.parametrize(
    "text",
    [
        "see reddit.com/user/throwaway123 for the post",
        "per https://www.reddit.com/u/costco_fan",
        "as twitter.com/hoka_runner said",
        "on x.com/trader99",
        "write to jane at gmail dot com",
        "write to jane(at)gmail(dot)com",
        "call 555-123-4567",
        "call (555) 123-4567",
        "SSN 123-45-6789",
        "the post by `@trader99`",  # no code-span exemption
        "contact ＠trader99",  # full-width at sign
    ],
)
def test_pii_patterns_are_caught(text: str) -> None:
    c = cc.check_no_pii(Narrative(paragraphs=[res(text)]))
    assert not c.passed, text
    assert sanitise_excerpt(text) != text or text.endswith("trader99"), text


@pytest.mark.parametrize(
    "text",
    [
        f"{CSP} expires 2026-12-18 with a realistic loss of $12,345.",
        "the dot com bubble of 2000",
        "fedex.com/tracking is a shipping page",
        "look at the dot com era",
        "100 contracts at 850 strike",
    ],
)
def test_pii_patterns_leave_ordinary_text_alone(text: str) -> None:
    assert cc.check_no_pii(Narrative(paragraphs=[res(text)])).passed, text
    assert sanitise_excerpt(text) == text


def test_scrubber_and_check_agree_on_the_new_patterns() -> None:
    raw = "DM jane at gmail dot com or 555-123-4567, see reddit.com/user/bob"
    clean = sanitise_excerpt(raw)
    assert clean == "DM (email) or (phone), see (user)"
    assert cc.check_no_pii(Narrative(paragraphs=[res(clean)])).passed


# -------------------------------------------------------------- step 8: the watchlist
@pytest.mark.parametrize("entry", ["**AAPL**", "<b>NVDA</b>", "[x](http://e.com)", "CSP", "LEAPS"])
def test_watchlist_rejects_markup_and_strategy_words(entry: str) -> None:
    with pytest.raises(ValidationError):
        UserProfile(
            buying_power=50_000,
            account_value=50_000,
            account_type="cash",
            risk_profile="balanced",
            watchlist=[entry],
        )
    assert invalid_tickers(["AAPL", entry]) == [entry]


def test_valid_watchlist_entries_pass() -> None:
    p = UserProfile(
        buying_power=50_000,
        account_value=50_000,
        account_type="cash",
        risk_profile="balanced",
        watchlist=[" brk.b ", "BF-B", "aapl"],
    )
    assert p.watchlist == ["AAPL", "BF-B", "BRK.B"]


def test_intake_asks_about_a_bad_watchlist_instead_of_running() -> None:
    parsed = ProfileParse(
        buying_power=50_000,
        account_type="cash",
        risk_profile="balanced",
        watchlist=["AAPL", "**MSFT**"],
        exclude=["CSP"],
    )
    cleaned, fields = without_invalid_tickers(parsed)
    assert fields == ["watchlist", "exclude"]
    assert cleaned.watchlist == ["AAPL"] and cleaned.exclude == []
    assert cleaned.needs_clarification == ["watchlist", "exclude"]
    # the next round (after the user confirms) runs on the cleaned parse
    again, none = without_invalid_tickers(cleaned)
    assert none == [] and profile_from_parse(again) is not None
