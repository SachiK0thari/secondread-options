"""W23: a PMCC request is filled with PMCC pairs, not plain LEAPS.

Before the fix the ranker's per-ticker cap ignored pairing (it dropped 44 of 48 pairs), the
sizer read a PMCC request as permission to buy any LEAPS, compliance counted PMCC as a LEAPS
request, and a short call sold through earnings never reached the risk warnings.
"""

from __future__ import annotations

from typing import Any

import pytest

from options_scout.config import AppConfig, ComplianceConfig, SizingReporting
from options_scout.core import compliance as cc
from options_scout.core import ranking, risk, screeners
from options_scout.core.models import OptionCandidate, RankedCandidate, SizedPortfolio
from tests.unit.test_compliance import facts
from tests.unit.test_mutation_risk import _ZERO
from tests.unit.test_mutation_screeners import (
    PMCC,
    TODAY,
    R,
    _chain,
    _exp,
    _pmcc_leaps,
    _quote,
    _snap,
)
from tests.unit.test_mutation_sizing import _lim, _pmcc_ranked, _run
from tests.unit.test_ranking_sizing_risk import _LOOSE, _call, _pos, _profile_for, _ranked


@pytest.fixture
def ccfg(config: AppConfig) -> ComplianceConfig:
    return config.compliance


def _leaps(ticker: str, n: int) -> OptionCandidate:
    return _call(ticker).model_copy(update={"id": f"LEAPS-{ticker}-{n}"})


def _pair_for(r: RankedCandidate, short_id: str = "SC-1") -> RankedCandidate:
    [paired] = _pmcc_ranked(r.candidate)
    assert paired.pmcc is not None
    sc = paired.pmcc.short_call.model_copy(update={"id": short_id})
    pair = paired.pmcc.model_copy(update={"short_call": sc})
    return r.model_copy(update={"pmcc": pair})


# --------------------------------------------------------------------------- ranker (step 2)
def _three_aaa_leaps_paired_last() -> list[RankedCandidate]:
    ranked = _ranked([_leaps("AAA", 1), _leaps("AAA", 2), _leaps("AAA", 3), _leaps("BBB", 1)])
    ranked[2] = _pair_for(ranked[2])  # the only paired LEAPS ranks third on its ticker
    return ranked


def test_cap_keeps_a_tickers_paired_leaps_for_a_pmcc_request() -> None:
    ranked = _three_aaa_leaps_paired_last()
    plain = ranking.cap_per_ticker(ranked, 2)
    assert [r.candidate.id for r in plain] == ["LEAPS-AAA-1", "LEAPS-AAA-2", "LEAPS-BBB-1"]
    kept = ranking.cap_per_ticker(ranked, 2, prefer_paired=True)
    # the pair takes a slot first; the best unpaired fills the other; score order is kept
    assert [r.candidate.id for r in kept] == ["LEAPS-AAA-1", "LEAPS-AAA-3", "LEAPS-BBB-1"]


def test_rank_candidates_prefers_pairs_only_when_pmcc_is_requested(
    config: AppConfig,
) -> None:
    lp = [_leaps("AAA", i).model_copy(update={"open_interest": 5_000 - i}) for i in (1, 2, 3)]
    pair = _pair_for(_ranked([lp[2]])[0]).pmcc
    assert pair is not None
    kw: dict[str, Any] = {
        "weights": config.settings.ranking.weights,
        "option_weights": config.settings.ranking.option_quality_weights,
        "rules": config.rules,
        "pmcc_pairs": [pair],
        "max_per_ticker": 2,
    }
    leaps_only = ranking.rank_candidates(lp, {}, {}, strategies={"leaps"}, **kw)
    assert [r.pmcc for r in leaps_only] == [None, None]
    pmcc = ranking.rank_candidates(lp, {}, {}, strategies={"pmcc"}, **kw)
    assert [r.candidate.id for r in pmcc if r.pmcc is not None] == ["LEAPS-AAA-3"]
    assert [r.rank for r in pmcc] == [1, 2]


