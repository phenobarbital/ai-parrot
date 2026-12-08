"""DatabaseQueryToolkit — Multi-database tools as an AbstractToolkit.

Exposes LLM-callable tools via public async methods:

  - get_database_metadata
  - validate_query
  - execute_database_query
  - fetch_database_row
  - get_table_metadata
  - test_connection
  - save_result

Every data call is default-deny unless constructed with a ``DataCatalog``
(or grant config) or the explicit in-process ``TRUSTED_INTERNAL`` sentinel.
Under a data catalog, caller-supplied credentials and non-SQL drivers are
rejected before source resolution, SQL statements are authorized and
tenant-scoped through ``CatalogView.authorize_sql``, and metadata discovery
returns only tables visible in the caller's view. Every query method also
routes through ``parrot.security.QueryValidator`` to block DDL/DML before
reaching the underlying source.

Part of FEAT-105 — databasetoolkit-clash.
Part of FEAT-136 — database-toolkit-parity.
Part of FEAT-988 — data-catalog.
"""
from __future__ import annotations

import contextlib
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Union

from pydantic import BaseModel

from parrot.datacatalog.caller import bind_caller, current_caller
from parrot.datacatalog.catalog import CatalogView, DataCatalog
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL
from parrot.security import QueryLanguage, QueryValidator
from parrot.tools.databasequery.base import (
    AbstractDatabaseSource,
    MetadataResult,
    QueryResult,
    RowResult,
    TableMeta,
    ValidationResult,
    add_row_limit,
)
from parrot.tools.databasequery.sources import get_source_class, normalize_driver
from parrot.tools.dataset_manager.sources.dialects import driver_to_dialect
from parrot.tools.toolkit import AbstractToolkit


# ---------------------------------------------------------------------------
# Driver → QueryLanguage mapping
# ---------------------------------------------------------------------------

#: Maps canonical driver names to their ``QueryLanguage`` for safety checks.
_DRIVER_TO_QUERY_LANGUAGE: dict[str, QueryLanguage] = {
    # SQL family
    "pg": QueryLanguage.SQL,
    "mysql": QueryLanguage.SQL,
    "bigquery": QueryLanguage.SQL,
    "sqlite": QueryLanguage.SQL,
    "oracle": QueryLanguage.SQL,
    "mssql": QueryLanguage.SQL,
    "clickhouse": QueryLanguage.SQL,
    "duckdb": QueryLanguage.SQL,
    # Time-series
    "influx": QueryLanguage.FLUX,
    # Document DB
    "mongo": QueryLanguage.MQL,
    "atlas": QueryLanguage.MQL,
    "documentdb": QueryLanguage.MQL,
    # Search
    "elastic": QueryLanguage.JSON,
}


def _resolve_query_language(driver: str) -> QueryLanguage:
    """Return the QueryLanguage for a driver name.

    Args:
        driver: Raw driver name (may be an alias such as 'postgres').

    Returns:
        The corresponding ``QueryLanguage`` enum value.

    Raises:
        ValueError: If the driver is not supported for query validation.
    """
    canonical = normalize_driver(driver)
    if canonical not in _DRIVER_TO_QUERY_LANGUAGE:
        raise ValueError(
            f"Unsupported driver for query validation: {driver!r} "
            f"(resolved to {canonical!r})"
        )
    return _DRIVER_TO_QUERY_LANGUAGE[canonical]


def _validator_result_to_validation_result(
    check: dict[str, Any],
    language: QueryLanguage,
) -> ValidationResult:
    """Convert a QueryValidator result dict into a ValidationResult.

    Args:
        check: Raw dict returned by ``QueryValidator.validate_query``.
        language: The query language that was validated.

    Returns:
        A ``ValidationResult`` with ``valid`` set to the safety flag.
    """
    is_safe = bool(check.get("is_safe", True))
    return ValidationResult(
        valid=is_safe,
        error=None if is_safe else check.get("message"),
        dialect=language.value,
    )


