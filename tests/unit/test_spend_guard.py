"""D6: the LLM spend guard on a hosted demo.

The operator pays for every visitor's model calls. On a hosted demo with a live model each call
is charged to a per-day ledger: one browser session may spend ``per_session_usd`` a day and the
whole deployment ``daily_usd``. Past either, the call goes to the rule-based stand-in instead (the
same path the app takes when a live reply fails Compliance), and the next day starts afresh.
No network: the "live" provider here is a fake that reports a fixed cost per call.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from options_scout.config import AppConfig, load_config
from options_scout.core.models import TokenUsage
from options_scout.llm.client import LLMClient, OpenRouterProvider, RuleBasedProvider
from options_scout.llm.spend import (
    BudgetedProvider,
    SpendLedger,
    current_scope,
    set_scope,
    spend_scope,
)

ROOT = Path(__file__).resolve().parents[2]


class _Reply(BaseModel):
    text: str


class _FakeLive:
    """Stands in for OpenRouter: answers every call and reports ``cost`` dollars for it."""

    name = "openrouter"

    def __init__(self, cost: float) -> None:
        self.cost = cost
        self.calls = 0

    def complete(self, *, task: str, model: str, schema: type[Any], **_: Any) -> Any:
        self.calls += 1
        return schema(text="live"), TokenUsage(model=model, task=task, cost_usd=self.cost)


class _FakeRules:
    name = "rule_based"

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, *, task: str, schema: type[Any], **_: Any) -> Any:
        self.calls += 1
        return schema(text="rules"), TokenUsage(model="rule_based", task=task)


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 18, 15, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def _ledger(
    tmp_path: Path, clock: _Clock, *, daily: float = 1.0, session: float = 0.5
) -> SpendLedger:
    return SpendLedger(
        tmp_path / "spend.sqlite", daily_usd=daily, per_session_usd=session, clock=clock
    )


def _call(provider: BudgetedProvider) -> str:
    out, _ = provider.complete(
        task="explain_trade", model="m", system="s", user="u", schema=_Reply, max_tokens=10
    )
    return str(out.text)


# ------------------------------------------------------------------ the ledger
def test_session_cap_trips_at_the_configured_amount(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, _Clock(), session=0.5)
    for _ in range(4):
        ledger.record("a", 0.1)
    assert ledger.blocked("a") is None  # $0.40 of $0.50
    ledger.record("a", 0.1)
    assert ledger.blocked("a") == "session"
    assert ledger.blocked("b") is None, "another browser session keeps its own budget"


def test_daily_ceiling_trips_for_everyone(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, _Clock(), daily=1.0, session=0.5)
    for scope in ("a", "b", "c"):
        ledger.record(scope, 0.34)
    assert ledger.blocked("d") == "daily"
    assert ledger.blocked(None) == "daily", "calls with no session (API, MCP) are capped too"


def test_calls_without_a_session_count_only_against_the_daily_ceiling(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, _Clock(), daily=1.0, session=0.5)
    ledger.record(None, 0.6)
    assert ledger.blocked(None) is None
    assert ledger.blocked("a") is None
    assert ledger.spent_today() == pytest.approx(0.6)


def test_budgets_reset_the_next_day(tmp_path: Path) -> None:
    clock = _Clock()
    ledger = _ledger(tmp_path, clock, daily=1.0, session=0.5)
    ledger.record("a", 1.0)
    assert ledger.blocked("a") == "daily"
    clock.now += timedelta(days=1)
    assert ledger.blocked("a") is None
    assert ledger.spent_today() == 0.0


def test_the_ledger_survives_a_restart(tmp_path: Path) -> None:
    """Counts live in SQLite on the data volume, so a container restart does not reset them."""
    clock = _Clock()
    _ledger(tmp_path, clock).record("a", 0.5)
    assert _ledger(tmp_path, clock).blocked("a") == "session"


def test_concurrent_sessions_lose_no_spend(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, _Clock(), daily=100.0, session=100.0)

    def spend(scope: str) -> None:
        for _ in range(25):
            ledger.record(scope, 0.01)

    threads = [threading.Thread(target=spend, args=(f"s{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert ledger.spent_today() == pytest.approx(1.0)


def test_negative_limits_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _ledger(tmp_path, _Clock(), daily=-1.0)


# ------------------------------------------------------------------ the provider wrapper
def test_under_budget_the_live_model_answers_and_is_charged(tmp_path: Path) -> None:
    live, rules = _FakeLive(cost=0.01), _FakeRules()
    ledger = _ledger(tmp_path, _Clock())
    provider = BudgetedProvider(live, rules, ledger)
    with spend_scope("a"):
        assert _call(provider) == "live"
    assert live.calls == 1 and rules.calls == 0
    assert ledger.spent_today() == pytest.approx(0.01)


def test_over_budget_the_rule_based_stand_in_answers_and_the_model_is_not_called(
    tmp_path: Path,
) -> None:
    live, rules = _FakeLive(cost=0.2), _FakeRules()
    provider = BudgetedProvider(live, rules, _ledger(tmp_path, _Clock(), session=0.5))
    with spend_scope("a"):
        answers = [_call(provider) for _ in range(5)]
    assert answers == ["live", "live", "live", "rules", "rules"]
    assert live.calls == 3, "the third call takes the session past $0.50; nothing after it"
    with spend_scope("b"):
        assert _call(provider) == "live"


def test_the_wrapper_reports_the_live_provider_name(tmp_path: Path) -> None:
    provider = BudgetedProvider(_FakeLive(0.0), _FakeRules(), _ledger(tmp_path, _Clock()))
    assert provider.name == "openrouter"


# ------------------------------------------------------------------ the session scope
def test_spend_scope_sets_and_restores() -> None:
    assert current_scope() is None
    with spend_scope("a"):
        assert current_scope() == "a"
    assert current_scope() is None


def test_set_scope_for_a_streamlit_script_run() -> None:
    import contextvars

    def run() -> str | None:
        set_scope("browser-session")
        return current_scope()

    assert contextvars.copy_context().run(run) == "browser-session"


def test_the_scope_reaches_langgraph_worker_threads(tmp_path: Path) -> None:
    """LangGraph runs sync nodes on a thread pool; the session scope must follow them there."""
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph

    class S(TypedDict):
        seen: str

    def node(_: S) -> S:
        return {"seen": str(current_scope())}

    g = StateGraph(S)
    g.add_node("n", node)
    g.add_edge(START, "n")
    g.add_edge("n", END)
    with spend_scope("browser-session"):
        out = g.compile().invoke({"seen": ""})
    assert out["seen"] == "browser-session"


# ------------------------------------------------------------------ config and wiring
def _with(cfg: AppConfig, **settings: Any) -> AppConfig:
    return cfg.model_copy(update={"settings": cfg.settings.model_copy(update=settings)})


@pytest.fixture
def cfg(tmp_path: Path) -> AppConfig:
    base = load_config(ROOT)
    paths = base.settings.paths.model_copy(update={"spend_db": tmp_path / "spend.sqlite"})
    return _with(base, paths=paths)


def test_settings_carry_the_limits(cfg: AppConfig) -> None:
    guard = cfg.settings.llm.spend_guard
    assert guard.daily_usd == pytest.approx(1.0)
    assert guard.per_session_usd == pytest.approx(0.5)
    assert guard.per_session_usd <= guard.daily_usd


def test_spend_db_path_can_be_overridden(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OPTIONS_SCOUT_SPEND_DB", str(tmp_path / "x.sqlite"))
    assert load_config(ROOT).settings.paths.spend_db == tmp_path / "x.sqlite"


def test_a_hosted_demo_with_a_live_model_is_guarded(
    monkeypatch: pytest.MonkeyPatch, cfg: AppConfig
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-not-a-real-key")  # no call is made
    client = LLMClient.from_config(_with(cfg, hosted_demo=True), mode="live")
    assert isinstance(client.provider, BudgetedProvider)
    assert isinstance(client.provider.live, OpenRouterProvider)
    assert isinstance(client.provider.fallback, RuleBasedProvider)
    assert client.is_live


def test_a_local_live_run_is_not_guarded(monkeypatch: pytest.MonkeyPatch, cfg: AppConfig) -> None:
    """Live evals and local use are the operator's own spend; the guard is for visitors."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-not-a-real-key")
    client = LLMClient.from_config(_with(cfg, hosted_demo=False), mode="live")
    assert isinstance(client.provider, OpenRouterProvider)


