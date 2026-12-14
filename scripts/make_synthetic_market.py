"""Write the synthetic market: deterministic option chains for the ten demo tickers.

Usage: .venv/bin/python scripts/make_synthetic_market.py [--seed N] [--out DIR]

Writes ``<fixtures>/market/<TICKER>.json`` and ``indices.json`` in the shape the old recorder
wrote (:class:`TickerFixture`, :class:`IndexFixture`), every file marked
``recorded_with="synthetic"``. No network, no API key, no provider data.

**Nothing here describes the real market.** Prices, volatilities, dividend yields, earnings
dates, the VIX path and the T-bill rate are round, hand-picked numbers chosen so the demo shows
its rules at work: affordable quality names that screen, large names too big for small
accounts, and one high-volatility name the quality gate rejects. They were never calibrated to,
or copied from, any recorded chain or quote.

How the data is made:

* **Closes:** 90 daily closes from a seeded random walk, built backwards so the last close is
  the hand-set spot price.
* **Chains:** nine expiries from about 4 weeks to about 2 years. Each option is priced with
  :func:`options_scout.core.pricing.bsm_price` on a hand-set surface: a base vol per ticker, a
  term slope, and a put skew in standardised moneyness. Mids never sit below intrinsic (listed
  options are American). Bid and ask straddle the mid, wider away from the money; open interest
  and volume fall off with distance from the money.
* **Indices:** a seeded mean-reverting VIX path of 252 closes and a fixed T-bill rate.

The same seed gives byte-identical files (``tests/unit/test_synthetic_market.py`` checks it, and
checks the committed files are this script's output).
"""

from __future__ import annotations

import argparse
import math
import random
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from options_scout.core import pricing, volatility
from options_scout.core.models import (
    OptionChain,
    OptionKind,
    OptionQuote,
    SpotQuote,
    TickerSnapshot,
)
from options_scout.data.fixtures import FixtureStore, IndexFixture, TickerFixture
from options_scout.data.market import atm_implied_vol

SEED = 20261211
# The simulated session: Friday 11 Dec 2026 at the close (16:00 New York).
SESSION = datetime(2026, 12, 11, 21, 0, tzinfo=UTC)
RISK_FREE_PERCENT = 3.75  # the simulated 13-week T-bill yield
CLOSES = 90
VIX_CLOSES = 252
NEAR_DTE = (20, 60)  # the facade's near window in fixture mode (CSP 30-45, -10/+15)


@dataclass(frozen=True)
class Ticker:
    """Hand-set parameters. Round numbers on purpose; none comes from a real quote."""

    price: float
    sector: str
    base_iv: float  # at-the-money implied vol at about one month
    term_slope: float  # vol points added per year of expiry
    skew: float  # vol added per standard deviation below the money
    realised_ratio: float  # realised vol as a share of implied for the close path
    drift: float  # annual drift of the close path
    dividend_yield: float
    avg_volume: float  # shares a day
    open_interest: int  # at the money, front monthly
    spread_pct: float  # bid-ask width over the mid at the money
    earnings: date | None  # next report; None for ETFs


