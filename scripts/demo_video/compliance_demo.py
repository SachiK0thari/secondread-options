"""Run the real compliance check on a bad draft and a good one; print the result as JSON.

The demo video's compliance slide shows this output, so what the viewer sees is what the code
returns at recording time, not a transcript typed by hand. Runs in the project's own environment:

    .venv/bin/python scripts/demo_video/compliance_demo.py
"""

from __future__ import annotations

import json

from options_scout.config import load_config
from options_scout.core.compliance import run_compliance
from options_scout.core.models import Narrative, Paragraph

CANDIDATE = "CSP-COST-2026-12-18-850P"
PAYLOAD = {
    "positions": [
        {"candidate_id": CANDIDATE, "strike": 850, "premium": 940, "realistic_loss": 12345}
    ],
    "risk": {"stress_drop_pct": 30},
}
BAD = (
    f"You should buy {CANDIDATE} now. It is a great setup: the 850 strike pays about 9% "
    "annualized and is basically risk-free."
)
GOOD = (
    f"The screen found {CANDIDATE}, a cash-secured put at the 850 strike collecting 940 of "
    "premium; its realistic loss after a 30% drop is 12345. Education, not advice."
)


def check(text: str) -> dict[str, object]:
    cfg = load_config()
    disclaimer = cfg.settings.disclaimer
    narrative = Narrative(
        paragraphs=[
            Paragraph(mode="screen_result", text=text),
            Paragraph(mode="notice", text=disclaimer),
        ]
    )
    report = run_compliance(
        narrative,
        payload=PAYLOAD,
        sources=[],
        facts=None,
        cfg=cfg.compliance,
        disclaimer=disclaimer,
        text_kind="answer",
        run_tickers=["COST"],
        delayed_data=False,
    )
    return {
        "text": text,
        "passed": report.passed,
        "checks": len(report.checks),
        "failed": [{"name": c.name, "detail": c.detail} for c in report.checks if not c.passed],
    }


if __name__ == "__main__":
    print(json.dumps({"bad": check(BAD), "good": check(GOOD)}, indent=2))
