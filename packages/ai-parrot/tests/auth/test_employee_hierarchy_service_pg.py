"""FEAT-999: optional isolated PostgreSQL recursive-query execution."""

import os
from uuid import uuid4

from asyncdb import AsyncDB
import pytest

from parrot.auth.hierarchy import EmployeeHierarchyService


@pytest.mark.asyncio
async def test_hierarchy_recursive_sql_pg() -> None:
    """Verify recursive hierarchy SQL against an isolated scratch PostgreSQL table."""
    dsn = os.environ.get("PARROT_TEST_PG_DSN", "").strip()
    if not dsn:
        pytest.skip("PARROT_TEST_PG_DSN is not set")

    table = f"public.tmp_emp_hierarchy_{uuid4().hex}"
    admin_db = AsyncDB("pg", dsn=dsn)

    async with await admin_db.connection() as conn:  # pylint: disable=E1101
        _, err = await conn.execute(
            f"""
            CREATE TABLE {table} (
                associate_id TEXT PRIMARY KEY,
                associate_oid TEXT,
                display_name TEXT,
                job_code TEXT,
                position_id TEXT,
                corporate_email TEXT,
                department TEXT,
                reports_to_associate_id TEXT,
                region TEXT,
                status TEXT NOT NULL
            )
            """
        )
        assert err is None, f"Failed to create scratch table {table}: {err}"

    try:
        rows = [
            # 4-level tree: E1 -> E2/E2B -> E3 -> E4/E4B (+ inactive E5_INACTIVE)
            ("E1", "OID1", "Chief Exec", "CEO", "P1", "ceo@example.com", "EXEC", None, "GLOBAL", "Active"),
            ("E2", "OID2", "VP Eng", "VP", "P2", "vp@example.com", "ENG", "E1", "NA", "Active"),
            ("E2B", "OID2B", "VP Sales", "VP", "P2B", "vpsales@example.com", "SALES", "E1", "NA", "Active"),
            ("E3", "OID3", "Eng Manager", "MGR", "P3", "mgr@example.com", "ENG", "E2", "NA", "Active"),
            ("E4", "OID4", "Alice Dev", "ENG", "P4", "alice@example.com", "ENG", "E3", "NA", "Active"),
            ("E4B", "OID4B", "Bob Dev", "ENG", "P4B", "bob@example.com", "ENG", "E3", "NA", "Active"),
            ("E5_INACTIVE", "OID5", "Former Dev", "ENG", "P5", "old@example.com", "ENG", "E3", "NA", "Inactive"),
            # 2-node cycle: CYC1 <-> CYC2
            ("CYC1", "OIDC1", "Cycle One", "OPS", "PC1", "cyc1@example.com", "OPS", "CYC2", "EU", "Active"),
            ("CYC2", "OIDC2", "Cycle Two", "OPS", "PC2", "cyc2@example.com", "OPS", "CYC1", "EU", "Active"),
            # Self-reference: SELF1 -> SELF1
            ("SELF1", "OIDS1", "Self Ref", "OPS", "PS1", "self@example.com", "OPS", "SELF1", "EU", "Active"),
        ]
        async with await admin_db.connection() as conn:  # pylint: disable=E1101
            for row in rows:
                _, err = await conn.execute(
                    f"""
                    INSERT INTO {table} (
                        associate_id, associate_oid, display_name, job_code,
                        position_id, corporate_email, department,
                        reports_to_associate_id, region, status
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                    """,
                    *row,
                )
                assert err is None, f"Failed to insert row {row[0]}: {err}"

        service = EmployeeHierarchyService(dsn=dsn, table=table)

        # Direct lookup + field mapping + inactive filter
        alice = await service.get_employee("E4")
        assert alice is not None
        assert alice.employee_id == "E4"
        assert alice.associate_oid == "OID4"
        assert alice.display_name == "Alice Dev"
        assert alice.email == "alice@example.com"
        assert alice.job_code == "ENG"
        assert alice.position_id == "P4"
        assert alice.department == "ENG"
        assert alice.program == "NA"
        assert alice.reports_to == "E3"
        assert alice.level == 0
        assert await service.get_employee("E5_INACTIVE") is None
        assert await service.get_employee("UNKNOWN") is None

        # Superiors (upward traversal)
        superiors_all = await service.get_superiors("E4")
        assert [(r.employee_id, r.level) for r in superiors_all] == [("E3", 1), ("E2", 2), ("E1", 3)]
        superiors_two = await service.get_superiors("E4", levels=2)
        assert [(r.employee_id, r.level) for r in superiors_two] == [("E3", 1), ("E2", 2)]
        assert await service.get_superiors("E1") == []
        assert await service.get_superiors("E5_INACTIVE") == []

        # Direct reports & subordinates (downward traversal, excludes inactive)
        direct_reports = await service.get_direct_reports("E3")
        assert [(r.employee_id, r.level) for r in direct_reports] == [("E4", 1), ("E4B", 1)]

        subs_all = await service.get_subordinates("E1")
        assert [(r.employee_id, r.level) for r in subs_all] == [
            ("E2", 1),
            ("E2B", 1),
            ("E3", 2),
            ("E4", 3),
            ("E4B", 3),
        ]
        subs_depth2 = await service.get_subordinates("E1", depth=2)
        assert [(r.employee_id, r.level) for r in subs_depth2] == [
            ("E2", 1),
            ("E2B", 1),
            ("E3", 2),
        ]

        # Colleagues (same non-null manager, active only, excluding self)
        colleagues_e4 = await service.get_colleagues("E4")
        assert [r.employee_id for r in colleagues_e4] == ["E4B"]
        assert await service.get_colleagues("E1") == []
        assert await service.get_colleagues("E5_INACTIVE") == []

        # Predicates
        assert await service.is_manager("E3") is True
        assert await service.is_manager("E4") is False
        assert await service.is_manager("SELF1") is False

        assert await service.reports_to("E4", "E1") is True
        assert await service.reports_to("E4", "E3") is True
        assert await service.reports_to("E1", "E4") is False
        assert await service.reports_to("E4", "E2B") is False
        assert await service.reports_to("E5_INACTIVE", "E3") is False

        assert await service.same_department("E2", "E4") is True
        assert await service.same_department("E4", "E2B") is False
        assert await service.same_department("E4", "E5_INACTIVE") is False

        # Cycle termination
        cyc_superiors = await service.get_superiors("CYC1")
        assert [(r.employee_id, r.level) for r in cyc_superiors] == [("CYC2", 1)]
        cyc_subs = await service.get_subordinates("CYC1")
        assert [(r.employee_id, r.level) for r in cyc_subs] == [("CYC2", 1)]
        assert await service.reports_to("CYC1", "CYC2") is True
        assert await service.reports_to("CYC1", "E1") is False

        # Self-reference termination
        assert await service.get_superiors("SELF1") == []
        assert await service.get_subordinates("SELF1") == []
        assert await service.get_direct_reports("SELF1") == []
        assert await service.get_colleagues("SELF1") == []
        assert await service.reports_to("SELF1", "SELF1") is False

        # Relationship classification
        assert await service.get_relationship("E1", "E1") == {"relationship": "same_person", "level": None}
        assert await service.get_relationship("E1", "E4") == {"relationship": "manages", "level": 3}
        assert await service.get_relationship("E4", "E1") == {"relationship": "reports_to", "level": 3}
        assert await service.get_relationship("E4", "E4B") == {"relationship": "colleagues", "level": None}
        assert await service.get_relationship("SELF1", "CYC1") == {"relationship": "same_department", "level": None}
        assert await service.get_relationship("E4", "E2B") == {"relationship": "none", "level": None}
    finally:
        async with await admin_db.connection() as conn:  # pylint: disable=E1101
            await conn.execute(f"DROP TABLE IF EXISTS {table}")