# ---------------------------------------------------------------------------- sizer (step 3)
def test_a_pmcc_only_request_sizes_pairs_only() -> None:
    ranked = _ranked([_leaps("AAA", 1), _leaps("BBB", 1)])
    ranked[1] = _pair_for(ranked[1])
    port = _run(ranked, _lim(max_loss_per_position=0.01), strategies={"pmcc"})
    assert [(p.candidate_id, p.pmcc_short_call_id) for p in port.positions] == [
        ("LEAPS-BBB-1", "SC-1")
    ]
    assert "LEAPS-AAA-1: PMCC requested, no short call passed the PMCC screen" in port.skipped
    both = _run(ranked, _lim(max_loss_per_position=0.01), strategies={"leaps", "pmcc"})
    assert [p.pmcc_short_call_id for p in both.positions] == [None, "SC-1"]


def test_policy_b_looks_only_at_tickers_a_pmcc_request_can_hold() -> None:
    # an unpaired LEAPS on AAA ranks first; it is not the "top-ranked" name for a PMCC request
    ranked = _ranked([_leaps("AAA", 1), _leaps("BBB", 1)])
    ranked[1] = _pair_for(ranked[1])
    rep = SizingReporting(require_top_ranked=True, top_tickers=1)
    port = _run(ranked, _lim(max_loss_per_position=0.01), strategies={"pmcc"}, reporting=rep)
    assert not port.account_too_small
    assert [p.ticker for p in port.positions] == ["BBB"]


# ----------------------------------------------------------------------------- risk (step 4)
def _msft_book() -> tuple[SizedPortfolio, dict[str, OptionCandidate]]:
    lp = _pos(
        "LEAPS-MSFT", "leaps", "MSFT", "Tech", notional=5_000, margin_used=0, loss=5_000, ddelta=0
    )
    sc_id = "PMCCSC-MSFT-2026-11-27-575C"
    lp = lp.model_copy(update={"pmcc_short_call_id": sc_id})
    leaps = _call("MSFT").model_copy(update={"id": "LEAPS-MSFT", "flags": []})
    sc = _call("MSFT").model_copy(
        update={"id": sc_id, "strategy": "pmcc_short_call", "flags": ["earnings_before_expiry"]}
    )
    return SizedPortfolio(positions=[lp], totals=_ZERO), {leaps.id: leaps, sc.id: sc}


def test_a_short_call_through_earnings_is_warned_and_flagged() -> None:
    port, cands = _msft_book()
    profile = _profile_for(100_000).model_copy(update={"strategies": {"pmcc"}, "options_level": 3})
    rep = risk.build_risk_report(port, profile, _LOOSE, [], cands)
    assert (
        "PMCCSC-MSFT-2026-11-27-575C (short call of LEAPS-MSFT): earnings before expiry."
        in rep.warnings
    )
    f = risk.suitability_facts(port, profile, _LOOSE, cands, rep)
    assert f.earnings_flagged == ["PMCCSC-MSFT-2026-11-27-575C"]
    assert f.strategies_present == ["pmcc"]
    assert (f.leaps_requested, f.pmcc_requested) == (False, True)


# ------------------------------------------------------------------------ compliance (step 5)
def _codes(ccfg: ComplianceConfig, **over: Any) -> list[str]:
    return [code for code, _ in cc.suitability_problems(facts(**over), "x", ccfg)]


