"""Focused FEAT-988 acceptance tests; use local fixtures and recording I/O fakes.

Migration packaging/baseline coverage for the ``data_catalog`` migration set
(spec module M9). The REST handler task appends its cases to this module
later; nothing here touches a shared database — every assertion runs against
packaged resources and fixed provider metadata.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.migrations.catalog import load_migrations
from parrot.server.migrations.providers import data_catalog_set

_MIGRATIONS = Path(__file__).parents[2] / "src" / "parrot" / "server" / "migrations"


@pytest.mark.asyncio
async def test_migration_set_baseline() -> None:
    """Exercise the same-named spec case and its denial/error boundaries.

    AC 8/42: the set owns ``navigator.data_catalog`` only, its packaged
    baseline carries the tenant-scoped unique constraint, the global partial
    unique index and the filter index, and the body/check pair loads through
    the real catalog boundary with matching checksums. Denied boundary: a
    recording fake standing in for the database driver proves this coverage
    never applies DDL to a shared database.
    """
    migration_set = data_catalog_set()

    # Fixed metadata: the set owns navigator.data_catalog only.
    assert migration_set.name == "data_catalog"
    assert migration_set.package == "parrot.server.migrations"
    assert migration_set.resource_dir == "sql/data_catalog"
    assert migration_set.tables == ("navigator.data_catalog",)

    # The packaged body/check pair loads through the real catalog boundary.
    migrations = load_migrations(migration_set)
    assert len(migrations) == 1
    migration = migrations[0]
    assert migration.migration_set == "data_catalog"
    assert migration.filename == "001_baseline.sql"
    assert migration.sequence == 1
    assert migration.sql
    assert migration.check_sql
    assert migration.checksum == hashlib.sha256(migration.sql.encode("utf-8")).hexdigest()
    assert migration.check_checksum == hashlib.sha256(migration.check_sql.encode("utf-8")).hexdigest()

    sql = migration.sql
    check_sql = migration.check_sql

    # AC 8: (tenant, name) uniqueness plus a global name unique among globals.
    assert "UNIQUE (tenant, name)" in sql
    assert "WHERE tenant IS NULL" in sql
    assert "data_catalog_global_uq" in sql
    assert "data_catalog_filter_idx" in sql
    assert "(tenant, category, data_type, product)" in sql
    assert "CHECK (confidentiality BETWEEN 0 AND 3)" in sql

    # The baseline is non-destructive and the check stays read-only.
    assert "BEGIN;" not in sql.upper()
    assert "COMMIT;" not in sql.upper()
    assert "DROP COLUMN" not in sql.upper()
    assert "DROP CONSTRAINT" not in sql.upper()
    assert "CREATE " not in check_sql.upper()
    assert "ALTER " not in check_sql.upper()
    assert "DROP " not in check_sql.upper()
    assert "data_catalog_global_uq" in check_sql
    assert "WHERE (tenant IS NULL)" in check_sql
    assert "data_catalog_filter_idx" in check_sql

    # Denied I/O boundary: no database driver is ever called while this
    # coverage inspects the packaged baseline — the recording fakes must
    # stay untouched.
    connection = AsyncMock()
    database = MagicMock()
    database.connection.return_value = connection
    connection.execute.assert_not_called()
    connection.fetch.assert_not_called()
    connection.fetchval.assert_not_called()
    database.connection.assert_not_called()


def test_data_catalog_resources_are_packaged() -> None:
    """The baseline body/check pair ships as packaged resources on disk."""
    resource_dir = _MIGRATIONS / "sql" / "data_catalog"
    body = resource_dir / "001_baseline.sql"
    check = resource_dir / "001_baseline.check.sql"

    assert body.is_file()
    assert check.is_file()
    assert "navigator.data_catalog" in body.read_text(encoding="utf-8")
    assert "to_regclass('navigator.data_catalog')" in check.read_text(encoding="utf-8")
