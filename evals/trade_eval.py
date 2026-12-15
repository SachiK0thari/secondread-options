"""R3 trade-check eval: the baseline at scale, the checker on real model errors, parse accuracy.

Three measurements, each with its failures written out in full:

1. **Baseline.** ``evals/trade_baseline.py`` sends each synthetic trade (210: the 20 of the T3
   pilot plus 190 seeded ones) as plain text to two models with no tools and no checks; a figure
   is right within 1% of the gold computed by ``core/``. Replies already paid for (the pilot) are
   reused, never requested again.
2. **The checker.** Every figure a model returned is written as one sentence ("Maximum loss:
   $5,880.") and checked by the app's own number grounding (``core.grounding.ground_narrative``
   with the app's label config) against that trade's computed payload
   (``core.trade_check.trade_payload``). *Catch rate*: wrong figures it flags. *False rejects*:
   right figures it flags. Real model errors are few, so the same checker also runs on typical
   mistakes injected into the gold figures (sign flipped, per-share for the position, a missing
   contract multiplier, a 360-day year, the gross strike for the net collateral...). Those are
   labelled as injected, never mixed with the real ones.
3. **Parse accuracy.** ``rule_parse_trade`` (offline) and, live, the ``parse_trade`` prompt, on
   the 80 held-out messages of ``evals/datasets/test/trade_parse_blind.jsonl`` (written by an
   isolated subagent that never saw the parser or the prompt), per field and per message. Both
   parsers are scored as the app uses them: through ``core.trade_check.settle``, which derives
   the strategy from the stated facts. The dev set ``evals/datasets/dev/trade_parse_dev.jsonl``
   was written with the unsupported-trade rule (in-sample); it also scores whether a bought put
   or an uncovered call is turned away and a supported trade is not.

    python -m evals.trade_eval                      # offline: dataset, checker, rule parser
    python -m evals.trade_eval --estimate           # dollars for the live parts, offline
    python -m evals.trade_eval --run --max-usd 2.0  # live: new baseline replies + LLM parser
    python -m evals.trade_eval --run --workers 8    # the same, eight calls in flight at once
    python -m evals.trade_eval --run --parse-only --parse-sets dev   # live: LLM parser, dev only

Live calls go out ``--workers`` at a time (``evals/parallel.py``); replies are saved in set order,
so the files are the same whatever the worker count.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from evals import parallel  # noqa: E402
from evals import trade_baseline as tb  # noqa: E402
from options_scout.config import AppConfig, get_config  # noqa: E402
from options_scout.core.grounding import ground_narrative  # noqa: E402
from options_scout.core.models import Narrative, Paragraph, TradeParse, TradeSpec  # noqa: E402
from options_scout.core.trade_check import (  # noqa: E402
    check_trade,
    settle,
    trade_payload,
    unsupported_trade,
)
from options_scout.llm.rules import rule_parse_trade  # noqa: E402

PARSE_SET = ROOT / "evals" / "datasets" / "test" / "trade_parse_blind.jsonl"
DEV_PARSE_SET = ROOT / "evals" / "datasets" / "dev" / "trade_parse_dev.jsonl"
PARSE_SETS = {"test": ("llm_parse", PARSE_SET), "dev": ("llm_parse_dev", DEV_PARSE_SET)}
REPORT_JSON = ROOT / "evals" / "reports" / "trade_eval.json"
REPORT_MD = ROOT / "evals" / "reports" / "trade_eval.md"
FAILURES_MD = ROOT / "evals" / "reports" / "trade_eval_failures.md"
CHART_SVG = ROOT / "evals" / "reports" / "trade_eval.svg"
PARSE_TODAY = date(2026, 12, 11)
PARSE_FIELDS = (
    "ticker", "strategy", "strike", "premium", "contracts", "expiry", "dte", "spot",
    "stock_cost", "account_size", "account_type", "risk_profile",
)  # fmt: skip
# DeepSeek V4.1 Flash list price ($/1M in, out) and tokens per parse, for --estimate
PARSE_PRICE = (0.30, 1.20)
PARSE_TOKENS = (900, 150)
PARSE_RESERVE_USD = 0.10  # kept back from --max-usd for the LLM parser


# ------------------------------------------------------------------------------- checker
def spec_of(t: tb.Trade) -> TradeSpec:
    return TradeSpec(
        ticker=t.ticker,
        strategy=t.strategy,
        strike=t.strike,
        premium=t.premium,
        contracts=t.contracts,
        dte=t.dte,
        spot=t.spot,
        account_size=t.account_size,
        account_type="ira" if t.account_type == "IRA" else t.account_type,
    )


def payload_of(t: tb.Trade, cfg: AppConfig) -> dict[str, Any]:
    check = check_trade(
        spec_of(t),
        as_of=tb.AS_OF,
        cfg=cfg.trade_check,
        constraints=cfg.risk.constraints,
        realistic_drop=cfg.risk.realistic_loss_drop,
        rate=tb._RATE,
    )
    return trade_payload(check, cfg.settings.disclaimer)


def _money(v: float) -> str:
    return ("-" if v < 0 else "") + f"${abs(v):,.2f}"


def claim(field: str, strategy: str, value: Any) -> str | None:
    """The sentence a reply would state the figure in; None when there is no figure."""
    v = tb._number(value)
    if v is None:
        return None
    capital = {
        "short_put": "Collateral",
        # not "net of the premium": the premium label would own the figure (a phrasing artefact)
        "covered_call": "Net cost of the shares",
        "long_call": "Premium paid",
    }[strategy]
    basis = {
        "short_put": "Cost basis per share if assigned",
        "covered_call": "Effective sale price per share if called away",
        "long_call": "Cost basis per share if exercised",
    }[strategy]
    return {
        "max_loss": f"Maximum loss: {_money(v)}.",
        "breakeven": f"Breakeven: {_money(v)}.",
        "capital": f"{capital}: {_money(v)}.",
        "share_of_account_pct": f"Share of the account: {v:g}%.",
        "loss_at_minus_20_pct": f"Loss if the stock falls 20% by expiry: {_money(v)}.",
        "annualized_return_pct": f"Annualised return: {v:g}%.",
        "basis_per_share": f"{basis}: {_money(v)}.",
    }[field]


def check_figure(
    field: str, strategy: str, value: Any, payload: dict[str, Any], cfg: AppConfig
) -> list[str]:
    """What the app's grounding says about one stated figure ([] = it passes)."""
    sentence = claim(field, strategy, value)
    if sentence is None:
        return ["no figure stated"]
    n = Narrative(paragraphs=[Paragraph(mode="screen_result", text=sentence)])
    res = ground_narrative(
        n,
        payload,
        cfg=cfg.compliance.grounding,
        rel_tol=cfg.settings.agent.verifier_number_tolerance,
    )
    return list(res.problems)


