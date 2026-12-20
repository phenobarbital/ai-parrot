"""Postgres schema, migration, and connection-pool base for GraphIndex (FEAT-520).

Module 1 of the GraphIndex Postgres backend. Owns the ``graphindex.*``
bitemporal schema (spec §2 "Schema DDL"), an idempotent versioned migration
in the house ``_MIGRATION_COLUMNS`` style (``wiki/store.py:166``,
``persist_sqlite.py:109``), asyncpg pool creation with pgvector codec
registration, and navconfig-backed settings.

``asyncpg`` is the only driver used anywhere in this backend — no other
ORM/SQL-toolkit imports (spec U4/D8).
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import TYPE_CHECKING, Any, Optional

from pydantic import BaseModel

if TYPE_CHECKING:
    import asyncpg

logger = logging.getLogger(__name__)

#: Postgres identifiers are spliced (never bound) into every DDL/DML
#: statement in this backend — an operator-controlled navconfig setting,
#: not user/LLM input, but nothing previously enforced that (code-review
#: finding: defense-in-depth). Deliberately conservative: lowercase
#: ``snake_case`` only, no quoting/escaping support needed.
_VALID_SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


def validate_schema_name(schema: str) -> None:
    """Reject a schema name that is not a safe, unquoted SQL identifier.

    Args:
        schema: The schema name to validate.

    Raises:
        ValueError: When ``schema`` does not match ``^[a-z_][a-z0-9_]*$``.
    """
    if not _VALID_SCHEMA_NAME.match(schema):
        raise ValueError(
            f"Invalid GraphIndex Postgres schema name {schema!r} — expected "
            "lowercase letters, digits, and underscores only, not starting "
            "with a digit (identifiers are interpolated directly into SQL)."
        )


def tenant_schema_name(tenant_id: str) -> str:
    """Return the schema that isolates one tenant: ``graphindex_<name>_<hash>``.

    The name is the tenant id in lower case with every other character as ``_`` (at most 40). The hash is the first 8 hex
    digits of the SHA-256 of the id, and keeps apart tenants whose names look alike. The result has at most 60 characters,
    under the limit of Postgres (63).

    Args:
        tenant_id: The tenant identifier.

    Returns:
        A schema name accepted by :func:`validate_schema_name`.

    Raises:
        ValueError: When ``tenant_id`` is empty.
    """
    if not tenant_id or not tenant_id.strip():
        raise ValueError("tenant_schema_name: tenant_id must be a non-empty string")
    name = re.sub(r"[^a-z0-9]+", "_", tenant_id.lower()).strip("_")[:40]
    digest = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()[:8]
    return f"graphindex_{name}_{digest}"


#: Version of the ``graphindex.*`` Postgres schema. Bumped whenever
#: ``_MIGRATION_COLUMNS`` grows a new entry.
PG_SCHEMA_VERSION = "2"

# ---------------------------------------------------------------------------
# navconfig-backed settings
# ---------------------------------------------------------------------------

#: Default Postgres schema name housing all GraphIndex tables.
DEFAULT_PG_SCHEMA = "graphindex"

#: Default pgvector embedding column dimension (deployment-fixed).
DEFAULT_EMBEDDING_DIM = 1536

#: Default ANN index kind (see the OQ3 spike note below).
DEFAULT_ANN_INDEX_KIND = "ivfflat"


class PgSettings(BaseModel):
    """Resolved GraphIndex Postgres settings."""

    dsn: Optional[str] = None
    schema_name: str = DEFAULT_PG_SCHEMA
    embedding_dim: int = DEFAULT_EMBEDDING_DIM
    ann_index_kind: str = DEFAULT_ANN_INDEX_KIND


def resolve_pg_settings(*, dsn: Optional[str] = None, schema: Optional[str] = None) -> PgSettings:
    """Resolve ``GRAPHINDEX_PG_*`` settings at call time.

    Precedence (via ``resolve_setting``): explicit argument, environment,
    navconfig, default. No framework default DSN is applied here; a caller
    that owns one passes it explicitly as ``dsn``.

    Args:
        dsn: Explicit DSN override.
        schema: Explicit schema-name override.

    Returns:
        The resolved settings.

    Raises:
        ValueError: When the resolved schema name is not a safe identifier.
    """
    from parrot.knowledge.wiki.project import resolve_setting

    schema_name = str(resolve_setting("GRAPHINDEX_PG_SCHEMA", explicit=schema, default=DEFAULT_PG_SCHEMA))
    validate_schema_name(schema_name)
    return PgSettings(
        dsn=resolve_setting("GRAPHINDEX_PG_DSN", explicit=dsn),
        schema_name=schema_name,
        embedding_dim=int(resolve_setting("GRAPHINDEX_EMBEDDING_DIM", default=DEFAULT_EMBEDDING_DIM)),
        ann_index_kind=str(resolve_setting("GRAPHINDEX_ANN_INDEX_KIND", default=DEFAULT_ANN_INDEX_KIND)),
    )


_LAZY_SETTING_FIELDS = {
    "GRAPHINDEX_PG_DSN": "dsn",
    "GRAPHINDEX_PG_SCHEMA": "schema_name",
    "GRAPHINDEX_EMBEDDING_DIM": "embedding_dim",
    "GRAPHINDEX_ANN_INDEX_KIND": "ann_index_kind",
}


def __getattr__(name: str) -> Any:
    """Lazily resolve GRAPHINDEX_PG_DSN / _SCHEMA / _EMBEDDING_DIM / _ANN_INDEX_KIND (PEP 562)."""
    field = _LAZY_SETTING_FIELDS.get(name)
    if field is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(resolve_pg_settings(), field)
    if name == "GRAPHINDEX_PG_DSN" and value is None:
        # Back-compat ONLY for this module attribute: it keeps its historical
        # framework default (parrot.conf), imported lazily on access so importing
        # this module stays free of parrot.conf. resolve_pg_settings() and
        # create_graph_persistence("postgres") deliberately do NOT use it and
        # require an explicit GRAPHINDEX_PG_DSN.
        from parrot.conf import default_dsn

        value = default_dsn
    return value


#: Namespace-prefix -> Postgres FTS regconfig map (D7). Declarative config,
#: never hardcoded in SQL strings. Longest-prefix match, default ``simple``.
GRAPHINDEX_FTS_REGCONFIG: dict[str, str] = {
    "legal:": "spanish",
    "sym:": "simple",
}


#: ANN index type for ``graphindex.embeddings``. Default ``"ivfflat"`` —
#: TASK-2770's OQ3 spike (``artifacts/logs/feat-520-oq3-spike.md``)
#: measured ivfflat beating hnsw on BOTH build time (~0.8s vs ~22.8s) and
#: query latency (~0.01s vs ~0.07s) at a 5k-row synthetic corpus on
#: pgvector 0.5.0, contradicting TASK-2769's provisional ``"hnsw"``
#: default. Config-overridable (``"hnsw"`` or ``"ivfflat"``); re-run the
#: spike before trusting this at a materially different corpus size,
#: dimension, or once the deployment target runs pgvector >=0.8 (iterative
#: scan changes hnsw's filtered-query economics).
def validate_embedding_dim(vector: list[float], *, dim: Optional[int] = None) -> None:
    """Reject a vector whose length does not match the configured dimension.

    Args:
        vector: The embedding to validate.
        dim: Expected dimension; defaults to ``GRAPHINDEX_EMBEDDING_DIM``.

    Raises:
        ValueError: When ``len(vector) != dim``.
    """
    expected = dim if dim is not None else resolve_pg_settings().embedding_dim
    if len(vector) != expected:
        raise ValueError(
            f"Embedding dimension mismatch: expected {expected}, got {len(vector)} "
            "(GRAPHINDEX_EMBEDDING_DIM configures the fixed column width)."
        )


def resolve_regconfig(namespace: str) -> str:
    """Resolve the FTS regconfig for a namespace via longest-prefix match.

    Args:
        namespace: A node/edge namespace such as ``"legal:core"`` or
            ``"sym:python"``.

    Returns:
        The configured regconfig name, or ``"simple"`` when no prefix in
        ``GRAPHINDEX_FTS_REGCONFIG`` matches.
    """
    best_match = ""
    best_regconfig = "simple"
    for prefix, regconfig in GRAPHINDEX_FTS_REGCONFIG.items():
        if namespace.startswith(prefix) and len(prefix) > len(best_match):
            best_match = prefix
            best_regconfig = regconfig
    return best_regconfig


# ---------------------------------------------------------------------------
# DDL (normative draft — spec §2 "Schema DDL")
# ---------------------------------------------------------------------------

#: Extensions required by the schema. Failure to create either surfaces a
#: clear, actionable error instead of a cryptic ``UndefinedObjectError``
#: deep inside a later ``CREATE TABLE``.
_REQUIRED_EXTENSIONS = ("vector", "btree_gist", "pg_trgm")

#: Key of the session-level advisory lock that serialises CREATE EXTENSION across every GraphIndex schema of one
#: database. It contains ":", which validate_schema_name() rejects, so it never equals a schema name, the input of
#: the per-schema lock key in ensure_schema().
_EXTENSIONS_LOCK_KEY = "parrot-graphindex:extensions"


def _ddl(schema: str) -> str:
    """Build the full idempotent DDL for the ``graphindex`` schema.

    Args:
        schema: The Postgres schema name (operator-controlled navconfig
            setting, not user input — safe to interpolate).

    Returns:
        A multi-statement SQL string, safe to execute repeatedly.
    """
    return f"""
