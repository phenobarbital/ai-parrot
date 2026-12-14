"""Brain scope — map a (tenant, agent) pair to a contained brain directory (FEAT-889 M1).

A brain is scoped by the server-resolved tenant of the request and the agent. Each scope lives
under ``<brain_root>/tenants/<tenant_id>/`` (``wiki.db`` + ``dream_state.json``). The set of
directories under ``tenants/`` is the set of known scopes, so it survives a restart with no
registry file. A FEAT-390 ``wiki.db`` directly under ``brain_root`` is legacy: detected, never
read or written.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict

from parrot.utils.paths import secure_path

from .brain import BrainStore

logger = logging.getLogger(__name__)

TENANTS_DIRNAME: Final[str] = "tenants"
WIKI_FILENAME: Final[str] = "wiki.db"
STATE_FILENAME: Final[str] = "dream_state.json"
LOCK_FILENAME: Final[str] = "dream.lock"


class BrainScope(BaseModel):
    """Identity of one brain: the request tenant and the agent."""

    model_config = ConfigDict(frozen=True)

    tenant_id: str
    agent_id: str


def scope_dir(brain_root: Path, tenant_id: str) -> Path:
    """Return ``brain_root/tenants/<tenant_id>``, contained in ``brain_root``. Creates nothing.

    Raises:
        ValueError: If tenant_id is unsafe or reserved, or the path escapes brain_root.
    """
    from parrot.skills.tenancy import validate_tenant_id

    return secure_path(brain_root, TENANTS_DIRNAME, validate_tenant_id(tenant_id), name="tenant id")


def has_legacy_brain(brain_root: Path) -> bool:
    """True when a FEAT-390 un-scoped ``wiki.db`` sits directly under ``brain_root``."""
    return (Path(brain_root) / WIKI_FILENAME).is_file()


class BrainRegistry:
    """Resolves and caches one ``BrainStore`` per tenant for a single agent.

    Attributes:
        brain_root: The agent's brain root directory.
        agent_id: The owning agent.
    """

    def __init__(self, brain_root: Path, agent_id: str) -> None:
        self.logger = logging.getLogger(__name__)
        self.brain_root = Path(brain_root)
        self.agent_id = agent_id
        self._stores: dict[str, BrainStore] = {}

    def get(self, tenant_id: str) -> BrainStore:
        """Return the scope's store, creating its directory on first use.

        Raises:
            ValueError: For an unsafe, reserved or escaping tenant id (no directory is created).
        """
        store = self._stores.get(tenant_id)
        if store is not None:
            return store
        directory = scope_dir(self.brain_root, tenant_id)
        store = BrainStore(
            directory,
            wiki_name=f"brain-{self.agent_id}-{tenant_id}",
            asserted_by=f"agent:{self.agent_id}",
        )
        self._stores[tenant_id] = store
        return store

    def find(self, tenant_id: str) -> BrainStore | None:
        """Return the scope's store, or ``None`` when the scope does not exist. Creates nothing.

        Raises:
            ValueError: For an unsafe, reserved or escaping tenant id.
        """
        if not scope_dir(self.brain_root, tenant_id).is_dir():
            return None
        return self.get(tenant_id)

    def known_tenants(self) -> list[str]:
        """Tenant ids with a directory under ``brain_root/tenants``, sorted."""
        tenants_root = self.brain_root / TENANTS_DIRNAME
        if not tenants_root.is_dir():
            return []

        tenants: list[str] = []
        for entry in sorted(tenants_root.iterdir()):
            if not entry.is_dir():
                continue
            try:
                scope_dir(self.brain_root, entry.name)
            except ValueError as exc:
                self.logger.warning("Skipping tenant directory %s: %s", entry, exc)
                continue
            tenants.append(entry.name)
        return tenants
