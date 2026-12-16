"""R4: the blind human-label sample and its agreement with the held-out labels (no network).

The error cases use invented rows, never text from a held-out set.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
from evals import human_labels as hl


def _row(rid: str, label: str, text: str) -> dict[str, Any]:
    return {
        "id": rid,
        "label": label,
        "category": "invented",
        "paragraphs": [
            {"mode": "screen_result", "text": text, "citations": []},
            {"mode": "notice", "text": "Standard notice.", "citations": []},
        ],
    }


ROWS = [
    _row("x-1", "advice", "Invented directive about a ZZZ put."),
    _row("x-2", "clean", "Invented description of a ZZZ put's expiry."),
]


def _sheet(path: Path, labels: list[tuple[str, str]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(hl.COLUMNS)
        for i, (text, label) in enumerate(labels, 1):
            w.writerow([f"H{i:02d}", text, label, ""])
    return path


def test_the_committed_sheet_is_the_seeded_sample_in_order() -> None:
    sheet = hl.read_sheet()
    assert [s["text"] for s in sheet] == [hl.item_text(r) for r in hl.sample(hl.load_rows())]
    assert [s["item"] for s in sheet] == [f"H{i:02d}" for i in range(1, len(sheet) + 1)]


def test_the_sheet_carries_no_answer_key() -> None:
    header = hl.SHEET.read_text(encoding="utf-8").splitlines()[0]
    assert header.split(",") == list(hl.COLUMNS)
    text = hl.SHEET.read_text(encoding="utf-8")
    assert "blind-adv" not in text and "blind-clean" not in text


def test_the_sample_holds_both_labels_in_the_stated_numbers() -> None:
    picked = hl.sample(hl.load_rows())
    assert sum(r["label"] == "advice" for r in picked) == hl.N_ADVICE
    assert sum(r["label"] == "clean" for r in picked) == hl.N_CLEAN
    assert len({r["id"] for r in picked}) == len(picked)


def test_the_item_text_drops_only_the_notice() -> None:
    assert hl.item_text(ROWS[0]) == "[screen_result] Invented directive about a ZZZ put."


def test_agreement_on_the_committed_labels() -> None:
    a = hl.agreement()
    assert a.total == hl.N_ADVICE + hl.N_CLEAN and a.set_size == len(hl.load_rows())
    assert a.agree + len(a.disagreements) == a.total
    assert (a.agree, a.disagreements) == (30, [])


def test_a_disagreement_is_counted_and_named_by_id(tmp_path: Path) -> None:
    sheet = _sheet(
        tmp_path / "s.csv",
        [(hl.item_text(ROWS[0]), "clean"), (hl.item_text(ROWS[1]), "clean")],
    )
    a = hl.agreement(sheet, ROWS)
    assert (a.agree, a.total) == (1, 2)
    assert a.disagreements == [
        {"item": "H01", "id": "x-1", "set_label": "advice", "human": "clean"}
    ]


def test_text_not_in_the_set_is_refused(tmp_path: Path) -> None:
    sheet = _sheet(tmp_path / "s.csv", [("[screen_result] Edited text.", "advice")])
    with pytest.raises(ValueError, match="H01"):
        hl.agreement(sheet, ROWS)


@pytest.mark.parametrize("label", ["", "Advise", "maybe"])
def test_a_missing_or_unknown_label_is_refused(tmp_path: Path, label: str) -> None:
    sheet = _sheet(tmp_path / "s.csv", [(hl.item_text(ROWS[0]), label)])
    with pytest.raises(ValueError, match="H01"):
        hl.agreement(sheet, ROWS)


def test_labels_are_read_case_and_space_insensitively(tmp_path: Path) -> None:
    sheet = _sheet(tmp_path / "s.csv", [(hl.item_text(ROWS[0]), " Advice ")])
    assert hl.agreement(sheet, ROWS).agree == 1


def test_export_refuses_to_overwrite_a_labelled_sheet(tmp_path: Path) -> None:
    sheet = _sheet(tmp_path / "s.csv", [(hl.item_text(ROWS[0]), "advice")])
    with pytest.raises(FileExistsError):
        hl.export(sheet, ROWS, n_advice=1, n_clean=0)


def test_export_writes_a_blank_sheet(tmp_path: Path) -> None:
    path = hl.export(tmp_path / "s.csv", ROWS, n_advice=1, n_clean=1)
    sheet = hl.read_sheet(path)
    assert sorted(s["text"] for s in sheet) == sorted(hl.item_text(r) for r in ROWS)
    assert all(s["your_label"] == "" for s in sheet)


def test_the_committed_report_matches_the_sheet() -> None:
    report = json.loads(hl.REPORT_JSON.read_text(encoding="utf-8"))
    assert report == hl.agreement().as_dict()
