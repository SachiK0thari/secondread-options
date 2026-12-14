"""Entity → ticker resolution (4.4): brand map → fuzzy SEC → optional LLM, all SEC-validated."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml
from rapidfuzz import fuzz, process

from options_scout.core.models import Materiality, TickerResolution
from options_scout.data.cache import SQLiteCache
from options_scout.social.adapters.sec import SECAdapter

log = logging.getLogger(__name__)

_SUFFIXES = re.compile(
    r"\b(inc|corp|corporation|co|company|ltd|plc|holdings?|group|the|llc|sa|nv|ag|lp|l\.p\.)\b\.?",
    re.IGNORECASE,
)
FUZZY_MIN_SCORE = 92  # conservative: a wrong ticker is worse than a miss
FUZZY_SHORT_MIN_SCORE = 97  # W32: names of six characters or fewer ("Square" → "Csquare")
FUZZY_SHORT_LEN = 6

# W32: an ambiguous alias (a brand that is also an ordinary word: Tide, Beats, Coach) counts in
# free text only when a context word sits near it. These words count for every brand; the
# brand's own ``context`` list in the brand map adds its product nouns.
GENERIC_CONTEXT: tuple[str, ...] = (
    "bought", "buy", "buying", "ordered", "purchased", "picked up", "pre-ordered", "preordered",
    "copped", "grabbed", "snagged", "haul", "restock", "in stock", "on sale", "coupon", "cart",
    "store", "shop", "shopping", "brand", "product",
)  # fmt: skip
CONTEXT_WINDOW = 80  # characters either side of the match


@dataclass(frozen=True)
class Brand:
    brand: str
    aliases: tuple[str, ...]
    company: str
    ticker: str | None
    materiality: Materiality
    sector: str
    type: str
    wikipedia: str | None
    google_trends: str | None = None  # search keyword override; default is the brand name
    # W32: names (brand or alias) that are also ordinary English words, and the brand's own
    # context words (product nouns) that let such a name count in free text
    ambiguous: frozenset[str] = frozenset()
    context: tuple[str, ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        return (self.brand, *self.aliases)


@dataclass(frozen=True)
class AliasPattern:
    """One alias of one brand, compiled for the rule-based extractor."""

    pattern: re.Pattern[str]
    brand: Brand
    ambiguous: bool
    context: re.Pattern[str] | None = None

    def hit(self, text: str) -> bool:
        """An unambiguous alias matches anywhere, any case. An ambiguous one needs a match that
        is capitalised ("Tide", "the Gap"), not the first word of a sentence, and has a context
        word within ``CONTEXT_WINDOW`` characters ("bought Tide pods" yes, "The tide came in"
        no)."""
        if not self.ambiguous:
            return self.pattern.search(text) is not None
        for m in self.pattern.finditer(text):
            if not any(c.isupper() for c in m.group(0)) or _sentence_initial(text, m.start()):
                continue
            lo, hi = max(0, m.start() - CONTEXT_WINDOW), m.end() + CONTEXT_WINDOW
            around = text[lo : m.start()] + " " + text[m.end() : hi]
            if self.context is not None and self.context.search(around):
                return True
        return False


def _sentence_initial(text: str, start: int) -> bool:
    before = text[:start].rstrip(" \t\"'([*_-")
    return not before or before[-1] in ".!?:\n"


def _context_pattern(brand: Brand) -> re.Pattern[str]:
    words = sorted({*GENERIC_CONTEXT, *brand.context}, key=len, reverse=True)
    alt = "|".join(re.escape(w) for w in words)
    return re.compile(rf"(?<![\w])(?:{alt})(?:s|es)?(?![\w])", re.IGNORECASE)


def _alias_entry(a: object) -> tuple[str, bool]:
    """An alias is a plain string or ``{alias: <name>, ambiguous: true}``."""
    if isinstance(a, dict):
        return str(a["alias"]), bool(a.get("ambiguous", False))
    return str(a), False


class BrandMap:
    def __init__(self, brands: list[Brand]) -> None:
        self.brands = brands
        self._index: dict[str, Brand] = {}
        self._ambiguous: set[str] = set()  # normalised ambiguous names (no containment match)
        for b in brands:
            for n in b.names:
                self._index.setdefault(_norm(n), b)
            self._ambiguous.update(_norm(n) for n in b.ambiguous)

    @classmethod
    def load(cls, path: Path) -> BrandMap:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        brands: list[Brand] = []
        for item in raw.get("brands", []):
            entries = [_alias_entry(a) for a in item.get("aliases", []) or []]
            ambiguous = {n for n, amb in entries if amb}
            if item.get("ambiguous"):
                ambiguous.add(str(item["brand"]))
            brands.append(
                Brand(
                    brand=str(item["brand"]),
                    aliases=tuple(n for n, _ in entries),
                    company=str(item.get("company", "")),
                    ticker=(str(item["ticker"]).upper() if item.get("ticker") else None),
                    materiality=item.get("materiality", "medium"),
                    sector=str(item.get("sector", "Unknown")),
                    type=str(item.get("type", "brand")),
                    wikipedia=(str(item["wikipedia"]) if item.get("wikipedia") else None),
                    google_trends=(
                        str(item["google_trends"]) if item.get("google_trends") else None
                    ),
                    ambiguous=frozenset(ambiguous),
                    context=tuple(str(c) for c in item.get("context", []) or []),
                )
            )
        return cls(brands)

    def lookup(self, name: str) -> Brand | None:
        """Exact alias match first; otherwise the longest alias contained in the name as whole
        words ("lulu leggings" → Lululemon, "Teva sandals" → Teva). Aliases shorter than 3 chars
        never match by containment. An ambiguous alias (W32) matches by containment only when
        the rest of the name holds one of the brand's context words or another of its names
        ("elf lip oil" → e.l.f., "Converse Chucks" → Converse, "tide came in fast" → none)."""
        hit = self._index.get(_norm(name))
        if hit is not None:
            return hit
        q = f" {_norm(name)} "
        best: tuple[int, Brand] | None = None
        for alias, brand in self._index.items():
            if len(alias) < 3:
                continue
            if f" {alias} " not in q or (best is not None and len(alias) <= best[0]):
                continue
            if alias in self._ambiguous and not self._has_context(brand, q.replace(alias, " ")):
                continue
            best = (len(alias), brand)
        return best[1] if best else None

    def _has_context(self, brand: Brand, rest: str) -> bool:
        words = {_norm(w) for w in (*GENERIC_CONTEXT, *brand.context, *brand.names)}
        return any(w and f" {w} " in f" {rest} " for w in words)

    def by_brand(self, brand: str) -> Brand | None:
        return next((b for b in self.brands if b.brand == brand), None)

    def alias_patterns(self) -> list[AliasPattern]:
        """Compiled word-boundary patterns for every alias, longest first (rule-based extractor).
        Ambiguous aliases carry the brand's context pattern (W32)."""
        pairs: list[tuple[str, Brand]] = [
            (n, b) for b in self.brands for n in b.names if len(n) >= 3
        ]
        pairs.sort(key=lambda x: -len(x[0]))
        contexts: dict[str, re.Pattern[str]] = {}
        out: list[AliasPattern] = []
        for n, b in pairs:
            amb = n in b.ambiguous
            if amb and b.brand not in contexts:
                contexts[b.brand] = _context_pattern(b)
            out.append(
                AliasPattern(
                    pattern=re.compile(
                        rf"(?<![\w$]){re.escape(n)}(?:'s|s)?(?![\w])", re.IGNORECASE
                    ),
                    brand=b,
                    ambiguous=amb,
                    context=contexts.get(b.brand) if amb else None,
                )
            )
        return out