def test_a_strategy_present_that_was_not_requested_fails(ccfg: ComplianceConfig) -> None:
    # plain LEAPS sized for a PMCC-only request: a fact, so the run is withheld
    assert _codes(
        ccfg,
        strategies_requested=["pmcc"],
        strategies_present=["leaps", "pmcc"],
        pmcc_present=True,
        pmcc_requested=True,
    ) == ["strategy_not_requested"]
    assert "strategy_not_requested" in cc.FACT_SUITABILITY_CODES
    assert (
        _codes(
            ccfg,
            strategies_requested=["pmcc"],
            strategies_present=["pmcc"],
            pmcc_present=True,
            pmcc_requested=True,
        )
        == []
    )
    # a PMCC with only LEAPS requested is now a strategy that was not asked for
    assert _codes(
        ccfg,
        strategies_requested=["leaps"],
        strategies_present=["pmcc"],
        pmcc_present=True,
        leaps_requested=True,
    ) == ["strategy_not_requested"]
    # an unrequested PMCC with no LEAPS request keeps its own code, reported once
    assert _codes(
        ccfg,
        strategies_requested=["csp"],
        strategies_present=["csp", "pmcc"],
        pmcc_present=True,
    ) == ["pmcc_without_leaps"]


# --------------------------------------------------------------------- screener (step 6)
def _earnings_snap(earnings: Any) -> Any:
    return _snap([_chain(38, calls=[_quote("call", 110, 38)])], earnings=earnings)


def test_a_short_call_through_earnings_is_excluded_by_default() -> None:
    lp = _pmcc_leaps()
    assert screeners.pair_pmcc([lp], _earnings_snap(_exp(10)), PMCC, today=TODAY, r=R) == []
    keep = PMCC.model_copy(update={"exclude_earnings_before_expiry": False})
    (p,) = screeners.pair_pmcc([lp], _earnings_snap(_exp(10)), keep, today=TODAY, r=R)
    assert "earnings_before_expiry" in p.short_call.flags
    # earnings after the short call's expiry: paired, unflagged
    (clear,) = screeners.pair_pmcc([lp], _earnings_snap(_exp(90)), PMCC, today=TODAY, r=R)
    assert "earnings_before_expiry" not in clear.short_call.flags


def test_a_short_call_with_unknown_earnings_is_excluded_by_default() -> None:
    lp = _pmcc_leaps()
    assert screeners.pair_pmcc([lp], _earnings_snap(None), PMCC, today=TODAY, r=R) == []
    keep = PMCC.model_copy(update={"exclude_when_earnings_unknown": False})
    (p,) = screeners.pair_pmcc([lp], _earnings_snap(None), keep, today=TODAY, r=R)
    assert screeners.FLAG_EARNINGS_UNKNOWN in p.short_call.flags


def test_the_shipped_config_excludes_short_calls_through_earnings(config: AppConfig) -> None:
    assert config.rules.pmcc.exclude_earnings_before_expiry is True
    assert config.rules.pmcc.exclude_when_earnings_unknown is True


# ---------------------------------------------- follow-up: an empty PMCC result explains itself
def test_a_pmcc_only_request_with_no_pair_sized_says_why() -> None:
    put = _pos("CSP-AAA", "csp", "AAA", "Tech", notional=5_000, margin_used=0, loss=1_500, ddelta=0)
    book = SizedPortfolio(positions=[put], totals=_ZERO)
    profile = _profile_for(100_000)

    def flags(port: SizedPortfolio, strategies: set[str], cands: Any = None) -> list[str]:
        p = profile.model_copy(update={"strategies": strategies})
        return risk.build_risk_report(port, p, _LOOSE, [], cands or {}).sizing_flags

    rep = risk.build_risk_report(
        book, profile.model_copy(update={"strategies": {"csp", "pmcc"}}), _LOOSE, [], {}
    )
    assert "no_pmcc_pair" in rep.sizing_flags
    assert any("No poor man's covered call was sized" in w for w in rep.sizing_warnings)
    assert "no_pmcc_pair" in flags(SizedPortfolio(positions=[], totals=_ZERO), {"pmcc"})
    # with LEAPS also requested plain LEAPS may fill the bucket; without PMCC there is nothing
    assert "no_pmcc_pair" not in flags(book, {"csp", "leaps", "pmcc"})
    assert "no_pmcc_pair" not in flags(book, {"csp"})
    port, cands = _msft_book()  # a sized pair: no note
    assert "no_pmcc_pair" not in flags(port, {"pmcc"}, cands)
