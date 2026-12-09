---
title: "FEAT-999 session userdata migration"
summary: "Migrate from legacy user knowledge bases, tools, and the ArangoDB hierarchy in AI-Parrot 3.0."
---

# FEAT-999 session userdata migration

## Purpose

FEAT-999 is a hard cut for AI-Parrot 3.0.0. It removes the legacy prose user knowledge bases, single-action user and
employee tools, and the ArangoDB employee-hierarchy copy. There are no compatibility aliases. Applications must adopt
the request-scoped userdata layer, core toolkits, or Postgres hierarchy service as shown below.

## Public API

- [`UserdataConfig`, `SessionProfileResolver`](ref:parrot.auth.session_profile) — prompt enrichment and the shared request snapshot.
- [`UserToolkit`](ref:parrot.tools.user_toolkit) — authenticated-user profile and hierarchy tools.
- [`EmployeeToolkit`, `AccessScope`](ref:parrot.tools.employee_toolkit) — authorized queries about other employees.
- [`EmployeeHierarchyService`](ref:parrot.auth.hierarchy) — direct Postgres hierarchy access.

## Configuration & Parameters

| Removed entry point | Migration disposition |
|---|---|
| `parrot.stores.kb.user.UserInfo` | Enable `userdata` for prompt identity; use `UserToolkit` for detail on demand. |
| `parrot.stores.kb.user.UserProfileKB` | Enable `userdata`; the structured profile now comes from `SessionProfileResolver`/`UserInfoService`. |
| `parrot.stores.kb.user.SessionStateKB` | No framework replacement. Session state is application-owned; store and inject it through the application's normal session/context path. |
| `parrot.stores.kb.hierarchy.EmployeeHierarchyKB` and the `parrot.stores.kb.hierarchy` module | Use the optional userdata hierarchy summary, `UserToolkit`, or `EmployeeToolkit`; direct queries use `EmployeeHierarchyService`. |
| `parrot.tools.userinfo.UserinfoTool` and the `parrot.tools.userinfo` module | Use `UserToolkit`, especially `user_get_my_profile`. |
| `parrot_tools.employees.EmployeesTool` and the `parrot_tools.employees` module | Use `EmployeeToolkit` for target queries or `UserToolkit` for self queries. The old action enum is gone. |
| `parrot_tools.employees.EmployeeAction` | No direct replacement. Call one of the five explicit `employee_*` tools or five `user_*` tools instead of selecting an action argument. |
| `parrot_tools.employees.EmployeesToolArgsSchema` | No replacement schema. Each toolkit method exposes only the arguments for its operation. |
| `parrot.interfaces.hierarchy.Employee` | Use the frozen `parrot.auth.hierarchy.EmployeeRecord` model. |
| `parrot.interfaces.hierarchy.EmployeeHierarchyManager` and the `parrot.interfaces.hierarchy` module | Use `EmployeeHierarchyService`, which reads `EMPLOYEES_TABLE` in Postgres directly. |
| `parrot_tools.TOOL_REGISTRY["employees"]` | Removed without a replacement registry name. Instantiate the core toolkit and register `EmployeeToolkit().get_tools()`. |
| `examples/kb/hierarchy.py` | Removed. Use `EmployeeHierarchyService` directly or one of the authorized toolkits. |

`parrot.stores.kb.user.UserPreferences` is explicitly preserved. Continue importing and using it from the same module;
it is not session identity and was not replaced by userdata.

The old `EmployeeHierarchyManager.import_from_postgres` workflow and its ArangoDB hierarchy copy are removed. There is
no import or synchronization job. `EmployeeHierarchyService` reads active rows from `EMPLOYEES_TABLE` using
`default_dsn`, with optional `dsn` and validated `table` constructor overrides.

## Usage Examples

Replace legacy tool construction with the core toolkits:

```python
from parrot.auth.session_profile import SessionProfileResolver, UserdataConfig
from parrot.tools.employee_toolkit import EmployeeToolkit
from parrot.tools.user_toolkit import UserToolkit

userdata = UserdataConfig.coerce({"enabled": True, "hierarchy": True})
resolver = SessionProfileResolver()
tools = [
    *UserToolkit(resolver=resolver).get_tools(),
    *EmployeeToolkit(resolver=resolver).get_tools(),
]
```

For application code that needs the backend without LLM tools:

```python
from parrot.auth.hierarchy import EmployeeHierarchyService

hierarchy = EmployeeHierarchyService()
```

Pass `userdata` to the bot constructor and register `tools` through the bot's normal tool entry point. The framework
must receive trusted server identity through its permission/request context; `ask(user_id=...)` is not a migration path.

## Gotchas

- This is a major-version breaking change. Imports from the deleted module paths fail; no deprecation shim is provided.
- `UserPreferences` remains a Redis knowledge base, but session state formerly stored through `SessionStateKB` must now
  be owned by the application.
- The new hierarchy backend adds live Postgres load and does not cache or maintain an ArangoDB copy. Index active
  `associate_id` and `reports_to_associate_id` lookups as described in the session userdata guide.
- `EmployeeToolkit` adds per-target authorization that `EmployeesTool` did not have. PBAC still gates tool names, while
  the toolkit enforces `ALL`, `DEPARTMENT`, `SUBORDINATES`, or `SELF` for each employee argument.
- Name-based core-toolkit discovery from DB tool lists is deferred; construct both toolkits in code.

## Related

- [Session userdata](../security/session-userdata.md) — prompt configuration, identity, and Postgres operations.
- [User and employee toolkits](../tools/user-employee-toolkits.md) — constructors, tools, scopes, and result contracts.
- [Employee hierarchy tool migration](../tools/hierarchy_tool.md) — concise replacement guide at the legacy URL.
- [PBAC guardrails](../security/pbac-guardrails.md) — policy behavior around toolkit calls.
