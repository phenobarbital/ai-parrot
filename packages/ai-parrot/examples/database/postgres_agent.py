"""Opt-in governed PostgreSQL graph demo.

Set ``POSTGRES_GRAPH_CONFIG`` to a host-owned JSON policy file. The file holds
the SQLite catalog path, connection metadata, limits, taxonomy, canonical
grants, and optional one-shot migration mapping; database credentials remain
only in the environment variable named by the configured connection.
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
from parrot.knowledge.wiki.schema.graph_migration import migrate_schema_graph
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

_CONFIG_ENV = "POSTGRES_GRAPH_CONFIG"
_DOMAIN_PROMPT = (
    "Use the governed graph tools to discover authorized metadata before answering. "
    "Do not infer access, limits, or data permissions from this question."
)


def _load_host_config() -> dict[str, Any]:
    """Read the host-owned graph policy and mapping file.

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
        raise RuntimeError("PostgreSQL graph policy could not be read.") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("PostgreSQL graph policy must be a JSON object.")
    return payload


def _configuration(payload: dict[str, Any]) -> tuple[SchemaStore, ConnectionSpec, GraphLimits, Taxonomy, GraphAccess]:
    """Validate host configuration without granting access from user input."""
    try:
        connection = ConnectionSpec.model_validate(payload["connection"])
        limits = GraphLimits.model_validate(payload["limits"])
        taxonomy = Taxonomy.model_validate(payload["taxonomy"])
        access = GraphAccess.model_validate(payload["access"])
        store_path = Path(str(payload["store_path"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("PostgreSQL graph policy is incomplete or invalid.") from exc
    if connection.driver != "pg":
        raise RuntimeError("PostgreSQL graph demo requires a pg connection.")
    if not os.environ.get(connection.credentials_env):
        raise RuntimeError("PostgreSQL credentials are not configured in the host environment.")
    if connection.connection_id not in access.connection_ids:
        raise RuntimeError("PostgreSQL graph policy does not authorize its configured connection.")
    return SchemaStore(store_path), connection, limits, taxonomy, access


async def _migrate_if_requested(store: SchemaStore, payload: dict[str, Any]) -> None:
    """Run the explicit one-shot migration only when the host requests it."""
    migration = payload.get("migration")
    if migration is None:
        return
    if not isinstance(migration, dict):
        raise RuntimeError("PostgreSQL migration policy must be an object.")
    try:
        mapping = {
            str(origin): ConnectionSpec.model_validate(spec)
            for origin, spec in dict(migration["mapping"]).items()
        }
        backup_path = Path(str(migration["backup_path"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("PostgreSQL migration mapping is incomplete or invalid.") from exc
    report = await migrate_schema_graph(store, mapping, backup_path=backup_path)
    logger.info("Migrated %d legacy schema origins into graph metadata.", len(report.markers))


async def main() -> None:
    """Migrate when requested, build governed metadata, and clean up resources."""
    try:
        payload = _load_host_config()
        store, connection, limits, taxonomy, access = _configuration(payload)
    except RuntimeError as exc:
        logger.error("PostgreSQL graph demo is not configured: %s", exc)
        return

    async def access_provider() -> GraphAccess:
        """Return the host-resolved authorization snapshot for this run."""
        return access

    sample_policy = SamplePolicy(enabled=False, max_rows=limits.max_rows, max_bytes=limits.max_result_bytes)
    service = DatabaseGraphService(
        store,
        (connection,),
        limits,
        GraphEnricher(taxonomy, limits, client=None, model=None),
    )
    runtime = GraphQueryRuntime(store, (connection,), limits, access_provider)
    agent = DatabaseAgent(name="postgres-graph-demo", graph_runtime=runtime)
    try:
        await _migrate_if_requested(store, payload)
        await service.build(connection.connection_id, sample_policy=sample_policy, access=access)
        await agent.configure()
        response = await agent.ask(_DOMAIN_PROMPT)
        logger.info("PostgreSQL graph demo completed: %s", response.output)
    except Exception:
        logger.exception("PostgreSQL graph demo did not complete.")
    finally:
        await agent.cleanup()
        await service.close()


if __name__ == "__main__":
    asyncio.run(main())