def test_a_hosted_demo_in_fixture_mode_needs_no_guard(cfg: AppConfig) -> None:
    client = LLMClient.from_config(_with(cfg, hosted_demo=True), mode="fixture")
    assert not isinstance(client.provider, BudgetedProvider)


def test_an_answer_past_the_cap_is_labelled_rule_based(
    monkeypatch: pytest.MonkeyPatch, cfg: AppConfig
) -> None:
    """The client marks a model-written narrative by the usage's model; a stand-in's answer must
    not be labelled as the model's after the guard switched it over."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-not-a-real-key")
    client = LLMClient.from_config(_with(cfg, hosted_demo=True), mode="live")
    assert isinstance(client.provider, BudgetedProvider)
    client.provider.ledger.record(None, 5.0)  # the day's ceiling is spent
    with spend_scope("a"):
        trade = client.parse_trade("sell 1 KO 60 put for 1.20, 30 days", today="2026-12-18")
    assert trade is not None
    assert client.usage[-1].model == "rule_based"
    assert client.usage[-1].cost_usd == 0.0


def test_the_notice_names_the_reason_and_is_silent_under_budget(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, _Clock(), daily=1.0, session=0.5)
    provider = BudgetedProvider(_FakeLive(0.0), _FakeRules(), ledger)
    assert provider.notice("a") is None
    ledger.record("a", 0.5)
    session_notice = provider.notice("a")
    assert session_notice is not None and "This session" in session_notice
    ledger.record("b", 0.5)
    daily_notice = provider.notice("c")
    assert daily_notice is not None and "00:00 UTC" in daily_notice
    for text in (session_notice, daily_notice):
        assert "Compliance" in text, "the visitor is told the answer is still checked"
