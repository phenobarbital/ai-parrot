"""Read-only synthetic workforce toolkit."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from parrot.tools.toolkit import AbstractToolkit
from pydantic import BaseModel, ConfigDict, Field, model_validator


__all__ = ["DemoWorkforceToolkit"]

_SOURCE = "demo_workforce"


class _WorkforceModel(BaseModel):
    """Strict immutable base for synthetic fixture records."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class _Employee(_WorkforceModel):
    """Public synthetic employee directory entry."""

    employee_id: str = Field(pattern=r"^E[0-9]{3}$")
    name: str = Field(min_length=1)
    department: str = Field(min_length=1)


class _Contract(_WorkforceModel):
    """Synthetic employment contract interval."""

    record_id: str = Field(pattern=r"^C[0-9]{3}$")
    employee_id: str = Field(pattern=r"^E[0-9]{3}$")
    start_date: date
    end_date: date
    kind: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_period(self) -> _Contract:
        """Reject a contract whose end precedes its start."""
        if self.end_date < self.start_date:
            raise ValueError("contract end_date must not precede start_date")
        return self


class _TimeEntry(_WorkforceModel):
    """Synthetic daily time entry."""

    record_id: str = Field(pattern=r"^T[0-9]{3}$")
    employee_id: str = Field(pattern=r"^E[0-9]{3}$")
    date: date
    hours: Decimal = Field(ge=0)


class _LeaveBalance(_WorkforceModel):
    """Synthetic leave balance at a point in time."""

    record_id: str = Field(pattern=r"^L[0-9]{3}$")
    employee_id: str = Field(pattern=r"^E[0-9]{3}$")
    date: date
    days: Decimal = Field(ge=0)


class _Absence(_WorkforceModel):
    """Synthetic employee absence interval."""

    record_id: str = Field(pattern=r"^A[0-9]{3}$")
    employee_id: str = Field(pattern=r"^E[0-9]{3}$")
    start_date: date
    end_date: date
    kind: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_period(self) -> _Absence:
        """Reject an absence whose end precedes its start."""
        if self.end_date < self.start_date:
            raise ValueError("absence end_date must not precede start_date")
        return self


class _WorkforceFixture(_WorkforceModel):
    """Validated aggregate of all synthetic workforce collections."""

    employees: list[_Employee]
    contracts: list[_Contract]
    time_entries: list[_TimeEntry]
    leave_balances: list[_LeaveBalance]
    absences: list[_Absence]

    @model_validator(mode="after")
    def validate_ids_and_references(self) -> _WorkforceFixture:
        """Require unique IDs and references to known employees."""
        employee_ids = [employee.employee_id for employee in self.employees]
        if len(employee_ids) != len(set(employee_ids)):
            raise ValueError("employee IDs must be unique")

        known_employees = set(employee_ids)
        record_ids: list[str] = []
        for records in (self.contracts, self.time_entries, self.leave_balances, self.absences):
            for record in records:
                record_ids.append(record.record_id)
                if record.employee_id not in known_employees:
                    raise ValueError(f"unknown employee reference: {record.employee_id}")
        if len(record_ids) != len(set(record_ids)):
            raise ValueError("record IDs must be unique")
        return self


