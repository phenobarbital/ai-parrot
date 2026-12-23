"""DB (asyncdb) Extension.

Async database interface for relational databases using asyncdb.
Supports PostgreSQL (pg) and BigQuery with driver-aware SQL generation,
prepared statement caching, and object serialization (datamodel / pydantic).
"""
from __future__ import annotations
import asyncio
import warnings
from functools import lru_cache
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from asyncdb import AsyncDB  # asyncdb[default] is in core deps
from asyncpg.exceptions import (
    DuplicateTableError,
    ForeignKeyViolationError,
    InvalidSQLStatementNameError,
    NotNullViolationError,
    PostgresError,
    PostgresSyntaxError,
    QueryCanceledError,
    UndefinedColumnError,
    UndefinedTableError,
    UniqueViolationError,
)
from navconfig.logging import logging
from parrot._imports import lazy_import  # noqa: F401 — available for lazy querysource/bigquery imports


logger = logging.getLogger("DBInterface")

_PG_DRIVERS = frozenset({"pg", "postgres", "postgresql"})


def _postgres_native_connection(conn: Any) -> Any | None:
    """Return the native connection owned by an acquired asyncdb pg wrapper."""
    get_connection = getattr(conn, "get_connection", None)
    return get_connection() if callable(get_connection) else None


async def _postgres_output(conn: Any, result: Any, error: Any) -> Any:
    """Serialize a native result with the acquired wrapper's configured format.

    asyncdb keeps the formatter chosen by ``output_format()`` in ``_serializer`` (``output`` when the
    format is native), so both are honoured.
    """
    serializer = getattr(conn, "__dict__", {}).get("_serializer") or getattr(conn, "output", None)
    if callable(serializer):
        return await serializer(result, error)
    return [result, error]


async def postgres_execute(conn: Any, sentence: str, *args: Any, **kwargs: Any) -> Any:
    """Execute on an acquired pg connection without suppressing cancellation signals.

    The installed asyncdb pg wrapper returns from ``finally`` and can therefore
    suppress task cancellation, PostgreSQL ``QueryCanceledError`` and integrity
    violations.  Its native asyncpg connection does not.  Running on that same
    connection keeps the active transaction and registered codecs, while routing
    the result back through the wrapper's formatter preserves the result shape.

    Fakes and non-pg-compatible wrappers without ``get_connection`` retain the
    existing ``conn.execute`` path.

    Args:
        conn: Acquired asyncdb connection wrapper.
        sentence: SQL statement.
        *args: Positional statement parameters.
        **kwargs: Extra arguments for the driver, such as ``timeout``.

    Returns:
        The ``[result, error]`` pair (or formatted result) the wrapper would return.  Integrity
        violations are reported in ``error`` as the asyncpg exception.

    Raises:
        QueryCanceledError: PostgreSQL cancelled the statement.
        asyncio.TimeoutError: The client-side ``timeout`` expired.
    """
    native = _postgres_native_connection(conn)
    if native is None:
        return await conn.execute(sentence, *args, **kwargs)

    try:
        result = await native.execute(sentence, *args, **kwargs)
    except (QueryCanceledError, asyncio.TimeoutError):
        raise
    except (UniqueViolationError, ForeignKeyViolationError, NotNullViolationError) as exc:
        logger.warning("AsyncPg: %s", exc)
        return await _postgres_output(conn, None, exc)
    except (InvalidSQLStatementNameError, PostgresSyntaxError, UndefinedColumnError, UndefinedTableError) as exc:
        return await _postgres_output(conn, None, exc)
    except DuplicateTableError as exc:
        return await _postgres_output(conn, None, f"Duplicated table: {exc}")
    except PostgresError as exc:
        return await _postgres_output(conn, None, f"Postgres Error: {exc}")
    except Exception as exc:
        return await _postgres_output(conn, None, f"Error on Execute: {exc}")
    return await _postgres_output(conn, result, None)


