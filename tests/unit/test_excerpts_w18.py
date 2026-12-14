"""W18: third-party text outside the narrative is sanitised, captioned and, from the bundled
corpus, labelled synthetic with a placeholder link."""

from __future__ import annotations

from datetime import UTC, date, datetime

from options_scout.bottleneck.engine import evidence_pack
from options_scout.config import get_config
from options_scout.core import news
from options_scout.core.compliance import check_no_pii, language_violations, sanitise_excerpt
from options_scout.core.excerpts import (
    POST_CAPTION,
    SYNTHETIC_LABEL,
    SYNTHETIC_URL,
    THIRD_PARTY_CAPTION,
    quoted,
)
from options_scout.core.models import (
    BottleneckEvidence,
    ConstraintLabel,
    EvidenceItem,
    FilingSnippet,
    Narrative,
    NewsBrief,
    NewsItem,
    Paragraph,
    SeriesPoint,
)
from options_scout.core.report import render_bottleneck_evidence, render_headline, render_news
from options_scout.social.adapters.alphavantage_news import AlphaVantageNewsAdapter
from options_scout.social.adapters.news import NewsAdapter

HOSTILE = (
    "@pump_king says ![chart](https://evil.example/x.png) **must buy** now, "
    "[proof](https://phish.example) <img src=x onerror=alert(1)> mail tips@pump.example "
    "| col | `code` ~~gone~~ r/wallstreetbets $5 to $50"
)


def _post(text: str, **kw: object) -> EvidenceItem:
    return EvidenceItem(
        post_id="p1",
        source="reddit",
        subreddit="stocks",
        score=10,
        date=date(2026, 10, 27),
        excerpt=text,
        **kw,  # type: ignore[arg-type]
    )


def test_hostile_post_renders_inert_captioned_and_without_the_handle() -> None:
    item = _post(HOSTILE)
    clean = item.excerpt
    # handles, e-mail, links, image and HTML gone; the PII check finds nothing
    assert "@" not in clean and "pump_king" not in clean and "wallstreetbets" not in clean
    assert "https://" not in clean and "evil" not in clean and "phish" not in clean
    assert "<" not in clean and ">" not in clean and "onerror" not in clean
    assert not any(ch in clean for ch in "*`~|[]")
    para = Paragraph(mode="screen_result", text=clean)
    assert check_no_pii(Narrative(paragraphs=[para])).passed
    # the text itself is still there to read, and still says what the post said
    assert "must buy" in clean and "(user) says" in clean
    # it would fail the language check as narrative text, which is why it is quoted, not stated
    assert language_violations(Narrative(paragraphs=[para]), get_config().compliance)
    md = quoted(clean)
    assert md.startswith("> ") and "\n" not in md and r"\$5 to \$50" in md
    # sanitising is idempotent, so a snapshot loaded again is unchanged
    assert sanitise_excerpt(clean) == clean
    assert EvidenceItem.model_validate(item.model_dump()).excerpt == clean


def test_sanitise_caps_length_and_strips_block_markers() -> None:
    out = sanitise_excerpt("# Heading\n\n> quoted\n- item " + "x" * 400)
    assert len(out) == 200 and out.endswith("…") and out.startswith("Heading quoted")
    assert BottleneckEvidence(
        kind="post", source="reddit", date=date(2026, 10, 1), excerpt="y" * 500
    ).excerpt.endswith("…")


def _snip(text: str) -> FilingSnippet:
    return FilingSnippet(
        id="s1",
        source="edgar",
        text=text,
        date=date(2026, 10, 1),
        url="https://www.sec.gov/Archives/edgar/data/1/x.htm",
        filer_ticker="VRT",
        form="10-K",
    )


def _label() -> ConstraintLabel:
    return ConstraintLabel(
        snippet_id="s1",
        layer_id="cooling",
        side="supplier",
        direction="tightening",
        kind="lead_time",
        confidence=0.9,
    )


SERIES = {"fred:PCU333415333415": [SeriesPoint(day=date(2026, 9, 1), value=101.5)]}


