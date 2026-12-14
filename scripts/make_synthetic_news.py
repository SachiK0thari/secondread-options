"""Write the synthetic per-ticker headlines the News Desk reads in fixture mode.

Usage: .venv/bin/python scripts/make_synthetic_news.py [--out DIR]

Writes ``<fixtures>/social/ticker_news.jsonl``: six headlines for each demo ticker
(:data:`options_scout.data.fixtures.DEMO_TICKERS`), dated every two days back from the day
before the simulated session in ``scripts/make_synthetic_market.py`` (Fri 2026-12-11), so all
of them fall inside the News Desk's 14-day lookback.

**Nothing here is real news.** Every headline was written by hand for the demo. The outlet
names are made up and say so, every URL is on ``example.com``, and no headline reports a
lawsuit, recall, probe or other legal event against a named company: the regulatory items are
industry-wide. Earnings items are previews of the synthetic report dates in the market
generator, so the two fixture sets agree. The headlines exist to exercise the News Desk's
categories (earnings, guidance, product, legal/regulatory, macro, other), its sentiment and its
recency weighting.

The same input gives a byte-identical file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from options_scout.data.fixtures import DEMO_TICKERS

# the day before the simulated session's close (scripts/make_synthetic_market.py SESSION)
NEWEST = datetime(2026, 12, 10, 16, 0, tzinfo=UTC)
STEP = timedelta(days=2)  # one headline every two days, newest first
HOURS = (16, 13, 10, 7, 15, 12)  # publication hour (UTC) of the 1st..6th headline
OUTLETS = ("Simulated Wire", "Simulated Markets Desk")

# (title, sentiment), newest first. Round sentiments; written for the demo, not real events.
HEADLINES: dict[str, list[tuple[str, float]]] = {
    "KO": [
        ("Analysts expect steady Coca-Cola earnings ahead of February report", 0.15),
        ("Coca-Cola reaffirms full-year outlook at investor conference", 0.2),
        ("Coca-Cola launches two new zero-sugar flavours in the US", 0.1),
        ("Beverage makers face new industry-wide labelling rules from regulator", -0.1),
        ("Consumer spending steady as inflation cools, data show", 0.05),
        ("Coca-Cola names new head of European bottling partnerships", 0.0),
    ],
    "CSCO": [
        ("Cisco earnings preview: networking orders seen stable before February report", 0.1),
        ("Cisco raises outlook for data-center switching demand", 0.3),
        ("Cisco unveils new security platform for hybrid offices", 0.15),
        ("Regulator proposes industry-wide rules for network equipment security", -0.05),
        ("Treasury yields rise after strong jobs report", -0.05),
        ("Cisco opens new engineering centre in Texas", 0.05),
    ],
    "NKE": [
        ("Nike earnings preview: analysts watch inventory ahead of March report", -0.1),
        ("Nike trims holiday-quarter outlook on softer wholesale orders", -0.3),
        ("Nike launches new running shoe line for spring", 0.1),
        ("Regulator proposes new import labelling rules for footwear makers", -0.1),
        ("Tariffs on footwear imports expected to rise next year", -0.15),
        ("Nike names new chief marketing officer", 0.05),
    ],
    "MRK": [
        (
            "Merck earnings preview: analysts expect steady vaccine sales before February report",
            0.1,
        ),
        ("Merck reaffirms full-year outlook after pipeline update", 0.15),
        ("Merck introduces new patient-support programme", 0.05),
        ("Regulator proposes industry-wide changes to drug price reporting", -0.15),
        ("Interest rates on hold as Fed signals patience", 0.0),
        ("Merck appoints new head of research partnerships", 0.05),
    ],
    "SBUX": [
        ("Starbucks earnings preview: same-store sales in focus before January report", -0.1),
        ("Starbucks expects turnaround to take longer, CEO says", -0.25),
        ("Starbucks introduces new winter menu", 0.1),
        ("Regulator proposes industry-wide menu labelling rules for restaurants", -0.05),
        ("Consumer spending on dining out slows, data show", -0.15),
        ("Starbucks to open new roastery in Chicago", 0.05),
    ],
    "ELF": [
        ("e.l.f. Beauty earnings preview: growth expected to cool before February report", -0.05),
        ("e.l.f. Beauty lifts outlook on strong holiday orders", 0.3),
        ("e.l.f. launches new skincare line", 0.15),
        ("Cosmetics makers face new industry-wide ingredient disclosure rules", -0.1),
        ("Tariffs on cosmetics imports expected to rise next year", -0.2),
        ("e.l.f. Beauty names new chief financial officer", 0.0),
    ],
    "AAPL": [
        ("Apple earnings preview: services growth in focus before January report", 0.15),
        ("Apple expects strong holiday-quarter demand for wearables", 0.2),
        ("Apple unveils new MacBook lineup", 0.1),
        ("Regulator opens industry-wide review of app store fees", -0.15),
        ("Fed holds interest rates steady as inflation cools", 0.0),
        ("Apple expands retail footprint with three new stores in India", 0.05),
    ],
    "COST": [
        ("Costco earnings preview: membership fees in focus before March report", 0.15),
        ("Costco reaffirms plan to open new warehouses next year", 0.1),
        ("Costco introduces new Kirkland Signature product line", 0.1),
        ("Regulator proposes industry-wide food labelling rules for retailers", -0.05),
        ("Retail sales rise as inflation cools, Commerce Department says", 0.1),
        ("Costco opens two new warehouses in Texas", 0.05),
    ],
    "SPY": [
        ("S&P 500 earnings season ends with most companies beating estimates", 0.2),
        ("Strategists lift year-end S&P 500 targets", 0.15),
        ("Fund managers launch new S&P 500 option income products", 0.05),
        ("SEC proposes new disclosure rules for index funds", -0.05),
        ("Treasury yields rise after strong jobs report", -0.1),
        ("Index provider announces quarterly rebalance dates", 0.0),
    ],
    "QQQ": [
        ("Nasdaq-100 earnings beat estimates as megacaps impress", 0.2),
        ("Analysts raise forecasts for tech spending next year", 0.1),
        ("Fund managers launch new Nasdaq-100 option income ETF", 0.05),
        ("Antitrust scrutiny of big tech intensifies in Washington", -0.15),
        ("Inflation report comes in cooler than expected", 0.1),
        ("Nasdaq announces annual Nasdaq-100 reconstitution date", 0.0),
    ],
}


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]


def rows() -> list[dict[str, object]]:
    if set(HEADLINES) != set(DEMO_TICKERS):
        raise SystemExit("HEADLINES must cover exactly DEMO_TICKERS")
    out: list[dict[str, object]] = []
    for ticker in DEMO_TICKERS:
        for i, (title, sentiment) in enumerate(HEADLINES[ticker]):
            day = NEWEST - i * STEP
            published = day.replace(hour=HOURS[i])
            out.append(
                {
                    "id": "tn-" + hashlib.sha1(f"{ticker}|{title}".encode()).hexdigest()[:10],
                    "title": title,
                    "published_at": published.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "source": OUTLETS[i % len(OUTLETS)],
                    "url": f"https://news.example.com/{ticker.lower()}/{_slug(title)}",
                    "query": ticker,
                    "sentiment": sentiment,
                }
            )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--out", type=Path, default=Path(__file__).resolve().parents[1] / "tests" / "fixtures"
    )
    args = ap.parse_args(argv)
    path = args.out / "social" / "ticker_news.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows())
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path} ({text.count(chr(10))} headlines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
