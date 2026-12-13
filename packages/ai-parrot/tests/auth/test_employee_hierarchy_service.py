"""FEAT-999: fake-connection hierarchy query contracts."""

from typing import Any

from pydantic import ValidationError
import pytest

from parrot.auth.hierarchy import EmployeeHierarchyService, EmployeeRecord


class _FakeConnection:
    """Fake asyncdb connection recording queries/params with queued responses."""

    def __init__(
        self,
        *,
        one_rows: list[Any] | None = None,
        all_rows: list[Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._one_rows = list(one_rows or [])
        self._all_rows = list(all_rows or [])
        self._error = error
        self.fetch_one_calls: list[tuple[str, tuple[Any, ...]]] = []
        self.fetch_all_calls: list[tuple[str, tuple[Any, ...]]] = []

    @property
    def all_calls(self) -> list[tuple[str, tuple[Any, ...]]]:
        """Return every recorded ``(query, params)`` call."""
        return [*self.fetch_one_calls, *self.fetch_all_calls]

    async def fetch_one(self, query: str, *params: Any) -> Any:
        self.fetch_one_calls.append((query, params))
        if self._error is not None:
            raise self._error
        return self._one_rows.pop(0) if self._one_rows else None

    async def fetch_all(self, query: str, *params: Any) -> Any:
        self.fetch_all_calls.append((query, params))
        if self._error is not None:
            raise self._error
        return self._all_rows.pop(0) if self._all_rows else None

    async def __aenter__(self) -> "_FakeConnection":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False


class _FakeConnectionCtx:
    """Mimics ``await db.connection()`` returning an async context manager."""

    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    def __await__(self):
        async def _inner() -> _FakeConnection:
            return self._conn

        return _inner().__await__()


class _FakeDB:
    """Fake AsyncDB returning one shared ``_FakeConnection``."""

    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    def connection(self) -> _FakeConnectionCtx:
        return _FakeConnectionCtx(self._conn)


def _make_service(
    *,
    table: str = "troc.troc_employees",
    one_rows: list[Any] | None = None,
    all_rows: list[Any] | None = None,
    error: Exception | None = None,
) -> tuple[EmployeeHierarchyService, _FakeConnection]:
    service = EmployeeHierarchyService(dsn="postgres://unused/test", table=table)
    conn = _FakeConnection(one_rows=one_rows, all_rows=all_rows, error=error)
    service._db = _FakeDB(conn)  # type: ignore[assignment]
    return service, conn


def _emp_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "employee_id": "E100",
        "associate_oid": "OID100",
        "display_name": "Ana Ruiz",
        "email": "ana@example.com",
        "job_code": "ENG-3",
        "position_id": "POS-100",
        "department": "TECH",
        "program": "NORTH",
        "reports_to": "M010",
    }
    row.update(overrides)
    return row


def test_hierarchy_table_identifier_validation() -> None:
    """Verify valid and invalid table identifiers and lazy construction."""
    svc_qualified = EmployeeHierarchyService(table="troc.troc_employees")
    assert svc_qualified._table == "troc.troc_employees"
    assert svc_qualified._db is None

    svc_unqualified = EmployeeHierarchyService(table="employees")
    assert svc_unqualified._table == "employees"
    assert svc_unqualified._db is None

    svc_underscore = EmployeeHierarchyService(table="_hr_schema.emp_2026")
    assert svc_underscore._table == "_hr_schema.emp_2026"
    assert svc_underscore._db is None

    # Default construction uses EMPLOYEES_TABLE without connecting.
    svc_default = EmployeeHierarchyService()
    assert svc_default._db is None

    invalid_tables = [
        "",
        "   ",
        "a.b.c",
        "x; drop table users",
        "troc.troc_employees\n",
        "123table",
        "troc.123table",
        ".employees",
        "troc.",
        "troc.emp-1",
        'troc."employees"',
    ]
    for bad in invalid_tables:
        with pytest.raises(ValueError, match="Invalid table identifier"):
            EmployeeHierarchyService(table=bad)


@pytest.mark.asyncio
async def test_hierarchy_params_bound() -> None:
    """Verify hostile IDs are bound parameters, active filters apply, and errors propagate."""
    hostile_a = "E1'; DROP TABLE troc.troc_employees; --"
    hostile_b = "M2' OR '1'='1"

    service, conn = _make_service(
        one_rows=[None, None, None, None, None, None, None, None],
        all_rows=[[], [], [], []],
    )

    assert await service.get_employee(hostile_a) is None
    assert await service.get_superiors(hostile_a, levels=3) == []
    assert await service.get_direct_reports(hostile_a) == []
    assert await service.get_subordinates(hostile_a, depth=2) == []
    assert await service.get_colleagues(hostile_a) == []
    assert await service.is_manager(hostile_a) is False
    assert await service.reports_to(hostile_a, hostile_b) is False
    assert await service.same_department(hostile_a, hostile_b) is False
    assert await service.get_relationship(hostile_a, hostile_b) == {"relationship": "none", "level": None}

    assert len(conn.all_calls) >= 9
    for query, params in conn.all_calls:
        assert hostile_a not in query
        assert hostile_b not in query
        assert "status = 'Active'" in query
        assert any(p in (hostile_a, hostile_b) for p in params)

    # Recursive queries carry WITH RECURSIVE and visited-path cycle guards.
    recursive_queries = [q for q, _ in conn.all_calls if "WITH RECURSIVE" in q]
    assert len(recursive_queries) >= 3
    for q in recursive_queries:
        assert "ANY(" in q

    # Empty / whitespace employee IDs return empty/None/False without querying DB.
    service_empty, conn_empty = _make_service()
    assert await service_empty.get_employee("") is None
    assert await service_empty.get_employee("   ") is None
    assert await service_empty.get_superiors("") == []
    assert await service_empty.get_direct_reports("") == []
    assert await service_empty.get_subordinates(" ") == []
    assert await service_empty.get_colleagues("") == []
    assert await service_empty.is_manager("") is False
    assert await service_empty.reports_to("", "M1") is False
    assert await service_empty.reports_to("E1", "") is False
    assert await service_empty.same_department("", "E2") is False
    assert await service_empty.same_department("E1", "") is False
    assert await service_empty.get_relationship("", "") == {"relationship": "none", "level": None}
    assert conn_empty.all_calls == []

    # Backend errors propagate instead of being swallowed.
    failing_service, _ = _make_service(error=RuntimeError("pg connection lost"))
    with pytest.raises(RuntimeError, match="pg connection lost"):
        await failing_service.get_employee("E100")
    with pytest.raises(RuntimeError, match="pg connection lost"):
        await failing_service.get_superiors("E100")
    with pytest.raises(RuntimeError, match="pg connection lost"):
        await failing_service.get_subordinates("E100")
    with pytest.raises(RuntimeError, match="pg connection lost"):
        await failing_service.is_manager("E100")


@pytest.mark.asyncio
async def test_hierarchy_row_mapping() -> None:
    """Verify column aliases, raw column mapping, frozen model, and no-manager peer guard."""
    # Aliased columns returned by SQL SELECT.
    service, conn = _make_service(
        one_rows=[_emp_row()],
        all_rows=[
            [_emp_row(employee_id="M010", level=1), _emp_row(employee_id="D001", level=2)],
            None,
        ],
    )

    rec = await service.get_employee("E100")
    assert isinstance(rec, EmployeeRecord)
    assert rec.employee_id == "E100"
    assert rec.associate_oid == "OID100"
    assert rec.display_name == "Ana Ruiz"
    assert rec.email == "ana@example.com"
    assert rec.job_code == "ENG-3"
    assert rec.position_id == "POS-100"
    assert rec.department == "TECH"
    assert rec.program == "NORTH"
    assert rec.reports_to == "M010"
    assert rec.level == 0

    with pytest.raises(ValidationError):
        rec.display_name = "Mutated"  # type: ignore[misc]

    select_sql = conn.fetch_one_calls[0][0]
    assert "associate_id AS employee_id" in select_sql
    assert "corporate_email AS email" in select_sql
    assert "region AS program" in select_sql
    assert "reports_to_associate_id AS reports_to" in select_sql

    superiors = await service.get_superiors("E100", levels=2)
    assert [(r.employee_id, r.level) for r in superiors] == [("M010", 1), ("D001", 2)]

    # fetch_all returning None (asyncdb convention for 0 rows) maps to [].
    peers = await service.get_colleagues("CEO1")
    assert peers == []
    colleagues_sql = conn.fetch_all_calls[-1][0]
    assert "reports_to_associate_id IS NOT NULL" in colleagues_sql
    assert "peer.associate_id <> self_emp.associate_id" in colleagues_sql

    # Raw EMPLOYEES_TABLE column names also map cleanly.
    raw_row = {
        "associate_id": "E200",
        "associate_oid": "OID200",
        "display_name": "Luis Vega",
        "corporate_email": "luis@example.com",
        "job_code": "MGR-1",
        "position_id": "POS-200",
        "department": "SALES",
        "region": "WEST",
        "reports_to_associate_id": "D001",
    }
    raw_service, _ = _make_service(one_rows=[raw_row, {"?column?": 1}], all_rows=[[raw_row]])
    raw_rec = await raw_service.get_employee("E200")
    assert raw_rec == EmployeeRecord(
        employee_id="E200",
        associate_oid="OID200",
        display_name="Luis Vega",
        email="luis@example.com",
        job_code="MGR-1",
        position_id="POS-200",
        department="SALES",
        program="WEST",
        reports_to="D001",
        level=0,
    )
    assert await raw_service.is_manager("D001") is True
    direct_reports = await raw_service.get_direct_reports("D001")
    assert len(direct_reports) == 1
    assert direct_reports[0].employee_id == "E200"
    assert direct_reports[0].level == 1


@pytest.mark.asyncio
async def test_hierarchy_levels_depth_bounds() -> None:
    """Verify None defaults to MAX_DEPTH, values > MAX_DEPTH clamp, and < 1 raise ValueError."""
    service, conn = _make_service(all_rows=[[], [], [], [], [], []])

    await service.get_superiors("E100", levels=None)
    await service.get_superiors("E100", levels=200)
    await service.get_superiors("E100", levels=3)
    await service.get_subordinates("E100", depth=None)
    await service.get_subordinates("E100", depth=999)
    await service.get_subordinates("E100", depth=4)

    bound_depths = [params[1] for _, params in conn.fetch_all_calls]
    assert bound_depths == [
        EmployeeHierarchyService.MAX_DEPTH,
        EmployeeHierarchyService.MAX_DEPTH,
        3,
        EmployeeHierarchyService.MAX_DEPTH,
        EmployeeHierarchyService.MAX_DEPTH,
        4,
    ]
    assert EmployeeHierarchyService.MAX_DEPTH == 50

    bad_service, bad_conn = _make_service()
    for bad_value in (0, -1, -100, False, True):
        with pytest.raises(ValueError, match="levels"):
            await bad_service.get_superiors("E100", levels=bad_value)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="depth"):
            await bad_service.get_subordinates("E100", depth=bad_value)  # type: ignore[arg-type]
    assert bad_conn.all_calls == []


