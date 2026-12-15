"""Concurrent eval calls (evals/parallel.py): same results in the same order as a sequential run,
a spend cap that holds across threads, and a failure that stops the calls not yet started."""

from __future__ import annotations

import importlib.util
import json
import random
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from evals import parallel
from evals import trade_baseline as tb
from evals import trade_eval as te
from evals.parallel import BudgetExceededError, SpendCap, cap_spend, pmap

from options_scout.config import get_config
from options_scout.core.models import TokenUsage
from options_scout.llm import rules
from options_scout.llm.client import LLMClient, RuleBasedProvider

ROOT = Path(__file__).resolve().parents[2]
OPUS = "anthropic/claude-opus-5.5"


# ----------------------------------------------------------------------------------- pmap
def test_pmap_keeps_input_order_when_calls_finish_out_of_order() -> None:
    def slow(i: int) -> int:
        time.sleep(random.uniform(0, 0.01))
        return i * i

    assert pmap(slow, range(40), workers=8) == [i * i for i in range(40)]


def test_pmap_runs_calls_at_once() -> None:
    in_flight = peak = 0
    lock = threading.Lock()

    def call(_: int) -> None:
        nonlocal in_flight, peak
        with lock:
            in_flight += 1
            peak = max(peak, in_flight)
        time.sleep(0.02)
        with lock:
            in_flight -= 1

    pmap(call, range(16), workers=4)
    assert peak == 4


def test_one_worker_runs_in_the_calling_thread() -> None:
    caller = threading.get_ident()
    assert set(pmap(lambda _: threading.get_ident(), range(5), workers=1)) == {caller}


def test_the_default_comes_from_set_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parallel, "WORKERS", 1)
    caller = threading.get_ident()
    assert set(pmap(lambda _: threading.get_ident(), range(5))) == {caller}
    parallel.set_workers(0)  # floors at one
    assert parallel.WORKERS == 1


def test_a_failure_is_raised_in_input_order_and_cancels_calls_not_started() -> None:
    started: list[int] = []
    lock = threading.Lock()

    def call(i: int) -> int:
        with lock:
            started.append(i)
        if i in (3, 5):
            raise ValueError(f"row {i}")
        time.sleep(0.01)
        return i

    with pytest.raises(ValueError, match="row 3"):
        pmap(call, range(200), workers=2)
    assert len(started) < 200


# ------------------------------------------------------------------------------ spend cap
class _Priced:
    name = "fake"

    def __init__(self, cost: float) -> None:
        self.cost = cost

    def complete(self, **_: Any) -> tuple[str, TokenUsage]:
        time.sleep(0.001)
        return "ok", TokenUsage(model="m", task="t", cost_usd=self.cost)


def test_the_cap_counts_every_thread_and_refuses_past_it() -> None:
    cap = SpendCap(_Priced(0.01), max_usd=1.0)
    pmap(lambda _: cap.complete(task="t"), range(50), workers=8)
    assert cap.calls == 50 and cap.spent == pytest.approx(0.50)
    with pytest.raises(BudgetExceededError):
        pmap(lambda _: cap.complete(task="t"), range(100), workers=8)
    # in-flight calls finish, so the cap is passed by fewer than one call per worker
    assert 1.0 <= cap.spent < 1.0 + 8 * 0.01 + 1e-9
    assert cap.refused >= 1


def test_cap_spend_sits_between_the_client_and_its_provider() -> None:
    cfg = get_config()
    llm = LLMClient(cfg, RuleBasedProvider(rules.handlers(cfg)), "live", cfg.settings.llm.active)
    cap = cap_spend(llm, 0.0)
    assert llm.provider is cap and cap.name == "rule_based"
    with pytest.raises(BudgetExceededError):
        llm.route_message("what is a covered call?", has_report=False)


# ------------------------------------------------- run_evals: same report, sequential or not
class _ShuffledRules:
    """The rule-based answers, from threads that finish in a random order."""

    name = "openrouter"

    def __init__(self) -> None:
        self.rules = RuleBasedProvider(rules.handlers(get_config()))

    def complete(self, **kw: Any) -> tuple[Any, TokenUsage]:
        time.sleep(random.uniform(0, 0.002))
        out, _ = self.rules.complete(**kw)
        return out, TokenUsage(model="fake", task=kw["task"], cost_usd=0.0001)


