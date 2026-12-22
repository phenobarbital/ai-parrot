"""Ownership helpers for rows in ``navigator.service_scheduler``."""

from __future__ import annotations

import uuid
from typing import Any

from navconfig import config as nav_config

_COLUMN_EXISTS_SQL = """
SELECT column_name
FROM information_schema.columns
WHERE table_schema = $1 AND table_name = $2 AND column_name = $3
"""
_READ_OWNER_SQL = "SELECT owner FROM navigator.service_scheduler WHERE schedule_id = $1"
_STAMP_OWNER_SQL = "UPDATE navigator.service_scheduler SET owner = $1 WHERE schedule_id = $2"
_NO_DATA = "Data was not found"


def scheduler_owner() -> str | None:
    """Return the configured scheduler owner, or ``None`` when it is blank."""
    value = nav_config.get("SCHEDULER_OWNER")
    if value is None:
        return None
    owner = str(value).strip()
    return owner or None


def is_owned(row_owner: str | None, owner: str | None) -> bool:
    """Return whether an unowned row or a row owned by this server may run."""
    normalized_row_owner = str(row_owner).strip() if row_owner is not None else ""
    normalized_owner = str(owner).strip() if owner is not None else ""
    return not normalized_row_owner or normalized_row_owner == normalized_owner


async def owner_column_exists(conn: Any) -> bool:
    """Return whether the scheduler table has its optional ``owner`` column."""
    rows, error = await conn.query(_COLUMN_EXISTS_SQL, "navigator", "service_scheduler", "owner")
    if error and error != _NO_DATA:
        raise RuntimeError(f"Failed to inspect scheduler owner column: {error}")
    return bool(rows)


async def read_owner(conn: Any, schedule_id: uuid.UUID) -> str | None:
    """Read one schedule's owner, returning ``None`` before the column exists."""
    if not await owner_column_exists(conn):
        return None
    rows, error = await conn.query(_READ_OWNER_SQL, schedule_id)
    if error == _NO_DATA:
        return None
    if error:
        raise RuntimeError(f"Failed to read scheduler owner: {error}")
    if not rows:
        return None
    return rows[0].get("owner")


async def stamp_owner(conn: Any, schedule_id: uuid.UUID, owner: str | None) -> bool:
    """Stamp one schedule with its owner when configured and supported.

    Raises:
        RuntimeError: If column inspection or the update fails.
    """
    normalized_owner = str(owner).strip() if owner is not None else ""
    if not normalized_owner or not await owner_column_exists(conn):
        return False
    _, error = await conn.execute(_STAMP_OWNER_SQL, normalized_owner, schedule_id)
    if error:
        raise RuntimeError(f"Failed to stamp scheduler owner: {error}")
    return True