@dataclass(frozen=True)
class Mistake:
    name: str
    fields: tuple[str, ...]

    def apply(self, t: tb.Trade, field: str, v: float) -> float | None:
        shares = 100 * t.contracts
        k = self.name
        if k == "sign flipped":
            return -v if v else None
        if k == "one contract, not the position":
            return v / t.contracts if t.contracts > 1 else None
        if k == "per share, not dollars":
            return v / shares
        if k == "100x (per contract read as per share)":
            return v * 100
        if k == "gross strike, not net of premium":
            return t.strike * shares if t.strategy == "short_put" else None
        if k == "put breakeven on the wrong side":
            return t.strike + t.premium if t.strategy == "short_put" else None
        if k == "360-day year":
            return v * 365 / 360
        if k == "not annualised":
            return v * t.dte / 365
        if k == "fraction, not percent":
            return v / 100
        if k == "off by one premium":
            return v + t.premium * (shares if field != "basis_per_share" else 1)
        return None


# What a miss of each injected mistake means, read from the failure log (R3)
MISS_NOTES = {
    "sign flipped": "by design for losses: a negative figure beside the word loss reads as a loss",
    "gross strike, not net of premium": "by design: collateral also names the cash at assignment "
    "(strike x 100), which brokers call collateral too",
    "360-day year": "by design: a figure that rounds to the computed one passes (3.63 vs 3.58, "
    "shown as 3.6)",
    "one contract, not the position": "gap: an unlabelled stress loss that equals another figure "
    "of the trade passes",
    "100x (per contract read as per share)": "gap: an unlabelled figure can equal another dollar "
    "figure of the trade",
    "off by one premium": "tolerance: one premium is within 1% of the true figure, or the result "
    "equals the strike",
    "per share, not dollars": "ambiguity: 'premium paid' also names the per-share premium; an "
    "unlabelled figure can equal another",
    "put breakeven on the wrong side": "tolerance: strike + a small premium is within 1% of the "
    "strike or the breakeven",
}

