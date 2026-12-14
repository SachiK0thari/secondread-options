"""Google News RSS / Yahoo Finance RSS as the 'Wall Street awareness' baseline, or fixture."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote_plus

import httpx

from options_scout.core.models import NewsItem
from options_scout.social.adapters.base import Mode, SourceStatus

log = logging.getLogger(__name__)

GOOGLE_NEWS = "https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
RSS_ITEM_CAP = 100  # Google News RSS returns at most this many items per search
YAHOO_RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline?s={ticker}&region=US&lang=en-US"


class NewsAdapter:
    name = "news"

    def __init__(
        self,
        mode: Mode,
        fixture_path: Path | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float = 20.0,
    ) -> None:
        self.mode = mode
        self.fixture_path = fixture_path
        self._transport = transport  # tests inject httpx.MockTransport
        self._timeout = timeout_seconds
        self._status = SourceStatus(name=self.name, mode=mode)
        self._fixture: list[NewsItem] | None = None
        # W30: start of complete coverage for the last ``fetch`` (None after a failure). A feed
        # that returned its full item cap holds only the newest headlines.
        self.last_covered_since: datetime | None = None

    def status(self) -> SourceStatus:
        return self._status

    def preload(self, items: list[NewsItem]) -> None:
        """Use ``items`` as the fixture corpus (a caller that reads a fixture with extra keys,
        such as the bottleneck engine's labelled headlines, parses the file itself)."""
        self._fixture = list(items)

    def fetch(self, query: str, since: datetime, ticker: str | None = None) -> list[NewsItem]:
        self.last_covered_since = None
        try:
            if self.mode == "fixture":
                out = [
                    n for n in self._load_fixture() if n.query == query and n.published_at >= since
                ]
                self.last_covered_since = since
            else:
                out, self.last_covered_since = self._fetch_live(query, since, ticker)
        except Exception as exc:
            self._status.ok = False
            self._status.errors.append(f"{query}: {type(exc).__name__}: {exc}")
            return []
        self._status.items += len(out)
        return out

    def _load_fixture(self) -> list[NewsItem]:
        if self._fixture is None:
            if self.fixture_path is None or not self.fixture_path.exists():
                raise FileNotFoundError(f"news fixture missing: {self.fixture_path}")
            items = []
            with self.fixture_path.open(encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        raw = {**json.loads(line), "synthetic": True}  # W18
                        items.append(NewsItem.model_validate(raw))
            self._fixture = items
        return self._fixture

    def _fetch_live(
        self, query: str, since: datetime, ticker: str | None
    ) -> tuple[list[NewsItem], datetime]:
        import feedparser

        urls = [GOOGLE_NEWS.format(q=quote_plus(query))]
        if ticker:
            urls.append(YAHOO_RSS.format(ticker=ticker))
        out: list[NewsItem] = []
        covered = since
        for url in urls:
            feed = feedparser.parse(self._get(url))
            times = [t for t in (_entry_time(e) for e in feed.entries) if t is not None]
            if len(feed.entries) >= RSS_ITEM_CAP and times:
                covered = max(covered, min(times))
            for e in feed.entries:
                published = _entry_time(e)
                if published is None or published < since:
                    continue
                link = str(getattr(e, "link", "") or "")
                nid = hashlib.sha1((link or str(e.get("title", ""))).encode()).hexdigest()[:16]
                out.append(
                    NewsItem(
                        id=nid,
                        title=str(e.get("title", ""))[:300],
                        published_at=published,
                        source=str(
                            getattr(getattr(e, "source", None), "title", "")
                            or feed.feed.get("title", "rss")
                        ),
                        url=link or None,
                        query=query,
                    )
                )
        return out, covered

    def _get(self, url: str) -> str:
        """The feed body over ``httpx``. ``feedparser.parse(url)`` fetched with ``urllib``, which
        on a python.org macOS build has no root certificates: every request failed certificate
        verification and the feed came back empty with no error, so news read "ok, 0 items".
        ``httpx`` verifies against ``certifi``, and a failed fetch now raises, which ``fetch``
        records in the source status. The error names the host only, never the query."""
        try:
            with httpx.Client(
                timeout=self._timeout,
                transport=self._transport,
                follow_redirects=True,
                headers={"User-Agent": "options-scout-ai/0.1 (educational screener)"},
            ) as client:
                resp = client.get(url)
        except httpx.HTTPError as exc:
            raise RuntimeError(f"{type(exc).__name__} reaching {httpx.URL(url).host}") from None
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} from {httpx.URL(url).host}")
        return resp.text


def _entry_time(e: object) -> datetime | None:
    for attr in ("published_parsed", "updated_parsed"):
        t = getattr(e, attr, None)
        if t:
            try:
                y, mo, d, h, mi, sec = (int(x) for x in t[:6])
                return datetime(y, mo, d, h, mi, sec, tzinfo=UTC)
            except (TypeError, ValueError):
                continue
    return None