@pytest.fixture(scope="module")
def run_evals() -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("run_evals_par", ROOT / "evals/run_evals.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_evals_par"] = mod
    spec.loader.exec_module(mod)
    yield mod
    sys.modules.pop("run_evals_par", None)


def _sections(mod: ModuleType, workers: int, tmp: Path) -> list[Any]:
    cfg = get_config()
    llm = LLMClient(cfg, _ShuffledRules(), "live", cfg.settings.llm.active)
    parallel.set_workers(workers)
    res = mod.Results()
    mod.eval_extraction(res, cfg, llm)
    mod.eval_profile(res, cfg, llm)
    mod.eval_injection(res, cfg, llm)
    mod.eval_routing(res, llm)
    mod.eval_news(res, llm)
    mod.eval_bottleneck(res, cfg, llm)
    return [(m.section, m.name, m.value, m.test, m.status, m.detail) for m in res.metrics]


def test_run_evals_rows_are_the_same_sequential_or_concurrent(
    run_evals: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_evals, "REPORTS", tmp_path)  # injection_llm.json goes here
    monkeypatch.setattr(run_evals, "LLM_REPEATS", 2)
    monkeypatch.setattr(parallel, "WORKERS", parallel.WORKERS)  # restored after the test
    sequential = _sections(run_evals, 1, tmp_path)
    concurrent = _sections(run_evals, 8, tmp_path)
    assert concurrent == sequential
    assert any("(LLM" in row[1] or "LLM " in row[1] for row in sequential)


# ------------------------------------------------------- trade eval: baseline and parser
def _fake_ask(model: str, prompt: str, key: str) -> tuple[str, float, dict[str, Any]]:
    time.sleep(random.uniform(0, 0.003))
    reply = '```json\n{"max_loss": 1}\n```'
    return reply, 0.01, {"prompt_tokens": 10, "completion_tokens": 5}


@pytest.fixture
def offline_baseline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-0000")
    monkeypatch.setattr(tb, "ask", _fake_ask)
    monkeypatch.setattr(tb, "REPORT_JSON", tmp_path / "trade_baseline.json")
    monkeypatch.setattr(parallel, "WORKERS", parallel.WORKERS)
    return tmp_path / "trade_baseline.json"


def test_baseline_replies_are_saved_in_set_order_whatever_the_workers(
    offline_baseline: Path,
) -> None:
    trades = tb.make_trades(30)
    saved = []
    for workers in (1, 6):
        parallel.set_workers(workers)
        baseline: dict[str, Any] = {}
        spent = te.run_live_baseline(trades, baseline, 10.0, {OPUS: 12})
        saved.append(json.loads(offline_baseline.read_text()))
        assert spent == pytest.approx(0.01 * (30 + 12))
    a, b = saved
    assert a["results"] == b["results"]
    ids = [t.id for t in trades]
    for model, rows in a["results"].items():
        assert [r["id"] for r in rows] == ids[: len(rows)], model
    assert len(a["results"][OPUS]) == 12


def test_baseline_stops_at_the_cap_with_every_thread_counted(offline_baseline: Path) -> None:
    parallel.set_workers(6)
    baseline: dict[str, Any] = {}
    spent = te.run_live_baseline(tb.make_trades(40), baseline, 0.2)
    assert 0.2 <= spent < 0.2 + 6 * 0.01 + 1e-9
    assert "stopped" in baseline
    on_file = json.loads(offline_baseline.read_text())
    assert sum(len(v) for v in on_file["results"].values()) == round(spent / 0.01)


def test_ask_backs_off_and_honours_retry_after() -> None:
    import httpx

    def err(status: int, headers: dict[str, str]) -> httpx.HTTPStatusError:
        req = httpx.Request("POST", tb.OPENROUTER_URL)
        res = httpx.Response(status, headers=headers, request=req)
        return httpx.HTTPStatusError("rate limited", request=req, response=res)

    assert [tb.retry_delay(i, ValueError()) for i in range(4)] == [2, 4, 8, 16]
    assert tb.retry_delay(0, err(429, {"retry-after": "7"})) == 7
    assert tb.retry_delay(0, err(429, {"retry-after": "900"})) == 60
    assert tb.retry_delay(1, err(429, {"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"})) == 4
    assert tb.retry_delay(9, err(500, {})) == 60
