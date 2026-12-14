"""Live search fixes found on the first live bottleneck run (2026-11-15).

* Google News RSS returned nothing and reported "ok": ``feedparser.parse(url)`` fetched over
  ``urllib``, which failed certificate verification on a python.org macOS build. The feed is now
  fetched with ``httpx`` and a failed fetch is an error.
* EDGAR full-text search matches exact phrases, and several layer keywords matched no filing.
  ``filing_keywords`` adds filing-worded phrases to the live EDGAR search only.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from options_scout.bottleneck.pipeline import _fetch_text
from options_scout.config import AppConfig
from options_scout.social.adapters.news import NewsAdapter

SINCE = datetime(2026, 11, 1, tzinfo=UTC)
RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Google News</title>
<item><title>Transformer lead times remain long - Grid Weekly</title>
<link>https://example.com/a</link><pubDate>Mon, 09 Nov 2026 12:00:00 GMT</pubDate>
<source url="https://example.com">Grid Weekly</source></item>
<item><title>Old story</title><link>https://example.com/b</link>
<pubDate>Mon, 05 Oct 2026 12:00:00 GMT</pubDate></item>
</channel></rss>"""


def test_news_rss_is_fetched_over_httpx_and_parsed() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, text=RSS)

    adapter = NewsAdapter("live", transport=httpx.MockTransport(handler))
    items = adapter.fetch("transformer lead time", SINCE)
    assert [i.title for i in items] == ["Transformer lead times remain long - Grid Weekly"]
    assert items[0].source == "Grid Weekly" and items[0].query == "transformer lead time"
    assert adapter.status().ok and seen and "q=transformer+lead+time" in seen[0]


def test_a_failed_news_fetch_is_an_error_not_an_empty_ok() -> None:
    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("certificate verify failed")

    adapter = NewsAdapter("live", transport=httpx.MockTransport(refused))
    assert adapter.fetch("secret phrase", SINCE) == []
    status = adapter.status()
    assert not status.ok and "news.google.com" in status.errors[0]
    assert "secret+phrase" not in status.errors[0]  # the host, never the URL with the query
    blocked = NewsAdapter("live", transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    assert blocked.fetch("x", SINCE) == [] and "HTTP 503" in blocked.status().errors[0]


class _Source:
    def __init__(self, name: str, mode: str) -> None:
        self.name, self.mode = name, mode
        self.keywords: list[str] = []

    def fetch(self, keywords: list[str], *_a: Any, **_k: Any) -> list[Any]:
        self.keywords = list(keywords)
        return []


def test_filing_keywords_reach_the_live_edgar_search_only(config: AppConfig) -> None:
    layer = config.themes.get("electrification").get_layer("grid")  # type: ignore[union-attr]
    assert layer is not None and "distribution transformers" in layer.filing_keywords
    until = datetime(2026, 11, 15, tzinfo=UTC)
    for name, mode, extra in (
        ("edgar", "live", True),
        ("edgar", "fixture", False),
        ("news", "live", False),
    ):
        src = _Source(name, mode)
        _fetch_text(src, layer, SINCE, until, "electrification")  # type: ignore[arg-type]
        assert src.keywords[: len(layer.keywords)] == layer.keywords
        assert ("distribution transformers" in src.keywords) is extra


def test_every_layer_has_filing_phrases_where_its_keywords_found_nothing(
    config: AppConfig,
) -> None:
    # the layers whose keywords matched no or almost no filing on the 2026-11-15 live run
    for layer_id in ("grid", "industrial", "memory", "power", "materials", "battery"):
        layer = next(lr for _, lr in config.themes.layers() if lr.id == layer_id)
        assert layer.filing_keywords, layer_id
        assert not set(layer.filing_keywords) & set(layer.keywords), layer_id


# ------------------------------------------------ recency-ranked live feeds feed no z-score
def test_evidence_only_sources_feed_no_dated_series() -> None:
    from datetime import date

    from options_scout.bottleneck import signals as sig
    from options_scout.core.models import ConstraintLabel, FilingSnippet

    def item(source: str, direction: str, kind: str, n: int) -> tuple[FilingSnippet, Any]:
        sid = f"{source}-{n}"
        day = date(2026, 11, 14)
        snip = FilingSnippet(id=sid, source=source, text="x", date=day, url=sid)  # type: ignore[arg-type]
        lbl = ConstraintLabel(
            snippet_id=sid,
            layer_id="grid",
            side="supplier",
            direction=direction,
            kind=kind,  # type: ignore[arg-type]
            confidence=0.9,
        )
        return snip, lbl

    items = [item("news", "tightening", "price", i) for i in range(5)]
    items += [item("news", "easing", "capacity", 9), item("edgar", "tightening", "price", 10)]
    full = sig.aggregate_layer(items)
    live = sig.aggregate_layer(items, evidence_only=frozenset({"news"}))
    assert sum(full.coverage.values()) == 6 and sum(full.supply_response.values()) == 1
    assert sum(live.coverage.values()) == 0 and sum(live.supply_response.values()) == 0
    assert set(full.tightening_by_source) == {"news", "edgar"}
    assert set(live.tightening_by_source) == {"edgar"} and sum(live.net_change.values()) == 1
    # the headlines still count as evidence: mention totals and the customer share
    assert live.tightening_total == full.tightening_total == 6 and live.n_snippets == 7


def test_live_engine_reads_no_news_baseline(config: AppConfig, tmp_path: Any) -> None:
    from options_scout.bottleneck.engine import BottleneckEngine
    from options_scout.bottleneck.sources import build_bottleneck_sources
    from options_scout.llm.client import LLMClient

    assert config.bottleneck.live_recency_ranked_sources == ["news"]
    llm = LLMClient.from_config(config, mode="none")
    offline = build_bottleneck_sources(config, "fixture")  # no network: fixture data, live rules
    end = datetime(2026, 10, 27, 23, 59, tzinfo=UTC)
    live = BottleneckEngine(config, llm, mode="live", sources=offline).run(end=end, persist=False)
    fixture = BottleneckEngine(config, llm, mode="fixture").run(end=end, persist=False)
    assert live.mode == "live" and fixture.mode == "fixture"
    for row in live.layer_rows:
        assert "coverage_z" not in row.components and "news_z" not in row.components
    assert all(r.components["priced_in"] == 0.0 for r in live.company_rows)  # no market facts
    assert any("news_z" in r.components for r in fixture.layer_rows)
    assert any(r.components["priced_in"] > 0 for r in fixture.company_rows)


def test_pytrends_client_builds_with_urllib3_2() -> None:
    import pytest

    pytest.importorskip("pytrends")
    from options_scout.social.adapters.google_trends import _pytrends_factory

    client = _pytrends_factory()  # raised TypeError (method_whitelist) when retries were set
    assert client is not None
