"""Bounded Postgres employee hierarchy queries (FEAT-999)."""

from collections.abc import Mapping
import logging
import re
from typing import Any, ClassVar

from asyncdb import AsyncDB
from pydantic import BaseModel, ConfigDict

from parrot.conf import EMPLOYEES_TABLE, default_dsn

_TABLE_IDENTIFIER_RE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?\Z")


class EmployeeRecord(BaseModel):
    """An active EMPLOYEES_TABLE row with its distance from the subject.

    Attributes:
        employee_id: Employee identifier mapped from ``associate_id``.
        associate_oid: Optional associate object identifier.
        display_name: Employee display name, if known.
        email: Corporate email mapped from ``corporate_email``.
        job_code: Employee job code, if known.
        position_id: Employee position identifier, if known.
        department: Employee department name or code, if known.
        program: Employee program/region mapped from ``region``.
        reports_to: Direct manager identifier mapped from ``reports_to_associate_id``.
        level: Traversal distance from the queried employee (``0`` for direct lookups
            and colleagues, ``1+`` for reporting chains).
    """

    model_config = ConfigDict(frozen=True)

    employee_id: str
    associate_oid: str | None = None
    display_name: str | None = None
    email: str | None = None
    job_code: str | None = None
    position_id: str | None = None
    department: str | None = None
    program: str | None = None
    reports_to: str | None = None
    level: int = 0


