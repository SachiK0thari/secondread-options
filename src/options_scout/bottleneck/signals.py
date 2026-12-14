"""Bottleneck signals (PRD 4A.7): pure functions over labelled snippets and price series.

Nothing here calls an LLM or a network. Each function returns a number in a known range, or
``None`` when the input cannot support the signal (too few price points, no series). A missing
signal is reported as missing (``price_series_missing`` on the board) and scores as neutral: the
layer score keeps its weight and counts it as zero, so losing a series can never raise a score
(W31). The z-scores reuse the social engine's weekly-bucket helpers, with the Poisson floor on the
standard deviation, so the two Market Intelligence signals are measured the same way.

Tightness counts **changes in a filer's language**, not snippets (W31). Forty filers repeating one
risk-factor sentence every quarter used to read as a +4 surge each filing season. Now every
document (a filing, a headline, a post) gets one stance for the layer, ``+1`` tightening, ``-1``
easing or ``0``; a filing counts only by how its stance differs from the same filer's previous
filing in the corpus (a filer's first filing counts against neutral, which is why the EDGAR
lookback must cover the z-score window plus one filing cycle, ``FILER_CYCLE_DAYS``). Headlines and
posts are not on a filing calendar and count once per document.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

from options_scout.bottleneck.themes import Layer
from options_scout.config import BottleneckNormalization, BottleneckScoreConfig
from options_scout.core.models import ConstraintLabel, FilingSnippet, SeriesPoint
from options_scout.social.signals import weekly_buckets, z_score

MIN_SERIES_POINTS = 6  # fewer observations than this: price signals are None (missing)
MIN_WINDOW_POINTS = 3  # points needed inside one slope window
PRICE_TREND_FULL_SCALE = 0.10  # a 10% move over the window saturates price_trend at ±1
PRICED_IN_RETURN_SCALE = 0.30  # 30% 90-day outperformance vs SPY saturates that term
PRICED_IN_HIGH_SCALE = 0.20  # 20% below the 52-week high: that term is 0
FILING_SOURCES = frozenset({"edgar", "transcripts"})  # on a filing calendar: count changes
POST_SOURCES = frozenset({"reddit"})  # never trip a falsifier on their own (W31)
# a quarterly filer's previous filing is about 91 days back; the text lookback must reach it for
# every filing inside the z-score window, or a repeated sentence reads as a new one
FILER_CYCLE_DAYS = 100

Components = dict[str, float | None]


@dataclass
class LayerSeries:
    """Daily series for one layer, built from labelled snippets.

    ``tightening`` / ``easing`` are weighted snippet counts (the board's mention chart and the
    totals); ``net_change`` is what ``tightness_z`` reads: per document, the change in a filer's
    stance or a headline's or post's stance, weighted by source. ``*_no_posts`` series leave the
    post sources out, for the falsifiers."""

    tightening: dict[date, float] = field(default_factory=lambda: defaultdict(float))
    easing: dict[date, float] = field(default_factory=lambda: defaultdict(float))
    net_change: dict[date, float] = field(default_factory=lambda: defaultdict(float))
    net_change_no_posts: dict[date, float] = field(default_factory=lambda: defaultdict(float))
    tightening_by_source: dict[str, dict[date, float]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(float))
    )
    supply_response: dict[date, float] = field(default_factory=lambda: defaultdict(float))
    supply_response_no_posts: dict[date, float] = field(default_factory=lambda: defaultdict(float))
    coverage: dict[date, float] = field(default_factory=lambda: defaultdict(float))
    tightening_total: float = 0.0
    tightening_customer: float = 0.0
    n_snippets: int = 0
    filers: int = 0  # distinct filers among the filing documents

    @property
    def net(self) -> dict[date, float]:
        """Weighted tightening minus easing snippets per day (descriptive; not the z input)."""
        out: dict[date, float] = defaultdict(float)
        for d, v in self.tightening.items():
            out[d] += v
        for d, v in self.easing.items():
            out[d] -= v
        return out


def _stance(labels: Sequence[ConstraintLabel]) -> int:
    """One document's stance for the layer: the sign of tightening minus easing snippets."""
    n = sum(1 for lb in labels if lb.direction == "tightening") - sum(
        1 for lb in labels if lb.direction == "easing"
    )
    return (n > 0) - (n < 0)


def _document_key(snip: FilingSnippet) -> str:
    """Snippets windowed from one filing, headline or post share a URL; without one each
    snippet stands alone."""
    return f"{snip.source}|{snip.url or snip.id}"


