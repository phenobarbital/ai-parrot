"""Opt-in Navigator graph demo; credentials and authorization come from the host.

Set ``NAVIGATOR_GRAPH_CONFIG`` to a host-owned JSON policy file before running
this module. The file supplies graph-store path, connection metadata, limits,
taxonomy, and canonical authorization grants. Credentials remain in the
environment variable named by ``connection.credentials_env``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any

from parrot.bots.database import DatabaseAgent
from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher
from parrot.knowledge.wiki.schema.graph_models import (
    ConnectionSpec,
    GraphAccess,
    GraphLimits,
    SamplePolicy,
    Taxonomy,
)
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
from parrot.knowledge.wiki.schema.graph_service import DatabaseGraphService
from parrot.knowledge.wiki.schema.store import SchemaStore

logger = logging.getLogger(__name__)

_CONFIG_ENV = "NAVIGATOR_GRAPH_CONFIG"
_DOMAIN_PROMPT = """Find people with access to the requested Navigator module.

Use the governed graph tools to discover the schema and supported relationship
paths. For explicit access, require every relevant active status. Return each
person once using only permitted names; use internal identities only to
deduplicate, never as a displayed value. Report active superusers separately
as implicit access. If a module slug belongs to multiple client or program
contexts, ask for the missing context before continuing.
"""


def _load_host_config() -> dict[str, Any]:
    """Load the host-owned policy without accepting policy from a question.

    Returns:
        Parsed JSON configuration.

    Raises:
        RuntimeError: If the host configuration variable is absent or invalid.
    """
    config_name = os.environ.get(_CONFIG_ENV)
    if not config_name:
        raise RuntimeError(f"Set {_CONFIG_ENV} to a host-owned graph policy file.")
    try:
        payload = json.loads(Path(config_name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Navigator graph policy could not be read.") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("Navigator graph policy must be a JSON object.")
    return payload


def _configuration(payload: dict[str, Any]) -> tuple[SchemaStore, ConnectionSpec, GraphLimits, Taxonomy, GraphAccess]:
    """Validate all host-owned graph configuration before opening a connection."""
    try:
        connection = ConnectionSpec.model_validate(payload["connection"])
        limits = GraphLimits.model_validate(payload["limits"])
        taxonomy = Taxonomy.model_validate(payload["taxonomy"])
        access = GraphAccess.model_validate(payload["access"])
        store_path = Path(str(payload["store_path"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("Navigator graph policy is incomplete or invalid.") from exc
    if connection.connection_id != "navigator" or connection.driver != "pg":
        raise RuntimeError("Navigator demo requires the host-defined pg connection named 'navigator'.")
    if connection.schemas != ("auth", "navigator"):
        raise RuntimeError("Navigator demo requires exactly the auth and navigator schemas.")
    if not os.environ.get(connection.credentials_env):
        raise RuntimeError("Navigator database credentials are not configured in the host environment.")
    if connection.connection_id not in access.connection_ids:
        raise RuntimeError("Navigator graph policy does not authorize its configured connection.")
    return SchemaStore(store_path), connection, limits, taxonomy, access


async def main() -> None:
    """Build explicitly, ask through five tools, then clean up owned resources."""
    try:
        store, connection, limits, taxonomy, access = _configuration(_load_host_config())
    except RuntimeError as exc:
        logger.error("Navigator graph demo is not configured: %s", exc)
        return

    async def access_provider() -> GraphAccess:
        """Return the fixed host-resolved authorization snapshot for this run."""
        return access

    sample_policy = SamplePolicy(enabled=False, max_rows=limits.max_rows, max_bytes=limits.max_result_bytes)
    service = DatabaseGraphService(
        store,
        (connection,),
        limits,
        GraphEnricher(taxonomy, limits, client=None, model=None),
    )
    runtime = GraphQueryRuntime(store, (connection,), limits, access_provider)
    agent = DatabaseAgent(name="navigator-graph-demo", graph_runtime=runtime)
    try:
        await service.build(connection.connection_id, sample_policy=sample_policy, access=access)
        await agent.configure()
        response = await agent.ask(_DOMAIN_PROMPT)
        logger.info("Navigator graph demo completed: %s", response.output)
    except Exception:
        logger.exception("Navigator graph demo did not complete.")
    finally:
        await agent.cleanup()
        await service.close()


if __name__ == "__main__":
    asyncio.run(main())