class DemoWorkforceToolkit(AbstractToolkit):
    """Serve synthetic workforce data without network access or writes."""

    read_tools = frozenset({"employee_profile", "employees_by_department", "labor_records"})

    def __init__(self, fixture: dict[str, Any], **kwargs: Any) -> None:
        """Validate every fixture record before accepting queries.

        Args:
            fixture: Mapping containing the five synthetic workforce collections.
            **kwargs: Configuration forwarded to ``AbstractToolkit``.
        """
        validated = _WorkforceFixture.model_validate(fixture)
        super().__init__(**kwargs)
        self._employees = {employee.employee_id: employee for employee in validated.employees}
        self._records: dict[str, list[_Contract | _TimeEntry | _LeaveBalance | _Absence]] = {
            "contracts": list(validated.contracts),
            "time_entries": list(validated.time_entries),
            "leave_balances": list(validated.leave_balances),
            "absences": list(validated.absences),
        }

    async def employee_profile(self, employee_id: str) -> dict[str, Any]:
        """Return a synthetic profile, or an explicit not-found result.

        Args:
            employee_id: Employee identifier in ``E000`` format.

        Returns:
            Synthetic employee data and provenance metadata.

        Raises:
            ValueError: If ``employee_id`` is malformed.
        """
        self._validate_employee_id(employee_id)
        employee = self._employees.get(employee_id)
        if employee is None:
            return self._result_metadata("employee", employee_id=employee_id, status="not_found")
        return {
            **employee.model_dump(mode="json"),
            **self._result_metadata("employee", status="ok"),
        }

    async def employees_by_department(self, department: str) -> list[dict[str, Any]]:
        """Return a stable synthetic directory for one department.

        Args:
            department: Exact department name from the fixture.

        Returns:
            Employee entries sorted by employee identifier, each with provenance.

        Raises:
            ValueError: If ``department`` is empty or not a string.
        """
        if not isinstance(department, str) or not department.strip():
            raise ValueError("department must be a non-empty string")
        employees = sorted(
            (employee for employee in self._employees.values() if employee.department == department),
            key=lambda employee: employee.employee_id,
        )
        return [
            {
                **employee.model_dump(mode="json"),
                **self._result_metadata("employee"),
            }
            for employee in employees
        ]

    async def labor_records(
        self,
        employee_id: str,
        record_kind: Literal["contracts", "time_entries", "leave_balances", "absences"],
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        """Filter one employee's synthetic labor records by an inclusive ISO period.

        Args:
            employee_id: Employee identifier in ``E000`` format.
            record_kind: One of the four supported labor record collections.
            start_date: Optional inclusive period start in ISO ``YYYY-MM-DD`` form.
            end_date: Optional inclusive period end in ISO ``YYYY-MM-DD`` form.

        Returns:
            An explicit status and only the selected employee's matching records.

        Raises:
            ValueError: If an identifier, kind, or period is invalid.
        """
        self._validate_employee_id(employee_id)
        if not isinstance(record_kind, str) or record_kind not in self._records:
            raise ValueError(f"unsupported record_kind: {record_kind}")
        period_start = self._parse_date(start_date, "start_date")
        period_end = self._parse_date(end_date, "end_date")
        if period_start is not None and period_end is not None and period_end < period_start:
            raise ValueError("end_date must not precede start_date")

        metadata = self._result_metadata(record_kind)
        if employee_id not in self._employees:
            return {
                "status": "not_found",
                "employee_id": employee_id,
                "records": [],
                **metadata,
            }

        records = [
            {
                **record.model_dump(mode="json"),
                **metadata,
            }
            for record in self._records[record_kind]
            if record.employee_id == employee_id and self._in_period(record, period_start, period_end)
        ]
        records.sort(key=lambda record: (record.get("date", record.get("start_date", "")), record["record_id"]))
        return {
            "status": "ok",
            "employee_id": employee_id,
            "records": records,
            **metadata,
        }

    @staticmethod
    def _validate_employee_id(employee_id: str) -> None:
        """Validate the public employee identifier contract."""
        if (
            not isinstance(employee_id, str)
            or len(employee_id) != 4
            or not employee_id.startswith("E")
            or any(character not in "0123456789" for character in employee_id[1:])
        ):
            raise ValueError("employee_id must match E[0-9]{3}")

    @staticmethod
    def _parse_date(value: str | None, field_name: str) -> date | None:
        """Parse an optional strict ISO calendar date."""
        if value is None:
            return None
        if (
            not isinstance(value, str)
            or len(value) != 10
            or value[4] != "-"
            or value[7] != "-"
            or any(character not in "0123456789" for character in value[:4] + value[5:7] + value[8:])
        ):
            raise ValueError(f"{field_name} must be an ISO date (YYYY-MM-DD)")
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"{field_name} must be an ISO date (YYYY-MM-DD)") from exc

    @staticmethod
    def _in_period(
        record: _Contract | _TimeEntry | _LeaveBalance | _Absence,
        period_start: date | None,
        period_end: date | None,
    ) -> bool:
        """Return whether a point or interval overlaps the inclusive query period."""
        record_start = record.date if isinstance(record, (_TimeEntry, _LeaveBalance)) else record.start_date
        record_end = record.date if isinstance(record, (_TimeEntry, _LeaveBalance)) else record.end_date
        if period_start is not None and record_end < period_start:
            return False
        if period_end is not None and record_start > period_end:
            return False
        return True

    @staticmethod
    def _result_metadata(record_kind: str, **values: Any) -> dict[str, Any]:
        """Build consistent provenance metadata for a synthetic result."""
        return {
            **values,
            "record_kind": record_kind,
            "synthetic": True,
            "source": _SOURCE,
        }
