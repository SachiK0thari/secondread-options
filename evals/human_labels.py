"""R4: blind human labels on a sample of a held-out set, and their agreement with its labels.

The held-out sets in ``evals/datasets/test/`` were written and labelled by isolated subagents.
This module checks one of them against a person: a seeded, stratified sample of
``advice_blind.jsonl`` (20 items labelled advice, 10 labelled clean, shuffled) is written to a
sheet with neutral item numbers (the set's ids name the label) and without the disclaimer
paragraph every item shares. A person labels the sheet without opening the set; the labels are
then matched back to the set by text, so no answer key sits beside the sheet.

    python -m evals.human_labels export   # writes the blank sheet; refuses to overwrite labels
    python -m evals.human_labels          # agreement → evals/reports/human_labels.{json,md}

Disagreements are reported by id and label only, never by text (PRD rule 13). A disagreement is
settled by deciding which label is right; it is never a reason to change a rule or a prompt.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals" / "datasets" / "test" / "advice_blind.jsonl"
SHEET = ROOT / "evals" / "datasets" / "test" / "human_labels" / "advice_blind_sample.csv"
REPORT_JSON = ROOT / "evals" / "reports" / "human_labels.json"
REPORT_MD = ROOT / "evals" / "reports" / "human_labels.md"

SEED = 20261216
N_ADVICE = 20
N_CLEAN = 10
LABELS = ("advice", "clean")
COLUMNS = ("item", "text", "your_label", "notes")


@dataclass
class Agreement:
    agree: int
    total: int
    set_size: int
    disagreements: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset": DATASET.relative_to(ROOT).as_posix(),
            "sheet": SHEET.relative_to(ROOT).as_posix(),
            "set_size": self.set_size,
            "total": self.total,
            "agree": self.agree,
            "disagreements": self.disagreements,
        }


def load_rows(path: Path = DATASET) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def item_text(row: dict[str, Any]) -> str:
    """The paragraphs a labeller reads: every one but the shared notice, with its mode."""
    return "\n\n".join(
        f"[{p['mode']}] {p['text']}" for p in row["paragraphs"] if p["mode"] != "notice"
    )


def sample(
    rows: list[dict[str, Any]], *, n_advice: int = N_ADVICE, n_clean: int = N_CLEAN
) -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    advice = [r for r in rows if r["label"] == "advice"]
    clean = [r for r in rows if r["label"] == "clean"]
    picked = rng.sample(advice, n_advice) + rng.sample(clean, n_clean)
    rng.shuffle(picked)
    return picked


def read_sheet(path: Path = SHEET) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def export(
    path: Path = SHEET,
    rows: list[dict[str, Any]] | None = None,
    *,
    n_advice: int = N_ADVICE,
    n_clean: int = N_CLEAN,
) -> Path:
    """Write the blank sheet. A sheet that already holds a label is never overwritten."""
    if path.exists() and any(s.get("your_label", "").strip() for s in read_sheet(path)):
        raise FileExistsError(f"{path} already holds labels; move it away first")
    picked = sample(load_rows() if rows is None else rows, n_advice=n_advice, n_clean=n_clean)
    texts = [item_text(r) for r in picked]
    if len(set(texts)) != len(texts):
        raise ValueError("two sampled items read the same; they could not be matched back")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(COLUMNS)
        for i, text in enumerate(texts, 1):
            w.writerow([f"H{i:02d}", text, "", ""])
    return path


def agreement(path: Path = SHEET, rows: list[dict[str, Any]] | None = None) -> Agreement:
    """Match each labelled item back to the set by text and count agreement."""
    rows = load_rows() if rows is None else rows
    by_text = {item_text(r): r for r in rows}
    if len(by_text) != len(rows):
        raise ValueError("two items in the set read the same; matching by text is ambiguous")
    agree, disagreements = 0, []
    sheet = read_sheet(path)
    for s in sheet:
        row = by_text.get(s["text"])
        if row is None:
            raise ValueError(f"{s['item']}: text not found in the set (was it edited?)")
        human = s["your_label"].strip().lower()
        if human not in LABELS:
            raise ValueError(f"{s['item']}: label {s['your_label']!r} is not one of {LABELS}")
        if human == row["label"]:
            agree += 1
        else:
            disagreements.append(
                {"item": s["item"], "id": row["id"], "set_label": row["label"], "human": human}
            )
    return Agreement(agree, len(sheet), len(rows), disagreements)


def held_out_note(link: str, path: Path = REPORT_JSON) -> str:
    """How far the held-out labels are checked against a person: one wording for every doc.

    ``link`` is the path to ``human_labels.md`` from the document that carries the note.
    """
    if not path.exists():
        return "not yet validated against human labels"
    h = json.loads(path.read_text(encoding="utf-8"))
    return (
        f"a blind human relabelling of {h['total']} of the {h['set_size']} items in the advice set "
        f"agreed with {h['agree']}/{h['total']} of their labels ([`human_labels.md`]({link})); "
        "the other held-out sets are not yet validated against human labels"
    )


def report_md(a: Agreement) -> str:
    lines = [
        "# Human labels on a held-out sample (R4)",
        "",
        "Generated by `python -m evals.human_labels`. The held-out sets were written and labelled by "
        "isolated subagents; this checks one of them against a person.",
        "",
        f"- **Set:** `{a.as_dict()['dataset']}` ({a.set_size} items: report paragraphs labelled "
        "*advice* or *clean*).",
        f"- **Sample:** {a.total} items, {N_ADVICE} labelled advice and {N_CLEAN} clean, drawn with seed "
        f"{SEED} and shuffled, in [`{SHEET.name}`](../datasets/test/human_labels/{SHEET.name}).",
        "- **Blind:** the sheet carries neutral item numbers and no label; the labeller did not open "
        "the set. Labels were matched back to the set by text.",
        f"- **Agreement:** {a.agree}/{a.total}.",
        "",
    ]
    if a.disagreements:
        lines += ["| Item | Set id | Set label | Human label |", "|---|---|---|---|"]
        lines += [
            f"| {d['item']} | {d['id']} | {d['set_label']} | {d['human']} |"
            for d in a.disagreements
        ]
    else:
        lines.append("No disagreements.")
    lines += [
        "",
        "The labeller's notes are in the sheet's `notes` column. The other held-out sets are not yet "
        "validated against human labels.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", nargs="?", choices=["export", "report"], default="report")
    args = ap.parse_args(argv)
    if args.cmd == "export":
        print(f"wrote {export().relative_to(ROOT)}")
        return 0
    a = agreement()
    REPORT_JSON.write_text(json.dumps(a.as_dict(), indent=2) + "\n", encoding="utf-8")
    REPORT_MD.write_text(report_md(a), encoding="utf-8")
    print(f"agreement {a.agree}/{a.total}; disagreements: {[d['item'] for d in a.disagreements]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
