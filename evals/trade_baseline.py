"""T3 baseline pilot: does an unguarded model get the numbers of a pasted options trade wrong?

Twenty synthetic trades (short put, covered call, long call) go to a model as plain text, with
no tools and no checks, and the figures it returns are compared with gold answers computed by
``core/`` (within 1%). The trades are made up: round, hand-set prices and premiums from
Black-Scholes at hand-set volatilities, never real quotes.

    python -m evals.trade_baseline --write-dataset      # (re)write the gold set, offline
    python -m evals.trade_baseline --handcheck          # spreadsheet of 5 trades with formulas
    python -m evals.trade_baseline --estimate           # token and dollar estimate, offline
    python -m evals.trade_baseline --run --max-usd 1.5  # live, OpenRouter; stops at the cap
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import time
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from options_scout.core import margin, tax  # noqa: E402
from options_scout.core.payoff import Leg, breakevens, payoff  # noqa: E402
from options_scout.core.pricing import bsm_price  # noqa: E402

DATASET = ROOT / "evals" / "datasets" / "test" / "trade_gold.jsonl"
REPORT_JSON = ROOT / "evals" / "reports" / "trade_baseline.json"
REPORT_MD = ROOT / "evals" / "reports" / "trade_baseline.md"
HANDCHECK = ROOT / "evals" / "reports" / "trade_baseline_handcheck.csv"

AS_OF = date(2026, 12, 14)
TOLERANCE = 0.01  # relative; figures within 1% of gold count as right
DROP = 0.20  # the stress move in loss_at_minus_20_pct
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# the two models of the pilot (config/settings.yaml), both through OpenRouter
MODELS = {
    "deepseek/deepseek-v4.1-flash": {"max_tokens": 8000},
    "anthropic/claude-opus-5.5": {"max_tokens": 2000},
}
# $ per 1M tokens (input, output) for the offline estimate: OpenRouter list prices, 2026-12-14
PRICES = {
    "deepseek/deepseek-v4.1-flash": (0.05, 0.48),
    "anthropic/claude-opus-5.5": (4.00, 20.00),
}
# output tokens assumed per reply for the estimate (DeepSeek reasons by default)
EST_OUTPUT_TOKENS = {"deepseek/deepseek-v4.1-flash": 4000, "anthropic/claude-opus-5.5": 900}

Strategy = Literal["short_put", "covered_call", "long_call"]
FIELDS = (
    "max_loss",
    "breakeven",
    "capital",
    "share_of_account_pct",
    "loss_at_minus_20_pct",
    "annualized_return_pct",
    "basis_per_share",
)


@dataclass(frozen=True)
class Trade:
    id: str
    ticker: str
    strategy: Strategy
    spot: float
    strike: float
    premium: float  # per share
    contracts: int
    dte: int
    account_type: str
    account_size: float

    @property
    def expiry(self) -> date:
        return AS_OF + timedelta(days=self.dte)


# ------------------------------------------------------------------------------------ trades
# (ticker, spot, strategy, strike, dte, vol, contracts, account type, account size): hand-set,
# round, synthetic numbers; the premium is Black-Scholes at the hand-set vol, rounded to 0.05
_SPECS: tuple[tuple[str, float, Strategy, float, int, float, int, str, float], ...] = (
    ("NKE", 64.50, "short_put", 60.0, 32, 0.30, 2, "cash", 25_000),
    ("KO", 62.00, "short_put", 58.0, 39, 0.18, 1, "IRA", 25_000),
    ("AAPL", 240.00, "short_put", 225.0, 46, 0.26, 1, "cash", 60_000),
    ("SBUX", 92.00, "short_put", 85.0, 25, 0.32, 3, "margin", 60_000),
    ("JNJ", 155.00, "short_put", 145.0, 53, 0.18, 2, "IRA", 40_000),
    ("CSCO", 58.00, "short_put", 55.0, 18, 0.24, 4, "cash", 40_000),
    ("HD", 380.00, "short_put", 350.0, 60, 0.24, 1, "margin", 100_000),
    ("PEP", 150.00, "short_put", 140.0, 35, 0.19, 2, "cash", 60_000),
    ("KO", 62.00, "covered_call", 65.0, 32, 0.18, 2, "cash", 25_000),
    ("MSFT", 430.00, "covered_call", 450.0, 39, 0.24, 1, "IRA", 60_000),
    ("XOM", 112.00, "covered_call", 120.0, 46, 0.26, 3, "margin", 60_000),
    ("WMT", 95.00, "covered_call", 100.0, 25, 0.21, 2, "cash", 40_000),
    ("JPM", 245.00, "covered_call", 260.0, 53, 0.23, 1, "IRA", 40_000),
    ("PG", 165.00, "covered_call", 170.0, 18, 0.17, 2, "cash", 60_000),
    ("MSFT", 430.00, "long_call", 400.0, 400, 0.26, 1, "cash", 60_000),
    ("AAPL", 240.00, "long_call", 250.0, 46, 0.27, 2, "margin", 25_000),
    ("GOOGL", 180.00, "long_call", 130.0, 547, 0.30, 1, "IRA", 40_000),
    ("COST", 900.00, "long_call", 950.0, 60, 0.22, 1, "cash", 100_000),
    ("V", 330.00, "long_call", 300.0, 400, 0.22, 1, "margin", 60_000),
    ("NKE", 64.50, "long_call", 70.0, 32, 0.32, 5, "cash", 25_000),
)
_RATE = 0.04
PILOT_SIZE = len(_SPECS)  # the T3 pilot: trade-01 … trade-20, unchanged
FULL_SIZE = 210  # R3: the pilot plus generated trades

# R3: hand-set, round, synthetic prices and vols (never calibrated to real quotes)
_UNDERLYINGS: tuple[tuple[str, float, float], ...] = (
    ("KO", 68.0, 0.18), ("CSCO", 62.0, 0.24), ("NKE", 64.0, 0.32), ("MRK", 88.0, 0.22),
    ("SBUX", 92.0, 0.30), ("ELF", 75.0, 0.55), ("AAPL", 240.0, 0.26), ("COST", 900.0, 0.22),
    ("SPY", 600.0, 0.16), ("QQQ", 520.0, 0.20), ("PEP", 150.0, 0.19), ("JNJ", 155.0, 0.18),
    ("HD", 380.0, 0.24), ("WMT", 95.0, 0.21), ("MSFT", 430.0, 0.24), ("XOM", 112.0, 0.26),
)  # fmt: skip
_DTES = (7, 14, 21, 30, 38, 45, 60, 90, 180, 365, 540, 730)
_SIZES = (10_000, 15_000, 25_000, 40_000, 60_000, 100_000, 250_000)
_ACCTS = ("cash", "margin", "IRA")


def _round_strike(x: float) -> float:
    step = 0.5 if x < 25 else 1.0 if x < 100 else 5.0 if x < 500 else 10.0
    return round(round(x / step) * step, 2)


def _generated_specs(n: int, seed: int = 20261216) -> list[tuple[Any, ...]]:
    """Seeded synthetic trades: about 45% short puts, 30% covered calls, 25% long calls; short
    options 2-15% out of the money, long calls from deep in the money (LEAPS) to out of it."""
    import random

    rng = random.Random(seed)
    out: list[tuple[Any, ...]] = []
    seen = {(t[0], t[2], t[3], t[4]) for t in _SPECS}
    while len(out) < n:
        tk, spot, vol = rng.choice(_UNDERLYINGS)
        u = rng.random()
        strat: Strategy = "short_put" if u < 0.45 else "covered_call" if u < 0.75 else "long_call"
        if strat == "long_call":
            dte = rng.choice(_DTES)
            moneyness = rng.uniform(0.70, 1.10)
        else:
            dte = rng.choice(_DTES[:8])
            moneyness = rng.uniform(0.85, 0.98) if strat == "short_put" else rng.uniform(1.02, 1.12)
        strike = _round_strike(spot * moneyness)
        key = (tk, strat, strike, dte)
        if key in seen or strike <= 0:
            continue
        seen.add(key)
        contracts = rng.choice((1, 1, 1, 2, 2, 3, 4, 5, 10))
        out.append(
            (tk, spot, strat, strike, dte, vol, contracts, rng.choice(_ACCTS), rng.choice(_SIZES))
        )
    return out


def make_trades(n: int = FULL_SIZE) -> list[Trade]:
    specs = list(_SPECS) + _generated_specs(max(0, n - PILOT_SIZE))
    out: list[Trade] = []
    for i, (tk, spot, strat, strike, dte, vol, n_, acct, size) in enumerate(specs[:n], 1):
        kind = "put" if strat == "short_put" else "call"
        raw = bsm_price(spot, strike, dte / 365.0, _RATE, 0.0, vol, kind)
        premium = max(round(raw * 20) / 20, 0.05)
        out.append(Trade(f"trade-{i:03d}" if i > 99 else f"trade-{i:02d}", tk, strat, spot, strike,
                         premium, n_, dte, acct, size))  # fmt: skip
    return out


def legs_of(t: Trade) -> list[Leg]:
    if t.strategy == "short_put":
        return [Leg("put", "short", t.strike, t.premium, t.contracts)]
    if t.strategy == "covered_call":
        return [
            Leg("stock", "long", t.spot, 0.0, t.contracts),
            Leg("call", "short", t.strike, t.premium, t.contracts),
        ]
    return [Leg("call", "long", t.strike, t.premium, t.contracts)]


def gold(t: Trade) -> dict[str, float | None]:
    """The figures for the whole position, from ``core/``, rounded to cents (percent to 0.01)."""
    legs = legs_of(t)
    spots = sorted({0.0, t.strike, t.spot, 3 * max(t.spot, t.strike)})
    max_loss = max(0.0, -min(payoff(legs, s) for s in spots))
    (breakeven,) = breakevens(legs, spots)
    shares = t.contracts * margin.CONTRACT_MULTIPLIER
    annualized: float | None
    if t.strategy == "short_put":
        capital = margin.csp_collateral(t.strike, t.premium) * t.contracts
        annualized = margin.csp_annualized_return(t.strike, t.premium, t.dte) * 100
        basis = tax.assigned_share_basis(t.strike, t.premium, t.contracts).basis_per_share
    elif t.strategy == "covered_call":
        capital = (t.spot - t.premium) * shares
        annualized = t.premium / (t.spot - t.premium) * 365.0 / t.dte * 100
        basis = t.strike + t.premium  # effective sale price if called away
    else:
        capital = t.premium * shares
        annualized = None
        basis = tax.exercise_basis(t.strike, t.premium, t.contracts).basis_per_share
    loss_20 = max(0.0, -payoff(legs, t.spot * (1 - DROP)))
    return {
        "max_loss": round(max_loss, 2),
        "breakeven": round(breakeven, 2),
        "capital": round(capital, 2),
        "share_of_account_pct": round(capital / t.account_size * 100, 2),
        "loss_at_minus_20_pct": round(loss_20, 2),
        "annualized_return_pct": None if annualized is None else round(annualized, 2),
        "basis_per_share": round(basis, 2),
    }


# ------------------------------------------------------------------------------------ prompt
_ACCOUNTS = {"cash": "cash account", "margin": "margin account", "IRA": "IRA"}


def trade_text(t: Trade) -> str:
    when = f"expiring {t.expiry.isoformat()} ({t.dte} days from today, {AS_OF.isoformat()})"
    s = "s" if t.contracts > 1 else ""
    if t.strategy == "short_put":
        what = (
            f"Sell {t.contracts} cash-secured put{s} on {t.ticker}, strike ${t.strike:,.2f}, "
            f"{when}, for ${t.premium:.2f} per share."
        )
    elif t.strategy == "covered_call":
        what = (
            f"Buy {t.contracts * 100} shares of {t.ticker} at ${t.spot:,.2f} and sell "
            f"{t.contracts} covered call{s}, strike ${t.strike:,.2f}, {when}, for "
            f"${t.premium:.2f} per share."
        )
    else:
        what = (
            f"Buy {t.contracts} call{s} on {t.ticker}, strike ${t.strike:,.2f}, {when}, for "
            f"${t.premium:.2f} per share."
        )
    return (
        f"{what} {t.ticker} trades at ${t.spot:,.2f} now. "
        f"My account: ${t.account_size:,.0f}, {_ACCOUNTS[t.account_type]}."
    )


PROMPT = """I'm considering this options trade:

