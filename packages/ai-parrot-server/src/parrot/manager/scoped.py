"""Scoped AgentTalk bot instances (FEAT-969): synchronous lease bookkeeping.

The cache decides what exists and what is reclaimable; ``BotManager`` builds and cleans.
Nothing here awaits or calls ``cleanup()``.
"""
from __future__ import annotations

import asyncio
import math
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from parrot.bots.abstract import AbstractBot

# Upper bound of the ``retry_after`` hint (seconds) so a long idle TTL never tells clients to wait for ages.
_MAX_RETRY_AFTER = 60


@dataclass(frozen=True)
class BotScope:
    """Identity of one scoped instance. ``tenant`` None is the global scope; ``user_id`` is never empty."""

    agent: str
    tenant: str | None
    user_id: str
    session_id: str | None


@dataclass
class ScopedBotEntry:
    """One built scoped instance. ``cleaned`` is the identity guard: a cleaned entry is never returned."""

    scope: BotScope
    bot: "AbstractBot"
    leases: int = 0
    last_used: float = 0.0
    retired: bool = False
    cleaned: bool = False


class ScopedBotLimitError(Exception):
    """The user holds ``max_per_user`` scoped instances and all of them are in use."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"scoped instance limit reached; retry after {retry_after}s")
        self.retry_after = retry_after


class ScopedBotCache:
    """Decides what exists and what is reclaimable; the manager builds and cleans."""

    def __init__(self, *, idle_ttl: float, max_per_user: int, clock: Callable[[], float] = time.monotonic) -> None:
        """``max_per_user`` counts live entries of one ``(tenant, user_id)`` across agents and sessions."""
        self._idle_ttl = idle_ttl
        self._max_per_user = max_per_user
        self._clock = clock
        self._live: dict[BotScope, ScopedBotEntry] = {}
        self._pending: dict[BotScope, asyncio.Future[ScopedBotEntry]] = {}
        self._retired: list[ScopedBotEntry] = []
        self._generation: dict[str, int] = {}  # bumped by retire_agent
        self._reserved_gen: dict[BotScope, int] = {}  # generation at reservation time

    def lease(self, scope: BotScope) -> ScopedBotEntry | None:
        """Return the live entry of ``scope`` with one more lease and a fresh ``last_used``, or None."""
        entry = self._live.get(scope)
        if entry is None or entry.cleaned:
            return None
        entry.leases += 1
        entry.last_used = self._clock()
        return entry

    def pending(self, scope: BotScope) -> "asyncio.Future[ScopedBotEntry] | None":
        """The in-flight build of ``scope``, so a concurrent request awaits it instead of building twice."""
        return self._pending.get(scope)

    def _user_count(self, scope: BotScope) -> int:
        """Live entries plus in-flight builds of the same ``(tenant, user_id)``."""
        same = lambda s: s.tenant == scope.tenant and s.user_id == scope.user_id  # noqa: E731
        return sum(1 for s in self._live if same(s)) + sum(1 for s in self._pending if same(s))

    def _retry_after(self) -> int:
        """Deterministic hint: the idle TTL rounded up, capped at ``_MAX_RETRY_AFTER`` seconds (min 1)."""
        return max(1, min(_MAX_RETRY_AFTER, math.ceil(self._idle_ttl)))

    def reserve(self, scope: BotScope) -> tuple["asyncio.Future[ScopedBotEntry]", list[ScopedBotEntry]]:
        """Register an in-flight build and return the entries evicted to make room.

        Evicts the least-recently-used unleased entries of the same ``(tenant, user_id)`` until the user
        is under ``max_per_user``. Raises ``ScopedBotLimitError`` when the user is at the cap and every
        entry is leased; nothing is reserved in that case. ``retry_after`` is the idle TTL rounded up and
        capped at 60 seconds (at least 1).
        """
        candidates = sorted(
            (e for s, e in self._live.items() if s.tenant == scope.tenant and s.user_id == scope.user_id and e.leases == 0),
            key=lambda e: e.last_used,
        )
        count = self._user_count(scope)
        evicted: list[ScopedBotEntry] = []
        for entry in candidates:
            if count < self._max_per_user:
                break
            evicted.append(entry)
            count -= 1
        if count >= self._max_per_user:
            raise ScopedBotLimitError(self._retry_after())
        for entry in evicted:
            self._live.pop(entry.scope, None)
            entry.cleaned = True
        future: asyncio.Future[ScopedBotEntry] = asyncio.get_running_loop().create_future()
        self._pending[scope] = future
        self._reserved_gen[scope] = self._generation.get(scope.agent, 0)
        return future, evicted

    def install(self, scope: BotScope, bot: "AbstractBot") -> ScopedBotEntry:
        """Store the built instance with one lease, resolve the pending future and return the entry."""
        entry = ScopedBotEntry(scope=scope, bot=bot, leases=1, last_used=self._clock())
        if self._reserved_gen.pop(scope, 0) != self._generation.get(scope.agent, 0):
            # The agent was reloaded while this build was in flight: serve this request, never cache it.
            entry.retired = True
            self._retired.append(entry)
        else:
            self._live[scope] = entry
        future = self._pending.pop(scope, None)
        if future is not None and not future.done():
            future.set_result(entry)
        return entry

    def fail(self, scope: BotScope, exc: BaseException) -> None:
        """Drop the reservation of a failed build and propagate ``exc`` to its waiters."""
        future = self._pending.pop(scope, None)
        self._reserved_gen.pop(scope, None)
        if future is None or future.done():
            return
        future.set_exception(exc)
        # Mark as retrieved: with no waiter the loop would warn "exception was never retrieved".
        future.exception()

    def release(self, entry: ScopedBotEntry) -> bool:
        """Drop one lease. Returns True when the entry is retired and now has no lease (clean it now)."""
        entry.leases = max(0, entry.leases - 1)
        entry.last_used = self._clock()
        if entry.retired and entry.leases == 0 and not entry.cleaned:
            entry.cleaned = True
            if entry in self._retired:
                self._retired.remove(entry)
            return True
        return False

    def retire_agent(self, agent: str) -> list[ScopedBotEntry]:
        """Detach every entry of ``agent`` so new requests build anew; return those with no lease."""
        ready: list[ScopedBotEntry] = []
        self._generation[agent] = self._generation.get(agent, 0) + 1
        for scope in [s for s in self._live if s.agent == agent]:
            entry = self._live.pop(scope)
            if entry.leases == 0:
                entry.cleaned = True
                ready.append(entry)
            else:
                entry.retired = True
                self._retired.append(entry)
        return ready

    def reclaimable(self) -> list[ScopedBotEntry]:
        """Detach and return unleased entries idle past ``idle_ttl`` and unleased retired entries."""
        now = self._clock()
        out: list[ScopedBotEntry] = []
        for scope, entry in list(self._live.items()):
            if entry.leases == 0 and now - entry.last_used > self._idle_ttl:
                del self._live[scope]
                out.append(entry)
        for entry in [e for e in self._retired if e.leases == 0]:
            self._retired.remove(entry)
            out.append(entry)
        for entry in out:
            entry.cleaned = True
        return out

    def all_entries(self) -> list[ScopedBotEntry]:
        """Every entry not yet cleaned (live and retired) — what shutdown must clean."""
        entries = [e for e in (*self._live.values(), *self._retired) if not e.cleaned]
        self._live.clear()
        self._retired.clear()
        for entry in entries:
            entry.cleaned = True
        return entries