def _filer_key(snip: FilingSnippet) -> str:
    return snip.filer_ticker or f"doc:{snip.url or snip.id}"


def aggregate_layer(
    items: Sequence[tuple[FilingSnippet, ConstraintLabel]],
    source_weights: Mapping[str, float] | None = None,
    reliability: Mapping[str, float] | None = None,
    evidence_only: frozenset[str] = frozenset(),
) -> LayerSeries:
    """Group one layer's labelled snippets into the daily series the signals read.

    ``source_weights`` (source name → multiplier, from ``bottleneck_sources.yaml``) blends sources
    in the tightening / easing counts and the stance changes; the per-source series stay
    unweighted for cross-source. ``reliability`` (``bottleneck_score.yaml``) weights each
    new-capacity item in the supply response: a filing above a headline above a post.

    ``evidence_only`` names sources whose items count in the mention totals and customer share
    but feed no dated series, so no z-score: a live feed ranked by recency (Google News RSS) has
    no baseline, and its last week always reads as a surge against the eight before.
    """
    ls = LayerSeries()
    sw = source_weights or {}
    rel = reliability or {}
    docs: dict[str, list[tuple[FilingSnippet, ConstraintLabel]]] = defaultdict(list)
    for snip, lbl in items:
        day = snip.date
        w = sw.get(snip.source, 1.0)
        ls.n_snippets += 1
        dated = snip.source not in evidence_only
        if dated:
            docs[_document_key(snip)].append((snip, lbl))
        if snip.source == "news" and dated:
            ls.coverage[day] += 1.0
        if lbl.direction == "tightening":
            ls.tightening[day] += w
            ls.tightening_total += w
            if lbl.side == "customer":
                ls.tightening_customer += w
        elif lbl.direction == "easing":
            ls.easing[day] += w
            if lbl.kind in ("capacity", "deal") and dated:
                r = rel.get(snip.source, 1.0)
                ls.supply_response[day] += r
                if snip.source not in POST_SOURCES:
                    ls.supply_response_no_posts[day] += r

    # one stance per document; filings count the change against the filer's previous filing
    filings: dict[str, list[tuple[date, str, str, int]]] = defaultdict(list)
    for key, group in docs.items():
        snip = min((s for s, _ in group), key=lambda s: s.date)
        stance = _stance([lb for _, lb in group])
        if snip.source in FILING_SOURCES:
            filings[f"{snip.source}|{_filer_key(snip)}"].append(
                (snip.date, key, snip.source, stance)
            )
        elif stance:
            _add_event(ls, snip.date, snip.source, float(stance), sw)
    ls.filers = len(filings)
    for history in filings.values():
        previous = 0
        for day, _key, source, stance in sorted(history):
            change = stance - previous
            previous = stance
            if change:
                _add_event(ls, day, source, float((change > 0) - (change < 0)), sw)
    return ls


def _add_event(
    ls: LayerSeries, day: date, source: str, direction: float, sw: Mapping[str, float]
) -> None:
    """One document moving toward tightening (+1) or easing (-1), weighted by its source."""
    w = sw.get(source, 1.0)
    ls.net_change[day] += direction * w
    if source not in POST_SOURCES:
        ls.net_change_no_posts[day] += direction * w
    if direction > 0:
        ls.tightening_by_source[source][day] += 1.0


# ----------------------------------------------------------------------- text-derived signals
def _z(daily: Mapping[date, float], end: date, norm: BottleneckNormalization, clip: float) -> float:
    recent, prior = weekly_buckets(daily, end, norm.baseline_weeks, norm.recent_days)
    return z_score(recent, prior, clip)


def tightness_z(ls: LayerSeries, end: date, norm: BottleneckNormalization) -> float:
    """z of the last ``recent_days`` stance changes (toward tightening minus toward easing)
    against the weekly baseline, with the Poisson floor on the standard deviation."""
    return _z(ls.net_change, end, norm, norm.tightness_z_clip)


def customer_confirmation(ls: LayerSeries) -> float:
    """Share of tightening mentions filed by a customer of the layer (0–1)."""
    if ls.tightening_total <= 0:
        return 0.0
    return min(1.0, ls.tightening_customer / ls.tightening_total)


def supply_response_z(ls: LayerSeries, end: date, norm: BottleneckNormalization) -> float:
    """z of recent reliability-weighted new-capacity / easing-deal items vs the weekly baseline
    (a penalty)."""
    return _z(ls.supply_response, end, norm, norm.supply_response_z_clip)


