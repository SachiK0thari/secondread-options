"""R3: the trade eval's offline parts (no network): the checker never rejects a right figure,
catches labelled mistakes, and the held-out parse set is well formed."""

from __future__ import annotations

import json

import pytest
from evals import trade_baseline as tb
from evals import trade_eval as te

from options_scout.config import AppConfig, get_config


@pytest.fixture(scope="module")
def cfg() -> AppConfig:
    return get_config()


def test_the_full_set_keeps_the_pilot_and_reaches_two_hundred(cfg: AppConfig) -> None:
    trades = tb.make_trades()
    assert len(trades) >= 200 and len({t.id for t in trades}) == len(trades)
    assert [t.id for t in trades[: tb.PILOT_SIZE]] == [f"trade-{i:02d}" for i in range(1, 21)]
    assert {t.strategy for t in trades} == {"short_put", "covered_call", "long_call"}


def test_every_right_figure_of_every_trade_passes_the_checker(cfg: AppConfig) -> None:
    rejected = []
    for t in tb.make_trades():
        payload = te.payload_of(t, cfg)
        for field, want in tb.gold(t).items():
            if want is not None and te.check_figure(field, t.strategy, want, payload, cfg):
                rejected.append((t.id, field, want))
    assert rejected == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_loss", 59.4),  # the per-share figure, equal to this put's breakeven
        ("max_loss", -11880),  # sign
        ("breakeven", 60.6),  # strike + premium: the call's breakeven, not the put's
        ("annualized_return_pct", 0.1152),  # a fraction, not a percent
        ("basis_per_share", 5940),  # per share x 100
    ],
)
def test_labelled_mistakes_are_caught(cfg: AppConfig, field: str, value: float) -> None:
    t = tb.make_trades()[0]  # 2 NKE 60 puts at 0.60
    assert te.check_figure(field, t.strategy, value, te.payload_of(t, cfg), cfg)


def test_the_held_out_parse_set_is_well_formed() -> None:
    rows = te.parse_rows()
    assert len(rows) == 80 and len({r["id"] for r in rows}) == 80
    for r in rows:
        assert set(r["gold"]) <= set(te.PARSE_FIELDS), r["id"]
        assert r["gold"].get("strategy") in (None, "short_put", "covered_call", "long_call")


def test_parse_scoring_counts_fields_and_exact_messages() -> None:
    rows = [{"id": "x", "message": "m", "gold": {"ticker": "NKE", "strike": 60}}]
    good = te.score_parse(rows, [{"ticker": "NKE", "strike": 60.0}])
    assert good["exact"] == 1 and good["per_field"]["strike"] == [1, 1]
    bad = te.score_parse(rows, [{"ticker": "NKE", "strike": 65.0}])
    assert bad["exact"] == 0 and bad["misses"][0]["wrong"][0]["field"] == "strike"
    assert json.dumps(bad)  # serialisable for the report


def test_the_dev_parse_set_is_well_formed_and_apart_from_the_held_out_set() -> None:
    dev = te.parse_rows(te.DEV_PARSE_SET)
    assert len({r["id"] for r in dev}) == len(dev) >= 30
    held_out = {" ".join(r["message"].lower().split()) for r in te.parse_rows()}
    for r in dev:
        assert set(r["gold"]) == set(te.PARSE_FIELDS), r["id"]
        assert r["unsupported"] in (None, "long_put", "uncovered_call"), r["id"]
        assert r["unsupported"] is None or r["gold"]["strategy"] is None, r["id"]
        assert " ".join(r["message"].lower().split()) not in held_out, r["id"]
    kinds = [r["unsupported"] for r in dev]
    assert kinds.count("long_put") >= 5 and kinds.count("uncovered_call") >= 5


def test_turned_away_counts_both_directions() -> None:
    rows = [
        {"id": "a", "message": "m", "unsupported": "long_put", "gold": {}},
        {"id": "b", "message": "m", "unsupported": None, "gold": {}},
        {"id": "c", "message": "m", "unsupported": "uncovered_call", "gold": {}},
    ]
    parsed = [
        {"option_type": "put", "side": "buy"},  # turned away: right
        {"option_type": "put", "side": "buy"},  # turned away: wrong
        {"error": "TimeoutError"},  # a failed parse turns nothing away
    ]
    ta = te.turned_away(rows, parsed)
    assert ta["caught"] == [1, 2] and ta["wrongly"] == [1, 1]
    assert [m["id"] for m in ta["misses"]] == ["b", "c"]
