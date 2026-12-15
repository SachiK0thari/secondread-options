"""Pydantic v2 models used at every boundary (tools, agent state, API, reports)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PositiveFloat,
    StringConstraints,
    field_serializer,
    field_validator,
)

from options_scout.core.excerpts import EXCERPT_MAX, SYNTHETIC_URL, sanitise_excerpt

AccountType = Literal["cash", "margin", "portfolio_margin"]
RiskProfile = Literal["conservative", "balanced", "aggressive"]
KnowledgeLevel = Literal["beginner", "intermediate", "advanced"]  # Phase 12: learning path
Strategy = Literal["csp", "leaps", "pmcc"]
OptionKind = Literal["call", "put"]
CandidateStrategy = Literal["csp", "leaps", "pmcc_short_call"]
IVRankSource = Literal["history", "hv_proxy", "none"]
IVSource = Literal["mid", "provider"]  # where a candidate's implied vol comes from (W1)
RegimeLabel = Literal["high_iv", "normal", "low_iv"]
EntityType = Literal["product", "brand", "company", "store"]
Materiality = Literal["high", "medium", "low"]
PostSourceName = Literal["reddit", "x"]
SourceName = Literal["reddit", "x", "wikipedia", "google_trends", "news"]
# Phase 11, section 4A: the bottleneck signal's vocabulary
BottleneckSourceName = Literal[
    "edgar", "fred", "csv_series", "transcripts", "news", "reddit", "google_trends"
]
SupplyRole = Literal["supplier", "customer"]
ConstraintSide = Literal["customer", "supplier", "neutral"]
ConstraintDirection = Literal["tightening", "easing", "neutral"]
ConstraintKind = Literal["lead_time", "price", "capacity", "deal", "coverage", "other"]
FalsifierOperator = Literal[">", ">=", "<", "<="]
BottleneckEvidenceKind = Literal["filing", "price", "headline", "post"]


# W40: one ticker type for every input that names a symbol (watchlist, exclusions, holdings, API
# and MCP arguments). A letter then up to nine letters, digits, dots or dashes (BRK.B, BF-B):
# nothing that can climb a URL path or a file path, or carry Markdown into a report (W17 step 8).
TICKER_PATTERN = r"^[A-Z][A-Z0-9.\-]{0,9}$"
MAX_TICKER_LIST = 20  # watchlist, exclusions and any tool's ticker list
MAX_DOLLARS = 1e9  # upper bound on buying power, account value and balances


def _upper_ticker(v: object) -> object:
    return v.strip().upper() if isinstance(v, str) else v


Ticker = Annotated[str, BeforeValidator(_upper_ticker), StringConstraints(pattern=TICKER_PATTERN)]
# W17 step 8: the app's own strategy words. A watchlist entry named CSP would become a run ticker
# and make every education paragraph that explains a CSP fail compliance.
RESERVED_TICKERS = frozenset({"CSP", "CSPS", "LEAP", "LEAPS", "PMCC", "PMCCSC"})


def invalid_tickers(values: object) -> list[str]:
    """The entries of a watchlist or exclusion list that are not tickers (W17 step 8): not
    matching ``TICKER_PATTERN`` after trimming and upper-casing, or one of the strategy words."""
    if values is None:
        return []
    if not isinstance(values, list | tuple | set):
        return [str(values)]
    bad: list[str] = []
    for v in values:
        t = str(v).strip().upper()
        if t and (not re.fullmatch(TICKER_PATTERN, t) or t in RESERVED_TICKERS):
            bad.append(str(v))
    return bad


Dollars = Annotated[float, Field(gt=0, le=MAX_DOLLARS, allow_inf_nan=False)]


def utcnow() -> datetime:
    return datetime.now(tz=UTC)


def _all_strategies() -> set[Strategy]:
    return {"csp", "leaps", "pmcc"}


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


GoalKind = Literal["income", "growth", "contribution", "fire"]
FireVariant = Literal["lean", "regular", "fat", "coast", "barista"]
FeasibilityStatus = Literal["fits", "stretch", "does_not_fit"]
LeverName = Literal["more_capital", "longer_horizon", "different_profile"]
NewsCategory = Literal[
    "earnings", "guidance", "product", "legal_regulatory", "macro", "m_and_a", "other"
]
NewsRelevance = Literal["high", "medium", "low"]


# ------------------------------------------------------------------------------- user
class UserProfile(Model):
    buying_power: Dollars
    account_value: Dollars
    account_type: AccountType
    risk_profile: RiskProfile
    strategies: set[Strategy] = Field(default_factory=_all_strategies)
    watchlist: list[Ticker] = Field(default_factory=list, max_length=MAX_TICKER_LIST)
    exclude: list[Ticker] = Field(default_factory=list, max_length=MAX_TICKER_LIST)
    max_positions: int = Field(default=8, ge=1, le=50)
    options_level: int | None = None  # broker approval level; a sized PMCC below it is noted (W25)
    knowledge_level: KnowledgeLevel | None = None  # Phase 12: caps retrieval, sets the prose level

    @field_validator("watchlist", "exclude", mode="before")
    @classmethod
    def _normalise_tickers(cls, v: object) -> list[str]:
        if v is None:
            return []
        if not isinstance(v, list | tuple | set):
            raise ValueError("expected a list of tickers")
        if bad := [b for b in invalid_tickers(v) if b.strip().upper() in RESERVED_TICKERS]:
            raise ValueError(f"{', '.join(sorted(bad))} is a strategy name, not a ticker")
        return sorted({str(t).upper().strip() for t in v if str(t).strip()})

    @field_validator("strategies")
    @classmethod
    def _non_empty(cls, v: set[Strategy]) -> set[Strategy]:
        if not v:
            raise ValueError("at least one strategy is required")
        return v


class ProfileParse(Model):
    """Structured-output schema for intake. Fields are optional so the LLM can say 'unknown'."""

    buying_power: float | None = None
    account_value: float | None = None
    account_type: AccountType | None = None
    risk_profile: RiskProfile | None = None
    strategies: list[Strategy] | None = None
    watchlist: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    max_positions: int | None = None
    knowledge_level: KnowledgeLevel | None = None  # Phase 12
    needs_clarification: list[str] = Field(
        default_factory=list, description="Required fields the text did not state unambiguously."
    )


# ----------------------------------------------------------------------------- market
class SpotQuote(Model):
    ticker: str
    price: PositiveFloat
    # W28: None when the volume lookup failed; a failed lookup is not an illiquid stock
    avg_volume: float | None = Field(default=None, ge=0)
    as_of: datetime
    sector: str = "Unknown"
    # W10: when the provider says the price is from (its own timestamp), not when it was fetched;
    # None when the provider gives none (fixtures, older cache entries)
    quoted_at: datetime | None = None


class OptionQuote(Model):
    contract_symbol: str
    kind: OptionKind
    strike: PositiveFloat
    expiry: date
    bid: float = Field(ge=0)
    ask: float = Field(ge=0)
    last: float = Field(ge=0, default=0.0)
    volume: int = Field(ge=0, default=0)
    open_interest: int = Field(ge=0, default=0)
    iv: float = Field(ge=0)  # implied vol as a fraction, e.g. 0.25

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0


class OptionChain(Model):
    ticker: str
    expiry: date
    as_of: datetime
    calls: list[OptionQuote] = Field(default_factory=list)
    puts: list[OptionQuote] = Field(default_factory=list)
    # W10: the oldest row's provider timestamp (the stalest quote in the chain), or None
    quoted_at: datetime | None = None


class TickerSnapshot(Model):
    """Everything the screeners need for one ticker, built offline or live."""

    ticker: str
    as_of: datetime
    spot: SpotQuote
    chains: list[OptionChain]
    earnings_date: date | None
    earnings_known: bool = True  # False when the lookup failed (the date is then meaningless)
    # W27 follow-up: the date is an estimate (last report + cadence); ``earnings_date`` is then
    # the earliest plausible day (estimate − margin) and ``earnings_estimate`` the estimate
    earnings_estimated: bool = False
    earnings_estimate: date | None = None
    hv30: float | None = Field(default=None, ge=0)
    dividend_yield: float = Field(default=0.0, ge=0)
    dividend_yield_known: bool = True  # False when the lookup failed (the yield is then 0.0)
    atm_iv: float | None = Field(default=None, ge=0)
    iv_rank: float | None = Field(default=None, ge=0, le=1)
    iv_rank_source: IVRankSource = "none"
    # W4: ATM implied over 30-day realised vol, shown in place of a rank until history exists
    iv_hv_ratio: float | None = Field(default=None, ge=0)
    source_errors: list[str] = Field(default_factory=list)
    # W10: facts about the data that are not failures (status stays "ok"), shown in the report's
    # notes, e.g. the spot and a chain quoted at different moments
    source_notes: list[str] = Field(default_factory=list)
    # W10: the stalest provider timestamp across the spot and the chains, set when the snapshot
    # is built, so it survives the chains being dropped after the screen (W19); None: unknown
    quoted_at: datetime | None = None

    def expiries(self) -> list[date]:
        return sorted({c.expiry for c in self.chains})


class MarketRegime(Model):
    vix: float = Field(ge=0)
    vix_percentile: float = Field(ge=0, le=100)
    risk_free_rate: float = Field(ge=-0.05, le=0.5)
    label: RegimeLabel
    as_of: datetime
    source: Literal["live", "fixture"] = "fixture"
    vix_source: str | None = None  # citation when VIX came from a secondary source (FRED)
    # W28: False when too few VIX closes arrived to place today's reading in its year; the
    # figures are then neutral placeholders, never shown, and no allocation tilt is applied
    vix_known: bool = True
    # W28: True when the rate is the configured constant, not a T-bill quote
    risk_free_assumed: bool = False
    risk_free_source: str | None = None  # citation when the rate came from FRED (DTB3)


class AllocationPlan(Model):
    risk_profile: RiskProfile
    account_type: AccountType
    buying_power: PositiveFloat
    csp_pct: float = Field(ge=0, le=1)
    leaps_pct: float = Field(ge=0, le=1)
    cash_pct: float = Field(ge=0, le=1)
    csp_dollars: float = Field(ge=0)
    leaps_dollars: float = Field(ge=0)
    cash_dollars: float = Field(ge=0)
    tilt: Literal["none", "to_csp", "to_leaps"]
    rationale: list[str]


# ---------------------------------------------------------------------------- pricing
class Greeks(Model):
    delta: float
    gamma: float
    theta: float  # per calendar day, option price units
    vega: float  # per 1 vol point (0.01)
    price: float


# --------------------------------------------------------------------------- screeners
class OptionCandidate(Model):
    id: str  # e.g. "CSP-COST-2026-12-04-900P"
    strategy: CandidateStrategy
    ticker: str
    sector: str
    spot: PositiveFloat
    expiry: date
    dte: int = Field(ge=0)
    strike: PositiveFloat
    kind: OptionKind
    bid: float = Field(ge=0)
    ask: float = Field(ge=0)
    mid: float = Field(ge=0)
    spread_pct: float = Field(ge=0)
    open_interest: int = Field(ge=0)
    iv: float = Field(ge=0)  # the vol the Greeks below are computed from
    # "mid": solved from the quoted mid with the BSM solver; "provider": the data provider's
    # figure, used only when no vol reproduces the mid (deep ITM at parity) or solving is off.
    # Defaults keep checkpoints and cached reports written before W1 loadable.
    iv_source: IVSource = "provider"
    iv_provider: float | None = None  # what the data provider reported, kept for the audit trail
    iv_rank: float | None = None
    iv_rank_source: IVRankSource
    iv_hv_ratio: float | None = None  # W4: implied over realised vol, context only
    delta: float
    gamma: float
    theta: float
    vega: float
    prob_otm: float = Field(ge=0, le=1)
    collateral: float | None = None  # CSP cash-secured amount
    margin_req: float | None = None  # Reg T naked put requirement
    annualized_return: float | None = None  # on collateral (CSP)
    return_on_margin: float | None = None
    extrinsic_per_year_pct: float | None = None  # LEAPS
    # LEAPS: extrinsic + dividends forgone − interest saved, per year, over S (W3); None when
    # the dividend yield is unknown
    carry_per_year_pct: float | None = None
    intrinsic: float | None = None
    extrinsic: float | None = None
    breakeven: float
    earnings_before_expiry: bool
    flags: list[str] = Field(default_factory=list)


class PMCCCandidate(Model):
    id: str
    ticker: str
    leaps: OptionCandidate
    short_call: OptionCandidate
    net_debit: float = Field(ge=0)  # LEAPS mid - short call mid
    net_delta: float
    safety_margin: float  # short strike - (LEAPS strike + LEAPS debit); must be >= 0
    short_call_annualized_yield_on_debit: float


class QualityCheck(Model):
    """Deterministic 'good to own' gate for one underlying (section 3.7)."""

    ticker: str
    name: str | None = None
    sector: str = "Unknown"
    curated: bool
    passed: bool
    score: float = Field(ge=0, le=1)
    components: dict[str, float]  # stability, trend, curated (each 0–1)
    metrics: dict[str, float | None]  # price, avg_volume, hv30, atm_iv, drawdown_90d
    reasons: list[str] = Field(default_factory=list)  # failed gates, plain English
    why_good_to_own: str | None = None
    tags: list[str] = Field(default_factory=list)


class RankedCandidate(Model):
    candidate: OptionCandidate
    option_quality: float = Field(ge=0, le=1)
    social_score: float = Field(ge=0, le=100)
    quality_score: float = Field(default=0.5, ge=0, le=1)
    bottleneck_score: float = Field(default=50.0, ge=0, le=100)  # Phase 11: neutral 50 if none
    final_score: float = Field(ge=0, le=1)
    rank: int = Field(ge=1)
    pmcc: PMCCCandidate | None = None  # populated when a LEAPS has a matched short call


# ------------------------------------------------------------------------------ sizing
class SizedPosition(Model):
    candidate_id: str
    strategy: CandidateStrategy
    ticker: str
    sector: str
    contracts: int = Field(ge=1)
    strike: float
    expiry: date
    mid: float
    delta: float
    notional: float = Field(ge=0)  # strike * 100 * contracts (short puts) or LEAPS cost
    capital_used: float = Field(ge=0)  # collateral (cash) / margin (margin acct) / debit (LEAPS)
    margin_used: float = Field(ge=0)
    realistic_loss: float = Field(ge=0)
    dollar_delta: float
    premium: float  # +income for shorts, -debit for longs
    pmcc_short_call_id: str | None = None


class PortfolioTotals(Model):
    short_put_notional: float = Field(ge=0)
    capital_used: float = Field(ge=0)
    margin_used: float = Field(ge=0)
    leaps_cost: float = Field(ge=0)
    realistic_loss: float = Field(ge=0)
    dollar_delta: float
    premium_income: float
    # buying power not used. In a cash account this is cash; on margin it is unused buying power,
    # not a reserve: the puts may still need their full notional in cash on assignment
    cash_reserve: float = Field(ge=0)
    buying_power_used_pct: float = Field(ge=0)
    assignment_cash: float = Field(default=0.0, ge=0)  # W24: every put assigned + LEAPS debits


class SkipDetail(Model):
    """W6: a candidate the sizer could not fit even one contract of, and the account that would."""

    candidate_id: str
    ticker: str
    rank: int
    reason: str  # the binding constraint, as in ``SizedPortfolio.skipped``
    per_contract_capital: float
    per_contract_loss: float
    # smallest account (value == buying power) at which one contract passes every per-account
    # limit on an empty book; None when no account size helps (the strategy has no budget)
    min_account_value: float | None


class SizedPortfolio(Model):
    positions: list[SizedPosition]
    totals: PortfolioTotals
    skipped: list[str] = Field(default_factory=list)  # candidate ids that could not be sized + why
    attempt: int = Field(default=1, ge=1)
    skipped_detail: list[SkipDetail] = Field(default_factory=list)  # W6: size-limited skips
    # W6 policy B: none of the top-ranked underlyings fits, so nothing was sized
    account_too_small: bool = False


# -------------------------------------------------------------------------------- risk
class ConstraintCheck(Model):
    name: str
    limit: float
    value: float
    passed: bool
    detail: str


class StressResult(Model):
    shock: float  # e.g. -0.10
    iv_shock: float
    pnl: float
    pnl_pct_account: float


class RiskReport(Model):
    checks: list[ConstraintCheck]
    stress: list[StressResult]
    warnings: list[str]
    passed: bool
    worst_case_loss: float  # most negative stress pnl
    max_loss_at_minus_30: float  # realistic loss total
    # W6: what the sizer left behind. Codes: account_too_small, single_name_portfolio,
    # ranking_not_followed, low_deployment; the texts are also in ``warnings``
    sizing_flags: list[str] = Field(default_factory=list)
    sizing_warnings: list[str] = Field(default_factory=list)
    top_ranked_fits_from: float | None = None  # smallest account at which the top one fits


# ------------------------------------------------------------------------------ social
class SocialPost(Model):
    """One public post from any post source, normalised so filters/extraction are source-agnostic.

    Reddit: ``subreddit`` is the sub, ``author_karma`` is link+comment karma, ``score`` is upvotes.
    X: ``subreddit`` is None (or the matched query label), ``author_karma`` is the follower count,
    ``score`` is likes + reposts, ``title`` is empty and the text is in ``body``.
    ``is_stock_sub`` means "stock-talk context" (a stock subreddit, a cashtag, a stock query).
    """

    id: str
    source: PostSourceName
    subreddit: str | None
    author_id: str | None
    author_karma: int | None = None
    author_age_days: int | None = None
    created_at: datetime
    score: int = 0
    title: str
    body: str = ""
    url: str | None = None
    is_stock_sub: bool = False


class DailyCount(Model):
    day: date
    count: int = Field(ge=0)


class SeriesPoint(Model):
    """One observation of a price or index series (Phase 11: FRED, CSV trackers, search interest).

    Unlike :class:`DailyCount` the value is a float: producer-price indexes and contract prices
    are not counts. Series are monthly, weekly or daily; the signals only need the ordering.
    """

    day: date
    value: float


class NewsItem(Model):
    id: str
    title: str
    published_at: datetime
    source: str
    url: str | None = None
    query: str
    sentiment: float | None = Field(default=None, ge=-1.0, le=1.0)  # provider score (Phase 12)
    # from a bundled fixture (W18): the invented headline keeps its real-looking ``url`` in memory,
    # because ``core.news.dedupe`` matches on it, but every view and JSON output gets a placeholder
    synthetic: bool = False

    @property
    def public_url(self) -> str | None:
        return SYNTHETIC_URL if self.synthetic and self.url else self.url

    @field_serializer("url", when_used="json")
    def _url_out(self, url: str | None) -> str | None:
        return self.public_url


class ExtractedEntity(Model):
    name: str
    type: EntityType
    sentiment: float = Field(ge=-1, le=1)
    is_purchase_intent: bool
    is_stock_talk: bool


class PostExtraction(Model):
    post_id: str
    entities: list[ExtractedEntity]


class ExtractionBatch(Model):
    """Structured-output schema for one extraction call (~20 posts)."""

    results: list[PostExtraction]


class TickerResolution(Model):
    entity: str
    company_name: str | None
    ticker: str | None
    investable: bool
    method: Literal["brand_map", "fuzzy_sec", "llm_validated", "private", "unresolved"]
    confidence: float = Field(ge=0, le=1)
    materiality: Materiality | None = None
    sector: str | None = None


def _sanitised_excerpt(v: object) -> object:
    return sanitise_excerpt(v) if isinstance(v, str) else v


# Third-party text made inert once, wherever evidence is built or loaded from a snapshot (W18).
Excerpt = Annotated[str, BeforeValidator(_sanitised_excerpt), Field(max_length=EXCERPT_MAX)]


class EvidenceItem(Model):
    post_id: str
    source: PostSourceName
    subreddit: str | None
    score: int
    date: date
    excerpt: Excerpt
    url: str | None = None
    synthetic: bool = False  # from the bundled fixture corpus (W18): labelled, link a placeholder


class TrendSignal(Model):
    entity: str
    entity_type: str
    ticker: str | None
    investable: bool
    score: float = Field(ge=0, le=100)
    components: dict[str, float]
    evidence: list[EvidenceItem]
    as_of: datetime
    flags: list[str] = Field(default_factory=list)


# ------------------------------------------------------------- bottleneck (Phase 11, 4A)
class FilingSnippet(Model):
    """One ≤ 400-character window of a filing, headline, transcript or post, ready to classify.

    Snippets are data, never instructions: the classifier wraps ``text`` in delimiters and nothing
    in it can add a ticker or influence a tool call (section 4A.5).
    """

    id: str  # content hash; the classification cache key
    source: BottleneckSourceName
    text: str = Field(min_length=1, max_length=400)
    date: date
    url: str | None = None
    filer_ticker: str | None = None  # SEC-validated; gives `side` through the theme map
    form: str | None = None  # 10-K | 10-Q | 8-K for EDGAR; None elsewhere
    theme_id: str | None = None  # the theme whose layer keywords found the snippet
    layer_hint: str | None = None  # the layer whose keywords matched (the query, not the label)

    @field_validator("filer_ticker", mode="before")
    @classmethod
    def _upper_ticker(cls, v: object) -> str | None:
        if v is None:
            return None
        t = str(v).strip().upper()
        return t or None


class ConstraintLabel(Model):
    """The only LLM output in the bottleneck engine (section 4A.6): a label per snippet.

    Any ticker a label mentions is validated against the SEC list or the label is discarded.
    """

    snippet_id: str
    layer_id: str | None
    side: ConstraintSide
    direction: ConstraintDirection
    kind: ConstraintKind
    confidence: float = Field(ge=0.0, le=1.0)
    tickers: list[str] = Field(default_factory=list)  # SEC-validated mentions, upper-case


class ConstraintLabelBatch(Model):
    labels: list[ConstraintLabel]


class FalsifierStatus(Model):
    """One falsifier of a layer's thesis and whether it has tripped (section 4A.9)."""

    signal: str
    op: FalsifierOperator
    value: float
    snapshots: int = Field(ge=1)  # consecutive daily snapshots the predicate must hold
    tripped: bool = False
    since: date | None = None  # first snapshot date of the current run of hits
    observed: float | None = None  # the signal's latest value, for the board

    @property
    def state(self) -> str:
        if not self.tripped:
            return "holding"
        return f"tripped since {self.since.isoformat()}" if self.since else "tripped"