async def postgres_ddl(conn: Any, sentence: str) -> Any:
    """Run idempotent DDL outside a transaction, tolerating the concurrent-creation race.

    Two workers running ``CREATE ... IF NOT EXISTS`` at once can make the loser fail with a unique
    violation on a system catalog.  The winner has committed by then, so one retry is a no-op.

    Args:
        conn: Acquired asyncdb connection wrapper.
        sentence: Idempotent DDL statement.

    Returns:
        The result of ``postgres_execute``.
    """
    outcome = await postgres_execute(conn, sentence)
    if isinstance(outcome, (list, tuple)) and len(outcome) == 2 and isinstance(outcome[1], UniqueViolationError):
        outcome = await postgres_execute(conn, sentence)
    return outcome


async def driver_query(conn: Any, driver: str, sentence: Any, *args: Any, **kwargs: Any) -> Any:
    """Query through ``postgres_query`` for pg drivers and ``conn.query`` for every other driver.

    Args:
        conn: Acquired asyncdb connection wrapper.
        driver: asyncdb driver name of ``conn``.
        sentence: Statement to run.
        *args: Positional statement parameters.
        **kwargs: Extra arguments for the driver.

    Returns:
        The ``[result, error]`` pair (or formatted result) of the query.
    """
    if driver in _PG_DRIVERS:
        return await postgres_query(conn, sentence, *args, **kwargs)
    return await conn.query(sentence, *args, **kwargs)


async def postgres_query(conn: Any, sentence: str, *args: Any, **kwargs: Any) -> Any:
    """Query on an acquired pg connection without suppressing cancellation signals.

    Args:
        conn: Acquired asyncdb connection wrapper.
        sentence: SQL statement.
        *args: Positional statement parameters.
        **kwargs: Extra arguments for the driver, such as ``timeout``.

    Returns:
        The ``[result, error]`` pair (or formatted result) the wrapper would return.

    Raises:
        QueryCanceledError: PostgreSQL cancelled the statement.
        asyncio.TimeoutError: The client-side ``timeout`` expired.
    """
    native = _postgres_native_connection(conn)
    if native is None:
        return await conn.query(sentence, *args, **kwargs)

    try:
        result = await native.fetch(sentence, *args, **kwargs)
    except (QueryCanceledError, asyncio.TimeoutError):
        raise
    except RuntimeError as exc:
        return await _postgres_output(conn, None, f"Query Error: {exc}")
    except (InvalidSQLStatementNameError, PostgresSyntaxError, UndefinedColumnError, UndefinedTableError) as exc:
        return await _postgres_output(conn, None, f"Sentence Error: {exc}")
    except PostgresError as exc:
        return await _postgres_output(conn, None, f"Postgres Error: {exc}")
    except Exception as exc:
        return await _postgres_output(conn, None, f"Error on Query: {exc}")
    return await _postgres_output(conn, result, None)


# ---------------------------------------------------------------------------
# SQL generation helpers (cacheable, pure functions)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=256)
def _build_insert_sql(schema: str, table: str, columns: tuple[str, ...]) -> str:
    """Build a parameterised INSERT statement."""
    qualified = f"{schema}.{table}" if schema else table
    cols = ", ".join(columns)
    placeholders = ", ".join(f"${i}" for i in range(1, len(columns) + 1))
    return f"INSERT INTO {qualified} ({cols}) VALUES ({placeholders})"


@lru_cache(maxsize=256)
def _build_update_sql(
    schema: str,
    table: str,
    set_columns: tuple[str, ...],
    where_columns: tuple[str, ...],
) -> str:
    """Build a parameterised UPDATE statement."""
    qualified = f"{schema}.{table}" if schema else table
    idx = 1
    set_parts: list[str] = []
    for col in set_columns:
        set_parts.append(f"{col} = ${idx}")
        idx += 1
    where_parts: list[str] = []
    for col in where_columns:
        where_parts.append(f"{col} = ${idx}")
        idx += 1
    return (
        f"UPDATE {qualified} SET {', '.join(set_parts)} "
        f"WHERE {' AND '.join(where_parts)}"
    )


