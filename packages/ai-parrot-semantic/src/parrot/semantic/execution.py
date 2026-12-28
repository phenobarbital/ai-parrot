"""Named-connection credential resolution and governed-SQL execution (spec §3 Module 9)."""

from __future__ import annotations

import contextlib
import logging
import os
import re
import time
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, Iterator, Mapping

from parrot.datacatalog.models import CatalogAccessDenied
from parrot.interfaces.database import get_default_credentials
from parrot.tools.databasequery.toolkit import DatabaseQueryToolkit

from .errors import SemanticAccessError, SemanticExecutionError
from .models import GovernedQuery

if TYPE_CHECKING:
    from .dataset_source import SemanticBinding

# SQL approved by the first authorization of a bound request; request-local, never shared.
_expected_sql: ContextVar[str | None] = ContextVar("semantic_expected_sql", default=None)
_POSTGRES_DRIVERS = frozenset({"pg", "postgres", "postgresql"})


@contextlib.contextmanager
def expect_authorized_sql(sql: str) -> Iterator[None]:
    """Scope the first-check SQL a bound dispatch must reproduce; cleared on any exit."""
    token = _expected_sql.set(sql)
    try:
        yield
    finally:
        _expected_sql.reset(token)


class ConnectionResolver:
    """Resolve a named connection into a credentials dict from the environment only."""

    PREFIX = "PARROT_SEMANTIC_CONN_"

    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        self.env = env if env is not None else os.environ

    def resolve(self, connection: str, driver: str) -> dict[str, Any]:
        """Defaults for `driver` overlaid with PARROT_SEMANTIC_CONN_<CONNECTION>_<KEY>.

        Args:
            connection: Named connection identifier.
            driver: Database driver name.

        Returns:
            The credentials dict.

        Raises:
            SemanticExecutionError: ``no_credentials`` when nothing resolves.
        """
        prefix = self.PREFIX + re.sub(r"[^A-Za-z0-9]", "_", connection).upper() + "_"
        creds: dict[str, Any] = dict(get_default_credentials(driver) or {})
        for key, value in self.env.items():
            if key.startswith(prefix) and len(key) > len(prefix):
                creds[key[len(prefix) :].lower()] = value
        if not creds:
            raise SemanticExecutionError("no_credentials", "no credentials configured for connection")
        if driver == "duckdb":
            # Governed SQL never writes: open DuckDB files read-only unless the host overrides it.
            creds.setdefault("read_only", True)
        return creds


class Executor:
    """Run governed SQL through a DatabaseQueryToolkit source."""

    def __init__(self, toolkit: DatabaseQueryToolkit, resolver: ConnectionResolver) -> None:
        self.toolkit = toolkit
        self.resolver = resolver
        self.logger = logging.getLogger(__name__)

    async def run_with_columns(
        self,
        governed: GovernedQuery,
        *,
        connection: str,
        binding: SemanticBinding | None = None,
    ) -> tuple[list[dict], int, bool, int, list[str]]:
        """Dispatch only the checked SQL and matching credentials. On mismatch deny before any driver call.

        Args:
            governed: The governed query plan to execute.
            connection: Named connection identifier for credential resolution.
            binding: Optional semantic binding for catalog-verified dispatch.

        Returns:
            (rows, row_count, truncated, duration_ms, columns).

        Raises:
            SemanticExecutionError: ``no_source``, ``no_credentials`` or ``execution_failed``.
            SemanticAccessError: On binding mismatch or unauthorized target.
        """
        # A bound call receives the original plan and reauthorizes it once more before dispatch.
        if binding is not None:
            expected = _expected_sql.get()
            if expected is None:
                raise SemanticAccessError("plan_mismatch", "Bound dispatch requires a checked plan")
            try:
                authorized = await binding.authorize_semantic_plan(governed)
            except CatalogAccessDenied as exc:
                self.logger.warning("semantic binding authorization failed: %s", exc)
                raise SemanticAccessError("binding_denied", "Governed plan failed catalog reauthorization") from exc
            if authorized.sql != expected:
                self.logger.warning("semantic plan SQL changed between checks")
                raise SemanticAccessError("plan_mismatch", "Governed plan SQL changed between checks")
            governed = authorized
            creds = self._resolve_bound_credentials(binding, governed.driver)
        else:
            # Unbound calls use the legacy resolver.
            creds = self.resolver.resolve(connection, governed.driver)

        try:
            source = self.toolkit.get_source(governed.driver)
        except Exception as exc:
            self.logger.warning("semantic source lookup failed: %s", type(exc).__name__)
            raise SemanticExecutionError("no_source", "unknown database driver") from exc

        t0 = time.perf_counter()
        try:
            result = await source.query(creds, governed.sql)
        except Exception as exc:
            self.logger.warning("semantic execution failed: %s", type(exc).__name__)
            raise SemanticExecutionError("execution_failed", "query execution failed") from exc
        duration_ms = int((time.perf_counter() - t0) * 1000)
        all_rows = list(result.rows or [])
        truncated = len(all_rows) > governed.limit
        rows = all_rows[: governed.limit]
        columns = list(result.columns or [])
        if not columns and rows:
            columns = list(rows[0].keys())
        return rows, len(rows), truncated, duration_ms, columns

    def _resolve_bound_credentials(self, binding: SemanticBinding, driver: str) -> dict[str, Any]:
        """Build the only dispatch target from the binding's catalog environment variable.

        No driver defaults or ``PARROT_SEMANTIC_CONN_*`` overrides are consulted: the value the
        catalog grants were written against is the value dispatched.

        By design (FEAT-1049, issue:b7577e64da63) this does not reuse ConnectionResolver.resolve /
        get_default_credentials or DatabaseQueryTool._get_credentials: those start from driver defaults and
        accept environment overrides or caller-provided credentials, which could send a bound plan to a target
        the catalog grants were not written against.

        Args:
            binding: The semantic binding carrying the catalog ``connection_env`` name.
            driver: The governed plan's database driver.

        Returns:
            A read-only file target for DuckDB, or a bare DSN for PostgreSQL.

        Raises:
            SemanticAccessError: On an unset variable, in-memory target or unsupported driver.
        """
        value = os.environ.get(binding.connection_env, "").strip()
        if not value:
            raise SemanticAccessError("no_credentials", "Bound connection environment is not set")
        if driver == "duckdb":
            if value.startswith(":memory:"):
                raise SemanticAccessError("invalid_target", "In-memory targets are not allowed for bound execution")
            return {"database": value, "read_only": True}
        if driver in _POSTGRES_DRIVERS:
            return {"dsn": value}
        raise SemanticAccessError("invalid_target", "Driver is not supported for bound execution")

    async def run(self, governed: GovernedQuery, *, connection: str) -> tuple[list[dict], int, bool, int]:
        """Returns (rows, row_count, truncated, duration_ms); DB errors -> SemanticExecutionError."""
        rows, row_count, truncated, duration_ms, _ = await self.run_with_columns(governed, connection=connection)
        return rows, row_count, truncated, duration_ms
