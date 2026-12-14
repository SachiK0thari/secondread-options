"""W31: the bottleneck engine's seasonal spikes, dead signal and unguarded falsifiers.

One block per step of the remediation plan: filer-level change (1), observation windows (2),
neutral missing signals (3), strict falsifier runs (4), post filters and reliability (5), the
mode-aware snapshot store (6) and the stated EDGAR sample (7).
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx

from options_scout.bottleneck import signals as sig
from options_scout.bottleneck.adapters.edgar_fts import EdgarFullTextSearch
from options_scout.bottleneck.adapters.social_bridge import RedditIndustrySource
from options_scout.bottleneck.engine import BottleneckEngine, BottleneckStore
from options_scout.bottleneck.score import layer_score
from options_scout.bottleneck.sources import sec_cik_to_ticker
from options_scout.bottleneck.themes import Falsifier, Layer, ThemeCompany
from options_scout.bottleneck.thesis import (
    FLAG_EASING,
    FLAG_EDGAR_SAMPLE,
    FLAG_PRICE_SERIES_MISSING,
    company_flags,
    evaluate_falsifiers,
    next_snapshot_day,
)
from options_scout.config import AppConfig
from options_scout.core.models import ConstraintLabel, FilingSnippet, SeriesPoint, SocialPost
from options_scout.data.cache import MemoryCache
from options_scout.llm.client import LLMClient
from options_scout.social.signals import weekly_buckets, z_score

END = date(2026, 10, 27)


def _item(
    day: date,
    direction: str,
    *,
    filer: str | None = None,
    url: str | None = None,
    source: str = "edgar",
    kind: str = "price",
    n: int = 0,
) -> tuple[FilingSnippet, ConstraintLabel]:
    sid = f"{source}-{filer}-{day.isoformat()}-{direction}-{kind}-{n}"
    snip = FilingSnippet(
        id=sid,
        source=source,
        text="x",
        date=day,
        filer_ticker=filer,
        url=url,
    )
    lbl = ConstraintLabel(
        snippet_id=sid,
        layer_id="grid",
        side="supplier",
        direction=direction,
        kind=kind,
        confidence=0.9,
    )
    return snip, lbl


# ----------------------------------------------------------------- 1. filer-level change
def _quarterly_repeaters(start: date, end: date) -> list[tuple[FilingSnippet, ConstraintLabel]]:
    """Forty filers repeat one tightening sentence in every quarterly filing, all inside a
    three-week filing season 30-50 days after each quarter end (the audit's case)."""
    items = []
    q = date(start.year - 1, 1, 1)
    while q <= end:
        for f in range(40):
            day = q + timedelta(days=30 + f % 21)
            if start <= day <= end:
                url = f"https://sec.example/{f}/{day.isoformat()}"
                items.append(_item(day, "tightening", filer=f"F{f:02d}", url=url))
        q = date(q.year + (q.month + 3 > 12), (q.month + 3 - 1) % 12 + 1, 1)
    return items


def test_a_repeated_sentence_is_not_a_seasonal_surge(config: AppConfig) -> None:
    norm = config.bottleneck.normalization
    lookback = config.bottleneck_sources.edgar.lookback_days
    old_spikes = new_max = 0.0
    spikes_old = 0
    for k in range(264):
        end = END - timedelta(days=k)
        corpus = _quarterly_repeaters(end - timedelta(days=lookback), end)
        ls = sig.aggregate_layer(corpus)
        new = abs(sig.tightness_z(ls, end, norm))
        new_max = max(new_max, new)
        recent, prior = weekly_buckets(ls.net, end, norm.baseline_weeks, norm.recent_days)
        old = z_score(recent, prior, norm.tightness_z_clip, count_floor=False)
        old_spikes = max(old_spikes, old)
        spikes_old += old >= 3.0
    assert old_spikes >= 3.0 and spikes_old > 10  # the scenario reproduces the audit's spikes
    assert new_max < 1.0  # counting changes per filer, the filing calendar reads as nothing


def test_tightness_counts_distinct_filers_turning(config: AppConfig) -> None:
    norm = config.bottleneck.normalization
    early = END - timedelta(days=100)
    items = []
    for f in range(6):  # six filers neutral last quarter, tightening this week
        items.append(_item(early, "neutral", filer=f"T{f}", url=f"u{f}a"))
        for n in range(4):  # four tightening windows of the same filing: still one filer
            items.append(
                _item(END - timedelta(days=1), "tightening", filer=f"T{f}", url=f"u{f}b", n=n)
            )
    ls = sig.aggregate_layer(items)
    assert ls.filers == 6 and ls.net_change[END - timedelta(days=1)] == 6.0
    assert ls.tightening[END - timedelta(days=1)] == 24.0  # the mention chart still counts snippets
    assert sig.tightness_z(ls, END, norm) == 4.0  # 6 against a zero baseline, Poisson floor 1
    # a filer that eases after tightening moves the series the other way
    back = sig.aggregate_layer(
        [
            _item(early, "tightening", filer="E", url="e1"),
            _item(END, "easing", filer="E", url="e2"),
        ]
    )
    assert back.net_change == {early: 1.0, END: -1.0}


def test_lookback_covers_the_z_window_plus_a_filing_cycle(config: AppConfig) -> None:
    norm = config.bottleneck.normalization
    window = norm.recent_days + 7 * norm.baseline_weeks
    assert config.bottleneck_sources.edgar.lookback_days >= window + sig.FILER_CYCLE_DAYS


# ------------------------------------------------------------- 2. observation windows
def _monthly(end: date, lag_days: int, months: int, slope: float) -> list[SeriesPoint]:
    published = end - timedelta(days=lag_days)
    last = date(published.year, published.month, 1)
    out = []
    for i in range(months):
        m = last.month - (months - 1 - i)
        y = last.year + (m - 1) // 12
        day = date(y, (m - 1) % 12 + 1, 1)
        out.append(SeriesPoint(day=day, value=100 * (1 + slope * i)))
    return out


def test_deceleration_is_computable_on_lagged_monthly_data(config: AppConfig) -> None:
    norm = config.bottleneck.normalization
    computed = 0
    for k in range(184):
        end = END - timedelta(days=k)
        pts = _monthly(end, 45, 14, 0.01)
        computed += sig.price_deceleration(pts, end, norm) is not None
    assert computed == 184  # was None on 184 of 184 days


def test_deceleration_reads_a_slowdown_between_the_windows(config: AppConfig) -> None:
    norm = config.bottleneck.normalization
    values = [100, 104, 108, 112, 116, 120, 124, 126, 127, 128]  # fast, then slow
    pts = [
        SeriesPoint(day=date(2026, 1, 1) + timedelta(days=30 * i), value=v)
        for i, v in enumerate(values)
    ]
    end = pts[-1].day + timedelta(days=40)
    recent, previous = sig.observation_windows(pts, end, norm.price_trend_days)
    assert [p.value for p in recent] == [126, 127, 128]
    assert [p.value for p in previous] == [116, 120, 124]
    decel = sig.price_deceleration(pts, end, norm)
    assert decel is not None and decel > 0.5
    # a daily series keeps windows of about price_trend_days each
    daily = [
        SeriesPoint(day=END - timedelta(days=i), value=100 * 1.001 ** (300 - i)) for i in range(300)
    ]
    r, p = sig.observation_windows(daily, END, norm.price_trend_days)
    assert len(r) == len(p) == norm.price_trend_days
    decel = sig.price_deceleration(daily, END, norm)  # steady growth does not slow
    assert decel is not None and decel < 0.01


def test_fixture_series_respect_the_publication_lag(config: AppConfig) -> None:
    import json

    fx = Path(config.paths.fixtures_dir) / "bottleneck" / "fred_series.json"
    series = json.loads(fx.read_text())
    # published by the 2026-12-11 as-of date: October at the latest (a 45-day lag)
    assert all(max(p["day"] for p in pts) <= "2026-10-01" for pts in series.values())


# ----------------------------------------------------------- 3. neutral missing signals
def test_losing_the_price_series_never_raises_the_score(config: AppConfig) -> None:
    cfg = config.bottleneck
    layer = config.themes.get("electrification").get_layer("grid")  # type: ignore[union-attr]
    assert layer is not None
    ls = sig.aggregate_layer([_item(END, "tightening", filer="GEV", url="g")])
    flat = [SeriesPoint(day=END - timedelta(days=30 * i), value=100.0) for i in range(12)]
    with_flat = sig.layer_components(
        layer, ls, {"fred:X": flat}, end=END, cfg=cfg, sources_enabled=6
    )
    missing = sig.layer_components(layer, ls, {}, end=END, cfg=cfg, sources_enabled=6)
    assert with_flat["price_trend"] == 0.0 and missing["price_trend"] is None
    assert layer_score(missing, cfg) <= layer_score(with_flat, cfg)
    assert FLAG_PRICE_SERIES_MISSING in company_flags(0.0, missing, [], cfg)
    assert FLAG_PRICE_SERIES_MISSING not in company_flags(0.0, with_flat, [], cfg)


# ------------------------------------------------------------- 4. strict falsifier runs
def _layer(snapshots: int = 3) -> Layer:
    return Layer(
        id="grid",
        name="Grid",
        keywords=["transformer lead time"],
        supplier_count="few",
        capacity_lead_years=3,
        thesis="Transformers are scarce for years.",
        falsifiers=[
            Falsifier(signal="tightness_z", op="<", value=-1.0, snapshots=snapshots),
            Falsifier(signal="supply_response_z", op=">", value=1.5, snapshots=1),
        ],
        companies=[
            ThemeCompany(
                ticker="GEV",
                role="supplier",
                materiality="high",
                pricing_power="high",
                capacity="constrained",
            )
        ],
    )


def test_scattered_snapshots_are_not_a_run() -> None:
    hit = {"tightness_z": -2.0, "supply_response_z": 0.0}
    scattered = [(date(2026, 6, 1), hit), (date(2026, 8, 15), hit), (date(2026, 11, 9), hit)]
    status = evaluate_falsifiers(_layer(), scattered)[0]
    assert not status.tripped and status.since is None
    # Friday, Monday, Tuesday is a run of three business days
    run = [(date(2026, 11, 6), hit), (date(2026, 11, 9), hit), (date(2026, 11, 10), hit)]
    status = evaluate_falsifiers(_layer(), run)[0]
    assert status.tripped and status.since == date(2026, 11, 6)
    # a missed weekday resets the run
    gap = [(date(2026, 11, 4), hit), (date(2026, 11, 6), hit), (date(2026, 11, 9), hit)]
    assert not evaluate_falsifiers(_layer(), gap)[0].tripped
    assert evaluate_falsifiers(_layer(2), gap)[0].since == date(2026, 11, 6)


def test_next_snapshot_day() -> None:
    fri, sat, sun, mon = (date(2026, 11, d) for d in (6, 7, 8, 9))
    assert next_snapshot_day(fri, sat) and next_snapshot_day(sat, sun)
    assert (
        next_snapshot_day(fri, mon) and next_snapshot_day(sat, mon) and next_snapshot_day(sun, mon)
    )
    assert not next_snapshot_day(fri, date(2026, 11, 10))
    assert not next_snapshot_day(mon, date(2026, 11, 11))


# --------------------------------------------------- 5. post filters and source reliability
def test_posts_alone_never_trip_a_falsifier_or_the_easing_flag(config: AppConfig) -> None:
    cfg = config.bottleneck
    posts = [
        _item(END - timedelta(days=d), "easing", source="reddit", kind="capacity", url=f"p{d}")
        for d in (0, 1)
    ]
    rel = cfg.supply_response_reliability
    ls = sig.aggregate_layer(posts, reliability=rel)
    layer = _layer()
    comps = sig.layer_components(layer, ls, {}, end=END, cfg=cfg, sources_enabled=6)
    assert comps["supply_response_z_no_posts"] == 0.0
    assert comps["supply_response_z"] is not None and comps["supply_response_z"] <= 0.5 + 1e-9
    # even a post-driven z above the threshold cannot trip it, nor set bottleneck_easing
    loud = {**comps, "supply_response_z": 3.0}
    status = {f.signal: f for f in evaluate_falsifiers(layer, [(END, loud)])}
    assert not status["supply_response_z"].tripped
    assert FLAG_EASING not in company_flags(0.0, loud, [], cfg)
    # the same two items filed with the SEC do trip it
    filed = sig.aggregate_layer(
        [
            _item(END - timedelta(days=d), "easing", filer=f"S{d}", url=f"f{d}", kind="capacity")
            for d in (0, 1)
        ],
        reliability=rel,
    )
    comps = sig.layer_components(layer, filed, {}, end=END, cfg=cfg, sources_enabled=6)
    status = {f.signal: f for f in evaluate_falsifiers(layer, [(END, comps)])}
    assert status["supply_response_z"].tripped


def test_supply_response_is_weighted_filing_above_headline_above_post(config: AppConfig) -> None:
    rel = config.bottleneck.supply_response_reliability
    assert rel["edgar"] > rel["news"] > rel["reddit"] > 0
    ls = sig.aggregate_layer(
        [
            _item(END, "easing", source=src, kind="capacity", url=src, filer="A")
            for src in ("edgar", "news", "reddit")
        ],
        reliability=rel,
    )
    assert ls.supply_response[END] == rel["edgar"] + rel["news"] + rel["reddit"]
    assert ls.supply_response_no_posts[END] == rel["edgar"] + rel["news"]


class _Posts:
    mode = "fixture"

    def __init__(self, posts: list[SocialPost]) -> None:
        self._posts = posts

    def fetch(self, since: datetime) -> list[SocialPost]:
        return list(self._posts)

    def status(self) -> object:
        return None


def _post(i: int, age: int | None, karma: int | None, author: str, day: int = 0) -> SocialPost:
    return SocialPost(
        id=f"p{i}",
        source="reddit",
        subreddit="electricians",
        author_id=author,
        author_karma=karma,
        author_age_days=age,
        created_at=datetime(2026, 10, 27 - day, 12, i, tzinfo=UTC),
        title=f"Post {i}",
        body=f"distribution transformer lead time is {40 + 13 * i} weeks at supplier {i}",
    )


def test_reddit_bridge_applies_the_trend_engines_account_filters(config: AppConfig) -> None:
    posts = [
        _post(1, 1, 5000, "new1"),  # day-old account
        _post(2, 1, 5000, "new2"),
        _post(3, 400, 10, "lowkarma"),
        _post(4, 400, 5000, "regular"),
        _post(5, 400, 5000, "regular"),  # second post the same day by the same author
        _post(6, 400, 5000, "regular", day=1),
    ]
    bridge = RedditIndustrySource(_Posts(posts), config.social.filters)  # type: ignore[arg-type]
    kept = bridge.posts(datetime(2026, 10, 1, tzinfo=UTC))
    assert [p.id for p in kept] == ["p6", "p4"] or [p.id for p in kept] == ["p4", "p6"]
    report = bridge.filter_report
    assert report is not None and report.dropped_new_account == 2 and report.dropped_low_karma == 1
    assert report.kept == 2
    assert all(p.author_id != "new1" for p in kept)


# ------------------------------------------------------------- 6. mode-aware snapshots
def test_live_runs_never_read_fixture_history(config: AppConfig, tmp_path: Path) -> None:
    llm = LLMClient.from_config(config, mode="none")
    store = BottleneckStore(tmp_path / "snap.sqlite")
    day1 = BottleneckEngine(config, llm, mode="fixture", store=store).run()
    assert day1.mode == "fixture" and store.count(mode="fixture") == 1
    key = "electrification/battery"
    assert store.layer_history(key, mode="live") == []
    assert store.latest(10**6, mode="live") is None and store.latest(10**6, mode="fixture")
    # pretend the day-1 snapshot came from a live run: the fixture engine no longer reads it, so
    # battery's two-snapshot price_trend falsifier stays untripped on day 2
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE bottleneck_snapshots SET mode = 'live'")
    day2 = BottleneckEngine(config, llm, mode="fixture", store=store).run(
        end=day1.as_of + timedelta(days=1), persist=False
    )
    battery = next(r for r in day2.layer_rows if r.layer_id == "battery")
    trend = next(f for f in battery.falsifiers if f.signal == "price_trend")
    assert not trend.tripped


def test_pre_w31_store_is_migrated_and_quarantined(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE bottleneck_snapshots (as_of TEXT PRIMARY KEY, payload TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO bottleneck_snapshots VALUES (?, ?)",
            ("2026-10-27T00:00:00+00:00", '{"signals": [], "layer_components": {"a/b": {}}}'),
        )
    store = BottleneckStore(path)
    assert store.count() == 1 and store.count(mode="unknown") == 1
    assert store.latest(10**6, mode="fixture") is None and store.latest(10**6, mode="live") is None
    assert store.layer_history("a/b", mode="live") == []
    store.close()
    assert BottleneckStore(path).count(mode="unknown") == 1  # a second open is a no-op


def test_board_readers_apply_the_max_age_and_the_mode() -> None:
    import inspect

    from ui.tabs import trends

    from options_scout.api import main as api

    for src in (inspect.getsource(trends.load_board), inspect.getsource(api.bottlenecks)):
        assert "10**6" not in src and "snapshot_max_age_hours" in src and "mode=" in src


# ---------------------------------------------------------------- 7. stated EDGAR sample
def test_edgar_sample_is_stated_beside_the_score(config: AppConfig) -> None:
    ciks = sec_cik_to_ticker(config.paths.fixtures_dir)
    hon = next(c for c, t in ciks.items() if t == "HON")
    page = {
        "hits": {
            "total": {"value": 143, "relation": "eq"},
            "hits": [
                {
                    "_id": f"0000950170-26-01234{i}:hon-2026063{i}.htm",
                    "_source": {
                        "ciks": [f"{hon:010d}"],
                        "display_names": [f"HONEYWELL  (HON)  (CIK {hon:010d})"],
                        "file_date": "2026-08-01",
                        "form_type": "10-Q",
                    },
                }
                for i in range(config.bottleneck_sources.edgar.max_documents_per_query + 2)
            ],
        }
    }
    doc = "<p>" + "Transformer lead time remained a constraint on our customers. " * 3 + "</p>"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "efts.sec.gov":
            return httpx.Response(200, json=page)
        return httpx.Response(200, text=doc)

    cache = MemoryCache()
    edgar = EdgarFullTextSearch(
        "live",
        config.bottleneck_sources.edgar,
        cache=cache,
        transport=httpx.MockTransport(handler),
        sleep=lambda _s: None,
        cik_to_ticker=ciks,
    )
    since = datetime(2026, 4, 30, tzinfo=UTC)
    edgar.fetch(["transformer lead time"], since, theme_id="electrification", layer_id="grid")
    cap = config.bottleneck_sources.edgar.max_documents_per_query
    assert edgar.sample["electrification/grid"] == (cap, 143)
    # the cached search keeps the total
    again = EdgarFullTextSearch(
        "live",
        config.bottleneck_sources.edgar,
        cache=cache,
        transport=httpx.MockTransport(handler),
        sleep=lambda _s: None,
        cik_to_ticker=ciks,
    )
    again.fetch(["transformer lead time"], since, theme_id="electrification", layer_id="grid")
    assert again.sample["electrification/grid"] == (cap, 143)
    comps = {"edgar_documents_read": float(cap), "edgar_hits_total": 143.0, "price_trend": 0.1}
    assert FLAG_EDGAR_SAMPLE in company_flags(0.0, comps, [], config.bottleneck)
    from ui.tabs.trends import edgar_sample_text

    assert edgar_sample_text(comps) == f"{cap} of 143" and edgar_sample_text({}) == "n/a"
