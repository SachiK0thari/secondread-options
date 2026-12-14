"""Measure the live LLM citation judge (W16 step 5) on the dev and blind citation-support sets.

Spends LLM credits: one judge call per row (22 on the dev set, 48 on the blind set; about
$0.0003 a call on DeepSeek V4.1 Flash at list price). Refuses to run unless the LLM client is
live, so set ``OPTIONS_SCOUT_LLM_MODE=live`` with a provider key in ``.env``. Prints counts for
the deterministic floor (``check_citations``: word overlap and quotations), the judge alone and
the two combined, by category too. For the blind set it prints row ids only, never text or the
judge's reasons, so the set stays blind. ``--floor-only`` measures the floor without a key.

    OPTIONS_SCOUT_LLM_MODE=live .venv/bin/python evals/judge_support_eval.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

sys.path.insert(0, str(ROOT / "evals"))

from run_evals import SUPPORT_SETS, support_set_counts  # type: ignore[import-not-found]  # noqa: E402

from options_scout.config import load_config, load_env  # noqa: E402
from options_scout.llm.client import LLMClient  # noqa: E402

SHOW_TEXT = {"dev": True, "test": False}  # the blind set prints ids only


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--set", choices=[*SUPPORT_SETS, "both"], default="both")
    ap.add_argument("--floor-only", action="store_true", help="no judge calls, no key needed")
    args = ap.parse_args()

    load_env()
    cfg = load_config(ROOT)
    llm: LLMClient | None = None
    if not args.floor_only:
        llm = LLMClient.from_config(cfg)
        if not llm.is_live:
            print(
                "not live: set OPTIONS_SCOUT_LLM_MODE=live and a provider key (or pass "
                "--floor-only); nothing was called"
            )
            return 2
        print(f"judge model: {llm.models.judge_model} ({cfg.settings.llm.provider})")

    for name in SUPPORT_SETS if args.set == "both" else [args.set]:
        path = SUPPORT_SETS[name]
        c = support_set_counts(cfg, llm, path)
        n, hit = c["n"], c["hit"]
        print(f"\n{name} ({path.name}): {n['unsupported']} unsupported, {n['supported']} supported")
        for k in hit:
            print(
                f"  {k:9} {hit[k]['unsupported']}/{n['unsupported']} unsupported caught · "
                f"{hit[k]['supported']}/{n['supported']} supported rejected"
            )
        last = "combined" if llm is not None else "floor"
        cats = ", ".join(
            f"{cat} {v['floor']}→{v['combined']}/{v['n']}"
            if llm
            else f"{cat} {v['floor']}/{v['n']}"
            for cat, v in sorted(c["by_category"].items())
        )
        print(f"  flagged by category ({'floor→' if llm else ''}{last}): {cats}")
        if c["errors"]:
            print(f"  judge errors: {c['errors']}")
        for row_id, cat, kind, reasons in c["wrong"]:
            detail = f": {'; '.join(reasons)}" if SHOW_TEXT[name] and reasons else ""
            print(f"  - {row_id} ({cat}, {kind}){detail}")

    if llm is not None:
        calls = sum(1 for u in llm.usage if u.task == "judge_support")
        print(f"\n{calls} judge calls, ${llm.total_cost():.4f} at the recorded or list price")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