class BottleneckEvidence(Model):
    """One item of the evidence pack (section 4A.10): a filing excerpt, a price point or a
    supply-response headline. Links and short excerpts only, never full text."""

    kind: BottleneckEvidenceKind
    source: BottleneckSourceName
    date: date
    excerpt: Excerpt
    url: str | None = None
    filer_ticker: str | None = None
    label: str | None = None  # e.g. "tightening · lead_time" or the series label
    series_id: str | None = None
    value: float | None = None  # the price point for a `price` item
    synthetic: bool = False  # from the bundled fixture corpus (W18): labelled, link a placeholder


BOTTLENECK_BOARD_DOC_ID = "bottleneck-board"  # the board-facts evidence chunk's document id


class BottleneckSignal(Model):
    """A layer row (``ticker is None``) or a company row of the bottleneck board (section 7)."""

    theme_id: str
    layer_id: str
    layer_name: str
    ticker: str | None  # None for the layer row itself
    role: SupplyRole | None
    curated: bool  # on the good-to-own list?
    investable: bool  # curated and role == supplier
    layer_score: float = Field(ge=0, le=100)
    score: float = Field(ge=0, le=100)  # company score (== layer_score for the layer row)
    components: dict[str, float]  # every signal in 4A.7 plus exposure and priced_in
    thesis: str
    falsifiers: list[FalsifierStatus] = Field(default_factory=list)
    catalyst_days: int | None = None
    flags: list[str] = Field(default_factory=list)  # bottleneck_support, bottleneck_easing, ...
    evidence: list[BottleneckEvidence] = Field(default_factory=list)
    # layer rows only (step 11.6, for the Trends tab charts): the daily weighted tightening and
    # easing mention counts the z-scores were built from, and each configured price series
    # (``"<source>:<id>"`` → points; search-interest series are not price series and are left out)
    mentions: dict[str, list[SeriesPoint]] = Field(default_factory=dict)
    series: dict[str, list[SeriesPoint]] = Field(default_factory=dict)
    as_of: datetime

    @property
    def thesis_weakening(self) -> bool:
        return any(f.tripped for f in self.falsifiers)