class EmployeeHierarchyService:
    """Employee hierarchy read straight from Postgres ``EMPLOYEES_TABLE`` (FEAT-999).

    Only rows with ``status = 'Active'`` are queried; key ``associate_id``, parent
    ``reports_to_associate_id``. Values are always bound parameters; the table name
    is validated as ``[schema.]table`` on construction.
    """

    MAX_DEPTH: ClassVar[int] = 50

    def __init__(self, dsn: str | None = None, table: str | None = None) -> None:
        """Configure lazy Postgres access and validate the table identifier.

        Args:
            dsn: Optional Postgres DSN. Defaults to ``parrot.conf.default_dsn``.
            table: Optional ``[schema.]table`` identifier. Defaults to
                ``parrot.conf.EMPLOYEES_TABLE``.

        Raises:
            ValueError: If the resolved ``table`` is not a valid ``[schema.]table``
                identifier.
        """
        self.logger = logging.getLogger(__name__)
        self._dsn = default_dsn if dsn is None else dsn
        self._table = EMPLOYEES_TABLE if table is None else table
        self._db: AsyncDB | None = None
        if not isinstance(self._table, str) or not _TABLE_IDENTIFIER_RE.fullmatch(self._table):
            raise ValueError(f"Invalid table identifier {self._table!r}: expected [schema.]table")

    def _get_db(self) -> AsyncDB:
        """Lazily construct the ``AsyncDB`` Postgres client."""
        if self._db is None:
            self._db = AsyncDB("pg", dsn=self._dsn)
        return self._db

    def _normalize_depth(self, value: int | None, *, name: str) -> int:
        """Normalize an optional traversal depth to ``1..MAX_DEPTH``.

        Args:
            value: Requested traversal depth, or ``None`` for ``MAX_DEPTH``.
            name: Parameter name used in validation error messages.

        Returns:
            An integer bounded to ``[1, MAX_DEPTH]``.

        Raises:
            ValueError: If ``value`` is not a positive integer.
        """
        if value is None:
            return self.MAX_DEPTH
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be an integer >= 1 (got {value!r})")
        return min(value, self.MAX_DEPTH)

    @staticmethod
    def _is_blank(value: str | None) -> bool:
        """Return whether an identifier argument is empty or whitespace-only."""
        return not isinstance(value, str) or not value.strip()

    @staticmethod
    def _row_to_record(row: Mapping[str, Any], *, default_level: int = 0) -> EmployeeRecord:
        """Convert a database row into a frozen ``EmployeeRecord``.

        Accepts both the aliased projection columns (``employee_id``, ``email``,
        ``program``, ``reports_to``) and the raw ``EMPLOYEES_TABLE`` column names
        (``associate_id``, ``corporate_email``, ``region``,
        ``reports_to_associate_id``).

        Args:
            row: Mapping returned by ``asyncdb``.
            default_level: Default level when the row omits ``level``.

        Returns:
            Populated ``EmployeeRecord`` instance.
        """
        data = dict(row)
        employee_id = data["employee_id"] if "employee_id" in data else data["associate_id"]
        email = data["email"] if "email" in data else data.get("corporate_email")
        program = data["program"] if "program" in data else data.get("region")
        reports_to = data["reports_to"] if "reports_to" in data else data.get("reports_to_associate_id")
        raw_level = data.get("level")
        level = default_level if raw_level is None else int(raw_level)
        return EmployeeRecord(
            employee_id=employee_id,
            associate_oid=data.get("associate_oid"),
            display_name=data.get("display_name"),
            email=email,
            job_code=data.get("job_code"),
            position_id=data.get("position_id"),
            department=data.get("department"),
            program=program,
            reports_to=reports_to,
            level=level,
        )

    async def _fetch_one(self, query: str, *params: Any) -> Mapping[str, Any] | None:
        """Execute a single-row query against the lazy Postgres connection."""
        db = self._get_db()
        async with await db.connection() as conn:  # pylint: disable=E1101
            return await conn.fetch_one(query, *params)

    async def _fetch_all(self, query: str, *params: Any) -> list[Mapping[str, Any]]:
        """Execute a multi-row query against the lazy Postgres connection."""
        db = self._get_db()
        async with await db.connection() as conn:  # pylint: disable=E1101
            rows = await conn.fetch_all(query, *params)
        return list(rows or [])

    async def _ancestry_level(self, employee_id: str, manager_id: str) -> int | None:
        """Return the upward distance from ``employee_id`` to ``manager_id``, or ``None``.

        Args:
            employee_id: Subordinate employee identifier.
            manager_id: Candidate ancestor identifier.

        Returns:
            Positive level (``1`` for direct manager, ``2+`` for higher) when
            ``manager_id`` appears in ``employee_id``'s bounded active chain;
            otherwise ``None``.
        """
        if self._is_blank(employee_id) or self._is_blank(manager_id) or employee_id == manager_id:
            return None

        query = f"""
        WITH RECURSIVE chain AS (
            SELECT
                m.associate_id,
                m.reports_to_associate_id,
                1 AS level,
                ARRAY[e.associate_id::text, m.associate_id::text] AS visited
            FROM {self._table} e
            JOIN {self._table} m
              ON m.associate_id = e.reports_to_associate_id
             AND m.status = 'Active'
            WHERE e.status = 'Active'
              AND e.associate_id = $1
              AND e.reports_to_associate_id IS NOT NULL
              AND e.reports_to_associate_id <> ''
              AND m.associate_id <> e.associate_id
            UNION ALL
            SELECT
                m.associate_id,
                m.reports_to_associate_id,
                c.level + 1 AS level,
                c.visited || m.associate_id::text
            FROM chain c
            JOIN {self._table} m
              ON m.associate_id = c.reports_to_associate_id
             AND m.status = 'Active'
            WHERE c.level < $3
              AND c.reports_to_associate_id IS NOT NULL
              AND c.reports_to_associate_id <> ''
              AND NOT (m.associate_id::text = ANY(c.visited))
        )
        SELECT level
        FROM chain
        WHERE associate_id = $2
        ORDER BY level ASC
        LIMIT 1
        """
        row = await self._fetch_one(query, employee_id, manager_id, self.MAX_DEPTH)
        if not row:
            return None
        data = dict(row)
        raw_level = data.get("level")
        return None if raw_level is None else int(raw_level)

    async def get_employee(self, employee_id: str) -> EmployeeRecord | None:
        """Return the active employee or ``None``; database errors propagate.

        Args:
            employee_id: The employee's ``associate_id``.

        Returns:
            The active ``EmployeeRecord``, or ``None`` if not found or blank.
        """
        if self._is_blank(employee_id):
            return None

        query = f"""
        SELECT
            associate_id AS employee_id,
            associate_oid,
            display_name,
            corporate_email AS email,
            job_code,
            position_id,
            department,
            region AS program,
            reports_to_associate_id AS reports_to
        FROM {self._table}
        WHERE status = 'Active'
          AND associate_id = $1
        """
        row = await self._fetch_one(query, employee_id)
        if not row:
            return None
        return self._row_to_record(row, default_level=0)

    async def get_superiors(self, employee_id: str, levels: int | None = None) -> list[EmployeeRecord]:
        """Return managers nearest first (``level`` 1, 2, ...), bounded by ``MAX_DEPTH``.

        Args:
            employee_id: The employee's ``associate_id``.
            levels: Maximum number of upward hops. ``None`` uses ``MAX_DEPTH``;
                values above ``MAX_DEPTH`` are clamped.

        Returns:
            List of active superiors ordered by ascending ``level``.

        Raises:
            ValueError: If ``levels`` is less than ``1`` (or not an integer).
        """
        max_levels = self._normalize_depth(levels, name="levels")
        if self._is_blank(employee_id):
            return []

        query = f"""
        WITH RECURSIVE chain AS (
            SELECT
                m.associate_id,
                m.associate_oid,
                m.display_name,
                m.corporate_email,
                m.job_code,
                m.position_id,
                m.department,
                m.region,
                m.reports_to_associate_id,
                1 AS level,
                ARRAY[e.associate_id::text, m.associate_id::text] AS visited
            FROM {self._table} e
            JOIN {self._table} m
              ON m.associate_id = e.reports_to_associate_id
             AND m.status = 'Active'
            WHERE e.status = 'Active'
              AND e.associate_id = $1
              AND e.reports_to_associate_id IS NOT NULL
              AND e.reports_to_associate_id <> ''
              AND m.associate_id <> e.associate_id
            UNION ALL
            SELECT
                m.associate_id,
                m.associate_oid,
                m.display_name,
                m.corporate_email,
                m.job_code,
                m.position_id,
                m.department,
                m.region,
                m.reports_to_associate_id,
                c.level + 1 AS level,
                c.visited || m.associate_id::text
            FROM chain c
            JOIN {self._table} m
              ON m.associate_id = c.reports_to_associate_id
             AND m.status = 'Active'
            WHERE c.level < $2
              AND c.reports_to_associate_id IS NOT NULL
              AND c.reports_to_associate_id <> ''
              AND NOT (m.associate_id::text = ANY(c.visited))
        )
        SELECT
            associate_id AS employee_id,
            associate_oid,
            display_name,
            corporate_email AS email,
            job_code,
            position_id,
            department,
            region AS program,
            reports_to_associate_id AS reports_to,
            level
        FROM chain
        ORDER BY level ASC
        """
        rows = await self._fetch_all(query, employee_id, max_levels)
        return [self._row_to_record(row, default_level=1) for row in rows]

    async def get_direct_reports(self, employee_id: str) -> list[EmployeeRecord]:
        """Return active direct reports, or an empty list.

        Args:
            employee_id: The manager's ``associate_id``.

        Returns:
            List of active direct reports (each with ``level=1``).
        """
        if self._is_blank(employee_id):
            return []

        query = f"""
        SELECT
            associate_id AS employee_id,
            associate_oid,
            display_name,
            corporate_email AS email,
            job_code,
            position_id,
            department,
            region AS program,
            reports_to_associate_id AS reports_to,
            1 AS level
        FROM {self._table}
        WHERE status = 'Active'
          AND reports_to_associate_id = $1
          AND associate_id <> $1
        ORDER BY display_name ASC NULLS LAST, associate_id ASC
        """
        rows = await self._fetch_all(query, employee_id)
        return [self._row_to_record(row, default_level=1) for row in rows]

    async def get_subordinates(self, employee_id: str, depth: int | None = None) -> list[EmployeeRecord]:
        """Return the active subtree up to ``depth`` levels (``None`` uses ``MAX_DEPTH``).

        Args:
            employee_id: Root manager's ``associate_id``.
            depth: Maximum number of downward hops. ``None`` uses ``MAX_DEPTH``;
                values above ``MAX_DEPTH`` are clamped.

        Returns:
            List of active subordinates ordered by ascending ``level``.

        Raises:
            ValueError: If ``depth`` is less than ``1`` (or not an integer).
        """
        max_depth = self._normalize_depth(depth, name="depth")
        if self._is_blank(employee_id):
            return []

        query = f"""
        WITH RECURSIVE tree AS (
            SELECT
                e.associate_id,
                e.associate_oid,
                e.display_name,
                e.corporate_email,
                e.job_code,
                e.position_id,
                e.department,
                e.region,
                e.reports_to_associate_id,
                1 AS level,
                ARRAY[e.reports_to_associate_id::text, e.associate_id::text] AS visited
            FROM {self._table} e
            WHERE e.status = 'Active'
              AND e.reports_to_associate_id = $1
              AND e.associate_id <> $1
            UNION ALL
            SELECT
                e.associate_id,
                e.associate_oid,
                e.display_name,
                e.corporate_email,
                e.job_code,
                e.position_id,
                e.department,
                e.region,
                e.reports_to_associate_id,
                t.level + 1 AS level,
                t.visited || e.associate_id::text
            FROM tree t
            JOIN {self._table} e
              ON e.reports_to_associate_id = t.associate_id
             AND e.status = 'Active'
            WHERE t.level < $2
              AND NOT (e.associate_id::text = ANY(t.visited))
        )
        SELECT
            associate_id AS employee_id,
            associate_oid,
            display_name,
            corporate_email AS email,
            job_code,
            position_id,
            department,
            region AS program,
            reports_to_associate_id AS reports_to,
            level
        FROM tree
        ORDER BY level ASC, display_name ASC NULLS LAST, associate_id ASC
        """
        rows = await self._fetch_all(query, employee_id, max_depth)
        return [self._row_to_record(row, default_level=1) for row in rows]

    async def get_colleagues(self, employee_id: str) -> list[EmployeeRecord]:
        """Return active peers sharing the employee's manager, excluding self.

        Employees with no manager (or a self-referential manager) have no peers.

        Args:
            employee_id: The employee's ``associate_id``.

        Returns:
            List of active colleagues sharing the same non-null manager.
        """
        if self._is_blank(employee_id):
            return []

        query = f"""
        SELECT
            peer.associate_id AS employee_id,
            peer.associate_oid,
            peer.display_name,
            peer.corporate_email AS email,
            peer.job_code,
            peer.position_id,
            peer.department,
            peer.region AS program,
            peer.reports_to_associate_id AS reports_to
        FROM {self._table} self_emp
        JOIN {self._table} peer
          ON peer.reports_to_associate_id = self_emp.reports_to_associate_id
         AND peer.status = 'Active'
         AND peer.associate_id <> self_emp.associate_id
        WHERE self_emp.status = 'Active'
          AND self_emp.associate_id = $1
          AND self_emp.reports_to_associate_id IS NOT NULL
          AND self_emp.reports_to_associate_id <> ''
          AND self_emp.reports_to_associate_id <> self_emp.associate_id
        ORDER BY peer.display_name ASC NULLS LAST, peer.associate_id ASC
        """
        rows = await self._fetch_all(query, employee_id)
        return [self._row_to_record(row, default_level=0) for row in rows]

    async def is_manager(self, employee_id: str) -> bool:
        """Return whether the employee has at least one active direct report.

        Args:
            employee_id: The employee's ``associate_id``.

        Returns:
            ``True`` if at least one other active employee reports to ``employee_id``.
        """
        if self._is_blank(employee_id):
            return False

        query = f"""
        SELECT 1
        FROM {self._table}
        WHERE status = 'Active'
          AND reports_to_associate_id = $1
          AND associate_id <> $1
        LIMIT 1
        """
        row = await self._fetch_one(query, employee_id)
        return row is not None

    async def reports_to(self, employee_id: str, manager_id: str) -> bool:
        """Return whether ``manager_id`` appears in ``employee_id``'s bounded chain.

        Args:
            employee_id: Subordinate employee's ``associate_id``.
            manager_id: Candidate superior's ``associate_id``.

        Returns:
            ``True`` when ``manager_id`` is an active ancestor within ``MAX_DEPTH``.
        """
        return await self._ancestry_level(employee_id, manager_id) is not None

    async def same_department(self, employee_id: str, other_id: str) -> bool:
        """Return whether two active employees share the same known department.

        Args:
            employee_id: First employee's ``associate_id``.
            other_id: Second employee's ``associate_id``.

        Returns:
            ``True`` when both employees are active and have identical non-blank
            departments; ``False`` if either is missing or has no department.
        """
        if self._is_blank(employee_id) or self._is_blank(other_id):
            return False

        emp = await self.get_employee(employee_id)
        if emp is None or not emp.department or not emp.department.strip():
            return False
        if employee_id == other_id:
            return True

        other = await self.get_employee(other_id)
        if other is None or not other.department or not other.department.strip():
            return False
        return emp.department == other.department

    async def get_relationship(self, employee_id: str, other_id: str) -> dict[str, Any]:
        """Classify the relationship between two employees.

        Precedence: ``same_person`` -> ``manages`` -> ``reports_to`` ->
        ``colleagues`` -> ``same_department`` -> ``none``.

        Args:
            employee_id: Subject employee's ``associate_id``.
            other_id: Other employee's ``associate_id``.

        Returns:
            ``{"relationship": <kind>, "level": int | None}`` where ``level`` is set
            only for ``manages`` and ``reports_to``.
        """
        if self._is_blank(employee_id) or self._is_blank(other_id):
            return {"relationship": "none", "level": None}

        if employee_id == other_id:
            return {"relationship": "same_person", "level": None}

        manages_level = await self._ancestry_level(other_id, employee_id)
        if manages_level is not None:
            return {"relationship": "manages", "level": manages_level}

        reports_level = await self._ancestry_level(employee_id, other_id)
        if reports_level is not None:
            return {"relationship": "reports_to", "level": reports_level}

        emp = await self.get_employee(employee_id)
        other = await self.get_employee(other_id)
        if emp is None or other is None:
            return {"relationship": "none", "level": None}

        if (
            emp.reports_to
            and emp.reports_to.strip()
            and emp.reports_to != emp.employee_id
            and other.reports_to != other.employee_id
            and emp.reports_to == other.reports_to
        ):
            return {"relationship": "colleagues", "level": None}

        if (
            emp.department
            and emp.department.strip()
            and other.department
            and emp.department == other.department
        ):
            return {"relationship": "same_department", "level": None}

        return {"relationship": "none", "level": None}
