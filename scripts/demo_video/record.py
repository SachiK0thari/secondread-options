"""Record the SecondRead-Options demo video end to end: narration, screen capture, captions, mix.

    make demo-video                      # full cut (~8 min) and short cut (~1 min)
    .venv-video/bin/python scripts/demo_video/record.py --cut short --no-tts   # silent dry run

What it does:
1. Runs the real compliance check (scripts/demo_video/compliance_demo.py) for the proof slide.
2. Speaks every `say:` line of scenes.yaml with ElevenLabs (ELEVENLABS_API_KEY and
   ELEVENLABS_VOICE_ID from the environment or .env). Clips are cached under
   build/demo_video/tts/ by text, voice and model, so a re-run only pays for changed lines.
3. Starts the Streamlit app on a free port in fixture mode, with its databases in
   build/demo_video/appdata/ and every paid key blanked: no MarketData, LLM, Alpha Vantage or
   FRED call is possible unless --live-market is passed (which keeps MARKETDATA_TOKEN and
   FRED_API_KEY and spends MarketData credits) or --live-llm (which keeps OPENROUTER_API_KEY so
   the live model writes the replies, on synthetic market data; spends LLM credits).
4. Drives a headless Chromium through the scenes with Playwright and captures Chrome's own
   screencast frames at 1920x1080 straight into ffmpeg (no intermediate files).
5. Cuts any wait on the app that outlasts the narration by a few seconds (labelled "⏩ N s
   later" on screen; --no-jump-cuts keeps them), places each narration clip at the moment it
   was spoken, writes an .srt file, burns the captions in and writes
   build/demo_video/<cut>.mp4.

Runs in its own environment (.venv-video, see requirements.txt); the app runs in .venv.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import imageio_ffmpeg
import yaml
from playwright.sync_api import Locator, Page, sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "build" / "demo_video"
APP_PY = ROOT / ".venv" / "bin" / "python"
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

VIEW_W, VIEW_H, SCALE = 1600, 900, 1.2  # CSS pixels x device scale = 1920 x 1080 frames
FPS = 30
GAP = 0.35  # seconds of silence between narration lines
JUMP_AFTER = 3.0  # a wait on the app is cut once it has run this long past the narration
TTS_MODEL = "eleven_multilingual_v2"
VOICE_SETTINGS = {
    "stability": 0.5,
    "similarity_boost": 0.8,
    "style": 0.0,
    "use_speaker_boost": True,
}
CHARS_PER_SECOND = 15.0  # duration estimate for --no-tts
PAID_KEYS = (
    "MARKETDATA_TOKEN",
    "MARKETDATA_API_KEY",
    "TRADIER_API_KEY",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "ALPHAVANTAGE_API_KEY",
    "FRED_API_KEY",
    "X_BEARER_TOKEN",
    "REDDIT_CLIENT_ID",
    "REDDIT_CLIENT_SECRET",
    "LANGSMITH_API_KEY",
)


def log(msg: str) -> None:
    print(f"[demo-video {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def dotenv() -> dict[str, str]:
    """KEY=value pairs from the project's .env, without printing or exporting them."""
    out: dict[str, str] = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            m = re.match(r"\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$", line)
            if m:
                out[m[1]] = m[2].strip().strip('"').strip("'")
    return out


# ---------------------------------------------------------------------------------- narration


@dataclass
class Clip:
    text: str
    path: Path | None  # None in --no-tts mode
    duration: float
    starts: list[float]  # per-character start times (seconds), for captions
    ends: list[float]


def media_duration(path: Path) -> float:
    proc = subprocess.run([FFMPEG, "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", proc.stderr)
    if not m:
        raise RuntimeError(f"cannot read the duration of {path}")
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


class Voice:
    def __init__(self, *, enabled: bool) -> None:
        env = {**dotenv(), **os.environ}
        self.enabled = enabled
        self.key = env.get("ELEVENLABS_API_KEY", "")
        self.voice = env.get("ELEVENLABS_VOICE_ID", "")
        if enabled and not (self.key and self.voice):
            sys.exit(
                "ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID must be set (.env), or pass --no-tts"
            )
        self.cache = OUT / "tts"
        self.cache.mkdir(parents=True, exist_ok=True)

    def _stem(self, text: str) -> Path:
        ident = json.dumps([text, self.voice, TTS_MODEL, VOICE_SETTINGS], sort_keys=True)
        return self.cache / hashlib.sha256(ident.encode()).hexdigest()[:20]

    def cached(self, text: str) -> bool:
        return self._stem(text).with_suffix(".mp3").exists()

    def clip(self, text: str) -> Clip:
        if not self.enabled:
            dur = len(text) / CHARS_PER_SECOND + 0.3
            n = max(len(text), 1)
            return Clip(
                text,
                None,
                dur,
                [dur * i / n for i in range(n)],
                [dur * (i + 1) / n for i in range(n)],
            )
        stem = self._stem(text)
        mp3, meta = stem.with_suffix(".mp3"), stem.with_suffix(".json")
        if not mp3.exists():
            log(f"TTS ({len(text)} chars): {text[:60]}…")
            resp = httpx.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice}/with-timestamps",
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": self.key},
                json={"text": text, "model_id": TTS_MODEL, "voice_settings": VOICE_SETTINGS},
                timeout=120,
            )
            if resp.status_code != 200:
                # the body names the problem (quota, voice, permission); it never echoes the key
                raise RuntimeError(f"ElevenLabs {resp.status_code}: {resp.text[:300]}")
            body = resp.json()
            mp3.write_bytes(base64.b64decode(body["audio_base64"]))
            meta.write_text(json.dumps({"text": text, "alignment": body.get("alignment")}))
        align = (json.loads(meta.read_text()).get("alignment") or {}) if meta.exists() else {}
        dur = media_duration(mp3)
        starts = align.get("character_start_times_seconds") or []
        ends = align.get("character_end_times_seconds") or []
        if len(starts) != len(text):  # alignment missing or normalised differently: spread evenly
            n = max(len(text), 1)
            starts = [dur * i / n for i in range(n)]
            ends = [dur * (i + 1) / n for i in range(n)]
        return Clip(text, mp3, dur, starts, ends)