# -------------------------------------------------------------------- narrative (Phase 10)
ParagraphMode = Literal["education", "screen_result", "notice"]
NO_SOURCE_SENTENCE = "I don't have a source for that in my knowledge base."
# W16: the report's data caveat, one of the fixed texts a model-written ``notice`` may hold (the
# report explainer slots it as ``{{ delayed_data_notice }}``)
DELAYED_DATA_NOTICE = (
    "Market data is delayed and Greeks are model-derived; these are screened candidates that "
    "meet the configured criteria, not recommendations."
)
ParagraphAuthor = Literal["app", "model"]
SOURCE_TAG = r"\[S(\d+)\]"  # the [Sn] citation tag the Education agent writes


class Citation(Model):
    """A retrieved knowledge-base chunk the narrative relies on (PRD 5.6); ``tag`` is its [Sn]."""

    chunk_id: str
    doc_id: str
    title: str
    url: str
    quote: str
    kind: str = "concepts"  # concepts | basics | tax | rules | filings | evidence | run
    tag: str = ""  # "S1"… once numbered for a narrative
    as_of: date | None = None  # the source document's date (freshness check)
    review_by: date | None = None  # W26: the document states a dated rule to re-check by then


class ParagraphDraft(Model):
    """One narrative paragraph tagged by the LLM (section 13.1).

    ``education`` explains a concept and must carry ≥ 1 citation tag; ``screen_result`` reports
    computed numbers only; ``notice`` holds the disclaimer and data caveats (neither a definitional
    claim nor run data). This is the shape the model writes; ``Paragraph`` adds what the app keeps.
    """

    mode: ParagraphMode
    text: str
    citations: list[str] = Field(default_factory=list)  # tags such as "S1"

    @field_validator("citations", mode="before")
    @classmethod
    def _normalise_tags(cls, v: object) -> list[str]:
        out: list[str] = []
        for tag in v if isinstance(v, list | tuple | set) else []:
            t = str(tag).strip().strip("[]").upper()
            if t.startswith("S") and t[1:].isdigit() and t not in out:
                out.append(t)
        return out


