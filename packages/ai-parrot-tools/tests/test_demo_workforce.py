"""Synthetic workforce tools and fixture validation tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from parrot_tools.demo_workforce import DemoWorkforceToolkit


def _load_fixture() -> dict[str, Any]:
    """Load the committed fixture from the repository root."""
    root = Path(__file__).resolve().parents[3]
    return json.loads((root / "agents/ontology_agent/workforce.fixture.json").read_text(encoding="utf-8"))


def _copy_fixture(fixture: dict[str, Any]) -> dict[str, Any]:
    """Return a JSON-safe deep copy for adversarial mutations."""
    return json.loads(json.dumps(fixture))


def test_fixture_integrity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject duplicate IDs, broken references, bad periods, dates, and hours."""
    del tmp_path, monkeypatch
    fixture = _load_fixture()
    assert set(fixture) == {"employees", "contracts", "time_entries", "leave_balances", "absences"}

    duplicate_employee = _copy_fixture(fixture)
    duplicate_employee["employees"].append(_copy_fixture(fixture)["employees"][0])
    with pytest.raises(ValueError):
        DemoWorkforceToolkit(duplicate_employee)

    duplicate_record = _copy_fixture(fixture)
    duplicate_record["contracts"][1]["record_id"] = "C001"
    with pytest.raises(ValueError):
        DemoWorkforceToolkit(duplicate_record)

    broken_reference = _copy_fixture(fixture)
    broken_reference["time_entries"][0]["employee_id"] = "E999"
    with pytest.raises(ValueError):
        DemoWorkforceToolkit(broken_reference)

    inverted_period = _copy_fixture(fixture)
    inverted_period["absences"][0]["end_date"] = "2026-01-19"
    with pytest.raises(ValueError):
        DemoWorkforceToolkit(inverted_period)

    invalid_date = _copy_fixture(fixture)
    invalid_date["contracts"][0]["start_date"] = "2026-02-30"
    with pytest.raises(ValueError):
        DemoWorkforceToolkit(invalid_date)

    negative_hours = _copy_fixture(fixture)
    negative_hours["time_entries"][0]["hours"] = "-0.01"
    with pytest.raises(ValueError):
        DemoWorkforceToolkit(negative_hours)

    negative_leave = _copy_fixture(fixture)
    negative_leave["leave_balances"][0]["days"] = "-0.01"
    with pytest.raises(ValueError):
        DemoWorkforceToolkit(negative_leave)

    unexpected_field = _copy_fixture(fixture)
    unexpected_field["employees"][0]["salary"] = "not allowed"
    with pytest.raises(ValueError):
        DemoWorkforceToolkit(unexpected_field)


@pytest.mark.asyncio
async def test_directory_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Return stable public profiles with explicit not-found and ID validation."""
    del tmp_path, monkeypatch
    fixture = _load_fixture()
    fixture["employees"].append(
        {"employee_id": "E003", "name": "Taylor Demo", "department": "Operations"}
    )
    fixture["employees"].reverse()
    toolkit = DemoWorkforceToolkit(fixture)
    next(employee for employee in fixture["employees"] if employee["employee_id"] == "E001")["name"] = "Mutated"

    profile = await toolkit.employee_profile("E001")
    assert profile == {
        "employee_id": "E001",
        "name": "Alex Demo",
        "department": "Operations",
        "status": "ok",
        "record_kind": "employee",
        "synthetic": True,
        "source": "demo_workforce",
    }
    profile["name"] = "Changed by caller"
    assert (await toolkit.employee_profile("E001"))["name"] == "Alex Demo"

    missing = await toolkit.employee_profile("E999")
    assert missing["status"] == "not_found"
    assert missing["employee_id"] == "E999"
    assert missing["synthetic"] is True

    for invalid_id in ("", "001", "E01", "E0001", "e001", "E00X"):
        with pytest.raises(ValueError):
            await toolkit.employee_profile(invalid_id)

    operations = await toolkit.employees_by_department("Operations")
    assert [employee["employee_id"] for employee in operations] == ["E001", "E003"]
    assert set(operations[0]) == {
        "employee_id",
        "name",
        "department",
        "record_kind",
        "synthetic",
        "source",
    }
    assert await toolkit.employees_by_department("Unknown") == []
    with pytest.raises(ValueError):
        await toolkit.employees_by_department("   ")


@pytest.mark.asyncio
async def test_labor_kinds_and_periods(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Filter all four kinds inclusively without mixing employee records."""
    del tmp_path, monkeypatch
    toolkit = DemoWorkforceToolkit(_load_fixture())
    boundaries = {
        "contracts": ("2025-01-01", "2025-01-01", "C001"),
        "time_entries": ("2026-01-15", "2026-01-15", "T001"),
        "leave_balances": ("2026-01-31", "2026-01-31", "L001"),
        "absences": ("2026-01-21", "2026-01-21", "A001"),
    }

    for record_kind, (start_date, end_date, expected_id) in boundaries.items():
        result = await toolkit.labor_records("E001", record_kind, start_date, end_date)
        assert result["status"] == "ok"
        assert result["record_kind"] == record_kind
        assert result["synthetic"] is True
        assert result["source"] == "demo_workforce"
        assert [record["record_id"] for record in result["records"]] == [expected_id]
        assert all(record["employee_id"] == "E001" for record in result["records"])
        assert all(record["record_kind"] == record_kind for record in result["records"])
        assert all(record["source"] == "demo_workforce" for record in result["records"])

    e002 = await toolkit.labor_records("E002", "time_entries")
    assert [record["record_id"] for record in e002["records"]] == ["T002"]
    assert all(record["employee_id"] == "E002" for record in e002["records"])

    outside = await toolkit.labor_records("E001", "time_entries", "2026-01-16", "2026-01-31")
    assert outside["records"] == []
    missing = await toolkit.labor_records("E999", "contracts")
    assert missing["status"] == "not_found"
    assert missing["records"] == []

    with pytest.raises(ValueError):
        await toolkit.labor_records("E001", "payroll")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        await toolkit.labor_records("E001", "contracts", "2026-02-30")
    with pytest.raises(ValueError):
        await toolkit.labor_records("E001", "contracts", "20260101")
    with pytest.raises(ValueError):
        await toolkit.labor_records("E001", "contracts", "2026-02-01", "2026-01-31")


def test_tool_surface(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Expose exactly three documented read-only domain operations."""
    del tmp_path, monkeypatch
    toolkit = DemoWorkforceToolkit(_load_fixture())
    tools = toolkit.get_tools()

    assert {tool.name for tool in tools} == {
        "employee_profile",
        "employees_by_department",
        "labor_records",
    }
    assert all(tool.description for tool in tools)
    assert toolkit.read_tools == frozenset(tool.name for tool in tools)