CREATE SCHEMA IF NOT EXISTS {schema};

CREATE TABLE IF NOT EXISTS {schema}.meta (
    key   text PRIMARY KEY,
    value text NOT NULL
);

CREATE TABLE IF NOT EXISTS {schema}.nodes (
    concept_id   text PRIMARY KEY,
    namespace    text NOT NULL DEFAULT '',
    category     text NOT NULL,
    node_id      text,
    lang         text NOT NULL DEFAULT 'simple',
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS {schema}.node_versions (
    version_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    concept_id   text NOT NULL REFERENCES {schema}.nodes ON DELETE CASCADE,
    validity     tstzrange NOT NULL DEFAULT tstzrange(now(), null),
    tx_from      timestamptz NOT NULL DEFAULT now(),
    title        text NOT NULL,
    summary      text NOT NULL DEFAULT '',
    body         text,
    body_ref     text,
    source_id    text,
    content_hash text,
    token_count  integer NOT NULL DEFAULT 0,
    fts          tsvector,
    provenance   text NOT NULL DEFAULT 'extracted',
    derived      boolean NOT NULL DEFAULT false,
    origin       text,
    asserted_by  text,
    updated_at   timestamptz,
    assertion    jsonb,
    domain_tags  jsonb,
    EXCLUDE USING gist (concept_id WITH =, validity WITH &&)
);
CREATE INDEX IF NOT EXISTS nv_current  ON {schema}.node_versions (concept_id) WHERE upper_inf(validity);
CREATE INDEX IF NOT EXISTS nv_validity ON {schema}.node_versions USING gist (validity);
CREATE INDEX IF NOT EXISTS nv_fts      ON {schema}.node_versions USING gin (fts);

CREATE TABLE IF NOT EXISTS {schema}.edges (
    edge_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    src          text NOT NULL,
    dst          text NOT NULL,
    rel          text NOT NULL,
    validity     tstzrange NOT NULL DEFAULT tstzrange(now(), null),
    tx_from      timestamptz NOT NULL DEFAULT now(),
    provenance   text NOT NULL DEFAULT 'extracted',
    derived      boolean NOT NULL DEFAULT false,
    confidence   real,
    assertion    jsonb,
    evidence_ref jsonb,
    source_id    text,
    CHECK ((provenance = 'inferred') = (confidence IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS e_src      ON {schema}.edges (src, rel) WHERE upper_inf(validity);
CREATE INDEX IF NOT EXISTS e_dst      ON {schema}.edges (dst, rel) WHERE upper_inf(validity);
CREATE INDEX IF NOT EXISTS e_validity ON {schema}.edges USING gist (validity);
-- At most one CURRENT row per logical edge (code-review finding): unlike
-- node_versions, edges has no EXCLUDE constraint (matches the spec's
-- normative DDL exactly), so without this the close-and-insert
-- read-then-write pattern in _upsert_edge/_upsert_wiki_edge has a race
-- window between two concurrent writers — both could observe "no current
-- row" and both INSERT, leaving two simultaneously-open rows for the
-- same (src, dst, rel). This partial unique index turns that into an
-- explicit UniqueViolationError instead of a silent duplicate, the same
-- "engine enforces it" philosophy as node_versions' EXCLUDE constraint.
CREATE UNIQUE INDEX IF NOT EXISTS edges_current_unique_idx
    ON {schema}.edges (src, dst, rel) WHERE upper_inf(validity);

CREATE TABLE IF NOT EXISTS {schema}.embeddings (
    concept_id   text NOT NULL,
    version_id   bigint NOT NULL REFERENCES {schema}.node_versions ON DELETE CASCADE,
    model        text NOT NULL DEFAULT '',
    embedding    vector({resolve_pg_settings().embedding_dim}) NOT NULL,
    PRIMARY KEY (version_id, model)
);

CREATE TABLE IF NOT EXISTS {schema}.symbols (
    concept_id   text PRIMARY KEY,
    rel_path     text NOT NULL,
    language     text NOT NULL,
    kind         text NOT NULL,
    name         text NOT NULL,
    qualname     text NOT NULL,
    parent       text,
    signature    text NOT NULL DEFAULT '',
    doc          text NOT NULL DEFAULT '',
    exported     boolean NOT NULL DEFAULT false,
    is_async     boolean NOT NULL DEFAULT false,
    depth        integer NOT NULL DEFAULT 1,
    start_line   integer,
    end_line     integer,
    start_byte   integer,
    end_byte     integer,
    node_kind    text,
    content_hash text,
    source_id    text
);
CREATE INDEX IF NOT EXISTS idx_symbols_name   ON {schema}.symbols (name);
CREATE INDEX IF NOT EXISTS idx_symbols_path   ON {schema}.symbols (rel_path);
CREATE INDEX IF NOT EXISTS idx_symbols_source ON {schema}.symbols (source_id);

CREATE TABLE IF NOT EXISTS {schema}.files (
    source_uri text PRIMARY KEY,
    mtime      double precision NOT NULL,
    sha1       text NOT NULL,
    indexed_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS {schema}.commits (
    commit_id    text PRIMARY KEY,
    seq          bigint GENERATED ALWAYS AS IDENTITY,
    op           text NOT NULL,
    agent_id     text,
    run_id       text,
    asserted_by  text NOT NULL,
    reason       text,
    committed_at timestamptz NOT NULL DEFAULT now(),
    payload      jsonb NOT NULL,
    reverted_at  timestamptz
);

CREATE TABLE IF NOT EXISTS {schema}.commit_items (
    commit_id  text NOT NULL REFERENCES {schema}.commits,
    item_type  text NOT NULL,
    item_key   text NOT NULL,
    collection text,
    prior      jsonb,
    PRIMARY KEY (commit_id, item_type, item_key)
);
"""


#: Columns added after v1 shipped. ``CREATE TABLE IF NOT EXISTS`` silently
#: skips existing tables/columns, so ``ensure_schema`` ALTERs these in when
#: missing (idempotent, no data rewrite) — same shape as
#: ``wiki/store.py:166`` / ``persist_sqlite.py:109``. Module 8 (TASK-2772)
#: adds the symbol FTS column here — ``simple`` regconfig only, never
#: language-stemmed (D7: code/symbols never get stemming). Schema version 2
#: (FEAT-1022) adds ``edges.domain_tags`` (queryable edge attributes) and
#: ``commit_items.undo`` (exact revert).
_MIGRATION_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "symbols": [("search_tsv", "tsvector")],
    "edges": [("domain_tags", "jsonb")],
    "commit_items": [("undo", "jsonb")],
}


async def _ensure_extensions(conn: asyncpg.Connection) -> None:
    """Create the Postgres extensions this schema requires, serialised database-wide.

    ``CREATE EXTENSION IF NOT EXISTS`` is not atomic: two sessions that both find an extension missing both
    insert it, and the second fails with a unique violation on ``pg_extension_name_index``. This function holds
    the session-level advisory lock ``pg_advisory_lock(hashtext(_EXTENSIONS_LOCK_KEY))`` around every
    ``CREATE EXTENSION`` and releases it in a ``finally`` block before returning, so it never nests inside the
    per-schema lock of ``ensure_schema()``. A session that does not take this lock (another parrot store creating
    ``vector``) can still race, so a ``UniqueViolationError`` is retried once, when ``IF NOT EXISTS`` sees the
    committed extension. ``asyncpg`` is imported here, not at module level, so importing this module stays free
    of it.

    Args:
        conn: An open asyncpg connection with sufficient privilege, outside any transaction.

    Raises:
        RuntimeError: When an extension cannot be created (missing privilege, extension not available on the
            server, or a second unique violation), with the existing actionable message and the asyncpg error as
            ``__cause__``. Errors of the lock and unlock statements propagate unchanged.
    """
    import asyncpg

    await conn.execute("SELECT pg_advisory_lock(hashtext($1))", _EXTENSIONS_LOCK_KEY)
    try:
        for ext in _REQUIRED_EXTENSIONS:
            statement = f"CREATE EXTENSION IF NOT EXISTS {ext}"
            try:
                try:
                    await conn.execute(statement)
                except asyncpg.exceptions.UniqueViolationError:
                    # A session that does not take this lock committed the same extension meanwhile; on the second
                    # run IF NOT EXISTS sees it. A second unique violation falls through to the handler below.
                    await conn.execute(statement)
            except asyncpg.PostgresError as exc:
                raise RuntimeError(
                    f"GraphIndex Postgres backend requires the '{ext}' extension, "
                    f"but it could not be created ({exc}). Install/enable "
                    f"'{ext}' on the target Postgres server (superuser or "
                    f"CREATE privilege on extensions may be required)."
                ) from exc
    finally:
        await conn.execute("SELECT pg_advisory_unlock(hashtext($1))", _EXTENSIONS_LOCK_KEY)


async def _migrate(conn: asyncpg.Connection, schema: str) -> None:
    """Apply any missing columns from ``_MIGRATION_COLUMNS`` idempotently.

    Args:
        conn: An open asyncpg connection.
        schema: The target schema name.
    """
    for table, columns in _MIGRATION_COLUMNS.items():
        existing = {
            row["column_name"]
            for row in await conn.fetch(
                "SELECT column_name FROM information_schema.columns " "WHERE table_schema = $1 AND table_name = $2",
                schema,
                table,
            )
        }
        for column, ddl_type in columns:
            if column in existing:
                continue
            await conn.execute(f"ALTER TABLE {schema}.{table} ADD COLUMN IF NOT EXISTS {column} {ddl_type}")


async def ensure_schema(pool: asyncpg.Pool, schema: str = DEFAULT_PG_SCHEMA) -> None:
    """Idempotently create/migrate the ``graphindex.*`` schema.

    Safe to call on every store initialization: a second call against an
    already-migrated schema is a no-op beyond the version-stamp upsert. A
    session-level advisory lock, taken before the transaction opens,
    serialises concurrent first uses of the same schema, and the
    post-migration block creates the GIN index on
    ``node_versions.domain_tags``.

    Args:
        pool: An asyncpg connection pool (see ``create_pg_pool``).
        schema: The target schema name.

    Raises:
        ValueError: When ``schema`` is not a safe SQL identifier.
    """
    validate_schema_name(schema)
    async with pool.acquire() as conn:
        await _ensure_extensions(conn)
        # Two first uses of the same schema race in the catalog ("CREATE ... IF NOT EXISTS" is not atomic), so an
        # advisory lock serialises them. It is a session-level lock taken BEFORE the transaction opens: a session
        # that waits for the lock inside an already open transaction keeps a stale catalog view (the search_path
        # lookups of _ensure_extensions cached the schema as missing), and its CREATE SCHEMA IF NOT EXISTS then
        # fails on pg_namespace once the holder commits. A transaction opened after the lock is granted reads the
        # committed catalog. The pool's reset on release also drops the lock if the unlock below cannot run.
        await conn.execute("SELECT pg_advisory_lock(hashtext($1))", schema)
        try:
            async with conn.transaction():
                await conn.execute(_ddl(schema))
                await _migrate(conn, schema)
                # Post-migration indexes on migrated columns (search_tsv must
                # already exist — guaranteed by _migrate() above).
                await conn.execute(f"""
                    CREATE INDEX IF NOT EXISTS symbols_search_tsv_idx ON {schema}.symbols USING gin (search_tsv);
                    CREATE INDEX IF NOT EXISTS symbols_qualname_trgm_idx
                        ON {schema}.symbols USING gin (qualname gin_trgm_ops);
                    CREATE INDEX IF NOT EXISTS symbols_name_trgm_idx
                        ON {schema}.symbols USING gin (name gin_trgm_ops);
                    CREATE INDEX IF NOT EXISTS nv_domain_tags
                        ON {schema}.node_versions USING gin (domain_tags jsonb_path_ops);
                    """)
                await conn.execute(
                    f"""
                    INSERT INTO {schema}.meta (key, value) VALUES ('schema_version', $1)
                    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                    """,
                    PG_SCHEMA_VERSION,
                )
        finally:
            await conn.execute("SELECT pg_advisory_unlock(hashtext($1))", schema)
    logger.info("graphindex Postgres schema '%s' ensured at version %s", schema, PG_SCHEMA_VERSION)


async def ensure_ann_index(
    pool: asyncpg.Pool,
    *,
    schema: str = DEFAULT_PG_SCHEMA,
    kind: Optional[str] = None,
) -> None:
    """Idempotently create the ANN index on ``graphindex.embeddings.embedding``.

    Config-driven, not called by :func:`ensure_schema` automatically —
    building an ANN index is a deliberate operational step (ivfflat in
    particular benefits from running after data is loaded). ``kind``
    defaults to ``"ivfflat"`` per TASK-2770's OQ3 spike measurements
    (``artifacts/logs/feat-520-oq3-spike.md``); ``"hnsw"`` remains
    available and config-selectable.

    Args:
        pool: An asyncpg connection pool.
        schema: The target schema name.
        kind: ``"hnsw"`` or ``"ivfflat"``.

    Raises:
        ValueError: For an unknown ``kind`` or an unsafe ``schema`` name.
    """
    validate_schema_name(schema)
    kind = kind if kind is not None else resolve_pg_settings().ann_index_kind
    index_name = f"embeddings_{kind}_idx"
    if kind == "hnsw":
        ddl = (
            f"CREATE INDEX IF NOT EXISTS {index_name} ON {schema}.embeddings "
            "USING hnsw (embedding vector_cosine_ops)"
        )
    elif kind == "ivfflat":
        ddl = (
            f"CREATE INDEX IF NOT EXISTS {index_name} ON {schema}.embeddings "
            "USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100)"
        )
    else:
        raise ValueError(f"Unknown ANN index kind {kind!r} — expected 'hnsw' or 'ivfflat'")

    async with pool.acquire() as conn:
        await conn.execute(ddl)
    logger.info("graphindex Postgres ANN index '%s' (%s) ensured on schema '%s'", index_name, kind, schema)


async def create_pg_pool(
    dsn: Optional[str] = None,
    *,
    schema: str = DEFAULT_PG_SCHEMA,
    min_size: int = 1,
    max_size: int = 10,
    **kwargs: Any,
) -> asyncpg.Pool:
    """Create an asyncpg pool configured for the GraphIndex Postgres backend.

    Registers the pgvector codec and sets ``search_path`` on every new
    connection so callers can reference unqualified table names.

    Args:
        dsn: asyncpg-compatible DSN. Defaults to ``GRAPHINDEX_PG_DSN``
            (resolved at call time from env/navconfig).
        schema: Schema to set as the connection's search_path.
        min_size: Minimum pool size.
        max_size: Maximum pool size.
        **kwargs: Extra kwargs forwarded to ``asyncpg.create_pool``.

    Returns:
        A ready-to-use ``asyncpg.Pool``.

    Raises:
        ValueError: When no DSN is resolved (no override and
            ``GRAPHINDEX_PG_DSN`` is set), or ``schema`` is not a safe SQL
            identifier.
    """
    validate_schema_name(schema)
    resolved_dsn = resolve_pg_settings(dsn=dsn).dsn
    if not resolved_dsn:
        raise ValueError(
            "No Postgres DSN resolved for the GraphIndex backend. Set "
            "GRAPHINDEX_PG_DSN (environment or navconfig), or pass dsn= explicitly."
        )

    import asyncpg
    from pgvector.asyncpg import register_vector

    # Bootstrap extensions BEFORE the pool exists (code-review finding):
    # with the default min_size=1, asyncpg.create_pool() eagerly opens a
    # connection — running the `init` callback below (register_vector)
    # — as part of THIS call, before any caller gets a chance to run
    # ensure_schema()'s CREATE EXTENSION. Against a genuinely fresh
    # server with no extensions installed yet, that eager connection's
    # register_vector() would fail with pgvector's raw "type not found"
    # error instead of _ensure_extensions()'s clear, actionable one.
    bootstrap_conn = await asyncpg.connect(dsn=resolved_dsn)
    try:
        await _ensure_extensions(bootstrap_conn)
    finally:
        await bootstrap_conn.close()

    async def _init(conn: asyncpg.Connection) -> None:
        await register_vector(conn)
        await conn.execute(f"SET search_path TO {schema}, public")

    return await asyncpg.create_pool(
        dsn=resolved_dsn,
        min_size=min_size,
        max_size=max_size,
        init=_init,
        **kwargs,
    )
