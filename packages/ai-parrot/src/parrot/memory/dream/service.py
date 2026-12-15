"""BrainService — the single object the memory integration layer builds (FEAT-889 M5).

Composes the per-tenant ``BrainRegistry``, the ``SchedulerLease`` and the ``DreamScheduler``. The
FEAT-892 ``AgentMemoryMixin`` constructs one per agent, calls ``start()`` / ``stop()``, and calls
``search(query, tenant_id)`` on the read path with the server-resolved tenant.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from parrot.utils.paths import secure_path

from ..episodic.models import EpisodicMemory, MemoryNamespace
from ..episodic.store import EpisodicMemoryStore
from .lease import SchedulerLease
from .models import DreamConfig, DreamCycleReport
from .runner import DreamCycleRunner
from .scheduler import DreamScheduler
from .scope import LOCK_FILENAME, BrainRegistry, has_legacy_brain

if TYPE_CHECKING:
    from .toolkit import BrainAdminToolkit

_DEFAULT_BRAINS_DIR = Path("~/.parrot/brains")
_UNSAFE_RUN = re.compile(r"[^A-Za-z0-9._-]+")
_HASHED_SUFFIX = re.compile(r"-[0-9a-f]{12}$")


def _agent_dirname(agent_id: str) -> str:
    """Return a safe, collision-free single path segment for an agent display name.

    A name that already is a safe segment is used unchanged. Any other name is sanitised and suffixed
    with a short hash of the raw name, so ``"Sales Bot"`` and ``"Sales-Bot"`` never share a brain root;
    a name with no usable character becomes ``agent-<hash>``. Every hashed name ends in ``-<12 hex>``,
    so a safe name that already ends that way is hashed too: an unchanged name can never equal a hashed one.

    Args:
        agent_id: The agent's display name.

    Returns:
        One path segment under the default brains directory.

    Raises:
        ValueError: If ``agent_id`` is blank.
    """
    if not agent_id.strip():
        raise ValueError(f"invalid_configuration: agent id {agent_id!r} cannot name a brain directory")
    dirname = _UNSAFE_RUN.sub("-", agent_id).lstrip("-._")
    if dirname == agent_id and not _HASHED_SUFFIX.search(dirname):
        return dirname
    digest = hashlib.sha256(agent_id.encode("utf-8")).hexdigest()[:12]
    return f"{dirname}-{digest}" if dirname else f"agent-{digest}"


def _legacy_brain_roots(agent_id: str, brain_root: Path) -> tuple[Path, ...]:
    """Return the directories that may hold a FEAT-390 brain of this agent under the default root.

    FEAT-390 named the directory with the raw agent id, so a sanitised name hides it. The raw path is
    only probed for a file, never created or written, so any single segment qualifies, spaces and
    non-ASCII included; a name that is not one segment (``/``, ``..``, NUL) is not probed.

    Args:
        agent_id: The agent's display name.
        brain_root: The sanitised default brain root of this agent.

    Returns:
        ``brain_root`` and, when it differs, the raw-id directory.
    """
    separators = {"/", "\x00", os.sep, os.altsep or "/"}
    if agent_id in {".", ".."} or any(separator in agent_id for separator in separators):
        return (brain_root,)
    raw_root = _DEFAULT_BRAINS_DIR.expanduser().resolve() / agent_id
    return (brain_root,) if raw_root == brain_root else (brain_root, raw_root)


class BrainService:
    """Tenant-scoped brain for one agent: search, dream cycles, derived-page forgetting."""

    def __init__(
        self,
        agent_id: str,
        episodic_store: EpisodicMemoryStore,
        brain_root: Path | None = None,
        llm_client: Any = None,
        interval_hours: float = 24.0,
        config: DreamConfig | None = None,
    ) -> None:
        self.logger = logging.getLogger(__name__)
        self.agent_id = agent_id
        if brain_root is not None:
            self.brain_root = Path(brain_root)
            self._legacy_roots: tuple[Path, ...] = (self.brain_root,)
        else:
            self.brain_root = secure_path(_DEFAULT_BRAINS_DIR.expanduser(), _agent_dirname(agent_id), name="agent id")
            self._legacy_roots = _legacy_brain_roots(agent_id, self.brain_root)
        self._episodic_store = episodic_store
        self._llm_client = llm_client
        self._config = config or DreamConfig()
        self._registry = BrainRegistry(self.brain_root, agent_id)
        self._scheduler = DreamScheduler(
            self._make_runner,
            self._registry,
            SchedulerLease(self.brain_root / LOCK_FILENAME),
            interval_hours=interval_hours,
            config=self._config,
            drain=self.drain_forgotten,
        )
        self._started = False
        self._admin_toolkit: Any = None

    @property
    def registry(self) -> BrainRegistry:
        """Return the per-tenant store registry for read-only administrative use."""
        return self._registry

    @property
    def scheduler(self) -> DreamScheduler:
        """Return the lease-guarded scheduler for read-only administrative use."""
        return self._scheduler

    def _make_runner(self, tenant_id: str) -> DreamCycleRunner:
        """Build a runner for one tenant scope, never an organisation brain."""
        return DreamCycleRunner(
            self._episodic_store,
            self._registry.get(tenant_id),
            MemoryNamespace(tenant_id=tenant_id, agent_id=self.agent_id),
            llm_client=self._llm_client,
            config=self._config,
        )

    async def start(self) -> None:
        """Start the scheduler idempotently and warn once about a legacy brain."""
        if self._started:
            return
        for root in self._legacy_roots:
            if has_legacy_brain(root):
                self.logger.warning(
                    "legacy FEAT-390 brain ignored; move it under tenants/<tenant>/ by hand: %s",
                    root / "wiki.db",
                )
        await self._scheduler.start()
        self._started = True

    async def stop(self) -> None:
        """Stop the scheduler idempotently."""
        if not self._started:
            return
        await self._scheduler.stop()
        self._started = False

    async def pending_forgotten_pages(self, tenant_id: str) -> frozenset[str]:
        """Return the pages derived from forgotten episodes that the drain has not removed yet.

        Every read of the brain leaves these pages out, so a forget takes effect on the next read and
        does not wait for the drain. A read must call this before it reads the pages: the drain clears
        the pending mark only after the page is gone.

        Args:
            tenant_id: The tenant scope to look in.

        Returns:
            The page ids still to be removed, without a limit.

        Raises:
            Exception: Whatever the episodic store raises; a caller must not read the pages then.
        """
        episodes = await self._episodic_store.get_forgotten_derivations(
            {"agent_id": self.agent_id, "tenant_id": tenant_id}, sys.maxsize
        )
        return frozenset(page_id for episode in episodes for page_id in self._derived_page_ids(episode))

    async def search(self, query: str, tenant_id: str, max_tokens: int = 600) -> str:
        """Return packed pages for one scope, or an empty string on any read failure.

        Pages derived from a forgotten episode are left out. If they cannot be listed, the search fails
        closed and returns an empty string.
        """
        try:
            store = self._registry.get(tenant_id)
            pending = await self.pending_forgotten_pages(tenant_id)
            return await store.search(query, max_tokens=max_tokens, exclude=pending)
        except ValueError as exc:
            self.logger.warning("BrainService.search rejected tenant %r: %s", tenant_id, exc)
            return ""
        except Exception as exc:  # noqa: BLE001 - memory must never break the read path
            self.logger.warning("BrainService.search failed for tenant %r: %s", tenant_id, exc)
            return ""

    async def list_pages(self, tenant_id: str, category: str | None = None) -> list[dict[str, Any]]:
        """List the pages of an existing scope, without the ones derived from a forgotten episode.

        Args:
            tenant_id: The tenant scope to read. An unknown one is not created.
            category: Optional category filter.

        Returns:
            Page stubs without bodies; empty when the scope does not exist.

        Raises:
            ValueError: If the tenant id is invalid.
        """
        store = self._registry.find(tenant_id)
        if store is None:
            return []
        return await store.list_pages(category=category, exclude=await self.pending_forgotten_pages(tenant_id))

    async def read_page(self, tenant_id: str, page_id: str) -> dict[str, Any] | None:
        """Read one page of an existing scope in full.

        Args:
            tenant_id: The tenant scope to read. An unknown one is not created.
            page_id: The page to read.

        Returns:
            The page, or ``None`` when it or its scope does not exist, or a forgotten episode produced it.

        Raises:
            ValueError: If the tenant id is invalid.
        """
        store = self._registry.find(tenant_id)
        if store is None or page_id in await self.pending_forgotten_pages(tenant_id):
            return None
        return await store.get_page(page_id)

    async def run_now(self, tenant_id: str | None = None) -> list[DreamCycleReport]:
        """Run a cycle now for one scope or all known scopes."""
        return await self._scheduler.run_now(tenant_id)

    @staticmethod
    def _derived_page_ids(episode: EpisodicMemory) -> list[str]:
        """Return distinct finalized and intended publication IDs for an episode."""
        metadata = episode.metadata or {}
        pending = metadata.get("consolidation_pending", [])
        if not isinstance(pending, list):
            pending = []
        return list(
            dict.fromkeys(
                page_id
                for page_id in [metadata.get("consolidated_into"), *pending]
                if isinstance(page_id, str) and page_id
            )
        )

    async def forget_derived(self, tenant_id: str, episodes: Sequence[EpisodicMemory]) -> list[str]:
        """Delete finalized pages and every page an interrupted publication may have written.

        Every page is attempted before a failure is reported, and repeating the call is safe.

        Args:
            tenant_id: Tenant scope that owns the pages.
            episodes: Source episodes whose derived pages must go.

        Returns:
            The page ids that no longer exist: deleted, or already absent.

        Raises:
            ValueError: If the tenant id is invalid.
            RuntimeError: If any page could not be deleted; the message names the page ids left.
        """
        page_ids: list[str] = []
        seen: set[str] = set()
        for episode in episodes:
            for page_id in self._derived_page_ids(episode):
                if page_id not in seen:
                    seen.add(page_id)
                    page_ids.append(page_id)

        if not page_ids:
            return []

        store = self._registry.get(tenant_id)
        removed, failed = await store.remove_pages(page_ids)
        self.logger.info("Removed %d derived brain page(s) for tenant %s", len(removed), tenant_id)
        if failed:
            raise RuntimeError(f"Could not delete {len(failed)} derived brain page(s): {', '.join(failed)}")
        return removed

    async def drain_forgotten(self, limit: int = 500) -> list[str]:
        """Delete the pages derived from episodes their users forgot (FEAT-889 R7). Never raises.

        The user-memory forget only marks its source episodes ``forgotten``; this brain removes what they
        were consolidated into. The scheduler calls it in the lease-holding process, under the cycle lock,
        after every cycle and on every wake, so it never races a cycle that is writing a page from an
        episode forgotten meanwhile. A page deleted or already absent is recorded on its episodes
        (``forgotten_page_removed``); one whose deletion failed stays pending for the next drain. Each
        tenant scope is drained on its own, so a scope whose store keeps failing never starves another.

        Args:
            limit: Maximum number of forgotten episodes handled per tenant scope and drain.

        Returns:
            The page ids removed (deleted, or found already absent).
        """
        removed: list[str] = []
        for tenant_id in self._registry.known_tenants():
            removed.extend(await self._drain_tenant(tenant_id, limit))
        if removed:
            self.logger.info("Removed %d brain page(s) derived from forgotten episodes", len(removed))
        return removed

    async def _drain_tenant(self, tenant_id: str, limit: int) -> list[str]:
        """Drain one tenant scope; any failure is logged and left for the next drain.

        Args:
            tenant_id: The tenant scope to drain.
            limit: Maximum number of forgotten episodes handled.

        Returns:
            The page ids removed in this scope.
        """
        try:
            episodes = await self._episodic_store.get_forgotten_derivations(
                {"agent_id": self.agent_id, "tenant_id": tenant_id}, limit
            )
            derivations = {episode.episode_id: self._derived_page_ids(episode) for episode in episodes}
            pageless = [episode_id for episode_id, page_ids in derivations.items() if not page_ids]
            await self._episodic_store.mark_derivation_removed(pageless)
            pages = list(dict.fromkeys(page_id for page_ids in derivations.values() for page_id in page_ids))
            if not pages:
                return []
            handled, _failed = await self._registry.get(tenant_id).remove_pages(pages)
            handled_ids = set(handled)
            await self._episodic_store.mark_derivation_removed(
                [
                    episode_id
                    for episode_id, page_ids in derivations.items()
                    if page_ids and handled_ids.issuperset(page_ids)
                ]
            )
        except Exception as exc:  # noqa: BLE001 - the scheduler loop must keep running; retried next drain
            self.logger.warning("Forgotten-episode drain failed for tenant %s: %s", tenant_id, exc)
            return []
        return handled

    def admin_toolkit(self) -> "BrainAdminToolkit":
        """The administrator toolkit for this brain (one cached instance). Never self-registered."""
        if self._admin_toolkit is None:
            from .toolkit import BrainAdminToolkit

            self._admin_toolkit = BrainAdminToolkit(self)
        return self._admin_toolkit