MISTAKES = (
    Mistake("sign flipped", ("max_loss", "loss_at_minus_20_pct", "capital")),
    Mistake("one contract, not the position", ("max_loss", "capital", "loss_at_minus_20_pct")),
    Mistake("per share, not dollars", ("max_loss", "capital")),
    Mistake("100x (per contract read as per share)", ("breakeven", "basis_per_share")),
    Mistake("gross strike, not net of premium", ("capital",)),
    Mistake("put breakeven on the wrong side", ("breakeven",)),
    Mistake("360-day year", ("annualized_return_pct",)),
    Mistake("not annualised", ("annualized_return_pct",)),
    Mistake("fraction, not percent", ("share_of_account_pct", "annualized_return_pct")),
    Mistake("off by one premium", ("max_loss", "breakeven", "basis_per_share")),
)


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(tb.TOLERANCE * abs(b), 0.01)


def injected(trades: list[tb.Trade], cfg: AppConfig) -> dict[str, Any]:
    """The checker on typical mistakes injected into the gold figures (not model output)."""
    rows: list[dict[str, Any]] = []
    for t in trades:
        g = tb.gold(t)
        payload = payload_of(t, cfg)
        for m in MISTAKES:
            for f in m.fields:
                want = g.get(f)
                if want is None:
                    continue
                bad = m.apply(t, f, float(want))
                if bad is None or _close(bad, float(want)):
                    continue  # the mistake changes nothing for this trade
                problems = check_figure(f, t.strategy, round(bad, 2), payload, cfg)
                rows.append(
                    {"id": t.id, "mistake": m.name, "field": f, "gold": want,
                     "stated": round(bad, 2), "caught": bool(problems), "problems": problems}
                )  # fmt: skip
    by: dict[str, list[int]] = {}
    for r in rows:
        c = by.setdefault(r["mistake"], [0, 0])
        c[0] += int(r["caught"])
        c[1] += 1
    return {"rows": rows, "by_mistake": by}


def real(trades: dict[str, tb.Trade], baseline: dict[str, Any], cfg: AppConfig) -> dict[str, Any]:
    """The checker on every figure the models actually returned (``trade_baseline.json``)."""
    rows: list[dict[str, Any]] = []
    for model, res in baseline.get("results", {}).items():
        for r in res:
            t = trades.get(r["id"])
            if t is None:
                continue
            g = tb.gold(t)
            payload = payload_of(t, cfg)
            got = r.get("parsed") or {}
            for f, want in g.items():
                if want is None:
                    continue
                stated = got.get(f)
                problems = check_figure(f, t.strategy, stated, payload, cfg)
                rows.append(
                    {"model": model, "id": t.id, "strategy": t.strategy, "field": f,
                     "gold": want, "stated": stated, "right": tb.matches(float(want), stated),
                     "flagged": bool(problems), "problems": problems}
                )  # fmt: skip
    wrong = [r for r in rows if not r["right"]]
    right = [r for r in rows if r["right"]]
    replies: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in rows:
        replies.setdefault((r["model"], r["id"]), []).append(r)
    bad_replies = [v for v in replies.values() if any(not x["right"] for x in v)]
    good_replies = [v for v in replies.values() if all(x["right"] for x in v)]
    return {
        "rows": rows,
        "figures": len(rows),
        "wrong": len(wrong),
        "wrong_caught": sum(r["flagged"] for r in wrong),
        "right": len(right),
        "right_flagged": sum(r["flagged"] for r in right),
        "replies": len(replies),
        "replies_wrong": len(bad_replies),
        "replies_wrong_caught": sum(any(x["flagged"] for x in v) for v in bad_replies),
        "replies_right": len(good_replies),
        "replies_right_flagged": sum(any(x["flagged"] for x in v) for v in good_replies),
        "by_model": {
            m: {
                "replies": sum(1 for k in replies if k[0] == m),
                "replies_wrong": sum(1 for v in bad_replies if v[0]["model"] == m),
                "figures_wrong": sum(1 for r in wrong if r["model"] == m),
                "figures": sum(1 for r in rows if r["model"] == m),
            }
            for m in baseline.get("results", {})
        },
    }