TICKERS: dict[str, Ticker] = {
    # affordable quality names: screen candidates for the $60k balanced persona
    "KO": Ticker(68.0, "Consumer Defensive", 0.18, 0.01, 0.020, 0.85, 0.06, 0.030, 12e6, 6000, 0.03, date(2027, 2, 10)),
    "CSCO": Ticker(62.0, "Technology", 0.22, 0.01, 0.020, 0.85, 0.08, 0.025, 18e6, 6000, 0.03, date(2027, 2, 17)),
    "NKE": Ticker(64.0, "Consumer Cyclical", 0.35, 0.00, 0.025, 0.80, 0.04, 0.020, 12e6, 8000, 0.03, date(2027, 3, 18)),
    "MRK": Ticker(88.0, "Healthcare", 0.24, 0.01, 0.020, 0.85, 0.05, 0.030, 10e6, 5000, 0.03, date(2027, 2, 2)),
    "SBUX": Ticker(92.0, "Consumer Cyclical", 0.28, 0.01, 0.025, 0.85, 0.06, 0.025, 9e6, 5000, 0.035, date(2027, 1, 12)),
    # the "hyped" contrast: high volatility, fails the quality gate
    "ELF": Ticker(75.0, "Consumer Defensive", 0.55, -0.05, 0.030, 0.95, 0.10, 0.0, 1.6e6, 1500, 0.08, date(2027, 2, 4)),
    # recognisable names that are too big for small accounts
    "AAPL": Ticker(240.0, "Technology", 0.26, 0.01, 0.025, 0.85, 0.10, 0.005, 50e6, 20000, 0.02, date(2027, 1, 14)),
    "COST": Ticker(900.0, "Consumer Defensive", 0.20, 0.01, 0.020, 0.85, 0.10, 0.005, 2.2e6, 2000, 0.035, date(2027, 3, 4)),
    # market overview and VIX regime
    "SPY": Ticker(600.0, "ETF", 0.15, 0.02, 0.035, 0.85, 0.08, 0.012, 60e6, 40000, 0.015, None),
    "QQQ": Ticker(520.0, "ETF", 0.19, 0.02, 0.035, 0.85, 0.10, 0.006, 40e6, 30000, 0.02, None),
}  # fmt: skip

# names whose next report falls inside the 30-45 day put window, so the earnings rule shows
EARNINGS_IN_PUT_WINDOW = ("SBUX", "AAPL")

_STRIKE_STEPS = (0.5, 1.0, 2.5, 5.0, 10.0, 25.0, 50.0)


def third_friday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(4 - first.weekday()) % 7 + 14)


def expiries() -> list[date]:
    """One weekly and eight monthlies, about 4 weeks to about 2 years out."""
    monthly = [(2027, 1), (2027, 2), (2027, 3), (2027, 6), (2027, 12), (2028, 1), (2028, 6)]
    out = [date(2027, 1, 8)] + [third_friday(y, m) for y, m in monthly]
    out.append(third_friday(2029, 1))
    return sorted(out)


def _cents(x: float) -> float:
    return math.floor(x * 100.0 + 0.5) / 100.0


def _strike_grid(spot: float, iv: float, T: float) -> list[float]:
    width = min(max(2.2 * iv * math.sqrt(T), 0.12), 0.55) * spot
    raw = 2.0 * width / 27.0
    step = min(_STRIKE_STEPS, key=lambda s: abs(math.log(s / raw)))
    centre = round(spot / step) * step
    n = max(math.ceil(width / step), 13)  # at least 27 strikes a side
    return [round(centre + i * step, 2) for i in range(-n, n + 1) if centre + i * step > 0]


def _surface_iv(t: Ticker, z: float, T: float) -> float:
    """Base vol, a term slope per year, and a skew that rises below the money."""
    z = min(max(z, -4.0), 4.0)
    base = t.base_iv + t.term_slope * (T - 1.0 / 12.0)
    return max(base - t.skew * z + 0.004 * z * z, 0.05)


def _quote(
    sym: str,
    t: Ticker,
    expiry: date,
    K: float,
    kind: OptionKind,
    T: float,
    r: float,
    oi_factor: float,
    rng: random.Random,
) -> OptionQuote:
    S = t.price
    z = math.log(K / S) / (t.base_iv * math.sqrt(T))  # standardised moneyness
    iv = _surface_iv(t, z, T)
    fair = max(pricing.bsm_price(S, K, T, r, t.dividend_yield, iv, kind), 0.0)
    fair = max(fair, pricing.intrinsic(S, K, kind) + 0.01)  # American: never below intrinsic
    half = max(0.5 * t.spread_pct * (1.0 + 0.35 * abs(z)) * fair, 0.01)
    bid = max(_cents(fair - half), 0.0)
    ask = max(_cents(fair + half), bid + 0.01)
    oi = int(t.open_interest * oi_factor * math.exp(-0.5 * (z / 1.5) ** 2) * rng.uniform(0.7, 1.3))
    volume = int(oi * rng.uniform(0.02, 0.15))
    cp = "C" if kind == "call" else "P"
    return OptionQuote(
        contract_symbol=f"{sym}{expiry:%y%m%d}{cp}{round(K * 1000):08d}",
        kind=kind,
        strike=K,
        expiry=expiry,
        bid=bid,
        ask=_cents(ask),
        last=_cents(fair),
        volume=volume,
        open_interest=oi,
        iv=round(iv, 4),
    )