def coverage_z(ls: LayerSeries, end: date, norm: BottleneckNormalization) -> float:
    return _z(ls.coverage, end, norm, norm.tightness_z_clip)


def cross_source(
    ls: LayerSeries,
    end: date,
    norm: BottleneckNormalization,
    *,
    series_confirmations: int,
    sources_enabled: int,
) -> tuple[int, float, dict[str, float]]:
    """Sources whose own series of documents moving toward tightening has z above the threshold,
    plus series sources that confirm through their price trend (counted by the caller). Returns
    ``(confirmations, normalised, per_source_z)``."""
    per_source: dict[str, float] = {}
    confirmations = series_confirmations
    for name, series in ls.tightening_by_source.items():
        sz = _z(series, end, norm, norm.tightness_z_clip)
        per_source[f"{name}_z"] = sz
        if sz > norm.cross_source_z_threshold:
            confirmations += 1
    return confirmations, confirmations / max(sources_enabled, 1), per_source


# ---------------------------------------------------------------------- price-series signals
def _window(points: Sequence[SeriesPoint], start: date, end: date) -> list[SeriesPoint]:
    return [p for p in points if start < p.day <= end]


def _slope_pct(window: Sequence[SeriesPoint], days: int) -> float | None:
    """Least-squares slope of value on day, expressed as the fractional change over ``days``."""
    if len(window) < MIN_WINDOW_POINTS:
        return None
    xs = [(p.day - window[0].day).days for p in window]
    ys = [p.value for p in window]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    var = sum((x - mx) ** 2 for x in xs)
    if var <= 0 or my == 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / var
    return slope * days / abs(my)


def price_trend(
    points: Sequence[SeriesPoint], end: date, norm: BottleneckNormalization
) -> float | None:
    """Normalised slope over the last ``price_trend_days`` (−1..1; ±1 at a 10% move). ``None``
    when the series is too short to say anything."""
    pts = sorted(points, key=lambda p: p.day)
    if len(pts) < MIN_SERIES_POINTS:
        return None
    window = _window(pts, end - timedelta(days=norm.price_trend_days), end)
    if len(window) < MIN_WINDOW_POINTS:
        window = pts[-MIN_WINDOW_POINTS:]
    pct = _slope_pct(window, norm.price_trend_days)
    if pct is None:
        return None
    return max(-1.0, min(1.0, pct / PRICE_TREND_FULL_SCALE))


def observation_windows(
    points: Sequence[SeriesPoint], end: date, days: int
) -> tuple[list[SeriesPoint], list[SeriesPoint]]:
    """The last ``n`` observations up to ``end`` and the ``n`` before them, where ``n`` is the
    number of observations in the last ``days`` but never fewer than ``MIN_WINDOW_POINTS`` (W31).

    Windows in calendar days could not work on a monthly series: with a normal publication lag a
    90-day window holds at most two observations. Counting observations gives a monthly series
    windows of three months each and a daily series windows of about ``days`` each."""
    pts = [p for p in sorted(points, key=lambda p: p.day) if p.day <= end]
    n = max(MIN_WINDOW_POINTS, len(_window(pts, end - timedelta(days=days), end)))
    if len(pts) < 2 * n:
        return pts[-n:], []
    return pts[-n:], pts[-2 * n : -n]


def price_deceleration(
    points: Sequence[SeriesPoint], end: date, norm: BottleneckNormalization
) -> float | None:
    """Second difference of the series as a 0–1 penalty: positive when prices still rise but more
    slowly than in the previous window (the method's step 10 warning). Both windows are counted in
    observations (see ``observation_windows``); ``None`` when the series is too short."""
    pts = sorted(points, key=lambda p: p.day)
    if len(pts) < MIN_SERIES_POINTS:
        return None
    days = norm.price_trend_days
    recent, previous = observation_windows(pts, end, days)
    r, p = _slope_pct(recent, days), _slope_pct(previous, days)
    if r is None or p is None:
        return None
    if r > 0 and p > r:
        return max(0.0, min(1.0, (p - r) / p))
    return 0.0