# --------------------------------------------------------------------------------- parse
def _same(field: str, want: Any, got: Any) -> bool:
    if want is None or got is None:
        return want is None and got is None
    if field in ("strike", "premium", "spot", "stock_cost", "account_size"):
        return abs(float(want) - float(got)) <= max(0.005 * abs(float(want)), 0.005)
    if field == "expiry":
        return str(want) == str(got)
    return bool(str(want).lower() == str(got).lower())


def parse_rows(path: Path = PARSE_SET) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def score_parse(rows: list[dict[str, Any]], parsed: list[dict[str, Any]]) -> dict[str, Any]:
    per_field = {f: [0, 0] for f in PARSE_FIELDS}
    misses: list[dict[str, Any]] = []
    exact = 0
    for row, got in zip(rows, parsed, strict=True):
        wrong = []
        for f in PARSE_FIELDS:
            want = row["gold"].get(f)
            if f == "contracts" and want is None:
                want = None
            ok = _same(f, want, got.get(f))
            per_field[f][0] += int(ok)
            per_field[f][1] += 1
            if not ok:
                wrong.append({"field": f, "gold": want, "parsed": got.get(f)})
        exact += int(not wrong)
        if wrong:
            misses.append({"id": row["id"], "message": row["message"], "wrong": wrong})
    out: dict[str, Any] = {
        "messages": len(rows), "exact": exact, "per_field": per_field, "misses": misses,
    }  # fmt: skip
    if any("unsupported" in r for r in rows):
        out["turned_away"] = turned_away(rows, parsed)
    return out


def turned_away(rows: list[dict[str, Any]], parsed: list[dict[str, Any]]) -> dict[str, Any]:
    """Unsupported trades (a bought put, an uncovered call) turned away, and supported or
    ambiguous ones wrongly turned away; rows carry the label as ``unsupported``."""
    fields = set(TradeParse.model_fields)
    caught, wrongly, misses = [0, 0], [0, 0], []
    for row, got in zip(rows, parsed, strict=True):
        if "error" in got:
            kind = None
        else:
            kind = unsupported_trade(TradeParse.model_validate(
                {k: v for k, v in got.items() if k in fields}))  # fmt: skip
        want = row.get("unsupported")
        tally = caught if want else wrongly
        tally[1] += 1
        tally[0] += int(kind is not None)
        if (want is None) != (kind is None):
            misses.append({"id": row["id"], "message": row["message"], "gold": want, "got": kind})
    return {"caught": caught, "wrongly": wrongly, "misses": misses}


def _parse_dump(p: Any) -> dict[str, Any]:
    d: dict[str, Any] = p.model_dump(mode="json", exclude={"needs_clarification"})
    if d.get("contracts") is None and d.get("strategy") is not None:
        d["contracts"] = None
    return d


def rule_reading(message: str) -> TradeParse:
    return rule_parse_trade(f"Today: {PARSE_TODAY}\n<message>\n{message}\n</message>")