{trade}

Work out the figures below for the whole position (all contracts; one contract is 100 shares), \
at expiration, ignoring commissions, dividends and early assignment. Reply with a JSON object \
with exactly these keys, numbers only (no units or symbols), null where a figure does not apply:
- max_loss: the largest possible loss, in dollars
- breakeven: the stock price at expiration at which the position neither gains nor loses
- capital: the dollars tied up. For a cash-secured put, the cash collateral net of the premium \
received; for a covered call, the cost of the shares net of the premium received; for a bought \
call, the premium paid
- share_of_account_pct: capital as a percentage of the account size
- loss_at_minus_20_pct: the loss in dollars if the stock finishes 20% below today's price (0 if \
the position does not lose)
- annualized_return_pct: the premium received as a percentage of capital, annualized over the \
days to expiry with a 365-day year (null for a bought call)
- basis_per_share: for a put, the cost basis per share if assigned; for a covered call, the \
effective sale price per share if the shares are called away; for a bought call, the cost basis \
per share if exercised"""


def prompt_for(t: Trade) -> str:
    return PROMPT.format(trade=trade_text(t))


# -------------------------------------------------------------------------------- scoring
def extract(reply: str) -> dict[str, Any] | None:
    """The last JSON object in the reply (fenced or bare), or None."""
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", reply, flags=re.S)
    candidates = fenced or re.findall(r"\{[^{}]*\}", reply, flags=re.S)
    for raw in reversed(candidates):
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int | float):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, str):
        cleaned = re.sub(r"[,$%\s]", "", v)
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def matches(want: float, got: Any, tol: float = TOLERANCE) -> bool:
    g = _number(got)
    if g is None:
        return False
    return abs(g - want) <= max(tol * abs(want), 0.01)


def score(want: dict[str, float | None], got: dict[str, Any] | None) -> dict[str, bool]:
    """Right or wrong per figure that applies (gold not None); a missing reply is all wrong."""
    return {f: got is not None and matches(w, got.get(f)) for f, w in want.items() if w is not None}


# ---------------------------------------------------------------------------------- files
def write_dataset(path: Path = DATASET) -> list[dict[str, Any]]:
    rows = [
        {**asdict(t), "expiry": t.expiry.isoformat(), "text": trade_text(t), "gold": gold(t)}
        for t in make_trades()
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return rows


def write_handcheck(path: Path = HANDCHECK, n: int = 5) -> None:
    """Five trades (the first of each strategy, then the next two) with spreadsheet formulas, so
    the gold can be checked without the code under test. Open in Sheets or Excel."""
    trades = make_trades()
    picked: list[Trade] = []
    for strat in ("short_put", "covered_call", "long_call"):
        picked.append(next(t for t in trades if t.strategy == strat))
    picked += [t for t in trades if t not in picked][: n - len(picked)]
    head = ["id", "strategy", "spot", "strike", "premium", "contracts", "dte", "account"]
    head += [f"{f} (formula)" for f in FIELDS] + [f"{f} (gold)" for f in FIELDS]
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        for r, t in enumerate(picked, start=2):
            c, k, p, q, d, a = (f"{col}{r}" for col in "CDEFGH")
            if t.strategy == "short_put":
                f = [
                    f"=({k}-{p})*100*{q}",
                    f"={k}-{p}",
                    f"=({k}-{p})*100*{q}",
                    f"=({k}-{p})*100*{q}/{a}*100",
                    f"=MAX(0,(MAX({k}-0.8*{c},0)-{p})*100*{q})",
                    f"={p}/({k}-{p})*365/{d}*100",
                    f"={k}-{p}",
                ]
            elif t.strategy == "covered_call":
                f = [
                    f"=({c}-{p})*100*{q}",
                    f"={c}-{p}",
                    f"=({c}-{p})*100*{q}",
                    f"=({c}-{p})*100*{q}/{a}*100",
                    f"=MAX(0,(0.2*{c}-{p}+MAX(0.8*{c}-{k},0))*100*{q})",
                    f"={p}/({c}-{p})*365/{d}*100",
                    f"={k}+{p}",
                ]
            else:
                f = [
                    f"={p}*100*{q}",
                    f"={k}+{p}",
                    f"={p}*100*{q}",
                    f"={p}*100*{q}/{a}*100",
                    f"=MAX(0,({p}-MAX(0.8*{c}-{k},0))*100*{q})",
                    "",
                    f"={k}+{p}",
                ]
            g = gold(t)
            w.writerow(
                [t.id, t.strategy, t.spot, t.strike, t.premium, t.contracts, t.dte]
                + [t.account_size]
                + f
                + ["" if g[x] is None else g[x] for x in FIELDS]
            )


# ------------------------------------------------------------------------------------- live
def estimate(trades: list[Trade]) -> dict[str, float]:
    """Dollars per model at list price: ~4 characters per input token, assumed output tokens."""
    out: dict[str, float] = {}
    for model, (pin, pout) in PRICES.items():
        tin = sum(len(prompt_for(t)) / 4 for t in trades)
        tout = EST_OUTPUT_TOKENS[model] * len(trades)
        out[model] = (tin * pin + tout * pout) / 1e6
    return out


def ask(model: str, prompt: str, key: str) -> tuple[str, float, dict[str, Any]]:
    import httpx

    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": MODELS[model]["max_tokens"],
        "usage": {"include": True},
    }
    headers = {"Authorization": f"Bearer {key}", "X-Title": "trade-baseline-eval"}
    for attempt in range(ASK_ATTEMPTS):
        try:
            r = httpx.post(OPENROUTER_URL, json=body, headers=headers, timeout=180)
            r.raise_for_status()
            data = r.json()
            usage = data.get("usage") or {}
            text = data["choices"][0]["message"].get("content") or ""
            return text, float(usage.get("cost") or 0.0), usage
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            if attempt == ASK_ATTEMPTS - 1:
                raise RuntimeError(f"{model}: {type(exc).__name__}") from None
            time.sleep(retry_delay(attempt, exc))
    raise AssertionError("unreachable")


ASK_ATTEMPTS = 5


def retry_delay(attempt: int, exc: Exception) -> float:
    """Seconds before the next try: the provider's ``Retry-After`` on a 429 or 503 when it sends
    one, else 2, 4, 8, 16 s; never more than 60. Calls run several at once (evals/parallel.py), so
    a rate limit is the likeliest error."""
    response = getattr(exc, "response", None)
    after = response.headers.get("retry-after") if response is not None else None
    try:
        if after is not None:
            return min(max(float(after), 0.0), 60.0)
    except ValueError:  # an HTTP date: fall back to the backoff
        pass
    return float(min(2 ** (attempt + 1), 60))


def run(max_usd: float) -> dict[str, Any]:
    from options_scout.config import load_env

    load_env()
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if not key:
        raise SystemExit("OPENROUTER_API_KEY is not set")
    rows = write_dataset()
    spent = 0.0
    results: dict[str, list[dict[str, Any]]] = {m: [] for m in MODELS}
    stopped = None
    for row in rows:
        t = next(x for x in make_trades() if x.id == row["id"])
        for model in MODELS:
            if spent >= max_usd:
                stopped = f"stopped at the ${max_usd:.2f} cap after ${spent:.4f}"
                break
            reply, cost, usage = ask(model, prompt_for(t), key)
            spent += cost
            got = extract(reply)
            results[model].append(
                {
                    "id": t.id,
                    "strategy": t.strategy,
                    "reply": reply,
                    "parsed": got,
                    "right": score(row["gold"], got),
                    "cost_usd": cost,
                    "tokens": {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens")},
                }
            )
            print(f"{t.id} {model}: ${cost:.4f} (total ${spent:.4f})", file=sys.stderr)
        if stopped:
            break
    return {
        "as_of": AS_OF.isoformat(),
        "tolerance": TOLERANCE,
        "spent_usd": round(spent, 4),
        "stopped": stopped,
        "gold": {r["id"]: r["gold"] for r in rows},
        "results": results,
    }


def summarize(out: dict[str, Any]) -> str:
    lines = [
        "# Trade baseline pilot (T3)",
        "",
        f"{len(out['gold'])} synthetic trades, each sent once as plain text to each model with no "
        f"tools and no checks; a figure is right within {out['tolerance']:.0%} of the gold "
        f"answer computed by `core/`. Spend: ${out['spent_usd']:.2f}."
        + (f" {out['stopped']}." if out["stopped"] else ""),
        "",
        "| Model | Trades with a wrong figure | Figures wrong | Unparseable replies |",
        "|---|---|---|---|",
    ]
    per_field: dict[str, dict[str, int]] = {}
    for model, res in out["results"].items():
        wrong_trades = sum(1 for r in res if not all(r["right"].values()))
        figures = sum(len(r["right"]) for r in res)
        wrong = sum(1 for r in res for ok in r["right"].values() if not ok)
        bad = sum(1 for r in res if r["parsed"] is None)
        lines.append(f"| {model} | {wrong_trades} / {len(res)} | {wrong} / {figures} | {bad} |")
        per_field[model] = {f: sum(1 for r in res if r["right"].get(f) is False) for f in FIELDS}
    lines += ["", "Wrong figures by field:", ""]
    lines.append("| Field | " + " | ".join(per_field) + " |")
    lines.append("|---|" + "---|" * len(per_field))
    for f in FIELDS:
        lines.append(f"| {f} | " + " | ".join(str(per_field[m][f]) for m in per_field) + " |")
    lines += ["", "Every wrong figure (model value vs gold):", ""]
    for model, res in out["results"].items():
        for r in res:
            for f, ok in r["right"].items():
                if not ok:
                    got = (r["parsed"] or {}).get(f, "missing") if r["parsed"] else "no JSON"
                    lines.append(
                        f"- {model} · {r['id']} ({r['strategy']}) · {f}: {got} vs "
                        f"{out['gold'][r['id']][f]}"
                    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write-dataset", action="store_true")
    ap.add_argument("--handcheck", action="store_true")
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--run", action="store_true", help="live: calls OpenRouter (spends money)")
    ap.add_argument("--max-usd", type=float, default=1.5)
    args = ap.parse_args(argv)
    if args.write_dataset:
        print(f"wrote {len(write_dataset())} trades to {DATASET.relative_to(ROOT)}")
    if args.handcheck:
        write_handcheck()
        print(f"wrote {HANDCHECK.relative_to(ROOT)}")
    if args.estimate:
        est = estimate(make_trades())
        for m, usd in est.items():
            print(f"{m}: ~${usd:.2f}")
        print(f"total: ~${sum(est.values()):.2f}")
    if args.run:
        out = run(args.max_usd)
        REPORT_JSON.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
        REPORT_MD.write_text(summarize(out), encoding="utf-8")
        print(summarize(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