@lru_cache(maxsize=256)
def _build_delete_sql(
    schema: str,
    table: str,
    where_columns: tuple[str, ...],
) -> str:
    """Build a parameterised DELETE statement."""
    qualified = f"{schema}.{table}" if schema else table
    parts = [f"{col} = ${i}" for i, col in enumerate(where_columns, 1)]
    return f"DELETE FROM {qualified} WHERE {' AND '.join(parts)}"


@lru_cache(maxsize=256)
def _build_select_sql(
    schema: str,
    table: str,
    fields: tuple[str, ...],
    where_columns: tuple[str, ...],
) -> str:
    """Build a parameterised SELECT statement."""
    qualified = f"{schema}.{table}" if schema else table
    cols = ", ".join(fields) if fields else "*"
    parts = [f"{col} = ${i}" for i, col in enumerate(where_columns, 1)]
    where_clause = f" WHERE {' AND '.join(parts)}" if parts else ""
    return f"SELECT {cols} FROM {qualified}{where_clause}"


def _obj_to_dict(obj: Any) -> dict:
    """Convert a datamodel or pydantic object to a plain dict."""
    if isinstance(obj, dict):
        return obj
    # pydantic v2
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    # python-datamodel
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    # pydantic v1 fallback
    if hasattr(obj, "dict"):
        return obj.dict()
    raise TypeError(
        f"Cannot convert {type(obj).__name__} to dict. "
        "Expected a dict, pydantic BaseModel, or python-datamodel instance."
    )


