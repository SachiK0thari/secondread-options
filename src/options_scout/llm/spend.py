"""LLM spend guard for a hosted demo (deployment plan D6).

The operator pays for every visitor's model calls. On a hosted demo (``hosted_demo: true``) with a
live model, ``LLMClient.from_config`` wraps the live provider in ``BudgetedProvider``: each call's
cost is added to a per-day ledger, and once a browser session has spent ``per_session_usd`` today,
or the whole deployment ``daily_usd``, the call goes to the rule-based stand-in instead. That is
the path the app already takes when a live reply fails Compliance, so the visitor still gets a
checked answer; the next day (UTC) starts afresh.

The session is a random id the UI keeps in ``st.session_state`` and sets with ``set_scope`` at the
top of each script run; LangGraph copies context variables into its worker threads, so the id
reaches every node. Calls with no session (the API, the MCP server) count against the daily
ceiling only. Without sign-in a visitor can open a new session, so the daily ceiling is the real
bound; the per-session cap stops one session from spending the day's budget alone.

The ledger stores only the day, the random session id and dollar amounts: no text, no person.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypeVar

from pydantic import BaseModel

from options_scout.core.models import TokenUsage

if TYPE_CHECKING:
    from options_scout.llm.client import LLMProvider

T = TypeVar("T", bound=BaseModel)
Blocked = Literal["session", "daily"]

_SCOPE: ContextVar[str | None] = ContextVar("options_scout_spend_scope", default=None)
_DAILY = "*"  # the deployment-wide row; session ids are hex, so they never collide with it
_KEEP_DAYS = 7  # older rows are pruned when the ledger opens

NOTICES: dict[Blocked, str] = {
    "session": (
        "This session has used its share of today's model budget for the demo. Answers now come "
        "from the rule-based writer, still checked by the Compliance agent."
    ),
    "daily": (
        "Today's model budget for this demo is used up. Answers now come from the rule-based "
        "writer, still checked by the Compliance agent, until the budget resets at 00:00 UTC."
    ),
}


def set_scope(scope: str | None) -> None:
    """Charge this context's model calls to ``scope`` (one Streamlit script run sets it once)."""
    _SCOPE.set(scope)


def current_scope() -> str | None:
    return _SCOPE.get()


@contextmanager
def spend_scope(scope: str | None) -> Iterator[None]:
    token = _SCOPE.set(scope)
    try:
        yield
    finally:
        _SCOPE.reset(token)


class SpendLedger:
    """Dollars spent per UTC day: one row for the deployment, one per browser session."""

    def __init__(
        self,
        db_path: Path,
        *,
        daily_usd: float,
        per_session_usd: float,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if daily_usd < 0 or per_session_usd < 0:
            raise ValueError("spend limits must be zero or more")
        self.db_path = db_path
        self.daily_usd = daily_usd
        self.per_session_usd = per_session_usd
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS spend ("
                " day TEXT NOT NULL, scope TEXT NOT NULL, usd REAL NOT NULL DEFAULT 0,"
                " PRIMARY KEY (day, scope))"
            )
            cutoff = (self._today() - timedelta(days=_KEEP_DAYS)).isoformat()
            con.execute("DELETE FROM spend WHERE day < ?", (cutoff,))

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # one short connection per operation: the UI's script threads share this object, and
        # SQLite's own file lock (30 s wait) orders writes from other processes
        with self._lock, closing(sqlite3.connect(self.db_path, timeout=30)) as con, con:
            yield con

    def _today(self) -> datetime:
        return self._clock().astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)

    def _day(self) -> str:
        return self._today().date().isoformat()

    def _spent(self, scope: str) -> float:
        with self._connect() as con:
            row = con.execute(
                "SELECT usd FROM spend WHERE day = ? AND scope = ?", (self._day(), scope)
            ).fetchone()
        return float(row[0]) if row else 0.0

    def spent_today(self, scope: str | None = None) -> float:
        """The deployment's spend today, or one session's when ``scope`` is given."""
        return self._spent(_DAILY if scope is None else scope)

    def record(self, scope: str | None, usd: float) -> None:
        if usd <= 0:
            return
        day = self._day()
        rows = [(day, _DAILY, usd)] + ([(day, scope, usd)] if scope else [])
        with self._connect() as con:
            con.executemany(
                "INSERT INTO spend (day, scope, usd) VALUES (?, ?, ?) "
                "ON CONFLICT (day, scope) DO UPDATE SET usd = usd + excluded.usd",
                rows,
            )

    def blocked(self, scope: str | None) -> Blocked | None:
        """Why the next model call may not go out, or ``None`` when it may."""
        if self.spent_today() >= self.daily_usd:
            return "daily"
        if scope is not None and self.spent_today(scope) >= self.per_session_usd:
            return "session"
        return None


class BudgetedProvider:
    """A live provider that answers through ``fallback`` once the ledger says the budget is spent.

    A call is let through while the budget is not yet reached, so the last call of a day can take
    the total a few tenths of a cent past the limit; the OpenRouter key's own credit limit is the
    hard backstop. A live call that raises is not charged here (its cost is unknown to the app).
    """

    def __init__(self, live: LLMProvider, fallback: LLMProvider, ledger: SpendLedger) -> None:
        self.live = live
        self.fallback = fallback
        self.ledger = ledger
        self.name = live.name

    def complete(
        self, *, task: str, model: str, system: str, user: str, schema: type[T], max_tokens: int
    ) -> tuple[T, TokenUsage]:
        scope = current_scope()
        target = self.fallback if self.ledger.blocked(scope) else self.live
        out, usage = target.complete(
            task=task, model=model, system=system, user=user, schema=schema, max_tokens=max_tokens
        )
        if target is self.live:
            self.ledger.record(scope, usage.cost_usd)
        return out, usage

    def notice(self, scope: str | None) -> str | None:
        """What to tell the visitor when this session's calls go to the stand-in, else ``None``."""
        reason = self.ledger.blocked(scope)
        return NOTICES[reason] if reason else None