def _oi_factor(expiry: date) -> float:
    dte = (expiry - SESSION.date()).days
    if expiry != third_friday(expiry.year, expiry.month):
        return 0.4  # weekly
    if dte <= 60:
        return 1.0
    if dte < 365:
        return 0.6
    return 0.3


def _closes(t: Ticker, rng: random.Random) -> list[float]:
    """A random walk built backwards from the spot, so the last close is the hand-set price."""
    sigma = t.base_iv * t.realised_ratio / math.sqrt(volatility.TRADING_DAYS)
    mu = t.drift / volatility.TRADING_DAYS - 0.5 * sigma * sigma
    logs = [math.log(t.price)]
    for _ in range(CLOSES - 1):
        logs.append(logs[-1] - (mu + sigma * rng.gauss(0.0, 1.0)))
    out = [_cents(math.exp(x)) for x in reversed(logs)]
    out[-1] = t.price
    return out


def make_ticker(symbol: str, seed: int) -> TickerFixture:
    t = TICKERS[symbol]
    rng = random.Random(f"{seed}:{symbol}")
    r = RISK_FREE_PERCENT / 100.0
    today = SESSION.date()
    closes = _closes(t, rng)
    chains: list[OptionChain] = []
    for expiry in expiries():
        T = pricing.years_to_expiry((expiry - today).days)
        strikes = _strike_grid(t.price, t.base_iv, T)
        oi_factor = _oi_factor(expiry)
        calls = [_quote(symbol, t, expiry, K, "call", T, r, oi_factor, rng) for K in strikes]
        puts = [_quote(symbol, t, expiry, K, "put", T, r, oi_factor, rng) for K in strikes]
        chains.append(
            OptionChain(ticker=symbol, expiry=expiry, as_of=SESSION, calls=calls, puts=puts)
        )
    hv30 = volatility.hist_vol(closes, 30)
    atm = atm_implied_vol(chains, t.price, today, NEAR_DTE, r=r, q=t.dividend_yield)
    rank = volatility.hv_proxy_iv_rank(atm, hv30) if atm is not None else None
    snap = TickerSnapshot(
        ticker=symbol,
        as_of=SESSION,
        spot=SpotQuote(
            ticker=symbol, price=t.price, avg_volume=t.avg_volume, as_of=SESSION, sector=t.sector
        ),
        chains=chains,
        earnings_date=t.earnings,
        hv30=round(hv30, 6),
        dividend_yield=t.dividend_yield,
        atm_iv=round(atm, 6) if atm is not None else None,
        iv_rank=round(rank, 6) if rank is not None else None,
        iv_rank_source="hv_proxy" if rank is not None else "none",
        iv_hv_ratio=round(atm / hv30, 6) if atm is not None and hv30 else None,
    )
    return TickerFixture(snapshot=snap, close_history=closes, recorded_with="synthetic")


def make_indices(seed: int) -> IndexFixture:
    """A mean-reverting VIX path around 17, ending mid-range, and a fixed T-bill rate."""
    rng = random.Random(f"{seed}:^VIX")
    vix = 17.0
    path: list[float] = []
    for _ in range(VIX_CLOSES):
        vix += 0.06 * (17.0 - vix) + 1.1 * rng.gauss(0.0, 1.0)
        vix = max(vix, 10.0)
        path.append(_cents(vix))
    return IndexFixture(
        as_of=SESSION,
        vix_history=path,
        vix_now=path[-1],
        irx_now=RISK_FREE_PERCENT,
        recorded_with="synthetic",
    )


def write_all(store: FixtureStore, seed: int = SEED) -> list[Path]:
    paths = [store.save(make_ticker(s, seed)) for s in sorted(TICKERS)]
    paths.append(store.save_indices(make_indices(seed)))
    return paths


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "tests" / "fixtures",
        help="fixtures directory; files go in its market/ folder",
    )
    args = parser.parse_args(argv)
    for path in write_all(FixtureStore(args.out), seed=args.seed):
        print("wrote", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