class DBInterface:
    """Interface for relational database operations using AsyncDB.

    Provides high-level CRUD helpers that build parameterised SQL,
    handle object serialisation, and delegate execution to the asyncdb driver.
    """

    # -----------------------------------------------------------------
    # Driver factory
    # -----------------------------------------------------------------

    def get_driver(
        self,
        driver: str = "pg",
        dsn: str = None,
        params: dict = None,
        timeout: int = 60,
        **kwargs,
    ) -> AsyncDB:
        """Create an AsyncDB driver instance."""
        return AsyncDB(
            driver,
            dsn=dsn,
            params=params,
            timeout=timeout,
            **kwargs,
        )

    # Backward-compatible alias
    def get_database(
        self,
        driver: str = "pg",
        dsn: str = None,
        params: dict = None,
        timeout: int = 60,
        **kwargs,
    ) -> AsyncDB:
        """Deprecated – use ``get_driver`` instead."""
        warnings.warn(
            "get_database() is deprecated, use get_driver() instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.get_driver(driver, dsn=dsn, params=params, timeout=timeout, **kwargs)

    # -----------------------------------------------------------------
    # Low-level execution
    # -----------------------------------------------------------------

    async def execute(
        self,
        sentence: str,
        *args,
        driver: str = "pg",
        dsn: str = None,
        **kwargs,
    ) -> Any:
        """Execute a raw SQL statement via the asyncdb driver.

        Args:
            sentence: SQL string to execute.
            *args: Positional parameters for the query.
            driver: asyncdb driver name (default ``'pg'``).
            dsn: Data-source name / connection string.
            **kwargs: Extra keyword arguments forwarded to the driver.

        Returns:
            Whatever the underlying driver ``execute()`` returns.
        """
        db = self.get_driver(driver, dsn=dsn)
        async with await db.connection() as conn:  # pylint: disable=E1101
            if driver == "pg":
                result = await postgres_execute(conn, sentence, *args, **kwargs)
            else:
                result = await conn.execute(sentence, *args, **kwargs)
            return result

    # -----------------------------------------------------------------
    # Prepared statements
    # -----------------------------------------------------------------

    async def prepared_statement(
        self,
        sentence: str,
        driver: str = "pg",
        dsn: str = None,
    ) -> Any:
        """Create a prepared statement on the underlying driver connection.

        For ``driver='pg'`` this calls ``conn.prepare(sentence)`` which
        returns ``(prepared_stmt, error)``.

        Args:
            sentence: SQL string to prepare.
            driver: asyncdb driver name.
            dsn: Data-source name.

        Returns:
            The prepared-statement object (or tuple) from the driver.
        """
        db = self.get_driver(driver, dsn=dsn)
        async with await db.connection() as conn:
            if hasattr(conn, "prepare"):
                return await conn.prepare(sentence)
            raise NotImplementedError(
                f"Driver '{driver}' does not support prepared statements."
            )

    # -----------------------------------------------------------------
    # DDL helpers
    # -----------------------------------------------------------------

    async def ensure_indexes(
        self,
        table: str,
        schema: str,
        fields: List[str],
        index_type: str = "btree",
        driver: str = "pg",
        dsn: str = None,
    ) -> str:
        """Create an index on *fields* if it does not already exist.

        For ``driver='pg'`` generates::

            CREATE INDEX IF NOT EXISTS idx_{schema}_{table}_{fields[0]}
            ON {schema}.{table} USING {index_type} (field1, field2, …)

        Args:
            table: Table name.
            schema: Schema name.
            fields: List of column names to index.
            index_type: Index method (default ``'btree'``).
            driver: asyncdb driver name.
            dsn: Data-source name.

        Returns:
            The DDL statement that was executed.
        """
        if not fields:
            raise ValueError("fields list must not be empty.")

        idx_name = f"idx_{schema}_{table}_{fields[0]}"
        qualified_table = f"{schema}.{table}" if schema else table
        columns = ", ".join(fields)

        if driver == "pg":
            ddl = (
                f"CREATE INDEX IF NOT EXISTS {idx_name} "
                f"ON {qualified_table} USING {index_type} ({columns})"
            )
        else:
            # Generic fallback (works for most SQL dialects)
            ddl = (
                f"CREATE INDEX IF NOT EXISTS {idx_name} "
                f"ON {qualified_table} ({columns})"
            )

        logger.debug("ensure_indexes: %s", ddl)
        await self.execute(ddl, driver=driver, dsn=dsn)
        return ddl

    # -----------------------------------------------------------------
    # CRUD operations
    # -----------------------------------------------------------------

    async def insert(
        self,
        table: str,
        schema: str,
        obj: Any,
        driver: str = "pg",
        dsn: str = None,
        **kwargs,
    ) -> Any:
        """Insert a single record.

        Converts *obj* (pydantic model, datamodel, or dict) to a dict
        and executes a parameterised ``INSERT`` statement.

        If the record already exists (unique violation) a warning is
        logged and ``None`` is returned.

        For ``driver='bigquery'`` the asyncdb driver's ``write()`` method
        is used instead of raw SQL.

        Args:
            table: Table name.
            schema: Schema name.
            obj: Data object to insert.
            driver: asyncdb driver name.
            dsn: Data-source name.
            **kwargs: Extra keyword arguments forwarded to the driver.

        Returns:
            Driver result on success, ``None`` on duplicate.
        """
        data = _obj_to_dict(obj)
        if not data:
            raise ValueError("Object yielded an empty dict – nothing to insert.")

        # BigQuery special path
        if driver == "bigquery":
            db = self.get_driver(driver, dsn=dsn)
            async with await db.connection() as conn:  # pylint: disable=E1101
                return await conn.write(
                    table=f"{schema}.{table}" if schema else table,
                    data=[data],
                    **kwargs,
                )

        columns = tuple(data.keys())
        values = list(data.values())
        sql = _build_insert_sql(schema, table, columns)

        logger.debug("insert: %s  values=%s", sql, values)

        try:
            outcome = await self.execute(sql, *values, driver=driver, dsn=dsn)
            if (
                isinstance(outcome, (list, tuple))
                and len(outcome) == 2
                and isinstance(outcome[1], UniqueViolationError)
            ):
                logger.warning("Insert skipped – record already exists in %s.%s: %s", schema, table, outcome[1])
                return None
            return outcome
        except Exception as exc:
            exc_str = str(exc).lower()
            if "unique" in exc_str or "duplicate" in exc_str or "already exists" in exc_str:
                logger.warning(
                    "Insert skipped – record already exists in %s.%s: %s",
                    schema, table, exc,
                )
                return None
            raise

    async def update(
        self,
        table: str,
        schema: str,
        obj: Any,
        unique_fields: List[str],
        driver: str = "pg",
        dsn: str = None,
    ) -> Any:
        """Update a record identified by *unique_fields*.

        The values for the ``WHERE`` clause are extracted from *obj*
        using *unique_fields*.  All remaining fields become the ``SET``
        clause.

        Args:
            table: Table name.
            schema: Schema name.
            obj: Data object with the new values.
            unique_fields: Column names that form the uniqueness criteria.
            driver: asyncdb driver name.
            dsn: Data-source name.

        Returns:
            Driver result.
        """
        data = _obj_to_dict(obj)
        if not data:
            raise ValueError("Object yielded an empty dict – nothing to update.")

        # Split data into SET columns and WHERE columns
        set_cols = [k for k in data if k not in unique_fields]
        if not set_cols:
            raise ValueError("No columns to update after excluding unique_fields.")

        where_cols = [k for k in unique_fields if k in data]
        if len(where_cols) != len(unique_fields):
            missing = set(unique_fields) - set(where_cols)
            raise ValueError(f"unique_fields {missing} not found in object.")

        sql = _build_update_sql(
            schema, table, tuple(set_cols), tuple(where_cols)
        )
        values = [data[c] for c in set_cols] + [data[c] for c in where_cols]

        logger.debug("update: %s  values=%s", sql, values)
        return await self.execute(sql, *values, driver=driver, dsn=dsn)

    async def delete(
        self,
        table: str,
        schema: str,
        obj: Any,
        unique_fields: List[str],
        driver: str = "pg",
        dsn: str = None,
    ) -> Any:
        """Delete a record identified by *unique_fields*.

        The ``WHERE`` values are extracted from *obj*.

        Args:
            table: Table name.
            schema: Schema name.
            obj: Data object containing the key values.
            unique_fields: Column names for the WHERE clause.
            driver: asyncdb driver name.
            dsn: Data-source name.

        Returns:
            Driver result.
        """
        data = _obj_to_dict(obj)

        where_cols = [k for k in unique_fields if k in data]
        if len(where_cols) != len(unique_fields):
            missing = set(unique_fields) - set(where_cols)
            raise ValueError(f"unique_fields {missing} not found in object.")

        sql = _build_delete_sql(schema, table, tuple(where_cols))
        values = [data[c] for c in where_cols]

        logger.debug("delete: %s  values=%s", sql, values)
        return await self.execute(sql, *values, driver=driver, dsn=dsn)

    async def filter(
        self,
        table: str,
        schema: str,
        conditions: Dict[str, Any],
        fields: Optional[List[str]] = None,
        driver: str = "pg",
        dsn: str = None,
    ) -> Optional[List[Any]]:
        """Select rows matching *conditions*.

        Args:
            table: Table name.
            schema: Schema name.
            conditions: ``{column: value}`` dict for the WHERE clause.
            fields: Columns to return (``None`` → ``*``).
            driver: asyncdb driver name.
            dsn: Data-source name.

        Returns:
            List of rows (asyncpg Records) or ``None``.
        """
        field_tuple = tuple(fields) if fields else ()
        where_cols = tuple(conditions.keys())
        sql = _build_select_sql(schema, table, field_tuple, where_cols)
        values = list(conditions.values())

        logger.debug("filter: %s  values=%s", sql, values)

        db = self.get_driver(driver, dsn=dsn)
        async with await db.connection() as conn:  # pylint: disable=E1101
            result = await conn.fetch_all(sql, *values)
            return result

    async def get(
        self,
        table: str,
        schema: str,
        conditions: Dict[str, Any],
        fields: Optional[List[str]] = None,
        driver: str = "pg",
        dsn: str = None,
    ) -> Optional[Any]:
        """Fetch a single row matching *conditions*.

        Args:
            table: Table name.
            schema: Schema name.
            conditions: ``{column: value}`` dict for the WHERE clause.
            fields: Columns to return (``None`` → ``*``).
            driver: asyncdb driver name.
            dsn: Data-source name.

        Returns:
            A single row (asyncpg Record) or ``None``.
        """
        field_tuple = tuple(fields) if fields else ()
        where_cols = tuple(conditions.keys())
        sql = _build_select_sql(schema, table, field_tuple, where_cols)
        values = list(conditions.values())

        logger.debug("get: %s  values=%s", sql, values)

        db = self.get_driver(driver, dsn=dsn)
        async with await db.connection() as conn:  # pylint: disable=E1101
            result = await conn.fetch_one(sql, *values)
            return result


# ---------------------------------------------------------------------------
# Default credential helpers (used by DatabaseQueryTool, DatasetManager, etc.)
# ---------------------------------------------------------------------------

# Driver alias → canonical name map for credential resolution
_CRED_ALIASES: dict[str, str] = {
    "postgres": "pg",
    "postgresql": "pg",
    "mariadb": "mysql",
    "bq": "bigquery",
    "sqlserver": "mssql",
    "influxdb": "influx",
    "mongodb": "mongo",
    "elasticsearch": "elastic",
    "opensearch": "elastic",
}


def get_default_credentials(driver: str) -> dict[str, Any]:
    """Return default credentials for a database driver from environment variables.

    Reads from ``navconfig.config`` using the same environment variable names
    as the legacy ``DatabaseQueryTool._get_default_credentials()`` (the
    authoritative reference). Returns ``{}`` when no env vars are set.
    Guards ``querysource.conf`` imports with ``try/except ImportError``.

    This is the single source of truth for env-var-based credential resolution
    across the toolkit layer (``AbstractDatabaseSource.get_default_credentials``)
    and the legacy tool layer (``DatabaseQueryTool._get_default_credentials``).

    Args:
        driver: Database driver name or alias
            (e.g. ``'pg'``, ``'postgresql'``, ``'mysql'``, ``'elastic'``).

    Returns:
        A ``dict[str, Any]`` with driver-specific credential keys. Returns
        ``{}`` if the driver is unknown or no environment variables are set.
        ``None`` values are stripped from the returned dict.

    Examples:
        >>> get_default_credentials("pg")
        {'host': 'localhost', 'port': '5432', 'database': 'postgres', ...}
        >>> get_default_credentials("unknowndriver")
        {}
    """
    from navconfig import config, BASE_DIR  # type: ignore[import]

    canonical = _CRED_ALIASES.get(driver.lower().strip(), driver.lower().strip())

    if canonical == "pg":
        pg_password = config.get("PG_PWD") or config.get("PG_PASSWORD")
        creds: dict[str, Any] = {
            "host": config.get("PG_HOST", fallback="localhost"),
            "port": config.get("PG_PORT", fallback="5432"),
            "database": config.get("PG_DATABASE", fallback="postgres"),
            "user": config.get("PG_USER", fallback="postgres"),
            "password": pg_password,
        }
        # Also include a DSN if querysource is available
        try:
            from querysource.conf import default_dsn  # type: ignore[import]
            if default_dsn:
                creds["dsn"] = default_dsn
        except ImportError:
            pass
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "mysql":
        creds = {
            "host": config.get("MYSQL_HOST", fallback="localhost"),
            "port": config.get("MYSQL_PORT", fallback="3306"),
            "database": config.get("MYSQL_DATABASE", fallback="mysql"),
            "user": config.get("MYSQL_USER", fallback="root"),
            "password": config.get("MYSQL_PASSWORD"),
        }
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "bigquery":
        bigquery_creds_path = config.get("BIGQUERY_CREDENTIALS") or config.get(
            "BIGQUERY_CREDENTIALS_PATH"
        )
        from pathlib import Path  # noqa: PLC0415

        creds = {
            "credentials": Path(bigquery_creds_path).resolve()
            if bigquery_creds_path
            else None,
            "project_id": config.get("BIGQUERY_PROJECT_ID"),
        }
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "sqlite":
        creds = {
            "database": config.get("SQLITE_DATABASE", fallback=":memory:"),
        }
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "oracle":
        creds = {
            "host": config.get("ORACLE_HOST", fallback="localhost"),
            "port": config.get("ORACLE_PORT", fallback="1521"),
            "service_name": config.get("ORACLE_SERVICE_NAME", fallback="xe"),
            "user": config.get("ORACLE_USER"),
            "password": config.get("ORACLE_PASSWORD"),
        }
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "mssql":
        creds = {
            "host": config.get("MSSQL_HOST", fallback="localhost"),
            "port": config.get("MSSQL_PORT", fallback="1433"),
            "database": config.get("MSSQL_DATABASE", fallback="master"),
            "user": config.get("MSSQL_USER"),
            "password": config.get("MSSQL_PASSWORD"),
        }
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "clickhouse":
        creds = {
            "host": config.get("CLICKHOUSE_HOST", fallback="localhost"),
            "port": config.get("CLICKHOUSE_PORT", fallback="9000"),
            "database": config.get("CLICKHOUSE_DATABASE", fallback="default"),
            "user": config.get("CLICKHOUSE_USER", fallback="default"),
            "password": config.get("CLICKHOUSE_PASSWORD"),
        }
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "duckdb":
        # DuckDB defaults to in-memory; no env vars needed
        return {}

    if canonical == "influx":
        influx_token = None
        try:
            from querysource.conf import INFLUX_TOKEN  # type: ignore[import]
            influx_token = INFLUX_TOKEN
        except (ImportError, AttributeError):
            influx_token = config.get("INFLUX_TOKEN")
        creds = {
            "host": config.get("INFLUX_HOST", fallback="localhost"),
            "port": config.get("INFLUX_PORT", fallback="8086"),
            "database": config.get("INFLUX_DATABASE", fallback="default"),
            "username": config.get("INFLUX_USERNAME"),
            "password": config.get("INFLUX_PASSWORD"),
            "token": influx_token,
            "org": config.get("INFLUX_ORG", fallback="my-org"),
        }
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "mongo":
        creds = {
            "driver": "mongo",
            "host": config.get("MONGODB_HOST", fallback="localhost"),
            "port": config.get("MONGODB_PORT", fallback="27017"),
            "database": config.get("MONGODB_DATABASE", fallback="test"),
            "username": config.get("MONGODB_USER"),
            "password": config.get("MONGODB_PASSWORD"),
            "dbtype": "mongodb",
        }
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "atlas":
        creds = {
            "driver": "mongo",
            "host": config.get("ATLAS_HOST"),
            "port": config.get("ATLAS_PORT", fallback="27017"),
            "database": config.get("ATLAS_DATABASE", fallback="test"),
            "username": config.get("ATLAS_USER"),
            "password": config.get("ATLAS_PASSWORD"),
            "dbtype": "atlas",
        }
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "documentdb":
        creds = {
            "driver": "mongo",
            "host": config.get("DOCUMENTDB_HOSTNAME", fallback="localhost"),
            "port": config.get("DOCUMENTDB_PORT", fallback="27017"),
            "database": config.get("DOCUMENTDB_DATABASE", fallback="test"),
            "username": config.get("DOCUMENTDB_USERNAME"),
            "password": config.get("DOCUMENTDB_PASSWORD"),
            "tlsCAFile": str(BASE_DIR.joinpath("env", "global-bundle.pem")),
            "ssl": config.get("DOCUMENTDB_USE_SSL", fallback=True),
            "collection_name": config.get(
                "DOCUMENTDB_COLLECTION", fallback="mycollection"
            ),
            "dbtype": "documentdb",
        }
        return {k: v for k, v in creds.items() if v is not None}

    if canonical == "elastic":
        creds = {
            "host": config.get("ELASTICSEARCH_HOST", fallback="localhost"),
            "port": config.get("ELASTICSEARCH_PORT", fallback="9200"),
            "db": config.get("ELASTICSEARCH_INDEX", fallback="logstash-*"),
            "user": config.get("ELASTICSEARCH_USER"),
            "password": config.get("ELASTICSEARCH_PASSWORD"),
            "protocol": config.get("ELASTICSEARCH_PROTOCOL", fallback="http"),
            "client_type": config.get(
                "ELASTICSEARCH_CLIENT_TYPE", fallback="auto"
            ),
        }
        return {k: v for k, v in creds.items() if v is not None}

    # Unknown driver
    return {}
