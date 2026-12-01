"""BrainService — the single object the memory integration layer builds (FEAT-889 M5).

Composes the per-tenant ``BrainRegistry``, the ``SchedulerLease`` and the ``DreamScheduler``. The
FEAT-892 ``AgentMemoryMixin`` constructs one per agent, calls ``start()`` / ``stop()``, and calls
``search(query, tenant_id)`` on the read path with the server-resolved tenant.
"""

from __future__ import annotations

import logging
import re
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


def _agent_dirname(agent_id: str) -> str:
    """Return a safe single path segment derived from an agent display name."""
    dirname = _UNSAFE_RUN.sub("-", agent_id).lstrip("-._")
    if not dirname:
        raise ValueError(f"invalid_configuration: agent id {agent_id!r} cannot name a brain directory")
    return dirname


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
        self.brain_root = (
            Path(brain_root)
            if brain_root is not None
            else secure_path(_DEFAULT_BRAINS_DIR.expanduser(), _agent_dirname(agent_id), name="agent id")
        )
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
        if has_legacy_brain(self.brain_root):
            self.logger.warning(
                "legacy FEAT-390 brain ignored; move it under tenants/<tenant>/ by hand: %s",
                self.brain_root / "wiki.db",
            )
        await self._scheduler.start()
        self._started = True

    async def stop(self) -> None:
        """Stop the scheduler idempotently."""
        if not self._started:
            return
        await self._scheduler.stop()
        self._started = False

    async def search(self, query: str, tenant_id: str, max_tokens: int = 600) -> str:
        """Return packed pages for one scope, or an empty string on any read failure."""
        try:
            store = self._registry.get(tenant_id)
            return await store.search(query, max_tokens=max_tokens)
        except ValueError as exc:
            self.logger.warning("BrainService.search rejected tenant %r: %s", tenant_id, exc)
            return ""
        except Exception as exc:  # noqa: BLE001 - memory must never break the read path
            self.logger.warning("BrainService.search failed for tenant %r: %s", tenant_id, exc)
            return ""

    async def run_now(self, tenant_id: str | None = None) -> list[DreamCycleReport]:
        """Run a cycle now for one scope or all known scopes."""
        return await self._scheduler.run_now(tenant_id)

    async def forget_derived(self, tenant_id: str, episodes: Sequence[EpisodicMemory]) -> list[str]:
        """Delete pages named by the episodes' ``consolidated_into`` metadata."""
        page_ids: list[str] = []
        seen: set[str] = set()
        for episode in episodes:
            page_id = episode.metadata.get("consolidated_into")
            if not isinstance(page_id, str) or not page_id or page_id in seen:
                continue
            seen.add(page_id)
            page_ids.append(page_id)

        if not page_ids:
            return []

        store = self._registry.get(tenant_id)
        deleted = await store.delete_pages(page_ids)
        self.logger.info("Deleted %d derived brain page(s) for tenant %s", len(deleted), tenant_id)
        return deleted

    def admin_toolkit(self) -> "BrainAdminToolkit":
        """The administrator toolkit for this brain (one cached instance). Never self-registered."""
        if self._admin_toolkit is None:
            from .toolkit import BrainAdminToolkit

            self._admin_toolkit = BrainAdminToolkit(self)
        return self._admin_toolkit
