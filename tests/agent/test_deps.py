"""Which LLM client each dependency gets.

On synthetic market data the trend scout and the bottleneck classifier read thousands of
generated posts and filings. Sending each batch to the live model took over 20 minutes for one
screen (W-T4), so on synthetic data they extract with the rule-based client. The live model still
writes every reply and narrative.
"""

from __future__ import annotations

import pytest

from options_scout.agent.deps import Deps, extraction_llm
from options_scout.bottleneck.engine import BottleneckStore
from options_scout.config import load_config
from options_scout.llm.client import LLMClient
from tests.conftest import REPO_ROOT


@pytest.fixture
def live_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPTIONS_SCOUT_LLM_MODE", "live")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")  # never called: nothing runs here


def test_on_synthetic_data_extraction_is_rule_based_and_writing_is_live(
    live_llm_env: None, tmp_path_factory: pytest.TempPathFactory
) -> None:
    cfg = load_config(REPO_ROOT)
    assert cfg.settings.data_mode == "fixture"
    deps = Deps.from_config(cfg)
    assert deps.llm.is_live
    assert deps.scout is not None
    assert not deps.scout.llm.is_live
    deps.bottleneck_store = BottleneckStore(tmp_path_factory.mktemp("bn") / "bottlenecks.sqlite")
    assert not deps.bottleneck().llm.is_live


def test_on_live_data_extraction_uses_the_live_model(live_llm_env: None) -> None:
    cfg = load_config(REPO_ROOT)
    live_cfg = cfg.model_copy(
        update={"settings": cfg.settings.model_copy(update={"data_mode": "live"})}
    )
    llm = LLMClient.from_config(live_cfg)
    assert llm.is_live
    assert extraction_llm(live_cfg, llm) is llm


def test_without_a_live_model_nothing_changes() -> None:
    cfg = load_config(REPO_ROOT)
    llm = LLMClient.from_config(cfg)
    assert not llm.is_live
    assert extraction_llm(cfg, llm) is llm