def _table_meta_key(meta: TableMeta) -> str:
    """Return the exact relation key for a database metadata entry without case folding.

    Args:
        meta: ``TableMeta`` object returned by a database source.

    Returns:
        ``"schema.table"`` when ``schema_name`` is set, otherwise ``meta.name``.
    """
    return f"{meta.schema_name}.{meta.name}" if meta.schema_name else meta.name


# ---------------------------------------------------------------------------
# DatabaseQueryToolkit
# ---------------------------------------------------------------------------


class DatabaseQueryToolkit(AbstractToolkit):
    """Multi-database toolkit — discover schema, validate queries, execute.

    Inherits from ``AbstractToolkit`` so public async methods are
    automatically discovered and wrapped as ``AbstractTool`` instances.  Use
    ``get_tools()`` to retrieve them and attach them to an Agent or AgentCrew.

    Tool names (with ``tool_prefix="dq"``):
      - ``dq_get_database_metadata``
      - ``dq_validate_query``
      - ``dq_execute_database_query``
      - ``dq_fetch_database_row``
      - ``dq_get_table_metadata``
      - ``dq_test_connection``
      - ``dq_save_result`` (only when ``output_dir`` is configured)

    Data catalog gate:
        By default ``data_catalog=None`` denies every data call with
        ``CatalogAccessDenied``. Pass a ``DataCatalog`` (or grant config) for
        per-caller catalog enforcement, or ``TRUSTED_INTERNAL`` for trusted
        in-process callers. Under a catalog, caller-supplied credentials and
        non-SQL drivers are rejected before source resolution, queries must
        reference only visible tables on a single catalog connection, and
        metadata discovery is filtered to the caller's view.

    DDL/DML guard:
        Every query-executing method calls
        ``parrot.security.QueryValidator.validate_query`` BEFORE contacting the
        underlying source, ensuring that dangerous statements (``DROP``,
        ``INSERT``, ``UPDATE``, …) are rejected even if the caller skips
        ``validate_query``.

    Supported drivers (canonical names):
        ``pg``, ``mysql``, ``bigquery``, ``sqlite``, ``oracle``, ``mssql``,
        ``clickhouse``, ``duckdb``, ``influx``, ``mongo``, ``atlas``,
        ``documentdb``, ``elastic`` — plus all aliases resolved by
        ``normalize_driver()``.
    """

    #: Prefix applied to every auto-generated tool name.
    #: Owner decision Q2: use "dq" to avoid clash with SQLToolkit prefix "sql".
    tool_prefix: Optional[str] = "dq"

    #: Internal helpers that must NOT become LLM-callable tools.
    #: ``cleanup``, ``start``, ``stop`` are also excluded by ``AbstractToolkit``
    #: but listed here for self-documentation clarity.
    exclude_tools: tuple[str, ...] = ("get_source", "cleanup", "start", "stop")

    def __init__(self, **kwargs: Any) -> None:
        """Initialise the toolkit.

        Args:
            **kwargs: Supported keyword arguments:
                - ``data_catalog`` (DataCatalog | CatalogGrant | dict |
                  TRUSTED_INTERNAL | None): Data catalog binding. Defaults to
                  ``None`` (default deny). Pass ``TRUSTED_INTERNAL`` only from
                  trusted in-process code.
                - ``output_dir`` (str | Path | None): Directory for ``save_result``
                  output files. When not set, ``save_result`` is excluded from the
                  tool list and returns an error dict if called directly.
                - ``static_dir`` (str | Path | None): Optional public URL root for
                  generating ``file_url`` values in ``save_result`` responses.
                - All other kwargs are forwarded to ``AbstractToolkit.__init__``.
        """
        output_dir = kwargs.pop("output_dir", None)
        static_dir = kwargs.pop("static_dir", None)
        raw_catalog = kwargs.pop("data_catalog", None)
        self.data_catalog: Any = (
            TRUSTED_INTERNAL if raw_catalog is TRUSTED_INTERNAL else DataCatalog.from_config(raw_catalog)
        )
        super().__init__(**kwargs)
        self._source_cache: dict[str, AbstractDatabaseSource] = {}

        self._output_dir: Optional[Path] = Path(output_dir) if output_dir else None
        self._static_dir: Optional[str] = str(static_dir) if static_dir else None

        # Exclude save_result if output_dir is not configured
        if self._output_dir is None:
            self.exclude_tools = self.exclude_tools + ("save_result",)

    # ── Lifecycle hooks ──────────────────────────────────────────────────────

    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
        """Bind caller context for each wrapped tool invocation."""
        bind_caller(kwargs.get("_permission_context"))

    async def _post_execute(self, tool_name: str, result: Any, /, **kwargs: Any) -> Any:
        """Serialize Pydantic BaseModel results to dicts for the LLM.

        Called automatically after every tool execution by ``AbstractToolkit``.
        Converts any ``pydantic.BaseModel`` instance into a plain dict so the
        LLM receives JSON-serializable data.

        Args:
            tool_name: Name of the tool that just executed.
            result: Raw result returned by the bound method.
            **kwargs: Arguments forwarded to the bound method.

        Returns:
            ``result.model_dump()`` if result is a BaseModel, otherwise
            the result unchanged.
        """
        if isinstance(result, BaseModel):
            return result.model_dump()
        return result

    # ── Data catalog gate ────────────────────────────────────────────────────

    async def _catalog_view(self) -> Optional[CatalogView]:
        """Return ``None`` when trusted; the caller's ``CatalogView`` otherwise.

        Raises:
            CatalogAccessDenied: When ``data_catalog`` is ``None``.
        """
        catalog = getattr(self, "data_catalog", None)
        if catalog is TRUSTED_INTERNAL:
            return None
        if catalog is None:
            raise CatalogAccessDenied(f"{type(self).__name__} denied: no data catalog configured")
        if not isinstance(catalog, DataCatalog):
            catalog = DataCatalog.from_config(catalog)
        return await catalog.resolve(current_caller())

    def _validate_catalog_driver(self, driver: str) -> tuple[str, str]:
        """Ensure *driver* is a supported SQL driver before any source resolution.

        Args:
            driver: Raw driver name or alias.

        Returns:
            Tuple of ``(canonical_driver, sqlglot_dialect)``.

        Raises:
            CatalogAccessDenied: If the driver is unsupported or non-SQL.
        """
        try:
            language = _resolve_query_language(driver)
        except ValueError as exc:
            raise CatalogAccessDenied(
                f"{type(self).__name__} denied: unsupported driver {driver!r}"
            ) from exc
        if language != QueryLanguage.SQL:
            raise CatalogAccessDenied(
                f"{type(self).__name__} denied: non-SQL driver {driver!r} is not allowed under a data catalog"
            )
        canonical = normalize_driver(driver)
        dialect = driver_to_dialect(canonical)
        if dialect is None:
            raise CatalogAccessDenied(
                f"{type(self).__name__} denied: unsupported SQL dialect for driver {driver!r}"
            )
        return canonical, dialect

    @staticmethod
    def _candidate_connection_envs(view: CatalogView, canonical_driver: str) -> list[str | None]:
        """Return distinct ``connection_env`` values for visible table entries of *canonical_driver*."""
        envs: list[str | None] = []
        seen: set[str | None] = set()
        for resolved in view.entries:
            entry = resolved.entry
            if entry.payload.kind != "table":
                continue
            if normalize_driver(entry.payload.driver) != canonical_driver:
                continue
            if entry.connection_env not in seen:
                seen.add(entry.connection_env)
                envs.append(entry.connection_env)
        return envs

    def _resolve_connection_credentials(self, connection_env: str | None) -> dict[str, Any] | None:
        """Resolve server-side credentials from a catalog ``connection_env`` name.

        Args:
            connection_env: Environment variable name holding a DSN, or ``None``
                to use the source's default connection.

        Returns:
            ``{"dsn": os.environ[connection_env]}`` when *connection_env* is set,
            or ``None`` for the default connection.

        Raises:
            CatalogAccessDenied: If *connection_env* is set on the entry but unset
                or empty in the process environment.
        """
        if connection_env is None:
            return None
        dsn = os.environ.get(connection_env)
        if not dsn or not dsn.strip():
            raise CatalogAccessDenied(
                f"{type(self).__name__} denied: catalog connection environment variable "
                f"{connection_env!r} is not set"
            )
        return {"dsn": dsn}

    async def _gate(
        self,
        driver: str,
        query: str | None,
        credentials: dict[str, Any] | None,
        *,
        table: str | None = None,
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Returns ``(query, credentials)`` to use.

        Trusted: unchanged. Otherwise: raises ``CatalogAccessDenied`` when
        ``credentials`` is given, when the driver's query language is not SQL,
        or when the matched tables use more than one ``connection_env``;
        rewrites the query with ``view.authorize_sql``; returns credentials
        built from the single ``connection_env`` (``{"dsn": os.environ[...]}``),
        or ``None`` for the default.
        """
        if getattr(self, "data_catalog", None) is TRUSTED_INTERNAL:
            return query, credentials

        if getattr(self, "data_catalog", None) is None:
            raise CatalogAccessDenied(f"{type(self).__name__} denied: no data catalog configured")

        if credentials is not None:
            raise CatalogAccessDenied(
                f"{type(self).__name__} denied: caller-supplied credentials are not allowed under a data catalog"
            )

        canonical, dialect = self._validate_catalog_driver(driver)
        view = await self._catalog_view()
        assert view is not None  # noqa: S101 - non-None guaranteed after trusted/None checks
        candidate_envs = self._candidate_connection_envs(view, canonical)

        if query is not None:
            if not candidate_envs:
                raise CatalogAccessDenied(
                    f"{type(self).__name__} denied: query references an unauthorized table"
                )
            matched: list[tuple[str | None, str]] = []
            last_denied: CatalogAccessDenied | None = None
            for env in candidate_envs:
                try:
                    authorized_sql = view.authorize_sql(
                        query,
                        driver=canonical,
                        dialect=dialect,
                        connection_env=env,
                    )
                except CatalogAccessDenied as exc:
                    last_denied = exc
                    continue
                matched.append((env, authorized_sql))

            if not matched:
                if len(candidate_envs) == 1 and last_denied is not None:
                    raise last_denied
                raise CatalogAccessDenied(
                    f"{type(self).__name__} denied: query references unauthorized tables "
                    "or spans multiple catalog connections"
                ) from last_denied
            if len(matched) > 1:
                raise CatalogAccessDenied(
                    f"{type(self).__name__} denied: query matches tables across multiple catalog connections"
                )
            selected_env, authorized_sql = matched[0]
            return authorized_sql, self._resolve_connection_credentials(selected_env)

        if table is not None:
            table_key = table.strip()
            matching_envs = [
                env
                for env in candidate_envs
                if table_key in view.tables(driver=canonical, connection_env=env)
            ]
            if not matching_envs:
                raise CatalogAccessDenied(
                    f"{type(self).__name__} denied: requested table is outside the caller's catalog view"
                )
            if len(matching_envs) > 1:
                raise CatalogAccessDenied(
                    f"{type(self).__name__} denied: requested table matches multiple catalog connections"
                )
            return None, self._resolve_connection_credentials(matching_envs[0])

        if not candidate_envs:
            raise CatalogAccessDenied(
                f"{type(self).__name__} denied: no catalogued tables available for driver {driver!r}"
            )
        if len(candidate_envs) > 1:
            raise CatalogAccessDenied(
                f"{type(self).__name__} denied: matched tables use more than one catalog connection"
            )
        return None, self._resolve_connection_credentials(candidate_envs[0])

    # ── Non-tool helpers ────────────────────────────────────────────────────

    def get_source(self, driver: str) -> AbstractDatabaseSource:
        """Return a (cached) source instance for *driver*.

        Not a tool — listed in ``exclude_tools``.

        Args:
            driver: Raw driver name (alias or canonical).

        Returns:
            A concrete ``AbstractDatabaseSource`` instance.
        """
        canonical = normalize_driver(driver)
        if canonical not in self._source_cache:
            cls = get_source_class(canonical)
            self._source_cache[canonical] = cls()
            self.logger.debug("Instantiated source for driver '%s'", canonical)
        return self._source_cache[canonical]

    async def cleanup(self) -> None:
        """Close all cached source pools.

        Not a tool — listed in ``exclude_tools``.  Called automatically by
        ``AbstractToolkit.stop()`` lifecycle if hooked.
        """
        for source in self._source_cache.values():
            with contextlib.suppress(Exception):
                if hasattr(source, "close"):
                    await source.close()
        self._source_cache.clear()

    # ── Public tools ────────────────────────────────────────────────────────

    async def get_database_metadata(
        self,
        driver: str,
        credentials: Optional[dict[str, Any]] = None,
        tables: Optional[list[str]] = None,
    ) -> MetadataResult:
        """Discover database schema. Call this FIRST before writing queries.

        Returns table names, column names, and data types for the target
        database. Under a data catalog, caller-supplied credentials and non-SQL
        drivers are rejected and only tables visible in the caller's catalog
        view are returned.

        Args:
            driver: Canonical driver name (e.g. ``'pg'``, ``'mysql'``,
                ``'bigquery'``, ``'sqlite'``) or a supported alias
                (e.g. ``'postgres'``, ``'postgresql'``). Non-SQL drivers are
                only permitted when constructed with ``TRUSTED_INTERNAL``.
            credentials: Optional connection credentials dictionary. Rejected
                under a data catalog; only accepted when trusted.
            tables: Optional list of table or collection names to inspect.
                Under a data catalog, intersected with the caller's visible
                tables using exact name matching.

        Returns:
            ``MetadataResult`` containing ``tables`` (list of ``TableMeta``)
            scoped to the caller's catalog view. Serialized to dict via
            ``_post_execute``.

        Raises:
            CatalogAccessDenied: If no data catalog is configured, if
                credentials are supplied under a catalog, or if a non-SQL
                driver is requested under a catalog.
        """
        if getattr(self, "data_catalog", None) is TRUSTED_INTERNAL:
            source = self.get_source(driver)
            creds = await source.resolve_credentials(credentials)
            return await source.get_metadata(creds, tables)

        if getattr(self, "data_catalog", None) is None:
            raise CatalogAccessDenied(f"{type(self).__name__} denied: no data catalog configured")

        if credentials is not None:
            raise CatalogAccessDenied(
                f"{type(self).__name__} denied: caller-supplied credentials are not allowed under a data catalog"
            )

        canonical, _ = self._validate_catalog_driver(driver)
        view = await self._catalog_view()
        assert view is not None  # noqa: S101 - non-None guaranteed after trusted/None checks
        candidate_envs = self._candidate_connection_envs(view, canonical)
        if not candidate_envs:
            return MetadataResult(driver=canonical, tables=[])

        requested: Optional[set[str]] = {t.strip() for t in tables} if tables is not None else None
        per_env_tables: list[tuple[str | None, list[str], set[str]]] = []
        for env in candidate_envs:
            env_allowed = set(view.tables(driver=canonical, connection_env=env).keys())
            effective = env_allowed & requested if requested is not None else env_allowed
            if effective:
                per_env_tables.append((env, sorted(effective), effective))

        if not per_env_tables:
            return MetadataResult(driver=canonical, tables=[])

        resolved_targets: list[tuple[dict[str, Any] | None, list[str], set[str]]] = []
        for env, target_tables, allowed_set in per_env_tables:
            if env is not None:
                dsn = os.environ.get(env)
                if not dsn or not dsn.strip():
                    self.logger.warning(
                        "Catalog metadata skipped because environment variable %s is unset",
                        env,
                    )
                    continue
                resolved_creds: dict[str, Any] | None = {"dsn": dsn}
            else:
                resolved_creds = None
            resolved_targets.append((resolved_creds, target_tables, allowed_set))

        if not resolved_targets:
            return MetadataResult(driver=canonical, tables=[])

        source = self.get_source(driver)
        filtered_tables: list[TableMeta] = []
        for resolved_creds, target_tables, allowed_set in resolved_targets:
            creds = await source.resolve_credentials(resolved_creds)
            result = await source.get_metadata(creds, tables=target_tables)
            for table_meta in result.tables:
                if _table_meta_key(table_meta) in allowed_set:
                    filtered_tables.append(table_meta)

        return MetadataResult(driver=canonical, tables=filtered_tables)

    async def validate_query(
        self,
        driver: str,
        query: str,
    ) -> ValidationResult:
        """Validate a query for catalog authorization, safety, and syntax.

        Applies a three-layer guard:

        1. **Data catalog gate** (``_gate``) — enforces default-deny, rejects
           non-SQL drivers, checks all referenced tables against the caller's
           catalog view on a single connection, and injects tenant predicates
           for global templates.
        2. **DDL/DML safety check** (``parrot.security.QueryValidator``) —
           rejects ``CREATE``, ``DROP``, ``INSERT``, ``UPDATE``, ``DELETE``,
           ``TRUNCATE``, ``GRANT``, ``EXEC``, etc. Returns immediately if
           the query is unsafe, *without* contacting the underlying database.
        3. **Syntactic check** (``source.validate_query`` via sqlglot) —
           only reached for authorized, safe queries; returns dialect-aware
           parse errors.

        Args:
            driver: Canonical driver name or alias (see ``get_database_metadata``).
            query: Query string to validate.

        Returns:
            ``ValidationResult`` with ``valid`` (bool), optional
            ``error`` (str), and ``dialect`` (str).  ``valid=False`` means the
            query MUST NOT be executed. Serialized to dict via ``_post_execute``.

        Raises:
            CatalogAccessDenied: If the catalog gate denies the query or driver.
        """
        authorized_query, _ = await self._gate(driver, query, None)
        query_to_validate = authorized_query if authorized_query is not None else query
        language = _resolve_query_language(driver)
        check = QueryValidator.validate_query(query_to_validate, language)
        if not check.get("is_safe", False):
            return _validator_result_to_validation_result(check, language)
        # Second layer: source-level syntactic check (sqlglot for SQL drivers).
        source = self.get_source(driver)
        return await source.validate_query(query_to_validate)

    async def get_table_metadata(
        self,
        driver: str,
        table: str,
        credentials: Optional[dict[str, Any]] = None,
    ) -> MetadataResult:
        """Get detailed metadata for a specific table or collection.

        Fetches schema information (column names, types, constraints) for a
        single named table, view, or collection. Under a data catalog, calls
        ``_gate`` first to reject caller credentials, non-SQL drivers,
        unauthorized tables, and multi-connection ambiguity before resolving
        the source.

        Args:
            driver: Canonical driver name or alias (see ``get_database_metadata``).
            table: The exact table, view, or collection name to inspect.
            credentials: Optional connection credentials dictionary. Rejected
                under a data catalog; only accepted when trusted.

        Returns:
            ``MetadataResult`` scoped to the single requested table.
            Serialized to dict via ``_post_execute``.

        Raises:
            CatalogAccessDenied: If the catalog gate denies access.
        """
        _, resolved_creds = await self._gate(driver, None, credentials, table=table)
        trusted = getattr(self, "data_catalog", None) is TRUSTED_INTERNAL
        target_key = table if trusted else table.strip()
        source = self.get_source(driver)
        creds = await source.resolve_credentials(resolved_creds)
        result = await source.get_metadata(creds, tables=[target_key])
        if trusted:
            return result
        filtered = [t for t in result.tables if _table_meta_key(t) == target_key]
        return MetadataResult(driver=result.driver, tables=filtered)

    async def test_connection(
        self,
        driver: str,
        credentials: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Test connectivity to the target database (trusted internal only).

        Denied with ``CatalogAccessDenied`` unless the toolkit was constructed
        with ``data_catalog=TRUSTED_INTERNAL``. When trusted, attempts a
        lightweight connection check appropriate for the driver (e.g.
        ``SELECT 1`` for SQL, ``ping`` for MongoDB, ``info()`` for
        Elasticsearch, ``buckets()`` for InfluxDB).

        Args:
            driver: Canonical driver name or alias.
            credentials: Optional explicit connection credentials. When omitted,
                the source falls back to environment-variable defaults.

        Returns:
            ``{"status": "success"}`` on success, or
            ``{"status": "error", "message": "<description>"}`` on failure.

        Raises:
            CatalogAccessDenied: Unless constructed with ``TRUSTED_INTERNAL``.
        """
        catalog = getattr(self, "data_catalog", None)
        if catalog is None:
            raise CatalogAccessDenied(f"{type(self).__name__} denied: no data catalog configured")
        if catalog is not TRUSTED_INTERNAL:
            raise CatalogAccessDenied(
                f"{type(self).__name__} denied: test_connection is only allowed for trusted internal callers"
            )
        try:
            source = self.get_source(driver)
            creds = await source.resolve_credentials(credentials)
            ok = await source.test_connection(creds)
            if ok:
                return {"status": "success"}
            return {"status": "error", "message": f"Connection test failed for driver {driver!r}"}
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "message": str(exc)}

    async def execute_database_query(
        self,
        driver: str,
        query: str,
        credentials: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
        max_rows: int = 10000,
    ) -> Union[QueryResult, ValidationResult]:
        """Execute an authorized, validated query and return matching rows.

        Runs ``_gate`` first to enforce the data catalog (rejecting caller
        credentials, non-SQL drivers, tables outside the caller's view, and
        queries spanning multiple connections, while resolving server-side
        connection credentials and injecting tenant predicates for global
        templates). Re-applies the ``QueryValidator`` DDL/DML guard before
        contacting the source, and injects a row limit (via ``add_row_limit``)
        when ``max_rows`` is positive.

        Args:
            driver: Canonical driver name or alias.
            query: Query string to execute (must be a read-only query).
            credentials: Optional explicit connection credentials. Rejected
                under a data catalog; only accepted when trusted.
            params: Optional parameterised query values
                (``{":name": value, ...}`` or driver-specific format).
            max_rows: Maximum number of rows to return.  Defaults to 10000.
                Pass ``0`` to disable the limit.

        Returns:
            ``QueryResult`` with a ``rows`` list and execution metadata on
            success. When the DDL/DML guard blocks the query, returns a
            ``ValidationResult`` with ``valid=False`` instead — callers that
            rely on type narrowing should account for both types.
            Serialized to dict via ``_post_execute``.

        Raises:
            CatalogAccessDenied: If the catalog gate denies the query, driver,
                or credentials.
        """
        authorized_query, resolved_creds = await self._gate(driver, query, credentials)
        query_to_run = authorized_query if authorized_query is not None else query
        language = _resolve_query_language(driver)
        check = QueryValidator.validate_query(query_to_run, language)
        if not check.get("is_safe", False):
            return _validator_result_to_validation_result(check, language)
        source = self.get_source(driver)
        creds = await source.resolve_credentials(resolved_creds)
        limited_query = add_row_limit(query_to_run, max_rows, driver)
        return await source.query(creds, limited_query, params)

    async def fetch_database_row(
        self,
        driver: str,
        query: str,
        credentials: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
        max_rows: int = 1,
    ) -> Union[RowResult, ValidationResult]:
        """Execute an authorized query and return at most one matching row.

        Use this instead of ``execute_database_query`` when you expect a single
        result (e.g. lookup by primary key). Runs ``_gate`` first and applies
        the same ``QueryValidator`` DDL/DML guard before contacting the source.

        Args:
            driver: Canonical driver name or alias.
            query: Query string expected to return one row/document.
            credentials: Optional explicit connection credentials. Rejected
                under a data catalog; only accepted when trusted.
            params: Optional parameterised query values.
            max_rows: Maximum number of rows to consider (default 1). Passed
                to ``add_row_limit()`` before delegating to the source.

        Returns:
            ``RowResult`` with a single ``row`` dict (or ``None``) on success.
            When the DDL/DML guard blocks the query, returns a
            ``ValidationResult`` with ``valid=False`` instead — callers that
            rely on type narrowing should account for both types.
            Serialized to dict via ``_post_execute``.

        Raises:
            CatalogAccessDenied: If the catalog gate denies the query, driver,
                or credentials.
        """
        authorized_query, resolved_creds = await self._gate(driver, query, credentials)
        query_to_run = authorized_query if authorized_query is not None else query
        language = _resolve_query_language(driver)
        check = QueryValidator.validate_query(query_to_run, language)
        if not check.get("is_safe", False):
            return _validator_result_to_validation_result(check, language)
        source = self.get_source(driver)
        creds = await source.resolve_credentials(resolved_creds)
        limited_query = add_row_limit(query_to_run, max_rows, driver)
        return await source.query_row(creds, limited_query, params)

    async def save_result(
        self,
        result: dict[str, Any],
        filename: Optional[str] = None,
        file_format: str = "csv",
    ) -> dict[str, Any]:
        """Save a prior query result to a file on disk.

        Converts the ``rows`` list in *result* to a DataFrame and writes it to
        the configured ``output_dir`` in the requested format.  Only available
        when the toolkit was constructed with a valid ``output_dir``.

        Supported formats:
          - ``"csv"``  — comma-separated values
          - ``"json"`` — JSON array (``orient="records"``)
          - ``"excel"`` — XLSX (requires ``openpyxl``)

        Args:
            result: A dict with at least a ``"rows"`` key (list of dicts),
                as returned by ``execute_database_query`` or ``get_database_metadata``.
            filename: Base filename (without extension).  When omitted, a
                timestamp-based name is generated.
            file_format: One of ``"csv"``, ``"json"``, or ``"excel"``.
                Defaults to ``"csv"``.

        Returns:
            ``{"file_path": ..., "file_url": ..., "row_count": ..., "file_format": ...}``
            on success, or ``{"error": "..."}`` on failure.
        """
        if self._output_dir is None:
            return {"error": "output_dir not configured"}

        import pandas as pd

        rows = result.get("rows", [])
        df = pd.DataFrame(rows if rows else [])

        # Generate filename if not provided
        if not filename:
            filename = f"result_{datetime.now():%Y%m%d_%H%M%S}"

        fmt = file_format.lower().strip()
        ext_map = {"csv": ".csv", "json": ".json", "excel": ".xlsx"}
        if fmt not in ext_map:
            return {"error": f"Unsupported file_format {file_format!r}. Use 'csv', 'json', or 'excel'."}

        ext = ext_map[fmt]
        out_path = self._output_dir / f"{filename}{ext}"
        try:
            self._output_dir.mkdir(parents=True, exist_ok=True)
            if fmt == "csv":
                df.to_csv(out_path, index=False)
            elif fmt == "json":
                df.to_json(out_path, orient="records", indent=2)
            elif fmt == "excel":
                df.to_excel(out_path, index=False)
        except Exception as exc:  # noqa: BLE001
            return {"error": f"Failed to write file: {exc}"}

        # Build optional static URL
        file_url: Optional[str] = None
        if self._static_dir:
            rel = os.path.relpath(str(out_path), self._static_dir)
            file_url = f"/static/{rel}"

        return {
            "file_path": str(out_path),
            "file_url": file_url,
            "row_count": len(df),
            "file_format": fmt,
        }