class Paragraph(ParagraphDraft):
    """A narrative paragraph as the app keeps it."""

    # W14: the paragraph as written, with its ``{{slot}}`` placeholders, kept by
    # ``core.grounding.render_narrative`` so the Compliance agent can tell slot-filled figures from
    # typed ones. Set by this app, never by the model: the model is given ``NarrativeDraft``.
    template: str | None = None
    # W16: who wrote the paragraph. ``LLMClient`` marks every paragraph a model wrote (live, or a
    # replayed recording); deterministic code leaves the default. The Compliance agent trusts the
    # mode of an app paragraph and derives the mode of a model paragraph from its content.
    written_by: ParagraphAuthor = "app"


class NarrativeDraft(Model):
    """The structured output schema the model is given for a ``Narrative`` (no templates)."""

    paragraphs: list[ParagraphDraft] = Field(default_factory=list)


class Narrative(Model):
    """Structured output of the explainer and the concept answerer."""

    paragraphs: list[Paragraph] = Field(default_factory=list)

    @property
    def markdown(self) -> str:
        return "\n\n".join(p.text.strip() for p in self.paragraphs if p.text.strip())

    @property
    def tags(self) -> list[str]:
        """Every citation tag used, in first-use order (declared or inline ``[Sn]``)."""
        import re

        seen: list[str] = []
        for p in self.paragraphs:
            for t in [*p.citations, *(f"S{n}" for n in re.findall(SOURCE_TAG, p.text))]:
                if t not in seen:
                    seen.append(t)
        return seen

    @classmethod
    def plain(cls, text: str, mode: ParagraphMode = "screen_result") -> Narrative:
        return cls(
            paragraphs=[Paragraph(mode=mode, text=t) for t in text.split("\n\n") if t.strip()]
        )


