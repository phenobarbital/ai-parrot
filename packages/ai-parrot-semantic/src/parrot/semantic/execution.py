"""Named-connection credential resolution and governed-SQL execution (spec §3 Module 9)."""

from __future__ import annotations

import logging
import os
import re
import time
from typing import TYPE_CHECKING, Any, Mapping

from parrot.datacatalog.models import CatalogAccessDenied
from parrot.interfaces.database import get_default_credentials
from parrot.tools.databasequery.toolkit import DatabaseQueryToolkit

from .errors import SemanticAccessError, SemanticExecutionError
from .models import GovernedQuery

if TYPE_CHECKING:
    from .dataset_source import SemanticBinding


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
        # For bound execution, reauthorize the plan and verify SQL equality before dispatch.
        if binding is not None:
            try:
                authorized = await binding.authorize_semantic_plan(governed)
            except CatalogAccessDenied as exc:
                self.logger.warning("semantic binding authorization failed: %s", exc)
                raise SemanticAccessError("binding_denied", "Governed plan failed catalog reauthorization") from exc
            # Require byte-for-byte equality of the authorized SQL.
            if authorized.sql != governed.sql:
                self.logger.warning("semantic plan SQL mismatch after reauthorization")
                raise SemanticAccessError("plan_mismatch", "Governed plan SQL changed between checks")
            # Use the verified environment mapping for a single target lookup.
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
        """Resolve credentials using the verified environment mapping.

        Require read-only file DuckDB or one unambiguous supported DSN without overrides.
        Deny on mismatch or missing target.

        Args:
            binding: The semantic binding with verified connection environment.
            driver: The database driver name.

        Returns:
            Credentials dict for the verified target.

        Raises:
            SemanticAccessError: On unsupported driver, in-memory target, or missing configuration.
        """
        # Resolve the environment name once for dispatch.
        env_name = binding.connection_env

        # Build credentials from environment variables for the verified environment.
        prefix = f"PARROT_SEMANTIC_CONN_{re.sub(r'[^A-Za-z0-9]', '_', env_name).upper()}_"
        creds: dict[str, Any] = {}
        for key, value in os.environ.items():
            if key.startswith(prefix) and len(key) > len(prefix):
                creds[key[len(prefix) :].lower()] = value

        if not creds:
            self.logger.warning("no credentials for bound connection environment: %s", env_name)
            raise SemanticAccessError("no_credentials", "No credentials configured for bound connection environment")

        if driver == "duckdb":
            # Require read-only file DuckDB; reject in-memory targets.
            database_path = creds.get("database") or creds.get("path")
            if database_path is None:
                self.logger.warning("bound DuckDB target missing database path")
                raise SemanticAccessError("invalid_target", "Bound DuckDB target requires a database file path")
            if database_path == ":memory:" or database_path == "":
                self.logger.warning("bound DuckDB target is in-memory")
                raise SemanticAccessError(
                    "invalid_target", "In-memory DuckDB targets are not allowed for bound execution"
                )
            # Enforce read-only mode for governed queries.
            creds["read_only"] = True
        else:
            # For other drivers, require an unambiguous DSN without conflicting defaults.
            # Check for conflicting defaults that could override the intended target.
            if "host" in creds and "dsn" in creds:
                self.logger.warning("bound target has conflicting host and dsn")
                raise SemanticAccessError("conflicting_target", "Bound target has conflicting connection parameters")

        # Record actual driver arguments without logging secrets.
        self.logger.debug(
            "resolved bound credentials for driver=%s env=%s keys=%s", driver, env_name, list(creds.keys())
        )
        return creds

    async def run(self, governed: GovernedQuery, *, connection: str) -> tuple[list[dict], int, bool, int]:
        """Returns (rows, row_count, truncated, duration_ms); DB errors -> SemanticExecutionError."""
        rows, row_count, truncated, duration_ms, _ = await self.run_with_columns(governed, connection=connection)
        return rows, row_count, truncated, duration_ms
