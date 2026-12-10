---
title: "User and employee toolkits"
summary: "Use the FEAT-999 self-service and authorized employee-directory toolkits."
---

# User and employee toolkits

## Purpose

`UserToolkit` exposes the authenticated user's profile and hierarchy. Its subject is always the trusted session user;
the LLM cannot choose another identity. `EmployeeToolkit` accepts an employee id or corporate email and independently
authorizes every target against the caller's access scope. Both are core toolkits under `parrot.tools` and use the same
request-scoped `SessionProfileResolver` as the optional `<userdata>` layer.

## Public API

- [`UserToolkit`](ref:parrot.tools.user_toolkit) — five self-scoped tools.
- [`EmployeeToolkit`, `AccessScope`](ref:parrot.tools.employee_toolkit) — five target-scoped tools and visibility rules.
- [`SessionProfileResolver`](ref:parrot.auth.session_profile) — shared profile snapshot and backend handles.
- [`EmployeeHierarchyService`](ref:parrot.auth.hierarchy) — bounded Postgres hierarchy queries.

## Configuration & Parameters

Constructors:

```python
from parrot.auth.session_profile import SessionProfileResolver
from parrot.tools.employee_toolkit import AccessScope, EmployeeToolkit
from parrot.tools.user_toolkit import UserToolkit

resolver = SessionProfileResolver()
user_toolkit = UserToolkit(resolver=resolver)
employee_toolkit = EmployeeToolkit(
    resolver=resolver,
    scope_groups={
        "superuser": AccessScope.ALL,
        "admin": AccessScope.ALL,
        "hr": AccessScope.DEPARTMENT,
    },
)
tools = [*user_toolkit.get_tools(), *employee_toolkit.get_tools()]
```

`resolver` is optional for both constructors. `EmployeeToolkit.scope_groups` is also optional. When omitted, it defaults
to `{"superuser": ALL, "admin": ALL}`. A supplied mapping replaces that default rather than merging with it; an empty
mapping disables group-based elevation. Scope matching uses the union of permission-context roles and profile groups and
chooses the widest configured match.

The exported tool names and arguments are:

| Toolkit | Tool name | Arguments | Success value |
|---|---|---|---|
| User | `user_get_my_profile` | none | Serialized `EmployeeProfile`. |
| User | `user_get_my_managers` | `levels=1` | `managers` list and `truncated`. |
| User | `user_get_my_colleagues` | none | `colleagues` list and `truncated`. |
| User | `user_get_my_reports` | `depth=1` | `reports` list and `truncated`. |
| User | `user_get_my_hierarchy` | none | Manager/director/count summary used by userdata. |
| Employee | `employee_get_info` | `employee` | `status: ok` and one `employee` record. |
| Employee | `employee_get_managers` | `employee`, `levels=1` | `status: ok`, `managers`, `count`, `truncated`, and `message` when the list is empty. |
| Employee | `employee_get_colleagues` | `employee` | `status: ok`, `colleagues`, `count`, `truncated`, and `message` when the list is empty. |
| Employee | `employee_get_reports` | `employee`, `depth=1` | `status: ok`, `reports`, `count`, `truncated`, and `message` when the list is empty. |
| Employee | `employee_get_relationship` | `employee`, `other_employee` | `status: ok`, relationship kind, and optional level. |

`levels` and `depth` must be positive integers or `None`. `None` requests the full bounded traversal; the hierarchy
service clamps traversals to 50 levels. List results are capped at 200 records. `employee` arguments accept an
`employee_id` or a corporate email; email lookup must resolve to exactly one profile.

### Access scopes

| Scope | Target rule |
|---|---|
| `ALL` | Any active employee. Default for `superuser` and `admin`. |
| `DEPARTMENT` | The caller and active employees with the same non-blank department. Available only through a custom `scope_groups` mapping. |
| `SUBORDINATES` | The caller and any active descendant in the caller's bounded reporting tree. Automatic fallback for managers without a mapped group. |
| `SELF` | The caller only. Default for other employees and the fail-closed fallback. |

An authorization backend error falls back to `SELF` while resolving the caller's scope and denies the target during an
authorization check.

### PBAC tool-name policy

PBAC controls whether a named tool may be listed or executed. For example, an operator policy can expose the employee
tools to HR:

```yaml
version: "1.0"
defaults:
  effect: deny
policies:
  - name: hr_employee_tools
    effect: allow
    resources:
      - "tool:employee_*"
    actions:
      - "tool:list"
      - "tool:execute"
    subjects:
      groups:
        - hr
    priority: 20
```

This is a tool-name gate, not argument-level PBAC. A permitted call still passes `EmployeeToolkit`'s per-target scope
check. Granting `tool:employee_*` does not grant `ALL`; configure `scope_groups` separately if HR should receive
`DEPARTMENT` or another scope.

## Usage Examples

Register the wrapped tools with a bot or `ToolManager`; the execution path supplies the server-owned
`_permission_context` to each toolkit's pre-execution hook. Do not derive that context from model arguments or client
payload fields.

```python
from parrot.auth.session_profile import SessionProfileResolver
from parrot.tools.employee_toolkit import EmployeeToolkit
from parrot.tools.user_toolkit import UserToolkit

resolver = SessionProfileResolver()
tools = [
    *UserToolkit(resolver=resolver).get_tools(),
    *EmployeeToolkit(resolver=resolver).get_tools(),
]
```

The toolkits work even when the bot's `userdata` prompt layer is disabled. Sharing a resolver lets prompt rendering and
tools reuse the same task-local snapshot when the layer is enabled.

## Gotchas

- Missing identity/profile and backend failures return stable `status: unavailable` payloads rather than raw exceptions.
  Invalid bounds return `status: invalid`.
- Employee targets that are unknown and targets that exist but are out of scope both return the identical
  `status: forbidden`, `Employee not found or not accessible` response. Do not replace it with a revealing error.
- Employee list filtering happens before the 200-row cap, so even the `truncated` flag does not disclose hidden rows.
- An empty employee list carries `message` ("No managers visible within your access scope.", and the `colleagues` / `reports` variants). The text is the same whether the employee has none or the caller's scope hid them, so it does not disclose hidden employees, and an empty list does not mean the employee has none.
- Visibility for a list is resolved once per call: one `get_subordinates` lookup under `SUBORDINATES`, one `get_employee` lookup under `DEPARTMENT`, none under `ALL` / `SELF`. A backend failure there leaves only the caller's row.
- Tool output is saved in per-user conversation history until compaction. Treat directory and hierarchy results as
  persistent conversation data.
- Name-based construction of these core toolkits from a DB `tools` list is deferred. They have no replacement entry in
  `parrot_tools.TOOL_REGISTRY`; instantiate them in code and register `get_tools()`.

## Related

- [Session userdata](../security/session-userdata.md) — shared trusted identity and request snapshot.
- [PBAC guardrails](../security/pbac-guardrails.md) — tool-call policy enforcement.
- [Employee hierarchy tool migration](hierarchy_tool.md) — the old URL and Postgres backend replacement.
- [FEAT-999 migration](../migration/feat-999-session-userdata-hard-cut.md) — removed tool and KB mappings.