def test_fixture_evidence_is_labelled_synthetic_with_placeholder_links() -> None:
    pack = evidence_pack(
        [(_snip("Lead times @ceo stretched to 40 weeks."), _label())],
        SERIES,
        date(2026, 10, 27),
        synthetic=True,
    )
    assert {e.kind for e in pack} == {"filing", "price"}
    assert all(e.synthetic and e.url == SYNTHETIC_URL for e in pack)
    assert "@ceo" not in pack[0].excerpt
    filing = "\n".join(render_bottleneck_evidence(pack[0]))
    assert filing.startswith(f"- {SYNTHETIC_LABEL}: filing VRT")
    assert THIRD_PARTY_CAPTION in filing and "\n  > Lead times (user) stretched" in filing
    assert "sec.gov" not in filing
    price = render_bottleneck_evidence(pack[1])
    assert len(price) == 1 and THIRD_PARTY_CAPTION not in price[0]


def test_live_evidence_keeps_its_links_and_no_label() -> None:
    pack = evidence_pack([(_snip("Lead times stretched."), _label())], SERIES, date(2026, 10, 27))
    assert not any(e.synthetic for e in pack)
    assert pack[0].url and pack[0].url.startswith("https://www.sec.gov/")
    assert pack[1].url == "https://fred.stlouisfed.org/series/PCU333415333415"
    assert SYNTHETIC_LABEL not in "\n".join(render_bottleneck_evidence(pack[0]))


def test_post_evidence_uses_the_post_caption() -> None:
    e = BottleneckEvidence(kind="post", source="reddit", date=date(2026, 10, 1), excerpt="hi")
    assert POST_CAPTION in render_bottleneck_evidence(e)[0]


def test_headline_is_sanitised_and_escaped() -> None:
    out = render_headline("**BUY** [now](https://x.example) @trader $TSLA")
    assert out == "“BUY now (user) \\$TSLA”"


def _headline(i: int, url: str, *, synthetic: bool) -> NewsItem:
    return NewsItem(
        id=f"n{i}",
        title=f"Headline number {i} about Costco",
        published_at=datetime(2026, 10, 27 - i, tzinfo=UTC),
        source="Wire",
        url=url,
        query="COST",
        synthetic=synthetic,
    )


def test_synthetic_headlines_keep_distinct_urls_for_dedupe_but_never_show_them() -> None:
    items = [
        _headline(1, "https://www.bloomberg.com/news/a", synthetic=True),
        _headline(2, "https://www.reuters.com/news/b", synthetic=True),
    ]
    assert len(news.dedupe(items)) == 2  # the dedupe still sees the two real-looking URLs
    for item in items:
        assert item.public_url == SYNTHETIC_URL
        dumped = item.model_dump(mode="json")
        assert dumped["url"] == SYNTHETIC_URL and dumped["synthetic"] is True
        assert "bloomberg" not in item.model_dump_json() and "reuters" not in item.model_dump_json()


def test_live_headline_keeps_its_link() -> None:
    item = _headline(1, "https://www.reuters.com/news/b", synthetic=False)
    assert item.public_url == item.url and item.model_dump(mode="json")["url"] == item.url


def test_fixture_news_loaders_mark_every_headline_synthetic() -> None:
    cfg = get_config()
    fx = cfg.paths.fixtures_dir / "social"
    av_cfg = cfg.news.sources.alphavantage
    rss = NewsAdapter("fixture", fx / cfg.sources.news.fixture_file)._load_fixture()
    av = AlphaVantageNewsAdapter("fixture", av_cfg, fx / av_cfg.fixture_file)._load_fixture()
    assert rss and av and all(n.synthetic for n in [*rss, *av])


def test_report_news_line_labels_a_synthetic_headline() -> None:
    item = _headline(1, "https://www.bloomberg.com/news/a", synthetic=True)
    brief = NewsBrief(
        ticker="COST",
        items=news.classify_items(
            [item], "COST", datetime(2026, 10, 27, tzinfo=UTC), get_config().news
        ),
        as_of=datetime(2026, 10, 27, tzinfo=UTC),
    )
    line = render_news([brief], [])
    assert f"{SYNTHETIC_LABEL}: “Headline number 1" in line and "bloomberg" not in line