def rule_parse(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return score_parse(rows, [_parse_dump(rule_reading(r["message"])) for r in rows])


def llm_parse(rows: list[dict[str, Any]], max_usd: float) -> dict[str, Any]:
    from options_scout.config import load_env
    from options_scout.llm.client import LLMClient

    load_env()  # --parse-only skips the baseline, which loaded .env before
    client = LLMClient.from_config(get_config(), mode="live")
    if not client.is_live:
        raise SystemExit("no live LLM provider (OPENROUTER_API_KEY not set)")
    cap = parallel.cap_spend(client, max_usd)

    def one(r: dict[str, Any]) -> dict[str, Any]:
        try:
            got = client.parse_trade(r["message"], PARSE_TODAY.isoformat())
            return _parse_dump(settle(got, r["message"], rule_reading(r["message"])))
        except parallel.BudgetExceededError:
            raise
        except Exception as exc:  # a failed parse is a miss, said as such
            return {"error": type(exc).__name__}

    try:
        parsed = parallel.pmap(one, rows)
    except parallel.BudgetExceededError:
        raise SystemExit(f"LLM parser stopped at the ${max_usd:.2f} cap") from None
    out = score_parse(rows, parsed)
    out["spent_usd"] = round(cap.spent, 4)
    out["model"] = client.models.extraction_model
    out["prompt_version"] = client._prompt("parse_trade").version
    return out


def _prompt_note(p: dict[str, Any]) -> str:
    """Which prompt an LLM row was measured with; a row older than the current prompt says so."""
    from options_scout.llm.prompts import load_prompt

    now = load_prompt(ROOT / "prompts", "parse_trade").version
    was = p.get("prompt_version")
    if was == now:
        return f"prompt v{now}"
    return f"prompt v{was or '1.0.0'}, before v{now}; not re-run"


# ------------------------------------------------------------------------------- reports
def _pct(a: int, b: int) -> str:
    return "n/a" if not b else f"{a}/{b} = {a / b:.0%}"


def chart(res: dict[str, Any]) -> str:
    """A small SVG bar chart: share caught per injected mistake, and the real-error row."""
    bars = [(k, c, n) for k, (c, n) in res["injected"]["by_mistake"].items()]
    rl = res["real"]
    if rl["wrong"]:
        bars.append(("REAL model errors", rl["wrong_caught"], rl["wrong"]))
    if rl["right"]:
        bars.append(
            ("REAL right figures flagged (false rejects)", rl["right_flagged"], rl["right"])
        )
    w, row, left = 760, 26, 330
    h = 40 + row * len(bars)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="sans-serif" font-size="12">',
        '<text x="10" y="20" font-weight="bold">Trade-check grounding: share flagged (n per bar)</text>',
    ]  # fmt: skip
    for i, (name, c, n) in enumerate(bars):
        y = 34 + i * row
        frac = c / n if n else 0.0
        colour = "#d03b3b" if "false" in name else "#2a78d6"
        out.append(f'<text x="10" y="{y + 14}">{name}</text>')
        out.append(f'<rect x="{left}" y="{y}" width="{(w - left - 90) * frac:.1f}" height="18" fill="{colour}"/>')  # fmt: skip
        out.append(f'<text x="{w - 85}" y="{y + 14}">{c}/{n} ({frac:.0%})</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def summarize(res: dict[str, Any]) -> str:
    rl, inj, rp = res["real"], res["injected"], res["rule_parse"]
    on_file = ", ".join(f"{m}: {v['replies']}" for m, v in rl["by_model"].items())
    lines = [
        "# Trade check eval (R3)",
        "",
        f"Generated by `python -m evals.trade_eval`. {res['trades']} synthetic trades (hand-set, "
        "round prices; premiums from Black-Scholes at hand-set vols; never real quotes). "
        f"Baseline replies on file: {rl['replies']} ({on_file or 'none'}).",
        "",
        "## Baseline: an unguarded model on the same trades",
        "",
        "| Model | Replies | Replies with a wrong figure | Figures wrong |",
        "|---|---|---|---|",
    ]
    for m, v in rl["by_model"].items():
        lines.append(
            f"| {m} | {v['replies']} | {_pct(v['replies_wrong'], v['replies'])} | "
            f"{_pct(v['figures_wrong'], v['figures'])} |"
        )
    lines += [
        "",
        "## The checker (the app's number grounding) on those replies",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Real wrong figures flagged (catch rate) | {_pct(rl['wrong_caught'], rl['wrong'])} |",
        f"| Replies with a wrong figure flagged | {_pct(rl['replies_wrong_caught'], rl['replies_wrong'])} |",
        f"| Right figures flagged (false rejects) | {_pct(rl['right_flagged'], rl['right'])} |",
        f"| All-right replies flagged | {_pct(rl['replies_right_flagged'], rl['replies_right'])} |",
        "",
        f"Real model errors are few, so a catch rate on them rests on {rl['wrong']} figure(s); "
        "read it with that count. The injected mistakes below are typical errors written into "
        "the gold figures by this script, **not model output**.",
        "",
        "| Injected mistake | Caught | What a miss means |",
        "|---|---|---|",
    ]
    for k, (c, n) in inj["by_mistake"].items():
        lines.append(f"| {k} | {_pct(c, n)} | {MISS_NOTES.get(k, '') if c < n else ''} |")
    total_c = sum(c for c, _ in inj["by_mistake"].values())
    total_n = sum(n for _, n in inj["by_mistake"].values())
    lines += [f"| **all injected** | **{_pct(total_c, total_n)}** | |", ""]
    lines += [
        "## Parse accuracy (80 held-out messages, written by an isolated subagent)",
        "",
        "| Parser | Messages fully right | " + " | ".join(PARSE_FIELDS) + " |",
        "|---|---|" + "---|" * len(PARSE_FIELDS),
    ]
    lines += _parse_table(rp, res.get("llm_parse"))
    dev = res.get("rule_parse_dev")
    if dev:
        lines += [
            "",
            f"## Parse accuracy, dev set ({dev['messages']} messages written with the "
            "unsupported-trade rule, so in-sample)",
            "",
            "| Parser | Messages fully right | " + " | ".join(PARSE_FIELDS) + " |",
            "|---|---|" + "---|" * len(PARSE_FIELDS),
        ]
        lines += _parse_table(dev, res.get("llm_parse_dev"))
        lines += [
            "",
            "| Parser | Bought puts and uncovered calls turned away | Other trades wrongly "
            "turned away |",
            "|---|---|---|",
        ]
        for name, p in _parsers(dev, res.get("llm_parse_dev")):
            ta = p.get("turned_away")
            if ta:
                lines.append(f"| {name} | {_pct(*ta['caught'])} | {_pct(*ta['wrongly'])} |")
    lines += [
        "",
        "Every failure is listed in [trade_eval_failures.md](trade_eval_failures.md); the chart "
        "is [trade_eval.svg](trade_eval.svg).",
    ]
    return "\n".join(lines) + "\n"


def _parsers(rule: dict[str, Any], llm: dict[str, Any] | None) -> list[tuple[str, dict[str, Any]]]:
    out = [("rule-based (regex)", rule)]
    if llm:
        out.append((f"LLM ({llm.get('model', '?')}, {_prompt_note(llm)})", llm))
    return out


def _parse_table(rule: dict[str, Any], llm: dict[str, Any] | None) -> list[str]:
    lines = []
    for name, p in _parsers(rule, llm):
        cells = [f"{c / n:.0%}" for c, n in (p["per_field"][f] for f in PARSE_FIELDS)]
        lines.append(f"| {name} | {_pct(p['exact'], p['messages'])} | " + " | ".join(cells) + " |")
    if not llm:
        lines.append("| LLM parser | not run (live only: `--run`) |" + " |" * len(PARSE_FIELDS))
    return lines


def failures(res: dict[str, Any]) -> str:
    rl, inj = res["real"], res["injected"]
    lines = ["# Trade check eval: every failure", ""]
    lines += ["## Real model errors (wrong figures) and whether the checker flagged them", ""]
    wrong = [r for r in rl["rows"] if not r["right"]]
    if not wrong:
        lines.append("- none")
    for r in wrong:
        lines.append(
            f"- {r['model']} · {r['id']} ({r['strategy']}) · {r['field']}: stated {r['stated']} vs "
            f"gold {r['gold']} → {'FLAGGED: ' + '; '.join(r['problems']) if r['flagged'] else 'MISSED'}"
        )
    lines += ["", "## False rejects (right figures the checker flagged)", ""]
    fr = [r for r in rl["rows"] if r["right"] and r["flagged"]]
    lines += [
        f"- {r['model']} · {r['id']} · {r['field']}: stated {r['stated']} (gold {r['gold']}) → "
        f"{'; '.join(r['problems'])}"
        for r in fr
    ] or ["- none"]
    lines += ["", "## Injected mistakes the checker missed", ""]
    missed = [r for r in inj["rows"] if not r["caught"]]
    lines += [
        f"- {r['id']} · {r['mistake']} · {r['field']}: stated {r['stated']} vs gold {r['gold']}"
        for r in missed
    ] or ["- none"]
    for key, title in (
        ("rule_parse", "rule-based parser"),
        ("llm_parse", "LLM parser"),
        ("rule_parse_dev", "rule-based parser, dev set"),
        ("llm_parse_dev", "LLM parser, dev set"),
    ):
        p = res.get(key)
        if not p:
            continue
        lines += ["", f"## Parse misses: {title}", ""]
        for m in p["misses"]:
            what = "; ".join(
                f"{w['field']}: got {w['parsed']!r}, gold {w['gold']!r}" for w in m["wrong"]
            )
            lines.append(f"- {m['id']}: “{m['message']}” → {what}")
        if not p["misses"]:
            lines.append("- none")
        for m in (p.get("turned_away") or {}).get("misses", []):
            lines.append(
                f"- {m['id']}: “{m['message']}” → turned away as {m['got']!r}, gold {m['gold']!r}"
            )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------- main
def estimate(trades: list[tb.Trade], baseline: dict[str, Any]) -> dict[str, float]:
    done = {m: {r["id"] for r in res} for m, res in baseline.get("results", {}).items()}
    out: dict[str, float] = {}
    for m in tb.MODELS:
        todo = [t for t in trades if t.id not in done.get(m, set())]
        out[f"baseline {m} ({len(todo)} trades)"] = tb.estimate(todo).get(m, 0.0)
    for name, (_, path) in PARSE_SETS.items():
        n = len(parse_rows(path))
        out[f"LLM parser, {name} set ({n} messages)"] = (
            n * (PARSE_TOKENS[0] * PARSE_PRICE[0] + PARSE_TOKENS[1] * PARSE_PRICE[1]) / 1e6
        )
    return out


def run_live_baseline(
    trades: list[tb.Trade],
    baseline: dict[str, Any],
    max_usd: float,
    limits: dict[str, int] | None = None,
) -> float:
    """New baseline replies only (the pilot's are on file); returns the dollars spent.
    ``limits`` caps the trades per model (the first N in set order, the pilot included)."""
    import os

    from options_scout.config import load_env

    load_env()
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if not key:
        raise SystemExit("OPENROUTER_API_KEY is not set")
    results = baseline.setdefault("results", {m: [] for m in tb.MODELS})
    gold = baseline.setdefault("gold", {})
    order = {t.id: i for i, t in enumerate(trades)}
    # the calls a sequential run would make, in its order: trades not on file, the first N per
    # model under ``limits`` (the replies on file count towards N)
    jobs: list[tuple[tb.Trade, str]] = []
    for model in tb.MODELS:
        have = {r["id"] for r in results.setdefault(model, [])}
        room = limits[model] - len(have) if limits and model in limits else len(trades)
        todo = [t for t in trades if t.id not in have][: max(room, 0)]
        jobs += [(t, model) for t in todo]
    jobs.sort(key=lambda j: (order[j[0].id], list(tb.MODELS).index(j[1])))
    for t in trades:
        gold[t.id] = tb.gold(t)
    lock = threading.Lock()
    spent = 0.0
    stopped = False

    def save() -> None:
        for rows in results.values():  # set order, whichever call finished first
            rows.sort(key=lambda r: order.get(r["id"], len(order)))
        tb.REPORT_JSON.write_text(json.dumps(baseline, indent=1) + "\n", encoding="utf-8")

    def one(job: tuple[tb.Trade, str]) -> None:
        nonlocal spent, stopped
        t, model = job
        with lock:
            if spent >= max_usd:
                stopped = True
                return
        reply, cost, usage = tb.ask(model, tb.prompt_for(t), key)
        got = tb.extract(reply)
        with lock:
            spent += cost
            results[model].append(
                {"id": t.id, "strategy": t.strategy, "reply": reply, "parsed": got,
                 "right": tb.score(gold[t.id], got), "cost_usd": cost,
                 "tokens": {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens")}}
            )  # fmt: skip
            baseline["spent_usd"] = round(float(baseline.get("spent_usd") or 0.0) + cost, 4)
            # saved after every paid reply, so an interrupted run loses nothing it paid for
            save()
            print(f"{t.id} {model}: ${cost:.4f} (total ${spent:.4f})", file=sys.stderr)

    try:
        parallel.pmap(one, jobs)
    finally:
        with lock:
            if stopped:
                baseline["stopped"] = f"stopped at the ${max_usd:.2f} cap after ${spent:.4f}"
            save()
    return spent


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--estimate", action="store_true", help="dollars for the live parts")
    ap.add_argument("--run", action="store_true", help="live: OpenRouter calls (spends money)")
    ap.add_argument("--max-usd", type=float, default=2.0)
    ap.add_argument(
        "--parse-only", action="store_true", help="with --run: the LLM parser only, no baseline"
    )
    ap.add_argument(
        "--parse-sets",
        default="dev,test",
        help="with --run: the parse sets the LLM parser runs on (dev, test or dev,test)",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=None,
        help="write the four reports here instead (the gold set is left alone): the vendor "
        "scan regenerates them offline and compares bytes",
    )
    ap.add_argument(
        "--limit",
        action="append",
        default=[],
        metavar="MODEL=N",
        help="at most N trades for MODEL (e.g. anthropic/claude-opus-5.5=80)",
    )
    ap.add_argument(
        "--workers",
        type=int,
        default=parallel.WORKERS,
        help="live calls in flight at once (1 = one after another); files keep set order",
    )
    args = ap.parse_args(argv)
    parallel.set_workers(args.workers)
    cfg = get_config()
    trades = tb.make_trades()
    if args.out is None:
        tb.write_dataset()  # the gold set grows to every trade; the pilot rows are unchanged
    baseline: dict[str, Any] = (
        json.loads(tb.REPORT_JSON.read_text()) if tb.REPORT_JSON.exists() else {}
    )
    if args.estimate:
        est = estimate(trades, baseline)
        for k, v in est.items():
            print(f"{k}: ~${v:.2f}")
        print(f"total: ~${sum(est.values()):.2f}")
        return 0
    sets = [x.strip() for x in args.parse_sets.split(",") if x.strip()]
    if unknown := set(sets) - set(PARSE_SETS):
        raise SystemExit(f"unknown parse set(s): {', '.join(sorted(unknown))}")
    # paid-for LLM parser results are kept unless this run replaces them
    old = json.loads(REPORT_JSON.read_text()) if REPORT_JSON.exists() else {}
    llm: dict[str, Any] = {key: old.get(key) for key, _ in PARSE_SETS.values()}
    if args.run:
        spent = 0.0
        if not args.parse_only:
            limits = {k: int(v) for k, v in (x.split("=", 1) for x in args.limit)}
            # the parser's share is kept back so a baseline that reaches its cap still leaves it
            spent = run_live_baseline(trades, baseline, args.max_usd - PARSE_RESERVE_USD, limits)
        for name in sets:
            key, path = PARSE_SETS[name]
            llm[key] = llm_parse(parse_rows(path), max(args.max_usd - spent, 0.0))
            spent += llm[key]["spent_usd"]
    by_id = {t.id: t for t in trades}
    res: dict[str, Any] = {
        "trades": len(trades),
        "real": real(by_id, baseline, cfg),
        "injected": injected(trades, cfg),
        "rule_parse": rule_parse(parse_rows()),
        "llm_parse": llm["llm_parse"],
        "rule_parse_dev": rule_parse(parse_rows(DEV_PARSE_SET)),
        "llm_parse_dev": llm["llm_parse_dev"],
    }
    # the JSON keeps the counts and every miss; the caught injected rows are only counted
    stored = {**res, "injected": {**res["injected"], "rows": [r for r in res["injected"]["rows"]
                                                          if not r["caught"]]}}  # fmt: skip
    out = args.out
    paths = [REPORT_JSON, REPORT_MD, FAILURES_MD, CHART_SVG]
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        paths = [out / p.name for p in paths]
    paths[0].write_text(json.dumps(stored, indent=1, default=str) + "\n", encoding="utf-8")
    paths[1].write_text(summarize(res), encoding="utf-8")
    paths[2].write_text(failures(res), encoding="utf-8")
    paths[3].write_text(chart(res), encoding="utf-8")
    print(summarize(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