def average_present(values: Sequence[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return sum(present) / len(present) if present else None


# -------------------------------------------------------------------------- priced in, catalyst
@dataclass(frozen=True)
class CompanyMarketFacts:
    """What the app already fetches for a ticker (step 11.4 passes it in; absent until then)."""

    rel_return_90d: float | None = None  # 90-day return minus SPY's, as a fraction
    dist_from_high: float | None = None  # (high_52w - spot) / high_52w, as a fraction
    iv_rank: float | None = None  # 0–100
    next_event: date | None = None  # next earnings date or configured data release


def priced_in(
    coverage_z_value: float | None, market: CompanyMarketFacts | None, clip: float
) -> float:
    """0–1 penalty blended from the terms available (PRD 4A.7 step 6): coverage z of the layer,
    90-day return vs SPY, distance to the 52-week high, IV rank. Terms without data are skipped;
    with nothing at all the penalty is 0."""
    terms: list[float] = []
    if coverage_z_value is not None:
        terms.append(max(0.0, min(1.0, coverage_z_value / max(clip, 1.0))))
    if market is not None:
        if market.rel_return_90d is not None:
            terms.append(max(0.0, min(1.0, market.rel_return_90d / PRICED_IN_RETURN_SCALE)))
        if market.dist_from_high is not None:
            terms.append(1.0 - max(0.0, min(1.0, market.dist_from_high / PRICED_IN_HIGH_SCALE)))
        if market.iv_rank is not None:
            terms.append(max(0.0, min(1.0, market.iv_rank / 100.0)))
    return round(sum(terms) / len(terms), 4) if terms else 0.0


def catalyst_days(as_of: date, next_event: date | None) -> int | None:
    if next_event is None:
        return None
    return max(0, (next_event - as_of).days)


# ------------------------------------------------------------------------- curated terms
def curated_layer_terms(layer: Layer, cfg: BottleneckScoreConfig) -> tuple[float, float]:
    """``supplier_scarcity`` and ``capacity_lead`` from the curated step-3 fields (0–1)."""
    scarcity = cfg.supplier_count[layer.supplier_count]
    lead = min(layer.capacity_lead_years / cfg.normalization.capacity_lead_years_cap, 1.0)
    return scarcity, lead


def layer_components(
    layer: Layer,
    ls: LayerSeries,
    series: Mapping[str, Sequence[SeriesPoint]],
    *,
    end: date,
    cfg: BottleneckScoreConfig,
    sources_enabled: int,
) -> Components:
    """Every signal of section 4A.7 for one layer. ``series`` maps ``"<source>:<id>"`` to points;
    search-interest series confirm cross-source but never enter ``price_trend``."""
    norm = cfg.normalization
    price_keys = [k for k in series if not k.startswith("google_trends:")]
    trends = [price_trend(series[k], end, norm) for k in price_keys]
    decels = [price_deceleration(series[k], end, norm) for k in price_keys]
    series_confirm = sum(1 for t in trends if t is not None and t > 0.5)
    for k in series:
        if k.startswith("google_trends:") and series[k]:
            daily = {p.day: p.value for p in series[k]}
            recent, prior = weekly_buckets(daily, end, norm.baseline_weeks, norm.recent_days)
            if (
                z_score(recent, prior, norm.tightness_z_clip, count_floor=False)
                > norm.cross_source_z_threshold
            ):
                series_confirm += 1
                break  # search interest counts once per layer
    confirmations, cross_norm, per_source = cross_source(
        ls, end, norm, series_confirmations=series_confirm, sources_enabled=sources_enabled
    )
    scarcity, lead = curated_layer_terms(layer, cfg)
    n_points = sum(len(series[k]) for k in price_keys)
    components: Components = {
        "tightness_z": tightness_z(ls, end, norm),
        # the same signals without the post sources: what the falsifiers read (W31)
        "tightness_z_no_posts": _z(ls.net_change_no_posts, end, norm, norm.tightness_z_clip),
        "customer_confirmation": customer_confirmation(ls),
        "price_trend": average_present(trends),
        "price_deceleration": average_present(decels),
        "supply_response_z": supply_response_z(ls, end, norm),
        "supply_response_z_no_posts": _z(
            ls.supply_response_no_posts, end, norm, norm.supply_response_z_clip
        ),
        "cross_source": float(confirmations),
        "cross_source_norm": cross_norm,
        "coverage_z": coverage_z(ls, end, norm),
        "supplier_scarcity": scarcity,
        "capacity_lead": lead,
        "snippets": float(ls.n_snippets),
        "filers": float(ls.filers),
        "tightening_mentions": ls.tightening_total,
        "easing_mentions": sum(ls.easing.values()),
        "price_series_points": float(n_points),
        **per_source,
    }
    return components


def finite(components: Mapping[str, float | None]) -> dict[str, float]:
    """Drop missing signals for models that carry ``dict[str, float]``."""
    return {k: float(v) for k, v in components.items() if v is not None and math.isfinite(v)}