@pytest.mark.asyncio
async def test_hierarchy_relationship_classification() -> None:
    """Verify all six relationship kinds and helper predicates."""
    # 1. same_person (no DB queries needed)
    svc_same, conn_same = _make_service()
    assert await svc_same.get_relationship("E1", "E1") == {"relationship": "same_person", "level": None}
    assert conn_same.all_calls == []

    # 2. manages (direct and indirect)
    svc_manages, _ = _make_service(one_rows=[{"level": 1}, {"level": 2}])
    assert await svc_manages.get_relationship("M1", "E1") == {"relationship": "manages", "level": 1}
    assert await svc_manages.get_relationship("D1", "E1") == {"relationship": "manages", "level": 2}

    # 3. reports_to (manages check returns None, reports_to check returns level)
    svc_reports, _ = _make_service(one_rows=[None, {"level": 3}])
    assert await svc_reports.get_relationship("E1", "CEO") == {"relationship": "reports_to", "level": 3}

    # 4. colleagues (neither manages nor reports_to; both share a non-null manager)
    svc_peers, _ = _make_service(
        one_rows=[
            None,
            None,
            _emp_row(employee_id="E1", reports_to="M1", department="TECH"),
            _emp_row(employee_id="E2", reports_to="M1", department="OPS"),
        ]
    )
    assert await svc_peers.get_relationship("E1", "E2") == {"relationship": "colleagues", "level": None}

    # 5. same_department (different managers or no manager, identical known department)
    svc_dept, _ = _make_service(
        one_rows=[
            None,
            None,
            _emp_row(employee_id="E1", reports_to=None, department="TECH"),
            _emp_row(employee_id="E2", reports_to=None, department="TECH"),
        ]
    )
    assert await svc_dept.get_relationship("E1", "E2") == {"relationship": "same_department", "level": None}

    # 6. none (different managers and different departments)
    svc_none, _ = _make_service(
        one_rows=[
            None,
            None,
            _emp_row(employee_id="E1", reports_to="M1", department="TECH"),
            _emp_row(employee_id="E2", reports_to="M2", department="HR"),
        ]
    )
    assert await svc_none.get_relationship("E1", "E2") == {"relationship": "none", "level": None}

    # 6b. none when both lack manager and department, or when one employee is missing
    svc_nulls, _ = _make_service(
        one_rows=[
            None,
            None,
            _emp_row(employee_id="E1", reports_to=None, department=None),
            _emp_row(employee_id="E2", reports_to=None, department=None),
            None,
            None,
            _emp_row(employee_id="E1", reports_to="M1", department="TECH"),
            None,
        ]
    )
    assert await svc_nulls.get_relationship("E1", "E2") == {"relationship": "none", "level": None}
    assert await svc_nulls.get_relationship("E1", "MISSING") == {"relationship": "none", "level": None}

    # Helper predicates: reports_to & same_department
    svc_helpers, _ = _make_service(
        one_rows=[
            {"level": 2},
            None,
            _emp_row(employee_id="E1", department="TECH"),
            _emp_row(employee_id="E2", department="TECH"),
            _emp_row(employee_id="E1", department="TECH"),
            _emp_row(employee_id="E3", department="FIN"),
            _emp_row(employee_id="E1", department=None),
            _emp_row(employee_id="E1", department="TECH"),
            None,
        ]
    )
    assert await svc_helpers.reports_to("E1", "D1") is True
    assert await svc_helpers.reports_to("E1", "E1") is False
    assert await svc_helpers.reports_to("E1", "OTHER") is False
    assert await svc_helpers.same_department("E1", "E2") is True
    assert await svc_helpers.same_department("E1", "E3") is False
    assert await svc_helpers.same_department("E1", "E4") is False
    assert await svc_helpers.same_department("E1", "MISSING") is False
