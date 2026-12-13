---
title: "EmployeeToolkit and Postgres hierarchy"
summary: "Migrate the removed EmployeesTool API to FEAT-999 core toolkits and EmployeeHierarchyService."
---

# EmployeeToolkit and Postgres hierarchy

## Purpose

This legacy documentation URL now describes the FEAT-999 replacement. `EmployeesTool` and the ArangoDB-backed
`EmployeeHierarchyManager` were removed in the AI-Parrot 3.0 hard cut. Use `EmployeeToolkit` for authorized queries
about other employees, `UserToolkit` for the authenticated user's own hierarchy, or `EmployeeHierarchyService` for
application-level Postgres queries.

## Public API

- [`EmployeeToolkit`, `AccessScope`](ref:parrot.tools.employee_toolkit) — target-aware employee directory tools.
- [`UserToolkit`](ref:parrot.tools.user_toolkit) — self-scoped profile and hierarchy tools.
- [`EmployeeHierarchyService`, `EmployeeRecord`](ref:parrot.auth.hierarchy) — direct Postgres hierarchy backend.

## Configuration & Parameters

`EmployeeHierarchyService(dsn=None, table=None)` lazily uses `parrot.conf.default_dsn` and
`parrot.conf.EMPLOYEES_TABLE` (`troc.troc_employees` by default). The table override must be a valid
`[schema.]table` identifier. Queries include only active rows, use bound employee-id parameters, prevent recursive
cycles, and cap manager/report traversal at 50 levels.

The service provides `get_employee`, `get_superiors`, `get_direct_reports`, `get_subordinates`, `get_colleagues`,
`is_manager`, `reports_to`, `same_department`, and `get_relationship`. Prefer the toolkits for LLM-facing use: they
normalize backend errors and, for `EmployeeToolkit`, authorize every target. `EmployeeToolkit` defaults `superuser` and
`admin` to `AccessScope.ALL`, managers to `SUBORDINATES`, and everyone else to `SELF`; `DEPARTMENT` is available through
a custom `scope_groups` mapping.

## Usage Examples

Create the authorized toolkit for a bot:

```python
from parrot.auth.session_profile import SessionProfileResolver
from parrot.tools.employee_toolkit import AccessScope, EmployeeToolkit

resolver = SessionProfileResolver()
employee_tools = EmployeeToolkit(
    resolver=resolver,
    scope_groups={
        "admin": AccessScope.ALL,
        "hr": AccessScope.DEPARTMENT,
    },
).get_tools()
```

Application code that already owns authorization may use the backend directly:

```python
from parrot.auth.hierarchy import EmployeeHierarchyService

hierarchy = EmployeeHierarchyService()
employee = await hierarchy.get_employee("E12345")
managers = await hierarchy.get_superiors("E12345", levels=2)
```

The direct service propagates database errors and does not enforce caller scope. Do not expose it directly to an LLM;
use `EmployeeToolkit` so trusted caller identity and per-target checks are applied.

## Gotchas

- The old action enum, `EmployeesTool`, `EmployeeHierarchyManager`, and their module paths no longer exist.
- There is no ArangoDB import or synchronization job. Queries run against the configured Postgres employee table.
- `None` traversal depth means the full bounded chain; invalid non-positive bounds raise from the service and return a
  structured `invalid` result from the toolkits.
- Cycles are bounded, but live hierarchy queries still need indexes on active `associate_id` and
  `reports_to_associate_id` rows.
- `EmployeeToolkit` returns the same forbidden result for missing and out-of-scope targets to prevent existence leaks.

## Related

- [User and employee toolkits](user-employee-toolkits.md) — all ten tool names, results, scopes, and PBAC example.
- [Session userdata](../security/session-userdata.md) — trusted identity, configuration, and database recommendations.
- [FEAT-999 migration](../migration/feat-999-session-userdata-hard-cut.md) — complete removed-symbol mapping.
- [PBAC guardrails](../security/pbac-guardrails.md) — tool-name policy enforcement.
