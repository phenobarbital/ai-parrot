"""Ownership helpers for rows in ``navigator.service_scheduler``."""

from __future__ import annotations

import uuid
from typing import Any

from navconfig import config as nav_config

from .sanitize import clean_str

_COLUMN_EXISTS_SQL = """
SELECT column_name
FROM information_schema.columns
WHERE table_schema = $1 AND table_name = $2 AND column_name = $3
"""
_READ_OWNER_SQL = "SELECT owner FROM navigator.service_scheduler WHERE schedule_id = $1"
_STAMP_OWNER_SQL = (
    "UPDATE navigator.service_scheduler SET owner = $1 WHERE schedule_id = $2 RETURNING schedule_id"
)


def scheduler_owner() -> str | None:
    """Return the configured scheduler owner, or ``None`` when it is blank or a null token."""
    return clean_str(nav_config.get("SCHEDULER_OWNER"))


def is_owned(row_owner: str | None, owner: str | None) -> bool:
    """Return whether an unowned row or a row owned by this server may run."""
    normalized_row_owner = str(row_owner).strip() if row_owner is not None else ""
    normalized_owner = str(owner).strip() if owner is not None else ""
    return not normalized_row_owner or normalized_row_owner == normalized_owner


async def _fetch_one(conn: Any, action: str, sentence: str, *args: Any) -> Any:
    """Return one row or ``None``, raising ``RuntimeError`` on any database error.

    asyncdb's ``pg.query()``/``execute()`` return from a ``finally`` block, which
    discards cancellations and timeouts; ``fetch_one()`` lets them propagate.
    """
    try:
        return await conn.fetch_one(sentence, *args)
    except Exception as exc:
        raise RuntimeError(f"Failed to {action}: {exc}") from exc


async def owner_column_exists(conn: Any) -> bool:
    """Return whether the scheduler table has its optional ``owner`` column."""
    args = ("navigator", "service_scheduler", "owner")
    return await _fetch_one(conn, "inspect scheduler owner column", _COLUMN_EXISTS_SQL, *args) is not None


async def read_owner(conn: Any, schedule_id: uuid.UUID) -> str | None:
    """Read one schedule's owner, returning ``None`` before the column exists."""
    if not await owner_column_exists(conn):
        return None
    row = await _fetch_one(conn, "read scheduler owner", _READ_OWNER_SQL, schedule_id)
    return None if row is None else row.get("owner")


async def stamp_owner(conn: Any, schedule_id: uuid.UUID, owner: str | None) -> bool:
    """Stamp one schedule with its owner when configured and supported.

    Raises:
        RuntimeError: If column inspection or the update fails, or no row was updated.
    """
    normalized_owner = str(owner).strip() if owner is not None else ""
    if not normalized_owner or not await owner_column_exists(conn):
        return False
    row = await _fetch_one(conn, "stamp scheduler owner", _STAMP_OWNER_SQL, normalized_owner, schedule_id)
    if row is None:
        raise RuntimeError(f"Failed to stamp scheduler owner: no row {schedule_id}")
    return True
