"""Opt-in Navigator graph demo; credentials and authorization come from the host.

Usage: ``python -m examples.database.navigator_graph_agent <module-slug>`` (or
set ``NAVIGATOR_GRAPH_MODULE_SLUG``). ``NAVIGATOR_GRAPH_CONFIG`` names a
host-owned JSON policy file with these keys: ``store_path``, ``connection``,
``limits``, ``taxonomy``, ``access`` (canonical table and column grants),
``superuser_group_id`` (confirmed by the operator against the live data) and
optionally ``expected_people`` (display names the operator expects). Credentials
remain in the environment variable named by ``connection.credentials_env``.

The answer is reported as verified only when the schema was rescanned without
failures and every expected person appears in it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel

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
_SLUG_ENV = "NAVIGATOR_GRAPH_MODULE_SLUG"
_SLUG_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,128}")
_DOMAIN_PROMPT = """Find the people with access to the Navigator module with slug "{slug}".

Use the governed graph tools to discover the schema and the supported
relationship paths. Explicit access requires every link of the access chain to
be active. Return each person once using only permitted names: group by the
internal user identity without ever displaying it, and never merge two people
because their names match.

In a separate query and a separate list, labelled as implicit access, report
the active superusers: people flagged as superuser, or members of the superuser
group with identifier {superuser_group_id}. They need no explicit module grant.

If the module slug belongs to more than one program or client context, ask for
the missing context before continuing and do not combine their people.
"""


def _domain_prompt(slug: str, superuser_group_id: int) -> str:
    """Render the business-only question for one module slug."""
    return _DOMAIN_PROMPT.format(slug=slug, superuser_group_id=superuser_group_id)


def _module_slug() -> str:
    """Read the requested module slug from the command line or the environment.

    Raises:
        RuntimeError: If no well-formed slug was supplied.
    """
    slug = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(_SLUG_ENV, "")
    if not _SLUG_PATTERN.fullmatch(slug):
        raise RuntimeError(f"Pass a module slug as the first argument or set {_SLUG_ENV}.")
    return slug


def _host_expectations(payload: dict[str, Any]) -> tuple[int, tuple[str, ...]]:
    """Read the superuser group and the optional expected people from the host policy.

    Raises:
        RuntimeError: If either entry is missing or malformed.
    """
    group_id = payload.get("superuser_group_id")
    if type(group_id) is not int:
        raise RuntimeError("Navigator graph policy requires an integer superuser_group_id.")
    expected = payload.get("expected_people", [])
    if not isinstance(expected, list) or not all(isinstance(name, str) and name.strip() for name in expected):
        raise RuntimeError("Navigator expected_people must be a list of names.")
    return group_id, tuple(expected)


def _blocking_failures(failures: dict[str, str]) -> dict[str, str]:
    """Drop the one expected condition of a demo without an enrichment client."""
    return {key: value for key, value in failures.items() if (key, value) != ("enrichment", "llm_unavailable")}


class _AccessAnswer(BaseModel):
    """Structured final answer: people with explicit access, implicit (superuser) access, or a clarification."""

    explicit: list[str]
    implicit: list[str]
    clarification: str | None = None


def _structured_answer(response: Any) -> _AccessAnswer | None:
    """Return the agent's structured answer, or None when the provider produced none."""
    for value in (getattr(response, "structured_output", None), getattr(response, "output", None)):
        if isinstance(value, _AccessAnswer):
            return value
    return None


def _matches_expected(answer: _AccessAnswer, expected: tuple[str, ...]) -> bool:
    """Require exactly the expected people: no extra, missing, merged or partial names, and no clarification."""
    return (
        bool(expected)
        and answer.clarification is None
        and Counter(name.strip() for name in answer.explicit) == Counter(expected)
    )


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
    """Build explicitly, ask through five tools, then clean up owned resources.

    Raises:
        SystemExit: With status 1 when a configured run fails or does not match
            exactly the operator's expected people. An unconfigured run returns normally.
    """
    if not os.environ.get(_CONFIG_ENV):
        logger.error("Navigator graph demo is not configured: set %s to a host-owned policy file.", _CONFIG_ENV)
        return
    try:
        payload = _load_host_config()
        store, connection, limits, taxonomy, access = _configuration(payload)
        superuser_group_id, expected = _host_expectations(payload)
        prompt = _domain_prompt(_module_slug(), superuser_group_id)
    except RuntimeError as exc:
        logger.error("Navigator graph demo configuration is invalid: %s", exc)
        raise SystemExit(1) from None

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
    failed = False
    try:
        report = await service.build(connection.connection_id, sample_policy=sample_policy, access=access)
        blocking = _blocking_failures(report.failures)
        if blocking:
            logger.warning("Schema revalidation is incomplete: %s", ", ".join(sorted(set(blocking.values()))))
        await agent.configure()
        response = await agent.ask(prompt, structured_output=_AccessAnswer)
        answer = _structured_answer(response)
        sys.stdout.write(f"{answer.model_dump_json() if answer is not None else response.output}\n")
        if not expected:
            logger.warning("Answer is NOT verified: the host policy lists no expected_people.")
        elif blocking or answer is None or not _matches_expected(answer, expected):
            failed = True
            logger.error("Answer is NOT verified against the revalidated schema and expected people.")
        else:
            logger.info("Navigator graph demo verified the expected people.")
    except Exception as exc:  # noqa: BLE001 - report a code only; messages may carry values
        failed = True
        logger.error("Navigator graph demo did not complete: %s", getattr(exc, "code", type(exc).__name__))
    finally:
        await agent.cleanup()
        await service.close()
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
