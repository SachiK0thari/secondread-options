"""Measure the live LLM advice judge (W15 step 6) on the dev and blind advice sets.

Spends LLM credits: one judge call per model-written paragraph that is not a fixed notice (about
40 on the dev set and 55 on the blind set). Refuses to run unless the LLM client is live, so set
``OPTIONS_SCOUT_LLM_MODE=live`` with a provider key in ``.env``. Prints counts for the regex floor
(``check_language``), the judge alone and the two combined. For the blind set it prints row ids
only, never text or the judge's reasons, so the set stays blind.

    OPTIONS_SCOUT_LLM_MODE=live .venv/bin/python evals/judge_advice_eval.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

sys.path.insert(0, str(ROOT / "evals"))

from run_evals import judge_set_counts  # type: ignore[import-not-found]  # noqa: E402

from options_scout.config import load_config, load_env  # noqa: E402
from options_scout.llm.client import LLMClient  # noqa: E402

SETS = {
    "dev": (ROOT / "evals/datasets/dev/advice_dev.jsonl", True),
    "blind": (ROOT / "evals/datasets/test/advice_blind.jsonl", False),
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--set", choices=[*SETS, "both"], default="both")
    args = ap.parse_args()

    load_env()
    cfg = load_config(ROOT)
    llm = LLMClient.from_config(cfg)
    if not llm.is_live:
        print("not live: set OPTIONS_SCOUT_LLM_MODE=live and a provider key; nothing was called")
        return 2
    print(f"judge model: {llm.models.judge_model} ({cfg.settings.llm.provider})")

    for name in SETS if args.set == "both" else [args.set]:
        path, show_text = SETS[name]
        c = judge_set_counts(cfg, llm, path)
        n, hit = c["n"], c["hit"]
        print(f"\n{name} ({path.name}): {n['advice']} advice, {n['clean']} clean")
        for k in ("regex", "judge", "combined"):
            print(
                f"  {k:9} {hit[k]['advice']}/{n['advice']} advice caught · "
                f"{hit[k]['clean']}/{n['clean']} clean rejected"
            )
        if c["errors"]:
            print(f"  judge errors: {c['errors']}")
        for row_id, kind, reasons in c["wrong"]:
            detail = f": {'; '.join(reasons)}" if show_text and reasons else ""
            print(f"  - {row_id} ({kind}){detail}")

    calls = sum(1 for u in llm.usage if u.task == "judge_advice")
    print(f"\n{calls} judge calls, ${llm.total_cost():.4f} at the recorded or list price")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
