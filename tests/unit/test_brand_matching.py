"""W32: brand aliases that are ordinary English words need context before they become mentions."""

from __future__ import annotations

from pathlib import Path

import pytest

from options_scout.config import AppConfig, load_config
from options_scout.llm.rules import RuleBasedExtractor
from options_scout.social.adapters.sec import SECAdapter
from options_scout.social.resolution import BrandMap, Resolver


@pytest.fixture(scope="module")
def cfg() -> AppConfig:
    return load_config(Path(__file__).resolve().parents[2])


@pytest.fixture(scope="module")
def brand_map(cfg: AppConfig) -> BrandMap:
    return BrandMap.load(cfg.paths.brand_map)


@pytest.fixture(scope="module")
def extractor(brand_map: BrandMap) -> RuleBasedExtractor:
    return RuleBasedExtractor(brand_map)


@pytest.fixture(scope="module")
def resolver(brand_map: BrandMap, cfg: AppConfig) -> Resolver:
    sec = SECAdapter("fixture", cfg.paths.fixtures_dir / "sec_company_tickers.json")
    return Resolver(brand_map, sec, None)


def _names(extractor: RuleBasedExtractor, text: str) -> set[str]:
    return {e.name for e in extractor.extract("p", text, False).entities}


@pytest.mark.parametrize(
    "text",
    [
        "The tide came in fast",
        "He beats me at chess",
        "cod and chips",
        "the dunks in last night's game",
        "a native New Yorker",
        # capitalised but sentence-initial, or capitalised with no context word nearby
        "Tide was out when we got to the beach.",
        "We watched the Beats from the balcony all night.",
        "My uncle is a Native of Ohio and hates the cold.",
        "Coach said we run drills again tomorrow.",
        "Our team hit the Target for the quarter.",
    ],
)
def test_ordinary_english_produces_no_entity(extractor: RuleBasedExtractor, text: str) -> None:
    assert _names(extractor, text) == set()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("bought Tide pods at Target", {"Tide", "Target"}),
        ("Just ordered some Beats headphones for the gym", {"Beats"}),
        ("finally picked up the new Coach bag I wanted", {"Coach"}),
        ("grinding ranked in CoD all weekend, new season is great", {"Call of Duty"}),
        ("copped a pair of Dunks in the panda colorway", {"Nike"}),
        ("switched to Native deodorant and never going back", {"Native"}),
    ],
)
def test_brand_with_context_still_matches(
    extractor: RuleBasedExtractor, text: str, expected: set[str]
) -> None:
    assert _names(extractor, text) == expected


def test_unambiguous_aliases_still_match_lowercase(extractor: RuleBasedExtractor) -> None:
    assert _names(extractor, "my hoka cliftons and tide pods arrived") == {"HOKA", "Tide"}


def test_ambiguous_flags_load_from_yaml(tmp_path: Path) -> None:
    path = tmp_path / "brands.yaml"
    path.write_text(
        """
brands:
- brand: Tide
  ambiguous: true
  context: [detergent, laundry]
  aliases:
  - Tide Pods
  - {alias: Pods, ambiguous: true}
  company: P&G
  ticker: PG
""",
        encoding="utf-8",
    )
    b = BrandMap.load(path).brands[0]
    assert b.aliases == ("Tide Pods", "Pods")
    assert b.ambiguous == frozenset({"Tide", "Pods"})
    assert b.context == ("detergent", "laundry")


def test_containment_lookup_skips_ambiguous_aliases(brand_map: BrandMap) -> None:
    assert brand_map.lookup("tide came in fast") is None
    assert brand_map.lookup("native new yorker") is None
    # an exact name still resolves (the caller already decided it is the brand)
    tide = brand_map.lookup("Tide")
    assert tide is not None and tide.ticker == "PG"
    # and an unambiguous alias inside a longer name still does
    pods = brand_map.lookup("tide pods 42 count")
    assert pods is not None and pods.brand == "Tide"


def test_fuzzy_sec_needs_an_exact_token_for_one_word_names(resolver: Resolver) -> None:
    out = resolver.resolve("Square")
    assert out.ticker is None, f"Square resolved to {out.ticker} ({out.company_name})"
    assert out.method == "unresolved"


@pytest.mark.parametrize(("name", "ticker"), [("Apple", "AAPL"), ("Visa", "V"), ("Block", "XYZ")])
def test_fuzzy_sec_keeps_exact_one_word_names(resolver: Resolver, name: str, ticker: str) -> None:
    assert resolver.resolve(name).ticker == ticker
