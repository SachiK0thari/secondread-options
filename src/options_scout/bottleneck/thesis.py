"""Thesis monitor (PRD 4A.9): falsifier predicates over consecutive daily snapshots, decay, flags.

A falsifier is ``signal op value for N snapshots``. It trips when the predicate holds on the last
``N`` consecutive daily snapshots (the current run included). Consecutive means each snapshot is
the next calendar day or the next business day after the one before (Friday then Monday is a run;
1 June, 15 August and 9 November are three separate runs of one, W31); a gap resets the run. A
signal that is missing on any of those days cannot trip it (not evaluable is not the same as
holding). Text signals are read without the post sources (``<signal>_no_posts`` when the snapshot
carries it), so posts alone never trip a falsifier. When any falsifier of a layer trips, every
company score in the layer is multiplied by ``easing_decay`` and the ``bottleneck_easing`` flag is
set. The report says *thesis weakening*; it never says exit.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta

from options_scout.bottleneck.themes import Layer
from options_scout.config import BottleneckScoreConfig
from options_scout.core.models import FalsifierStatus

FLAG_SUPPORT = "bottleneck_support"
FLAG_EASING = "bottleneck_easing"
FLAG_WEAKENING = "thesis_weakening"
FLAG_PRICE_SERIES_MISSING = "price_series_missing"
FLAG_EDGAR_SAMPLE = "edgar_sample_capped"

History = Sequence[tuple[date, Mapping[str, float | None]]]  # oldest → newest, current last

# text signals the falsifiers and the easing flag read without posts, when the snapshot has them
NO_POSTS_VIEW: dict[str, str] = {
    "tightness_z": "tightness_z_no_posts",
    "supply_response_z": "supply_response_z_no_posts",
}


def falsifier_value(comps: Mapping[str, float | None], signal: str) -> float | None:
    """The value a falsifier on ``signal`` reads: the post-free view when present (W31)."""
    view = NO_POSTS_VIEW.get(signal)
    if view is not None and view in comps:
        return comps[view]
    return comps.get(signal)


def next_snapshot_day(prev: date, nxt: date) -> bool:
    """True when ``nxt`` follows ``prev`` with no missed day: the next calendar day, or the next
    business day (Friday or Saturday then Monday). Exchange holidays are not modelled, so a
    Monday holiday breaks a run; that errs toward not tripping."""
    if nxt - prev == timedelta(days=1):
        return True
    following = prev + timedelta(days=1)
    while following.weekday() >= 5:
        following += timedelta(days=1)
    return nxt == following


def evaluate_falsifiers(layer: Layer, history: History) -> list[FalsifierStatus]:
    """One status per falsifier of ``layer`` given the dated component history."""
    out: list[FalsifierStatus] = []
    for f in layer.falsifiers:
        observed = falsifier_value(history[-1][1], f.signal) if history else None
        run_start: date | None = None
        run_len = 0
        for day, comps in reversed(history):
            if run_start is not None and not next_snapshot_day(day, run_start):
                break  # a gap between snapshots resets the run
            value = falsifier_value(comps, f.signal)
            if value is None or not f.holds(float(value)):
                break
            run_len += 1
            run_start = day
        tripped = run_len >= f.snapshots
        out.append(
            FalsifierStatus(
                signal=f.signal,
                op=f.op,
                value=f.value,
                snapshots=f.snapshots,
                tripped=tripped,
                since=run_start if tripped else None,
                observed=float(observed) if observed is not None else None,
            )
        )
    return out


def easing_signalled(components: Mapping[str, float | None], cfg: BottleneckScoreConfig) -> bool:
    """4A.8: ``price_deceleration`` or ``supply_response_z`` (without posts) above its flag
    threshold."""
    decel = components.get("price_deceleration")
    srz = falsifier_value(components, "supply_response_z")  # posts alone never set it
    return (decel is not None and decel > cfg.flags.price_deceleration_max) or (
        srz is not None and srz > cfg.flags.supply_response_z_max
    )


def apply_thesis(
    score: float, falsifiers: Sequence[FalsifierStatus], cfg: BottleneckScoreConfig
) -> tuple[float, bool]:
    """Return ``(decayed score, weakening)``: the score × ``easing_decay`` when any falsifier
    tripped, unchanged otherwise."""
    weakening = any(f.tripped for f in falsifiers)
    return (round(score * cfg.easing_decay, 2) if weakening else score), weakening


def company_flags(
    score: float,
    components: Mapping[str, float | None],
    falsifiers: Sequence[FalsifierStatus],
    cfg: BottleneckScoreConfig,
) -> list[str]:
    flags: list[str] = []
    if score >= cfg.flags.support_min:
        flags.append(FLAG_SUPPORT)
    weakening = any(f.tripped for f in falsifiers)
    if weakening or easing_signalled(components, cfg):
        flags.append(FLAG_EASING)
    if weakening:
        flags.append(FLAG_WEAKENING)
    if components.get("price_trend") is None:
        flags.append(FLAG_PRICE_SERIES_MISSING)
    if (components.get("edgar_hits_total") or 0) > (components.get("edgar_documents_read") or 0):
        flags.append(FLAG_EDGAR_SAMPLE)
    return flags
