"""Run an eval's model calls several at a time, and stop paying at a cap.

A live eval spends nearly all its time waiting on the provider: about 3,400 calls one after
another took hours. ``pmap`` keeps up to ``workers`` calls in flight and returns the results in
input order, so every report is built from the same rows in the same order as a sequential run.
``SpendCap`` wraps an ``LLMClient``'s provider and refuses new calls once the dollars reported
by the provider reach the cap; calls already in flight finish, so a run can pass the cap by at most
``workers`` calls.

Rate limits: the OpenRouter and Anthropic SDK clients already retry 429 and 5xx answers with
exponential backoff and honour ``Retry-After`` (``max_retries=3``); ``evals/trade_baseline.ask``
does the same by hand.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

T = TypeVar("T")
R = TypeVar("R")

DEFAULT_WORKERS = 8
WORKERS = max(int(os.environ.get("EVAL_WORKERS", DEFAULT_WORKERS)), 1)


def set_workers(n: int) -> None:
    """``--workers N``: 1 runs every call in the calling thread, one after another."""
    global WORKERS
    WORKERS = max(int(n), 1)


def pmap(fn: Callable[[T], R], items: Iterable[T], workers: int | None = None) -> list[R]:
    """``[fn(x) for x in items]`` with up to ``workers`` calls at once, results in input order.

    The first failure (in input order) is raised, as a sequential loop would raise it; calls not
    yet started are cancelled so a failing run does not keep spending."""
    todo = list(items)
    n = WORKERS if workers is None else max(workers, 1)
    if n == 1 or len(todo) <= 1:
        return [fn(x) for x in todo]
    pool = ThreadPoolExecutor(max_workers=min(n, len(todo)), thread_name_prefix="eval")
    try:
        futures = [pool.submit(fn, x) for x in todo]
        return [f.result() for f in futures]
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


class BudgetExceededError(RuntimeError):
    """The spend cap was reached; no further model calls are made."""


class SpendCap:
    """A provider wrapper that counts dollars across threads and refuses calls past ``max_usd``."""

    def __init__(self, provider: Any, max_usd: float) -> None:
        self.provider = provider
        self.max_usd = float(max_usd)
        self.spent = 0.0
        self.calls = 0
        # calls refused at the cap; the app catches model errors in places (the explainer falls
        # back to its template, a judge counts an error), so a caller checks this, not exceptions
        self.refused = 0
        self._lock = threading.Lock()

    @property
    def name(self) -> str:
        return str(self.provider.name)

    def complete(self, **kwargs: Any) -> Any:
        with self._lock:
            if self.spent >= self.max_usd:
                self.refused += 1
                raise BudgetExceededError(
                    f"spend cap ${self.max_usd:.2f} reached after ${self.spent:.4f} "
                    f"({self.calls} calls)"
                )
        out, usage = self.provider.complete(**kwargs)
        with self._lock:
            self.spent += float(usage.cost_usd)
            self.calls += 1
        return out, usage


def cap_spend(llm: Any, max_usd: float) -> SpendCap:
    """Put a ``SpendCap`` between ``llm`` and its provider; returns it so the caller can read
    ``spent``. Every model call the client makes goes through it, judges included."""
    cap = SpendCap(llm.provider, max_usd)
    llm.provider = cap
    return cap
