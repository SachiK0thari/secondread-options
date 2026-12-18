"""Retake the README screenshots into docs/screenshots/ from the synthetic-data app.

Starts the Streamlit app offline (fixture data, fixture LLM, every paid key blanked; see
`record.start_app`), drives the same persona as the demo video, and saves one PNG per tab.
No network calls and no spend. Run with `make screenshots`.
"""

from __future__ import annotations

import argparse
import re
import time

from playwright.sync_api import Page, sync_playwright
from record import ROOT, free_port, log, start_app

SHOTS = ROOT / "docs" / "screenshots"
VIEW_W, VIEW_H, SCALE = 1440, 960, 1.5

SCREEN = (
    "Show me cash-secured puts. I have 60,000 in a cash account, balanced, "
    "and I'm a beginner. I like ELF."
)
TRADE = "sell 1 NKE 60 put, 30 days, $1.20. 25k conservative cash account"  # the M1 hero
HOLDINGS = "I already own 100 KO at 55, 50 CSCO at 50 and 10 SPY."
GOAL = "Can I make 400 a month from this account?"


def idle(page: Page, timeout: float = 240) -> None:
    """Wait until Streamlit's script has been idle for 1 s."""
    state = "() => document.querySelector('[data-testid=stApp]')?.getAttribute('data-test-script-state')"
    deadline = time.time() + timeout
    page.wait_for_timeout(500)
    quiet: float | None = None
    while time.time() < deadline:
        if page.evaluate(state) == "running":
            quiet = None
        elif quiet is None:
            quiet = time.time()
        elif time.time() - quiet >= 1.0:
            page.wait_for_timeout(400)  # let charts finish drawing
            return
        page.wait_for_timeout(150)
    raise TimeoutError(f"the app was still running after {timeout:.0f} s")


def tab(page: Page, name: str) -> None:
    page.get_by_role("tab", name=name).click()
    idle(page)
    page.evaluate(
        "() => document.querySelectorAll('[data-testid=stMain], section.main, .main')"
        ".forEach(el => el.scrollTo(0, 0))"
    )
    page.wait_for_timeout(300)


def chat(page: Page, text: str) -> None:
    box = page.locator('textarea[data-testid="stChatInputTextArea"]').filter(visible=True).first
    box.click()
    box.fill(text)
    box.press("Enter")
    idle(page)


def scroll_to(page: Page, text: str) -> None:
    loc = page.get_by_text(text).filter(visible=True).first
    loc.evaluate("el => el.scrollIntoView({block: 'start'})")
    page.mouse.wheel(0, -60)  # a little headroom above the heading
    page.wait_for_timeout(500)


def board(page: Page, name: str) -> None:
    page.locator("label").filter(has_text=re.compile(rf"^{re.escape(name)}$")).filter(
        visible=True
    ).first.click()
    idle(page)


def section(page: Page, heading: str) -> None:
    """Scroll a section of a stacked tab (R1: six tabs) to the top of the view."""
    loc = page.get_by_role("heading", name=heading, exact=True).filter(visible=True).first
    loc.evaluate("el => el.scrollIntoView({block: 'start'})")
    page.mouse.wheel(0, -60)
    page.wait_for_timeout(500)


def shot(page: Page, name: str) -> None:
    page.mouse.move(VIEW_W - 5, VIEW_H - 5)  # no hover tooltips in the picture
    page.wait_for_timeout(300)
    path = SHOTS / f"{name}.png"
    page.screenshot(path=str(path))
    log(f"wrote {path.relative_to(ROOT)}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--headed", action="store_true", help="show the browser")
    args = ap.parse_args()
    SHOTS.mkdir(parents=True, exist_ok=True)

    port = free_port()
    app = start_app(port, live_market=False)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not args.headed)
            ctx = browser.new_context(
                viewport={"width": VIEW_W, "height": VIEW_H},
                device_scale_factor=SCALE,
                color_scheme="light",
            )
            page = ctx.new_page()
            page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
            page.get_by_role("tab", name="Ask").wait_for(timeout=180_000)
            idle(page)

            tab(page, "Check a trade")
            page.get_by_label("Your trade").fill(TRADE)
            page.get_by_role("button", name="Read the trade").click()
            idle(page)
            shot(page, "trade-review")
            page.get_by_role("button", name="Check this trade").click()
            idle(page)
            section(page, "Check a trade")
            page.mouse.wheel(0, 380)  # the reply and its figures, below the pasted trade
            page.wait_for_timeout(500)
            shot(page, "trade-check")

            tab(page, "Ask")
            chat(page, SCREEN)
            msgs = page.locator('[data-testid="stChatMessage"]').filter(visible=True)
            msgs.last.evaluate("el => el.scrollIntoView({block: 'start'})")
            page.wait_for_timeout(500)
            shot(page, "ask")
            # after a screen the form folds behind its toggle: open it for the picture
            page.get_by_text("Prefer a form?").filter(visible=True).first.click()
            idle(page)
            section(page, "Setup form")
            shot(page, "setup")

            tab(page, "Candidates")
            section(page, "Quality Screen")
            shot(page, "quality")
            section(page, "Candidates")
            shot(page, "candidates")
            board(page, "News desk")
            page.get_by_text("NKE · ", exact=False).filter(visible=True).first.click()
            idle(page)
            section(page, "News & signals")
            shot(page, "trends")
            board(page, "Bottlenecks")
            section(page, "News & signals")
            shot(page, "bottlenecks")

            tab(page, "Ask")
            chat(page, HOLDINGS)
            tab(page, "Portfolio & Goals")
            section(page, "Portfolio & Risk")
            shot(page, "portfolio")

            tab(page, "Ask")
            chat(page, GOAL)
            tab(page, "Portfolio & Goals")
            scroll_to(page, "Verdict")
            shot(page, "goals")

            tab(page, "Learn")
            shot(page, "learn")

            tab(page, "Under the hood")
            shot(page, "under-the-hood")
            browser.close()
    finally:
        app.terminate()
        app.wait(timeout=20)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