def _norm(s: str) -> str:
    s = s.lower().strip()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_company(s: str) -> str:
    return _norm(_SUFFIXES.sub(" ", s))


class Resolver:
    """brand map → fuzzy SEC match → LLM proposal (validated) → private/unresolved."""

    def __init__(
        self,
        brand_map: BrandMap,
        sec: SECAdapter,
        cache: SQLiteCache | None = None,
        llm_propose: Callable[[str], str | None] | None = None,
    ) -> None:
        self.brand_map = brand_map
        self.sec = sec
        self.cache = cache
        self.llm_propose = llm_propose
        self._sec_names: dict[str, str] | None = None  # normalised company name → ticker
        self.hallucinated_rejections = 0

    def _sec_index(self) -> dict[str, str]:
        if self._sec_names is None:
            self._sec_names = {}
            for t, c in self.sec.companies().items():
                self._sec_names.setdefault(_norm_company(c.title), t)
        return self._sec_names

    def resolve(self, entity: str) -> TickerResolution:
        key = f"resolve:{_norm(entity)}"
        if self.cache is not None:
            hit = self.cache.get(key)
            if hit is not None:
                return TickerResolution.model_validate(hit)
        res = self._resolve_uncached(entity)
        if self.cache is not None:
            self.cache.set(key, res.model_dump(mode="json"), ttl_seconds=30 * 86400)
        return res

    def _resolve_uncached(self, entity: str) -> TickerResolution:
        # 1. curated brand map
        b = self.brand_map.lookup(entity)
        if b is not None:
            if b.ticker and self.sec.is_valid_ticker(b.ticker):
                return TickerResolution(
                    entity=entity,
                    company_name=self.sec.name_of(b.ticker) or b.company,
                    ticker=b.ticker,
                    investable=True,
                    method="brand_map",
                    confidence=0.98,
                    materiality=b.materiality,
                    sector=b.sector,
                )
            return TickerResolution(
                entity=entity,
                company_name=b.company or None,
                ticker=None,
                investable=False,
                method="private",
                confidence=0.95,
                materiality=b.materiality,
                sector=b.sector,
            )
        # 2. fuzzy match against SEC company names. W32: a one-word name must equal a whole
        # word of the SEC name ("Square" never matches "Csquare"), and a name of six characters
        # or fewer needs a higher score.
        index = self._sec_index()
        q = _norm_company(entity)
        if q:
            choices = list(index.keys())
            if " " not in q:
                choices = [c for c in choices if q in c.split()]
            cutoff = FUZZY_SHORT_MIN_SCORE if len(q) <= FUZZY_SHORT_LEN else FUZZY_MIN_SCORE
            match = process.extractOne(q, choices, scorer=fuzz.WRatio, score_cutoff=cutoff)
            if match is not None:
                name, score, _ = match
                ticker = index[name]
                return TickerResolution(
                    entity=entity,
                    company_name=self.sec.name_of(ticker),
                    ticker=ticker,
                    investable=True,
                    method="fuzzy_sec",
                    confidence=float(score) / 100.0,
                    materiality="medium",
                    sector=None,
                )
        # 3. LLM proposal, must validate against SEC or be discarded
        if self.llm_propose is not None:
            proposed = self.llm_propose(entity)
            if proposed:
                t = proposed.strip().upper()
                if self.sec.is_valid_ticker(t):
                    return TickerResolution(
                        entity=entity,
                        company_name=self.sec.name_of(t),
                        ticker=t,
                        investable=True,
                        method="llm_validated",
                        confidence=0.7,
                        materiality="low",
                        sector=None,
                    )
                self.hallucinated_rejections += 1
                log.info("discarded unvalidated ticker %r for %r", proposed, entity)
        return TickerResolution(
            entity=entity,
            company_name=None,
            ticker=None,
            investable=False,
            method="unresolved",
            confidence=0.0,
        )