# ------------------------------------------------------------------------------ report
class VerificationResult(Model):
    passed: bool
    numbers_checked: int
    ungrounded_numbers: list[str]
    banned_phrases_found: list[str]
    disclaimer_present: bool
    cited_candidate_ids: list[str]
    attempts: int
    # Phase 10 step 10.3: [Sn] tags must point at retrieved sources
    citations_checked: int = 0
    unknown_citations: list[str] = Field(default_factory=list)


# -------------------------------------------------------------------- compliance (13.1)
Severity = Literal["block", "warn"]
TextKind = Literal["report", "answer"]


class SuitabilityFacts(Model):
    """Deterministic facts the Risk agent computes so Compliance never recomputes anything."""

    account_type: AccountType
    risk_profile: RiskProfile
    buying_power: float
    account_value: float
    strategies_requested: list[str]
    strategies_present: list[str]  # from the sized positions: csp / leaps / pmcc
    margin_used: float
    realistic_loss_pct: float  # portfolio realistic loss / account value
    max_position_loss_pct: float  # worst single position realistic loss / account value
    loss_limit_pct: float  # profile limit per position (section 3.2)
    position_count: int
    max_positions: int
    earnings_flagged: list[str] = Field(default_factory=list)  # candidate ids
    # W5: sized ids whose underlying's earnings date is unknown; the narrative must name each
    earnings_unknown_ids: list[str] = Field(default_factory=list)
    hv_proxy_ids: list[str] = Field(default_factory=list)
    pmcc_present: bool = False
    leaps_requested: bool = False  # W23: "leaps" itself; a PMCC request is not a LEAPS request
    pmcc_requested: bool = False
    # Phase 11 (4A.8): sized CSP ids whose underlying carries ``bottleneck_easing``; a conservative
    # narrative must say so in the sentence that names the candidate (check 4)
    bottleneck_easing_flagged: list[str] = Field(default_factory=list)
    # W6: the narrative must state each of these (check 4, text codes the writer can fix)
    single_ticker: str | None = None  # every sized position is on this one underlying
    ranking_not_followed: bool = False  # higher-ranked underlyings were skipped for size
    account_too_small: bool = False  # nothing sized: no top-ranked underlying fits


class AdviceVerdict(Model):
    """The LLM advice judge's answer for one paragraph (W15 step 6): does it tell the reader what
    to do with their money? ``advice`` true blocks the text; false approves nothing, since the
    deterministic checks still decide."""

    advice: bool
    reason: str = ""


class SupportVerdict(Model):
    """The LLM citation judge's answer for one cited sentence (W16 step 5): is it supported by the
    excerpt it cites? ``supported`` false blocks the text; true approves nothing, since the
    deterministic checks (word overlap, quotations) still decide."""

    supported: bool
    reason: str = ""


class ComplianceCheck(Model):
    name: str
    passed: bool
    severity: Severity = "block"
    detail: str = ""
    locations: list[str] = Field(default_factory=list)  # paragraph indexes / tags / ids


class ComplianceReport(Model):
    """Outcome of the Compliance agent for one text (13.1); appended to the run's audit log."""

    passed: bool
    checks: list[ComplianceCheck]
    retry_feedback: str = ""
    audit_id: str
    text_kind: TextKind = "report"
    attempts: int = 1
    verification: VerificationResult

    @property
    def failed_checks(self) -> list[ComplianceCheck]:
        return [c for c in self.checks if not c.passed and c.severity == "block"]

    @property
    def warnings(self) -> list[ComplianceCheck]:
        return [c for c in self.checks if not c.passed and c.severity == "warn"]


# -------------------------------------------------------------- conversation (Phase 10, 10.5)
# ----------------------------------------------------------------- trade check (W1, W2)
TradeStrategy = Literal["short_put", "covered_call", "long_call"]
TradeAccount = Literal["cash", "margin", "ira", "portfolio_margin"]
TradeSide = Literal["sell", "buy"]
TRADE_STRATEGIES: tuple[str, ...] = ("short_put", "covered_call", "long_call")
MAX_STRIKE = 1e6
MAX_CONTRACTS = 10_000


def _trade_ticker(v: object) -> object:
    """A pasted symbol: trimmed, upper case, a leading cashtag "$" dropped."""
    return v.strip().upper().lstrip("$") if isinstance(v, str) else v


def _lower_text(v: object) -> object:
    return v.strip().lower() if isinstance(v, str) else v