# ---------------------------------------------------------------------------------- captions


def caption_chunks(clip: Clip, offset: float, limit: int = 84) -> list[tuple[float, float, str]]:
    """Split a line into caption-sized pieces at sentence, then clause, boundaries."""
    text = clip.text
    pieces: list[tuple[int, int]] = []
    for m in re.finditer(r"[^.!?]+[.!?]*\s*", text):
        s, e = m.start(), m.end()
        while e - s > limit:  # break long sentences at the last comma or space before the limit
            window = text[s : s + limit]
            cut = max(window.rfind(", "), window.rfind(": "), window.rfind("; "))
            cut = cut + 2 if cut > limit // 3 else window.rfind(" ") + 1
            pieces.append((s, s + cut))
            s += cut
        pieces.append((s, e))
    out = []
    for s, e in pieces:
        words = text[s:e].strip()
        if not words:
            continue
        e_idx = min(e, len(clip.ends)) - 1
        out.append((offset + clip.starts[s], offset + clip.ends[e_idx], words))
    return out


def srt_time(t: float) -> str:
    ms = round(max(t, 0) * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def write_srt(path: Path, cues: list[tuple[float, float, str]]) -> None:
    lines = []
    cues = sorted(cues)
    for i, (a, b, text) in enumerate(cues, 1):
        end = b + 0.25
        if i < len(cues):  # never overlap the next cue, or two captions stack on screen
            end = min(end, cues[i][0] - 0.04)
        lines += [str(i), f"{srt_time(a)} --> {srt_time(max(end, a + 0.3))}", text, ""]
    path.write_text("\n".join(lines))


# ---------------------------------------------------------------------------------- screen capture


class FrameSink:
    """Chrome screencast frames (JPEG, sent only when the screen changes) -> constant 30 fps H.264."""

    def __init__(self, path: Path) -> None:
        self.proc = subprocess.Popen(
            [
                FFMPEG,
                "-y",
                "-loglevel",
                "error",
                "-f",
                "image2pipe",
                "-c:v",
                "mjpeg",
                "-framerate",
                str(FPS),
                "-i",
                "-",
                "-vf",
                f"scale={int(VIEW_W * SCALE)}:{int(VIEW_H * SCALE)}:flags=lanczos:out_range=tv,"
                "format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "14",
                str(path),
            ],
            stdin=subprocess.PIPE,
        )
        self.t0: float | None = None
        self.last: bytes | None = None
        self.written = 0
        self.received = 0  # frames Chrome sent, for the per-scene log
        self.max_drift = 0.0  # largest gap seen between Chrome's frame clock and arrival time
        self._clock_offset: float | None = None
        # jump cuts: wall-clock spans left out of the video (the app working, nothing said)
        self.paused_at: float | None = None
        self.cuts: list[tuple[float, float]] = []  # (wall-clock start, seconds left out)

    def frame(self, jpeg: bytes, chrome_ts: float) -> None:
        # Frames are timed by arrival: the event loop is pumped continuously, so this is
        # accurate to a few milliseconds and cannot drift the way a mapped Chrome clock can.
        ts = time.time()
        self.received += 1
        if self._clock_offset is None:
            self._clock_offset = ts - chrome_ts
        self.max_drift = max(self.max_drift, abs(ts - chrome_ts - self._clock_offset))
        if self.t0 is None:
            self.t0, self.last = ts, jpeg
            return
        if self.paused_at is None:
            self._fill(ts)
        self.last = jpeg

    def pause(self) -> None:
        """Stop the video clock: until resume(), the screen is not recorded."""
        if self.paused_at is None and self.t0 is not None:
            now = time.time()
            self._fill(now)
            self.paused_at = now

    def resume(self) -> float:
        """Restart the video clock on the newest screen; returns the seconds left out."""
        if self.paused_at is None:
            return 0.0
        left_out = time.time() - self.paused_at
        self.cuts.append((self.paused_at, left_out))
        self.paused_at = None
        return left_out

    def video_time(self, wall: float) -> float:
        """Where a wall-clock moment lands in the cut video."""
        assert self.t0 is not None
        skipped = sum(min(n, max(wall - s, 0.0)) for s, n in self.cuts)
        return wall - self.t0 - skipped

    def _fill(self, ts: float) -> None:
        assert self.t0 is not None and self.last is not None and self.proc.stdin
        target = int(self.video_time(ts) * FPS)
        while self.written < target:
            self.proc.stdin.write(self.last)
            self.written += 1

    def finish(self) -> float:
        self.resume()
        self._fill(time.time())
        assert self.proc.stdin
        self.proc.stdin.close()
        if self.proc.wait() != 0:
            raise RuntimeError("ffmpeg failed while encoding the screen capture")
        return self.written / FPS


# ---------------------------------------------------------------------------------- page helpers

OVERLAY_JS = r"""
(() => {
  if (window.top !== window) return;  // slides are iframes: no second cursor inside them
  const css = `
    [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"],
    [data-testid="stHeader"] { visibility: hidden !important; }
    #demo-cursor { position: fixed; left: 0; top: 0; width: 26px; height: 26px; z-index: 2147483647;
      pointer-events: none; transition: opacity .3s; filter: drop-shadow(0 2px 3px rgba(0,0,0,.35)); }
    #demo-cursor.click::after { content: ""; position: absolute; left: -14px; top: -14px; width: 28px;
      height: 28px; border-radius: 50%; border: 3px solid rgba(255,75,75,.8); animation: demo-ping .45s ease-out; }
    @keyframes demo-ping { from { transform: scale(.3); opacity: 1 } to { transform: scale(1.4); opacity: 0 } }
    .demo-hl { position: fixed; z-index: 2147483000; pointer-events: none; border: 3px solid #ff4b4b;
      border-radius: 10px; box-shadow: 0 0 0 6px rgba(255,75,75,.16); opacity: 0; transition: opacity .35s; }
    .demo-hl.on { opacity: 1; }
    #demo-slide { position: fixed; inset: 0; z-index: 2147482000; border: 0; width: 100vw; height: 100vh;
      opacity: 0; transition: opacity .5s ease; pointer-events: none; background: #0e1726; }
    #demo-slide.on { opacity: 1; }
    #demo-jump { position: fixed; top: 18px; right: 22px; z-index: 2147483600; pointer-events: none;
      background: rgba(14,23,38,.88); color: #fff; font: 600 17px/1 -apple-system, "Helvetica Neue", sans-serif;
      padding: 10px 16px; border-radius: 999px; opacity: 0; transition: opacity .3s; }
    #demo-jump.on { opacity: 1; }
  `;
  function install() {
    if (document.getElementById('demo-cursor')) return;
    const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
    const c = document.createElement('div'); c.id = 'demo-cursor';
    c.innerHTML = '<svg viewBox="0 0 24 24" width="26" height="26"><path d="M3 2l7.5 19 2.6-7.6L21 10.8z" fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    c.style.transform = 'translate(800px, 450px)';
    document.body.appendChild(c);
    document.addEventListener('mousemove', e => { c.style.transform = `translate(${e.clientX}px, ${e.clientY}px)`; }, true);
    document.addEventListener('mousedown', () => { c.classList.remove('click'); void c.offsetWidth; c.classList.add('click'); }, true);
  }
  function scroller() {
    for (const sel of ['[data-testid="stMain"]', '[data-testid="stAppViewContainer"]', '.main']) {
      const el = document.querySelector(sel);
      if (el && el.scrollHeight > el.clientHeight + 4 && getComputedStyle(el).overflowY !== 'visible') return el;
    }
    return document.scrollingElement;
  }
  window.__demo = {
    install,
    showSlide(html) {
      let f = document.getElementById('demo-slide');
      if (!f) { f = document.createElement('iframe'); f.id = 'demo-slide'; document.body.appendChild(f); }
      f.classList.remove('on');
      return new Promise(res => {
        f.onload = () => { requestAnimationFrame(() => { f.classList.add('on'); setTimeout(res, 550); }); };
        f.srcdoc = html;
      });
    },
    slideStep(n) { const f = document.getElementById('demo-slide'); if (f && f.contentWindow.step) f.contentWindow.step(n); },
    hideSlide() {
      const f = document.getElementById('demo-slide'); if (!f) return Promise.resolve();
      f.classList.remove('on');
      return new Promise(res => setTimeout(() => { f.remove(); res(); }, 550));
    },
    // shown after a jump cut, so the viewer knows time was left out and how much
    jump(text) {
      let j = document.getElementById('demo-jump');
      if (!j) { j = document.createElement('div'); j.id = 'demo-jump'; document.body.appendChild(j); }
      j.textContent = text; j.classList.add('on');
      clearTimeout(j._t); j._t = setTimeout(() => j.classList.remove('on'), 2600);
    },
    cursor(show) { const c = document.getElementById('demo-cursor'); if (c) c.style.opacity = show ? 1 : 0; },
    // headless Chrome only sends a screencast frame when something repaints; this invisible
    // 2-pixel heartbeat guarantees the latest screen (a slide that just faded in) is captured
    tick() {
      let b = document.getElementById('demo-beat');
      if (!b) { b = document.createElement('div'); b.id = 'demo-beat'; document.body.appendChild(b);
        Object.assign(b.style, {position: 'fixed', right: '0', bottom: '0', width: '2px', height: '2px',
          zIndex: 2147483647, pointerEvents: 'none'}); }
      b.style.background = b.style.background === 'rgba(0, 0, 0, 0.01)' ? 'rgba(0, 0, 0, 0.02)' : 'rgba(0, 0, 0, 0.01)';
    },
    highlight(x, y, w, h) {
      const d = document.createElement('div'); d.className = 'demo-hl';
      Object.assign(d.style, {left: x + 'px', top: y + 'px', width: w + 'px', height: h + 'px'});
      document.body.appendChild(d); requestAnimationFrame(() => d.classList.add('on'));
    },
    clear() { document.querySelectorAll('.demo-hl').forEach(d => { d.classList.remove('on'); setTimeout(() => d.remove(), 400); }); },
    scrollBy(dy) { scroller().scrollBy({top: dy, behavior: 'smooth'}); },
    scrollTop() { scroller().scrollTo({top: 0, behavior: 'smooth'}); },
    scrollIntoView(el, offset) {
      const s = scroller(); const r = el.getBoundingClientRect();
      const top = (s === document.scrollingElement ? 0 : s.getBoundingClientRect().top);
      s.scrollBy({top: r.top - top - offset, behavior: 'smooth'});
    },
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install); else install();
})();
"""


class Director:
    """Runs the scene steps against the page and keeps the narration timeline."""

    def __init__(
        self, page: Page, voice: Voice, slides: dict[str, str], *, jump_cuts: bool = True
    ) -> None:
        self.page = page
        self.voice = voice
        self.slides = slides
        self.busy_until = 0.0
        self.spoken: list[tuple[float, Clip]] = []  # (wall-clock start, clip)
        self.sink: FrameSink | None = None  # set once capture starts
        self.jump_cuts = jump_cuts

    # -- timing
    def pump(self, seconds: float) -> None:
        while seconds > 0:
            step = min(seconds, 0.4)
            self.page.wait_for_timeout(step * 1000)
            seconds -= step
            if seconds > 0:
                self.page.evaluate("window.__demo && window.__demo.tick()")

    def hold(self) -> None:
        while (left := self.busy_until - time.time()) > 0:
            self.page.evaluate("window.__demo.tick()")
            self.pump(min(left, 0.4))

    def say(self, text: str) -> None:
        self.hold()
        if self.spoken:
            self.pump(GAP)
        clip = self.voice.clip(" ".join(text.split()))
        start = time.time()
        self.spoken.append((start, clip))
        self.busy_until = start + clip.duration

    # -- page
    def idle(self, timeout: float = 240, *, cut: bool = False) -> None:
        """Wait until Streamlit's script has stopped running for 0.8 s (a chat turn reruns twice).

        With ``cut``, a wait that outlasts the narration by JUMP_AFTER seconds is left out of the
        video (a jump cut), and a label states how long the app actually took."""
        state = "() => document.querySelector('[data-testid=stApp]')?.getAttribute('data-test-script-state')"
        began = time.time()
        deadline = began + timeout
        self.pump(0.5)
        quiet_since: float | None = None
        cutting = cut and self.jump_cuts and self.sink is not None
        while time.time() < deadline:
            now = time.time()
            if (
                cutting
                and self.sink is not None
                and self.sink.paused_at is None
                and now - began >= JUMP_AFTER
                and now >= self.busy_until + 0.3
            ):
                self.sink.pause()
            if self.page.evaluate(state) == "running":
                quiet_since = None
            elif quiet_since is None:
                quiet_since = time.time()
            elif time.time() - quiet_since >= 0.8:
                self.pump(0.3)
                if self.sink is not None and self.sink.resume() > 0:
                    took = time.time() - began
                    log(f"jump cut: {took:.0f} s of app time shown as ~{JUMP_AFTER:.0f} s")
                    self.page.evaluate("t => window.__demo.jump(t)", f"⏩ {took:.0f} s later")
                    self.pump(0.2)
                return
            self.pump(0.15)
        if self.sink is not None:
            self.sink.resume()
        raise TimeoutError(f"the app was still running after {timeout:.0f} s")

    def visible(self, text: str, exact: bool = False) -> Locator:
        return self.page.get_by_text(text, exact=exact).filter(visible=True).first

    def glide_to(self, loc: Locator, *, dx: float = 0.5, dy: float = 0.5) -> tuple[float, float]:
        loc.scroll_into_view_if_needed()
        box = loc.bounding_box()
        if not box:
            raise RuntimeError(f"no bounding box for {loc}")
        x, y = box["x"] + box["width"] * dx, box["y"] + box["height"] * dy
        self.page.mouse.move(x, y, steps=22)
        self.pump(0.15)
        return x, y

    def click(self, loc: Locator) -> None:
        x, y = self.glide_to(loc)
        self.page.mouse.click(x, y)

    def tab(self, name: str) -> None:
        self.click(self.page.get_by_role("tab", name=name))
        self.idle()
        self.page.evaluate("window.__demo.scrollTop()")
        self.pump(0.6)

    def chat(self, text: str) -> None:
        box = (
            self.page.locator('textarea[data-testid="stChatInputTextArea"]')
            .filter(visible=True)
            .first
        )
        self.page.evaluate("el => window.__demo.scrollIntoView(el, 420)", box.element_handle())
        self.pump(0.7)
        self.click(box)
        box.press_sequentially(text, delay=32)
        self.pump(0.45)
        box.press("Enter")
        self.idle(cut=True)

    def last_reply(self) -> None:
        msgs = self.page.locator('[data-testid="stChatMessage"]').filter(visible=True)
        self.page.evaluate("el => window.__demo.scrollIntoView(el, 70)", msgs.last.element_handle())
        self.pump(0.9)

    def scroll_to(self, text: str) -> None:
        loc = self.visible(text)
        self.page.evaluate("el => window.__demo.scrollIntoView(el, 80)", loc.element_handle())
        self.pump(0.9)

    def target(self, spec: Any) -> Locator:
        if isinstance(spec, str):
            return self.visible(spec)
        if "css" in spec:  # {css: ..., has_text: ..., nth: -1}: e.g. one expander by its label
            loc = self.page.locator(spec["css"]).filter(visible=True)
            if "has_text" in spec:
                loc = loc.filter(has_text=spec["has_text"])
            n = spec.get("nth", 0)
            return loc.last if n == -1 else loc.nth(n)
        if "testid" in spec:
            loc = self.page.locator(f'[data-testid="{spec["testid"]}"]').filter(visible=True)
            if "near" in spec:  # the first such element after the heading text
                anchor = self.visible(spec["near"])
                loc = anchor.locator(f'xpath=following::*[@data-testid="{spec["testid"]}"]')
                return loc.first
            n = spec.get("nth", 0)
            return loc.last if n == -1 else loc.nth(n)
        loc = self.visible(spec["text"])
        for _ in range(spec.get("up", 0)):
            loc = loc.locator("xpath=..")
        return loc

    def highlight(self, spec: Any) -> None:
        try:
            box = self.target(spec).bounding_box(timeout=4000)
        except Exception:  # a missing target must not stop the recording
            box = None
        if not box:
            log(f"highlight skipped, nothing visible for {spec!r}")
            return
        pad = 8
        x, y = max(box["x"] - pad, 4), max(box["y"] - pad, 4)
        w = min(box["width"] + 2 * pad, VIEW_W - x - 4)
        h = min(box["height"] + 2 * pad, VIEW_H - y - 4)
        self.page.mouse.move(x + w - 18, y + h - 10, steps=18)
        self.page.evaluate("([x, y, w, h]) => window.__demo.highlight(x, y, w, h)", [x, y, w, h])
        self.pump(0.3)

    def board(self, name: str) -> None:
        self.click(
            self.page.locator("label")
            .filter(has_text=re.compile(rf"^{re.escape(name)}$"))
            .filter(visible=True)
            .first
        )
        self.idle()

    def radio(self, label: str) -> None:
        self.click(self.page.locator("label").filter(has_text=label).filter(visible=True).first)
        self.idle()

    def fill(self, label: str, text: str) -> None:
        box = (
            self.page.locator(f'input[aria-label="{label}"], textarea[aria-label="{label}"]')
            .filter(visible=True)
            .first
        )
        self.click(box)
        box.press_sequentially(text, delay=45)
        box.press("Enter")
        self.idle()

    def button(self, label: str) -> None:
        self.click(self.page.get_by_role("button", name=label).filter(visible=True).first)
        self.idle(cut=True)

    def expand(self, label: str) -> None:
        self.click(self.page.locator("summary").filter(has_text=label).filter(visible=True).last)
        self.pump(0.5)

    def slide(self, name: str) -> None:
        self.page.evaluate("window.__demo.clear()")
        self.page.evaluate("window.__demo.cursor(false)")
        self.page.evaluate("html => window.__demo.showSlide(html)", self.slides[name])
        self.page.evaluate("window.__demo.tick()")

    def hide_slide(self) -> None:
        self.page.evaluate("window.__demo.hideSlide()")
        self.page.evaluate("window.__demo.cursor(true)")

    # -- dispatcher
    def run(self, step: dict[str, Any]) -> None:
        ((kind, arg),) = step.items()
        if kind == "say":
            self.say(str(arg))
        elif kind == "hold":
            self.hold()
        elif kind == "wait":
            self.pump(float(arg))
        elif kind == "slide":
            self.slide(arg)
        elif kind == "slide_step":
            self.page.evaluate("n => window.__demo.slideStep(n)", int(arg))
        elif kind == "hide_slide":
            self.hide_slide()
        elif kind == "tab":
            self.tab(arg)
        elif kind == "chat":
            self.chat(arg)
        elif kind == "last_reply":
            self.last_reply()
        elif kind == "expand":
            self.expand(arg)
        elif kind == "scroll_to":
            self.scroll_to(arg)
        elif kind == "scroll_by":
            self.page.evaluate("dy => window.__demo.scrollBy(dy)", int(arg))
            self.pump(0.8)
        elif kind == "highlight":
            self.highlight(arg)
        elif kind == "clear":
            self.page.evaluate("window.__demo.clear()")
            self.pump(0.3)
        elif kind == "board":
            self.board(arg)
        elif kind == "radio":
            self.radio(arg)
        elif kind == "fill":
            self.fill(arg["label"], arg["text"])
        elif kind == "click":
            self.button(arg)
        else:
            raise ValueError(f"unknown step {kind!r}")


# ---------------------------------------------------------------------------------- app server


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def start_app(port: int, *, live_market: bool, live_llm: bool = False) -> subprocess.Popen[bytes]:
    appdata = OUT / "appdata"
    shutil.rmtree(appdata, ignore_errors=True)
    appdata.mkdir(parents=True)
    env = dict(os.environ)
    for key in PAID_KEYS:  # an empty value wins over .env (load_dotenv never overrides)
        env[key] = ""
    file_env = dotenv()
    if live_market:
        for key in ("MARKETDATA_TOKEN", "FRED_API_KEY"):
            env[key] = os.environ.get(key) or file_env.get(key, "")
    if (
        live_llm
    ):  # the live model writes (OpenRouter, config/settings.yaml); market data stays synthetic
        env["OPENROUTER_API_KEY"] = os.environ.get("OPENROUTER_API_KEY") or file_env.get(
            "OPENROUTER_API_KEY", ""
        )
        if not env["OPENROUTER_API_KEY"]:
            raise RuntimeError("--live-llm needs OPENROUTER_API_KEY in the environment or .env")
    env.update(
        OPTIONS_SCOUT_DATA_MODE="fixture",
        OPTIONS_SCOUT_LLM_MODE="live" if live_llm else "fixture",
        OPTIONS_SCOUT_TRACING="",
        OPTIONS_SCOUT_CACHE_DB=str(appdata / "cache.sqlite"),
        OPTIONS_SCOUT_CHECKPOINT_DB=str(appdata / "checkpoints.sqlite"),
        OPTIONS_SCOUT_IV_SNAPSHOT_DB=str(appdata / "iv.sqlite"),
        OPTIONS_SCOUT_TRENDS_DB=str(appdata / "trends.sqlite"),
        OPTIONS_SCOUT_BOTTLENECK_DB=str(appdata / "bottleneck.sqlite"),
    )
    logf = (OUT / "streamlit.log").open("wb")
    proc = subprocess.Popen(
        [
            str(APP_PY),
            "-m",
            "streamlit",
            "run",
            "ui/streamlit_app.py",
            "--server.port",
            str(port),
            "--server.headless",
            "true",
            "--browser.gatherUsageStats",
            "false",
            "--theme.base",
            "light",
            "--client.toolbarMode",
            "minimal",
        ],
        cwd=ROOT,
        env=env,
        stdout=logf,
        stderr=subprocess.STDOUT,
    )
    deadline = time.time() + 120
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/_stcore/health", timeout=2).status_code == 200:
                return proc
        except httpx.HTTPError:
            pass
        if proc.poll() is not None:
            raise RuntimeError(f"Streamlit exited; see {OUT / 'streamlit.log'}")
        time.sleep(0.5)
    proc.terminate()
    raise RuntimeError("Streamlit did not become healthy within 120 s")


def warm_up(browser: Any, port: int, scenes: list[dict[str, Any]]) -> None:
    """Run the cut's first screen once in a separate, unrecorded browser session, so the trend
    store and the knowledge index are built before the camera rolls and the recorded screen shows
    only the live model's own latency. (Bulk extraction on synthetic data is rule-based:
    ``agent/deps.py::extraction_llm``.)"""
    text = next(
        (s["chat"] for sc in scenes for s in sc["steps"] if "chat" in s and "Show me" in s["chat"]),
        None,
    )
    if text is None:
        return
    log("warm-up: one unrecorded screen so the trend store and index are built")
    t0 = time.time()
    ctx = browser.new_context(viewport={"width": VIEW_W, "height": VIEW_H})
    page = ctx.new_page()
    page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
    scout = page.get_by_role("tab", name="Scout")
    scout.wait_for(timeout=180_000)
    scout.click()  # "Check a trade" is the first tab (R1); the chat input lives on Scout
    box = page.locator('textarea[data-testid="stChatInputTextArea"]').filter(visible=True).first
    box.fill(text)
    box.press("Enter")
    state = "() => document.querySelector('[data-testid=stApp]')?.getAttribute('data-test-script-state')"
    deadline = time.time() + 300
    page.wait_for_timeout(1000)
    quiet: float | None = None
    while time.time() < deadline:
        if page.evaluate(state) == "running":
            quiet = None
        elif quiet is None:
            quiet = time.time()
        elif time.time() - quiet >= 2.0:
            break
        page.wait_for_timeout(500)
    else:
        raise TimeoutError("warm-up screen still running after 300 s")
    ctx.close()
    log(f"warm-up done in {time.time() - t0:.0f} s")


# ---------------------------------------------------------------------------------- assembly


def test_count() -> str:
    """The offline suite's passing count from the committed eval report, as "1,597"."""
    rows = json.loads((ROOT / "evals" / "reports" / "latest.json").read_text())
    row = next(r for r in rows if r["name"].startswith("Offline test suite"))
    m = re.match(r"(\d+) passed", row["value"])
    if m is None:
        raise RuntimeError(f"no test count in the eval report: {row['value']!r}")
    return f"{int(m.group(1)):,}"


def trade_figures() -> dict[str, str]:
    """The proof slide's figures, from the committed trade eval (``make trade-eval``)."""
    r = json.loads((ROOT / "evals" / "reports" / "trade_eval.json").read_text())
    real = r["real"]
    ds = real["by_model"]["deepseek/deepseek-v4.1-flash"]
    op = real["by_model"]["anthropic/claude-opus-5.5"]
    return {
        "{{TRADES}}": str(r["trades"]),
        "{{DS_WRONG}}": f"{ds['replies_wrong']} / {ds['replies']}",
        "{{OPUS_WRONG}}": f"{op['replies_wrong']} of {op['replies']}",
        "{{CAUGHT}}": f"{real['wrong_caught']} / {real['wrong']}",
        "{{RIGHT_FLAGGED}}": f"{real['right_flagged']} / {real['right']:,}",
    }


def load_slides(presenter: str, repo: str) -> dict[str, str]:
    data = subprocess.run(
        [str(APP_PY), str(HERE / "compliance_demo.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    result = json.loads(data)
    failed = {f["name"] for f in result["bad"]["failed"]}
    expected = {"check_numbers", "check_education_only", "check_language"}
    if result["bad"]["passed"] or not expected <= failed or not result["good"]["passed"]:
        raise RuntimeError(f"compliance output no longer matches the narration: {result}")
    base = (HERE / "slides" / "base.css").read_text()
    slides = {}
    for path in sorted((HERE / "slides").glob("*.html")):
        html = path.read_text().replace("{{BASE_CSS}}", base)
        html = html.replace("{{PRESENTER}}", presenter).replace("{{REPO}}", repo)
        html = html.replace("{{TESTS}}", test_count())
        for key, value in trade_figures().items():
            html = html.replace(key, value)
        html = html.replace("{{DATA_JSON}}", json.dumps(result))
        slides[path.stem] = html
    return slides


def select(
    scenes: list[dict[str, Any]], cut: str, live: bool, only: set[str]
) -> list[dict[str, Any]]:
    out = []
    for sc in scenes:
        if cut not in sc.get("cuts", ["full"]):
            continue
        when = sc.get("when")
        if (when == "live" and not live) or (when == "offline" and live):
            continue
        if only and sc["id"] not in only:
            continue
        out.append(sc)
    return out


def mix(
    cut: str, video: Path, spoken: list[tuple[float, Clip]], sink: FrameSink, *, captions: bool
) -> Path:
    cues: list[tuple[float, float, str]] = []
    inputs: list[str] = ["-i", str(video)]
    filters: list[str] = []
    labels: list[str] = []
    for i, (start, clip) in enumerate(spoken, 1):
        offset = sink.video_time(start)
        cues += caption_chunks(clip, offset)
        if clip.path is not None:
            inputs += ["-i", str(clip.path)]
            ms = max(int(offset * 1000), 0)
            filters.append(f"[{len(labels) + 1}:a]adelay={ms}|{ms}[a{i}]")
            labels.append(f"[a{i}]")
    srt = OUT / f"{cut}.srt"
    write_srt(srt, cues)
    final = OUT / f"{cut}.mp4"
    vf = "[0:v]copy[v]"
    if captions:
        style = (
            "FontName=Helvetica Neue,FontSize=10,PrimaryColour=&H00FFFFFF,BorderStyle=3,"
            "OutlineColour=&H90101010,Outline=5,Shadow=0,MarginV=14"
        )
        vf = f"[0:v]subtitles={srt.name}:force_style='{style}'[v]"
    if labels:
        audio = (
            ";".join(filters)
            + ";"
            + "".join(labels)
            + f"amix=inputs={len(labels)}:normalize=0:dropout_transition=0,"
            "loudnorm=I=-16:TP=-1.5:LRA=11,apad[aout]"
        )
        graph = vf + ";" + audio
        maps = [
            "-map",
            "[v]",
            "-map",
            "[aout]",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-shortest",
        ]
    else:
        graph = vf
        maps = ["-map", "[v]"]
    cmd = [
        FFMPEG,
        "-y",
        "-loglevel",
        "error",
        *inputs,
        "-filter_complex",
        graph,
        *maps,
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-color_range",
        "tv",
        "-movflags",
        "+faststart",
        final.name,
    ]
    subprocess.run(cmd, cwd=OUT, check=True)
    return final


def record(cut: str, args: argparse.Namespace, voice: Voice, slides: dict[str, str]) -> Path:
    scenes = select(
        yaml.safe_load((HERE / "scenes.yaml").read_text())["scenes"],
        cut,
        args.live_market,
        set(args.only or []),
    )
    lines = [" ".join(str(s["say"]).split()) for sc in scenes for s in sc["steps"] if "say" in s]
    log(f"{cut}: {len(scenes)} scenes, {len(lines)} narration lines")
    # generate (or load) every clip before recording, so a quota error fails early
    for text in lines:
        voice.clip(text)

    # a test run (--only or --no-tts) never overwrites the real cut
    name = cut + ("-test" if (args.only or args.no_tts) else "")
    port = free_port()
    app = start_app(port, live_market=args.live_market, live_llm=args.live_llm)
    silent = OUT / f"{name}.silent.mp4"
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not args.headed)
            if args.live_llm:
                warm_up(browser, port, scenes)
            ctx = browser.new_context(
                viewport={"width": VIEW_W, "height": VIEW_H},
                device_scale_factor=SCALE,
                color_scheme="light",
            )
            ctx.add_init_script(OVERLAY_JS)
            page = ctx.new_page()
            page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
            page.get_by_role("tab", name="Scout").wait_for(timeout=180_000)
            page.wait_for_function(
                "() => !!window.__demo && !!document.getElementById('demo-cursor')"
            )
            director = Director(page, voice, slides, jump_cuts=not args.no_jump_cuts)
            director.idle()
            first = scenes[0]["steps"][0] if scenes else {}
            if "slide" in first:  # open on the first slide, before the first frame
                director.slide(first["slide"])
                director.pump(0.8)
                scenes[0] = {**scenes[0], "steps": scenes[0]["steps"][1:]}

            sink = FrameSink(silent)
            director.sink = sink
            cdp = ctx.new_cdp_session(page)

            def on_frame(params: dict[str, Any]) -> None:
                sink.frame(base64.b64decode(params["data"]), float(params["metadata"]["timestamp"]))
                cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})

            cdp.on("Page.screencastFrame", on_frame)
            cdp.send(
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": 92,
                    "maxWidth": int(VIEW_W * SCALE),
                    "maxHeight": int(VIEW_H * SCALE),
                    "everyNthFrame": 1,
                },
            )
            director.pump(0.5)
            for sc in scenes:
                log(
                    f"scene {sc['id']} (frames received {sink.received}, "
                    f"clock drift {sink.max_drift:.2f} s)"
                )
                for step in sc["steps"]:
                    director.run(step)
                director.hold()
                if os.environ.get("DEMO_VIDEO_DEBUG"):
                    (OUT / "debug").mkdir(exist_ok=True)
                    page.screenshot(path=str(OUT / "debug" / f"{cut}-{sc['id']}.png"))
            director.pump(0.8)
            log(f"{name}: {sink.received} frames received in total")
            cdp.send("Page.stopScreencast")
            director.pump(0.2)
            length = sink.finish()
            browser.close()
    finally:
        app.terminate()
        try:
            app.wait(timeout=15)
        except subprocess.TimeoutExpired:
            app.kill()
    if sink.t0 is None:
        raise RuntimeError("no frames were captured")
    log(f"{cut}: captured {length:.1f} s of video; mixing narration")
    final = mix(name, silent, director.spoken, sink, captions=not args.no_captions)
    silent.unlink(missing_ok=True)
    (OUT / f"{name}.timeline.json").write_text(
        json.dumps(
            [
                {
                    "at": round(sink.video_time(s), 2),
                    "seconds": round(c.duration, 2),
                    "text": c.text,
                }
                for s, c in director.spoken
            ],
            indent=2,
        )
    )
    log(f"{name}: wrote {final.relative_to(ROOT)} ({media_duration(final):.0f} s)")
    return final


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cut", choices=["full", "short", "both"], default="both")
    ap.add_argument("--no-tts", action="store_true", help="silent dry run with estimated timings")
    ap.add_argument(
        "--no-captions",
        action="store_true",
        help="do not burn captions in (the .srt is still written)",
    )
    ap.add_argument(
        "--live-market",
        action="store_true",
        help="live MarketData scene with MARKETDATA_TOKEN from .env (spends MarketData credits)",
    )
    ap.add_argument(
        "--live-llm",
        action="store_true",
        help="the live model writes the replies (OPENROUTER_API_KEY from .env; spends LLM credits)",
    )
    ap.add_argument(
        "--max-chars",
        type=int,
        default=9000,
        help="refuse to send more than this many new characters to ElevenLabs in one run",
    )
    ap.add_argument("--presenter", default="", help="name shown on the title and closing slides")
    ap.add_argument("--repo", default="", help="repository URL shown on the closing slide")
    ap.add_argument("--only", nargs="*", help="record only these scene ids (for testing)")
    ap.add_argument("--headed", action="store_true", help="show the browser while recording")
    ap.add_argument(
        "--no-jump-cuts",
        action="store_true",
        help="keep every second of the app's waits (by default a long wait is cut and labelled)",
    )
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    voice = Voice(enabled=not args.no_tts)
    cuts = ["full", "short"] if args.cut == "both" else [args.cut]
    all_scenes = yaml.safe_load((HERE / "scenes.yaml").read_text())["scenes"]
    new_chars = 0
    seen: set[str] = set()
    for cut in cuts:
        for sc in select(all_scenes, cut, args.live_market, set(args.only or [])):
            for step in sc["steps"]:
                if "say" in step:
                    text = " ".join(str(step["say"]).split())
                    if text not in seen and voice.enabled and not voice.cached(text):
                        new_chars += len(text)
                    seen.add(text)
    log(
        f"narration: {len(seen)} lines; {new_chars} characters not yet cached"
        + ("" if voice.enabled else " (no TTS in this run)")
    )
    if new_chars > args.max_chars:
        log(f"refusing: {new_chars} > --max-chars {args.max_chars}")
        return 2

    slides = load_slides(args.presenter, args.repo)
    for cut in cuts:
        record(cut, args, voice, slides)
    return 0


if __name__ == "__main__":
    sys.exit(main())
