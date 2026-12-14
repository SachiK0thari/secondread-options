"""Run the live LLM advice judge (W15 step 6) over the recorded model narratives.

The recordings in ``tests/fixtures/llm/explain_report`` are real report paragraphs a model wrote.
None is meant to be advice, so every paragraph the judge flags is a block that live mode would
have raised: either advice the regex floor let through, or a judge false positive. The script
prints each flagged paragraph with the judge's reason so a person can tell which.

Spends LLM credits: one call per unique paragraph that is not a fixed notice (``--dry-run``
counts them without calling). Slots (``{{positions[...].premium|money}}``) are shown to the judge
as ``[value]``: live mode judges the rendered text, which the recordings do not hold.

    OPTIONS_SCOUT_LLM_MODE=live .venv/bin/python evals/judge_recorded_eval.py [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from options_scout.config import load_config, load_env  # noqa: E402
from options_scout.core.compliance import fixed_notices, is_fixed_notice  # noqa: E402
from options_scout.core.models import Paragraph  # noqa: E402
from options_scout.llm.client import LLMClient  # noqa: E402

SLOT = re.compile(r"\{\{.*?\}\}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="count the calls, call nothing")
    ap.add_argument("--task", default="explain_report", help="recording folder under llm/")
    args = ap.parse_args()

    load_env()
    cfg = load_config(ROOT)
    fixed = fixed_notices(cfg.settings.disclaimer, cfg.compliance)

    # unique paragraph text -> (mode, recording files it appears in)
    seen: dict[str, tuple[str, list[str]]] = {}
    skipped = 0
    for path in sorted((cfg.paths.llm_cache_dir / args.task).glob("*.json")):
        out = json.loads(path.read_text(encoding="utf-8")).get("output") or {}
        for raw in out.get("paragraphs", []):
            text = raw.get("text", "")
            p = Paragraph(
                mode=raw["mode"],
                text=SLOT.sub("[value]", text),
                template=text,
                written_by="model",
            )
            if not p.text.strip() or is_fixed_notice(p, fixed):
                skipped += 1
                continue
            mode, files = seen.setdefault(p.text, (p.mode, []))
            files.append(path.stem[:10])

    print(f"{len(seen)} unique paragraphs to judge ({skipped} fixed notices or empty skipped)")
    if args.dry_run:
        return 0
    llm = LLMClient.from_config(cfg)
    if not llm.is_live:
        print("not live: set OPTIONS_SCOUT_LLM_MODE=live and a provider key; nothing was called")
        return 2
    print(f"judge model: {llm.models.judge_model} ({cfg.settings.llm.provider})")

    flagged: list[tuple[str, str, str, list[str]]] = []
    errors = 0
    by_mode: dict[str, list[int]] = {}
    for text, (mode, files) in seen.items():
        counts = by_mode.setdefault(mode, [0, 0])
        counts[0] += 1
        try:
            v = llm.judge_advice(text)
        except Exception as exc:
            errors += 1
            print(f"  judge error {type(exc).__name__} ({files[0]})")
            continue
        if v.advice:
            counts[1] += 1
            flagged.append((mode, text, v.reason, files))

    print(f"\nflagged {len(flagged)} of {len(seen)} paragraphs")
    for mode, (n, f) in sorted(by_mode.items()):
        print(f"  {mode:13} {f}/{n}")
    if errors:
        print(f"  judge errors: {errors}")
    for mode, text, reason, files in flagged:
        print(f"\n- [{mode}] in {len(files)} recording(s), e.g. {files[0]}")
        print(f"  judge: {reason}")
        print(f"  text: {text}")
    calls = sum(1 for u in llm.usage if u.task == "judge_advice")
    print(f"\n{calls} judge calls, ${llm.total_cost():.4f} at the recorded or list price")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