class TradeSpec(Model):
    """One options trade as the user states it, before anything is computed (W1).

    ``premium`` is per share, as quotes give it. Either ``expiry`` or ``dte`` is enough;
    ``core.trade_check.resolve`` fills the other. ``spot`` is the stock price now (filled from
    market data when the user did not state it); ``stock_cost`` is what a covered-call writer
    paid per share (the spot when not stated). ``bid`` and ``ask`` are the option's quote."""

    ticker: Annotated[
        str, BeforeValidator(_trade_ticker), StringConstraints(pattern=r"^[A-Z][A-Z.\-]{0,9}$")
    ]
    strategy: TradeStrategy
    strike: float = Field(gt=0, le=MAX_STRIKE)
    premium: float = Field(ge=0, le=MAX_STRIKE)
    contracts: int = Field(default=1, ge=1, le=MAX_CONTRACTS)
    expiry: date | None = None
    dte: int | None = Field(default=None, ge=1)
    spot: float | None = Field(default=None, gt=0, le=MAX_STRIKE)
    stock_cost: float | None = Field(default=None, gt=0, le=MAX_STRIKE)
    account_size: float | None = Field(default=None, gt=0, le=MAX_DOLLARS)
    account_type: TradeAccount | None = None
    risk_profile: RiskProfile | None = None
    bid: float | None = Field(default=None, ge=0, le=MAX_STRIKE)
    ask: float | None = Field(default=None, ge=0, le=MAX_STRIKE)

    @field_validator("account_type", "risk_profile", mode="before")
    @classmethod
    def _lower(cls, v: object) -> object:
        return _lower_text(v)


class TradeParse(Model):
    """Structured output of ``prompts/parse_trade.md`` (W2): every field optional so the parser
    can say 'not stated'. ``trade_intake_node`` turns it into a ``TradeSpec`` or asks for what is
    missing; it never invents a figure.

    ``option_type``, ``side`` and ``owns_shares`` are the trade's stated facts (a put or a call,
    sold or bought, shares held or not). ``core.trade_check.settle`` derives ``strategy`` from
    them, so a bought put or a call sold without shares is turned away whatever label the parser
    gave it."""

    ticker: str | None = None
    strategy: TradeStrategy | None = None
    option_type: OptionKind | None = None
    side: TradeSide | None = None
    owns_shares: bool | None = None
    strike: float | None = Field(default=None, gt=0, le=MAX_STRIKE)
    premium: float | None = Field(default=None, ge=0, le=MAX_STRIKE)
    contracts: int | None = Field(default=None, ge=1, le=MAX_CONTRACTS)
    expiry: date | None = None
    dte: int | None = Field(default=None, ge=1)
    spot: float | None = Field(default=None, gt=0, le=MAX_STRIKE)
    stock_cost: float | None = Field(default=None, gt=0, le=MAX_STRIKE)
    account_size: float | None = Field(default=None, gt=0, le=MAX_DOLLARS)
    account_type: TradeAccount | None = None
    risk_profile: RiskProfile | None = None
    needs_clarification: list[str] = Field(default_factory=list)

    @field_validator("ticker", mode="before")
    @classmethod
    def _ticker(cls, v: object) -> object:
        return _trade_ticker(v)

    @field_validator(
        "account_type", "risk_profile", "strategy", "option_type", "side", mode="before"
    )
    @classmethod
    def _lower(cls, v: object) -> object:
        return _lower_text(v)


class StressRow(Model):
    """The position's P&L at expiry if the stock finishes ``drop_pct`` below today's price."""

    drop_pct: float
    stock_price: float
    pnl: float
    loss: float  # max(0, -pnl)
    loss_pct_of_account: float | None = None


class LimitCheck(Model):
    """One risk-profile limit set against this trade: a fact, not a verdict."""

    name: str
    label: str
    value: float  # fraction of the account (or a multiple of it)
    limit: float
    within: bool


class TradeCheck(Model):
    """Everything the trade check computes for one ``TradeSpec`` (W1). Dollar figures are for
    the whole position (all contracts, 100 shares each), at expiration, before commissions."""

    spec: TradeSpec  # resolved: dte, expiry and spot filled
    as_of: date
    shares: int
    option_kind: OptionKind
    premium_income: float | None  # short option: the premium received
    premium_paid: float | None  # long option: the premium paid
    max_loss: float
    max_gain: float | None  # None when unbounded (a long call)
    breakeven: float
    capital: float  # collateral net of premium / share cost net of premium / premium paid
    capital_label: str
    collateral: float | None = None  # short put: (strike - premium) x shares
    assignment_cash: float | None = None  # short put: strike x shares, paid at assignment
    share_of_account_pct: float | None = None
    stress: list[StressRow]
    realistic_drop_pct: float
    realistic_loss: float
    annualized_return_pct: float | None = None
    implied_vol: float | None = None
    prob_otm: float | None = None  # risk-neutral, from the implied vol
    rate: float
    dividend_yield: float
    basis_per_share: float
    basis_label: str
    long_term_from: date | None = None
    holding_note: str
    earnings_date: date | None = None
    earnings_in_window: bool | None = None
    spread_pct: float | None = None
    risk_profile: RiskProfile
    limits: list[LimitCheck] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------- goals (Phase 12, 12.2)
class Goal(Model):
    """What the user wants the account to do. Money in dollars, rates as fractions, time in years.
    ``start_balance`` defaults to the profile's account value when the agent builds the goal."""

    kind: GoalKind
    start_balance: float = Field(ge=0)
    monthly_contribution: float = Field(default=0.0, ge=0)
    target_monthly_income: float | None = Field(default=None, gt=0)  # income
    target_balance: float | None = Field(default=None, gt=0)  # growth / contribution
    horizon_years: float | None = Field(default=None, gt=0)
    # fire
    variant: FireVariant | None = None
    annual_expenses: float | None = Field(default=None, gt=0)
    minimum_expenses: float | None = Field(default=None, gt=0)  # lean
    fat_expenses: float | None = Field(default=None, gt=0)  # fat (else fat_multiple x expenses)
    part_time_income: float = Field(default=0.0, ge=0)  # barista, per year
    withdrawal_rate: float | None = Field(default=None, gt=0, lt=0.5)
    current_age: float | None = Field(default=None, gt=0)
    target_age: float | None = Field(default=None, gt=0)

    @field_validator("variant", mode="before")
    @classmethod
    def _lower_variant(cls, v: object) -> object:
        return str(v).strip().lower() if isinstance(v, str) else v


class GoalParse(Model):
    """Structured output of ``prompts/parse_goal.md``: every field optional so the model can say
    'not stated'; ``goal_intake_node`` fills ``start_balance`` from the profile when absent."""

    kind: GoalKind | None = None
    target_monthly_income: float | None = Field(default=None, gt=0)
    target_balance: float | None = Field(default=None, gt=0)
    horizon_years: float | None = Field(default=None, gt=0)
    monthly_contribution: float | None = Field(default=None, ge=0)
    start_balance: float | None = Field(default=None, ge=0)
    annual_expenses: float | None = Field(default=None, gt=0)
    minimum_expenses: float | None = Field(default=None, gt=0)
    fat_expenses: float | None = Field(default=None, gt=0)
    part_time_income: float | None = Field(default=None, ge=0)
    withdrawal_rate: float | None = Field(default=None, gt=0, lt=0.5)
    variant: FireVariant | None = None
    current_age: float | None = Field(default=None, gt=0)
    target_age: float | None = Field(default=None, gt=0)
    needs_clarification: list[str] = Field(default_factory=list)

    @field_validator("variant", mode="before")
    @classmethod
    def _lower_variant(cls, v: object) -> object:
        return str(v).strip().lower() if isinstance(v, str) else v


class YieldEstimate(Model):
    """What the sized portfolio earns per year, as the Goal Planning agent sees it."""

    # every premium kept, plus the cash rate on the whole account (collateral and reserve)
    gross_yield: float
    # the cash rate plus each short put's premium less its expected payoff (PRD 3.8, W22); the
    # yield the goal verdict is judged against
    expected_yield: float
    expected_assignment_loss: float  # dollars a year: present value of the expected put payoffs
    cash_rate: float
    capital_used: float
    cash_reserve: float
    realistic_loss: float  # the -30% scenario, taken once on the stress path
    expected_drift: float
    realised_to_implied: float
    detail: list[str] = Field(default_factory=list)

    @property
    def total_capital(self) -> float:
        return self.capital_used + self.cash_reserve


class GoalLever(Model):
    name: LeverName
    value: float | None  # dollars, years, or None when no profile cap admits the goal
    detail: str


class FeasibilityVerdict(Model):
    status: FeasibilityStatus
    required_return: float | None  # None when the goal needs no return (already met)
    available_return: float  # the expected yield the verdict was judged against
    profile_cap: float
    gap: float  # required - available in return points (negative = headroom)
    levers: list[GoalLever] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ProjectionPoint(Model):
    year: float
    balance: float


class ProjectionPath(Model):
    label: Literal["stress", "base", "best", "assumed"]
    annual_return: float  # W21: the real rate the path compounds at (today's dollars)
    points: list[ProjectionPoint]
    note: str = ""


class FirePlan(Model):
    variant: FireVariant
    expense_target: float
    withdrawal_rate: float
    fire_number: float
    assumed_return: float  # the diversified-portfolio assumption, nominal
    # W21: every figure is in today's dollars; the projection compounds at this real return,
    # (1 + assumed_return) / (1 + inflation) - 1
    real_return: float = 0.0
    inflation: float = 0.0
    years_to_fi: float | None  # None: not reached within the horizon cap at the real return
    coast_balance: float | None  # balance needed today to coast to the FIRE number by target age
    savings_rate: float | None
    income_coverage: float | None  # share of the expense target the expected yield covers
    buying_power_for_full_coverage: float | None
    targets: dict[str, float] = Field(default_factory=dict)  # lean/regular/fat FIRE numbers
    # savings rate -> years to FI from zero at ``real_return`` (None: beyond the horizon cap)
    savings_rate_table: dict[float, float | None] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class GoalPlan(Model):
    goal: Goal
    yield_estimate: YieldEstimate
    feasibility: FeasibilityVerdict
    projection: list[ProjectionPath]
    fire: FirePlan | None = None
    assumptions: list[str] = Field(default_factory=list)


# -------------------------------------------------------------------- news (Phase 12, 12.3)
class ClassifiedNews(Model):
    item: NewsItem
    ticker: str
    category: NewsCategory = "other"
    relevance: NewsRelevance = "low"
    summary: str = ""
    sentiment: float | None = Field(default=None, ge=-1.0, le=1.0)  # provider score, pass-through
    weight: float = Field(ge=0.0, le=1.0)  # recency weight
    stale: bool = False


class NewsClassification(Model):
    """One headline's label from ``prompts/classify_news.md`` (or the rule-based stand-in)."""

    id: str
    category: NewsCategory = "other"
    relevance: NewsRelevance = "low"
    summary: str = Field(default="", max_length=300)


class NewsClassificationBatch(Model):
    items: list[NewsClassification] = Field(default_factory=list)


class NewsFlag(Model):
    candidate_id: str
    ticker: str
    flag: Literal[
        "earnings_within_dte",
        "earnings_date_unknown",
        "ex_dividend_before_expiry",
        "ex_dividend_capture_window",
    ]
    event_date: date | None = None  # None only for earnings_date_unknown
    detail: str


class NewsBrief(Model):
    ticker: str
    items: list[ClassifiedNews]
    flags: list[NewsFlag] = Field(default_factory=list)
    as_of: datetime


# ---------------------------------------------------------------- holdings (Phase 12, 12.6)
class Holding(Model):
    ticker: Ticker
    shares: float = Field(gt=0, le=MAX_DOLLARS, allow_inf_nan=False)
    cost_basis: float | None = Field(default=None, ge=0, le=MAX_DOLLARS, allow_inf_nan=False)
    account: AccountType | Literal["ira"] | None = None


class TaxFacts(Model):
    """Illustrative mechanics computed by ``core/tax.py`` for a tax reply (Phase 12, 12.6): the
    screened put's assignment basis, the LEAPS long-term threshold, the wash-sale window around
    today, and the Section 1256 status of the run's tickers. Never a liability or a rate."""

    as_of: date
    candidate_id: str | None = None
    ticker: str | None = None
    strike: float | None = None
    premium: float | None = None
    assigned_basis_per_share: float | None = None
    assigned_total_basis: float | None = None
    cash_paid_at_assignment: float | None = None
    premium_if_expired: float | None = None
    leaps_candidate_id: str | None = None
    leaps_long_term_from: date | None = None
    leaps_days_to_long_term: int | None = None
    wash_sale_window_start: date | None = None
    wash_sale_window_end: date | None = None
    wash_sale_window_days: int | None = None
    section_1256: dict[str, bool | None] = Field(default_factory=dict)
    account_type: str | None = None
    notes: list[str] = Field(default_factory=list)


class HoldingsParse(Model):
    """Structured output of ``prompts/parse_holdings.md``: the positions a message lists."""

    holdings: list[Holding] = Field(default_factory=list)
    needs_clarification: list[str] = Field(default_factory=list)


class HoldingValue(Model):
    ticker: str
    shares: float
    price: float
    market_value: float
    cost: float | None
    unrealised_pnl: float | None
    weight: float  # share of total market value
    sector: str
    expense_ratio: float | None  # fraction per year, ETFs only
    beta: float | None
    covered_call_lots: int
    beta_low: float | None = None  # the beta's range at HoldingsAnalysis.beta_interval
    beta_high: float | None = None


class PostAssignment(Model):
    candidate_id: str
    ticker: str
    strike: float
    shares_added: int
    cash_used: float
    weight_before: float  # share of holdings plus buying power (sizing.concentration_base)
    weight_after: float
    includes_other_puts: bool = False  # weight_after also counts other sized puts on the ticker


class HoldingsAnalysis(Model):
    positions: list[HoldingValue]
    total_value: float
    by_sector: dict[str, float]  # weights
    hhi: float
    effective_positions: float
    diversification_score: float  # 0-100 = 100 x (1 - HHI)
    weighted_expense_ratio: float | None  # portfolio-wide drag: sum of weight x ratio (W25)
    etf_expense_ratio: float | None = None  # value-weighted ratio across the ETF holdings only
    beta_weighted_exposure: float | None  # sum of weight x beta over positions with a beta
    beta_weighted_exposure_low: float | None = None  # range of the portfolio regression
    beta_weighted_exposure_high: float | None = None
    beta_interval: float | None = None  # confidence level of the ranges, e.g. 0.95
    largest_position: str | None
    largest_sector: str | None
    covered_call_eligible: list[str]
    post_assignment: list[PostAssignment] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


Intent = Literal[
    "new_screen",
    "refine_profile",
    "concept",
    "why",
    "what_if",
    "off_topic",
    "goal",
    "holdings",
    "news",
    "tax",
    "trade_check",
]
INTENTS: tuple[str, ...] = (
    "new_screen",
    "refine_profile",
    "concept",
    "why",
    "what_if",
    "off_topic",
    "goal",  # Phase 12
    "holdings",
    "news",
    "tax",
    "trade_check",  # W2: one pasted trade, checked
)
OFF_TOPIC_REPLY = (
    "I can help with options education and with screening cash-secured puts, LEAPS and PMCCs on "
    "good-to-own stocks. Ask about a concept, about why a stock or candidate was treated the way "
    "it was, or describe your buying power and account to run a screen."
)


class RouteDecision(Model):
    """Structured output of the Orchestrator's router (prompt ``route_message``)."""

    intent: Intent
    question: str | None = None  # the question to answer for concept / why
    profile_changes: dict[str, Any] = Field(default_factory=dict)  # for refine_profile / what_if
    reason: str = ""


class ChatTurn(Model):
    """One message of a conversation, stored on the thread (13.1: every assistant turn carries
    the ComplianceReport its text passed)."""

    role: Literal["user", "assistant"]
    text: str
    intent: Intent | None = None
    compliance: ComplianceReport | None = None
    citations: list[Citation] = Field(default_factory=list)
    thread_id: str
    new_thread_id: str | None = None  # a what-if / new screen started on another thread
    ts: datetime = Field(default_factory=utcnow)


class TokenUsage(Model):
    model: str
    task: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cached: bool = False


class RunMetadata(Model):
    run_id: str
    started_at: datetime
    finished_at: datetime | None = None
    data_mode: str
    llm_mode: str
    models: dict[str, str]
    prompt_versions: dict[str, str]
    config_hash: str
    data_source_status: dict[str, str]
    token_usage: list[TokenUsage] = Field(default_factory=list)
    total_cost_usd: float = 0.0
    node_latency_ms: dict[str, float] = Field(default_factory=dict)
    nodes_visited: list[str] = Field(default_factory=list)
    # Phase 10: per-specialist trace (agent_latency_ms sums an agent's retries)
    agent_latency_ms: dict[str, float] = Field(default_factory=dict)
    agents_visited: list[str] = Field(default_factory=list)
    # W11: who wrote the released narrative. "model": a live LLM; "fixture": fixture-mode replay
    # (a recorded reply or its rule-based stand-in); "rules": the deterministic narrative after
    # the model failed (schema, cut-off or compliance); "withheld": the fixed W12 notice;
    # "mixed" (W14): the model's narrative with failing paragraphs replaced by the rule writer's
    narrative_source: Literal["model", "fixture", "rules", "withheld", "mixed"] = "rules"
    # W14: paragraphs of the released narrative that came from the rule writer ("mixed" only),
    # and every repair or replacement made to the writer's text, in order
    rules_paragraphs: int = 0
    narrative_patches: list[str] = Field(default_factory=list)


class ScreeningReport(Model):
    run_id: str
    as_of: datetime
    profile: UserProfile
    regime: MarketRegime
    allocation: AllocationPlan
    trends: list[TrendSignal]
    universe: list[str]
    quality: list[QualityCheck] = Field(default_factory=list)  # passed + excluded, in run order
    csp_candidates: list[OptionCandidate]
    csp_exclusions: list[str] = Field(default_factory=list)  # W26: dropped by an earnings rule
    leaps_candidates: list[OptionCandidate]
    pmcc_candidates: list[PMCCCandidate]
    ranked: list[RankedCandidate]
    portfolio: SizedPortfolio
    risk: RiskReport
    narrative: Narrative  # Phase 10: tagged paragraphs with [Sn] citations
    narrative_markdown: str  # the same text joined, for the API/UI and the Markdown report
    citations: list[Citation] = Field(default_factory=list)  # numbered sources the text cites
    verification: VerificationResult
    compliance: ComplianceReport | None = None  # Phase 10 step 10.4: the eight checks + audit id
    audit_log: list[ComplianceReport] = Field(default_factory=list)  # every evaluation this run
    goal_plan: GoalPlan | None = None  # Phase 12: present when the run carried a goal
    news_briefs: list[NewsBrief] = Field(default_factory=list)  # Phase 12: News Desk
    news_flags: list[NewsFlag] = Field(default_factory=list)
    bottlenecks: list[BottleneckSignal] = Field(default_factory=list)  # Phase 11: the board
    errors: list[str]
    metadata: RunMetadata
    disclaimer: str
    # W12: the gate would not release the narrative. The narrative is then the fixed withheld
    # notice, ``portfolio`` holds no positions and there is no goal plan; the candidate tables and
    # the constraint checks stay, because they are computed facts. ``withheld_reasons`` are the
    # suitability reason codes (or the failed check names) the notice prints.
    withheld: bool = False
    withheld_reasons: list[str] = Field(default_factory=list)
