# TASK-6652: Company example: finance SQL function allowlist and result guards for finance and workforce

**Feature**: FEAT-1051 — google-client tech debt
**Spec**: `sdd/specs/google-client-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6651
**Assigned-to**: unassigned
**Discovered-from**: `issue:896097f250cf`
**Discovered-from**: `issue:d7f1206a0f5e`

---

## Context

Spec §1 P7 and §2 M6 (`issue:896097f250cf` remainder, `issue:d7f1206a0f5e`). The removed `CompanyPolicyExecutor` checked
results: row count within the policy `max_rows`, `tenant_id` of every finance row, workforce records inside the requested
employee, synthetic provenance. Today every guard of the example (`agents/ontology_agent_support/tools.py::company_guard_factories`,
repo-root `agents/` tree) checks arguments only. `31111f3f2a` already writes `LIMIT max_rows` into the finance SQL, but
`SELECT json_agg(f) FROM finance_actuals f` returns every tenant row packed into one row (d7f1206a0f5e), and
`query_to_xml(…)`, `dblink(…)` or `pg_read_file(…)` run SQL or read files the table confinement never parses.

Probes 2026-12-19 (sqlglot 30.30.0, main venv): the 19 allowlisted classes all exist; `And` / `Or` are `Func` **and**
`Connector` subclasses (so the check skips `exp.Connector`); the planned check accepts every query the existing company
tests use plus SUM / COUNT (incl. DISTINCT) / AVG / MIN / MAX / ROUND / DATE_TRUNC / COALESCE / EXTRACT / TO_CHAR / CAST /
`::` / CASE / FILTER / NULLIF / ABS / UPPER / LOWER / CURRENT_DATE / BETWEEN / IN / LIKE / `||`, and refuses json_agg, jsonb_agg,
array_agg, string_agg, xmlagg, json_object_agg, ARRAY(subquery), query_to_xml, pg_read_file, dblink, row_to_json, to_json
and EXISTS. `sql_name()` mangles acronyms (`J_S_O_N_ARRAY_AGG`); the postgres rendering up to the first `(` gives
`JSON_AGG` / `STRING_AGG` (spec rev 0.4). Fixture limits: largest department 1 employee, at most 1 labor record per kind
and employee, 8 finance rows per table, all `tenant_id = "demo-company"`; seed caps: employee_profile 1,
employees_by_department 100, labor_records 100, finance 100-1000.

Depends on TASK-6651 (`NamedGuard`, result guards in `PolicyGuardedTool`).

---

## Scope

**Ladder**: R6 · reuses `_cap_sql_rows` (`tools.py:147`), sqlglot (pinned `sqlglot>=30.1,<31`), `Principal.tenant_id`,
the `fetch_dataset` result keys (`shape.rows`, `data` / `sample_rows`, `complete`; `tools/dataset_manager/tool.py`
`_finish_fetch`) and `DemoWorkforceToolkit._result_metadata` (`synthetic`, `source == "demo_workforce"`) · est. ~90 LOC

- `_FINANCE_SQL_FUNCTIONS` (19 classes, Blueprint) and `_check_sql_functions(tree)`: every `tree.find_all(exp.Func)` node
  that is not an `exp.Connector` must be an instance of the allowlist, else
  `PermissionError("Access denied: SQL function <NAME> is not allowed in finance queries.")`. `exp.Anonymous` is never
  allowed. `_cap_sql_rows` calls it right after the `exp.Query` check, before any early return.
- `readonly_sql` returns `NamedGuard(arguments=_check, result=_check_rows)`. `_check_rows(kwargs, result)`: an error envelope
  (a dict with an `"error"` key) passes; a non-dict raises; `result["shape"]["rows"]` above `max_rows` raises; for every
  row of `data` (`sample_rows` when `complete` is false): a non-dict row, a `tenant_id` value different from
  `principal.tenant_id` (a row without the column, such as an aggregate, passes), or any `list` / `dict` cell value raises.
- New named guard `workforce_scope` (`max_rows = max(policy.max_rows …, default=1)`) returns `NamedGuard(result=_check)`.
  Records are the result, or `[result]` for a dict; each must be a dict with `synthetic is True` and
  `source == "demo_workforce"`, at most `max_rows` of them. When the call has an `employee_id` argument, every record's
  `employee_id` (when present) and every nested `records[*].employee_id` must equal it, and the nested records may number
  at most `max_rows`. Any violation raises `PermissionError`.
- `company.ontology.yaml`: `guards: [workforce_scope]` on the `employee_profile`, `employees_by_department` and
  `labor_records` grants (they are the only `DemoWorkforceToolkit` grants, so shared-grant compatibility holds).
- `test_company_named_guards` follows: the factory set gains `workforce_scope`; `readonly_sql = factories["readonly_sql"](…).arguments`.
- `finance-analysis/SKILL.md` (Spanish): one line naming the allowed SQL functions and saying row-packing aggregates are refused.
- `wiki/bots/agents/ontology-agent.md`: the finance function allowlist, the result checks and the read-only DSN role.

**NOT in scope**: core `guarded_tools.py` (TASK-6651); catalog / data-catalog function confinement (spec Non-Goals); the Jira
result checks of the old executor; `parrot_tools/demo_workforce.py`; any byte bound on results.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `agents/ontology_agent_support/tools.py` | MODIFY | allowlist + function check; finance and workforce result guards |
| `agents/ontology_agent/company.ontology.yaml` | MODIFY | `guards: [workforce_scope]` on 3 grants |
| `agents/ontology_agent/skills/finance-analysis/SKILL.md` | MODIFY | allowed-functions line |
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | MODIFY | follow `NamedGuard`; 3 new tests |
| `wiki/bots/agents/ontology-agent.md` | MODIFY | document allowlist, result checks, read-only DSN |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# agents/ontology_agent_support/tools.py:13-24 (already present)
import sqlglot
from sqlglot import exp
from parrot.knowledge.ontology.guarded_tools import GuardFactory, SourceUnavailable, ToolBuildRequest, ToolkitFactory  # :16-21, add NamedGuard
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import ToolGrant
# NamedGuard exists only after TASK-6651:
from parrot.knowledge.ontology.guarded_tools import NamedGuard
```

### Existing Signatures to Use
```python
# agents/ontology_agent_support/tools.py
def _cap_sql_rows(sql: str, max_rows: int) -> str: ...            # :147; parse at :150, exp.Query check :153-154, early return :158
def _validate_readonly_sql(sql: str) -> None: ...                  # :178
def company_guard_factories() -> dict[str, GuardFactory]: ...      # :241
    def _readonly_sql(grant, policies, principal) -> Callable[[dict[str, Any]], None]: ...   # :244 ("del grant, principal")
    def _jql_projects(grant, policies, principal) -> Callable[[dict[str, Any]], None]: ...   # :264
    return {"readonly_sql": _readonly_sql, "jql_projects": _jql_projects}                    # :293
# packages/ai-parrot/src/parrot/knowledge/ontology/principal.py:26  Principal.tenant_id
# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py _finish_fetch: result["shape"] = {"rows": n, "columns": m};
#   result["data"] + result["complete"] = True, or result["sample_rows"] + result["complete"] = False
# packages/ai-parrot-tools/src/parrot_tools/demo_workforce.py
_SOURCE = "demo_workforce"                                          # :14
async def employee_profile(self, employee_id: str) -> dict[str, Any]: ...            # :133 (dict with employee_id + provenance)
async def employees_by_department(self, department: str) -> list[dict[str, Any]]: ...  # :154 (list of employee dicts)
async def labor_records(self, employee_id, record_kind, start_date=None, end_date=None) -> dict[str, Any]: ...  # :180
    # {"status", "employee_id", "records": [record dicts with employee_id + provenance], **provenance}
def _result_metadata(record_kind: str, **values) -> dict[str, Any]: ...  # :279 adds record_kind, synthetic=True, source=_SOURCE
# agents/ontology_agent/company.ontology.yaml grants: employee_profile :111-112, employees_by_department :118-119,
#   labor_records :125-127 (principal_argument: employee_id)
# packages/ai-parrot/tests/bots/test_ontology_company_agent.py
def test_company_named_guards(monkeypatch: pytest.MonkeyPatch) -> None: ...   # :1109; set(factories) at :1119;
    # readonly_sql = factories["readonly_sql"](sql_grant, [finance_policy], principal) at :1135; reused through :1260
# helper _load_agent_module(monkeypatch) makes "ontology_agent_support" importable (used at :1111)
```

### Does NOT Exist
- No `_FINANCE_SQL_FUNCTIONS`, `_check_sql_functions`, finance result check, `workforce_scope` in the example.
- No `test_finance_sql_function_allowlist`, `test_finance_result_guard`, `test_workforce_result_guard`.
- `agents/` is NOT under `packages/ai-parrot/src/parrot/`; it is the repo-root agents tree.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "agents/ontology_agent_support/tools.py", "action": "MODIFY"},
    {"path": "agents/ontology_agent/company.ontology.yaml", "action": "MODIFY"},
    {"path": "agents/ontology_agent/skills/finance-analysis/SKILL.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_ontology_company_agent.py", "action": "MODIFY"},
    {"path": "wiki/bots/agents/ontology-agent.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:agents/ontology_agent_support/tools.py#_cap_sql_rows",
    "sym:agents/ontology_agent_support/tools.py#_validate_readonly_sql",
    "sym:agents/ontology_agent_support/tools.py#company_guard_factories",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/principal.py#Principal",
    "sym:packages/ai-parrot-tools/src/parrot_tools/demo_workforce.py#DemoWorkforceToolkit._result_metadata",
    "sym:packages/ai-parrot/tests/bots/test_ontology_company_agent.py#test_company_named_guards"
  ]
}
```

---

## Implementation Notes

- The result guards are defence in depth behind the argument-side guarantees (catalog confinement with the tenant filter,
  `principal_argument`, the LIMIT rewrite); never loosen any of those (spec §7).
- A disallowed function now fails a call that used to succeed; the SKILL.md line tells the model what is allowed.
- Every refusal message starts with `Access denied:` (the existing tests match on it).
- `NamedGuard` is a frozen dataclass from core; never return tuples.

---

## Implementation Blueprint

### Steps (in order)
1. Allowlist + `_check_sql_functions`, called from `_cap_sql_rows` — *why*: d7f1206a0f5e (row packing) and the
   function-borne reads.
2. `readonly_sql` returns a `NamedGuard` with the finance row check — *why*: 896097f250cf (tenant on rows, cap).
3. `workforce_scope` + YAML — *why*: 896097f250cf (employee boundary, provenance, cap).
4. Tests (update `test_company_named_guards` first), SKILL.md, wiki.

### `agents/ontology_agent_support/tools.py` (MODIFY)
```python
# INSERT after _JQL_MAX_DAYS (:62):
_FINANCE_SQL_FUNCTIONS: tuple[type[exp.Func], ...] = (
    exp.Sum, exp.Count, exp.Avg, exp.Min, exp.Max, exp.Round, exp.Abs, exp.Coalesce, exp.Nullif, exp.Cast,
    exp.Extract, exp.TimestampTrunc, exp.DateTrunc, exp.TimeToStr, exp.Upper, exp.Lower, exp.Case, exp.If,
    exp.CurrentDate,
)
"""SQL functions a finance summary may use; row-packing aggregates and file/remote readers are refused."""


def _check_sql_functions(tree: exp.Expression) -> None:
    """Refuse every SQL function outside the finance allowlist, including functions sqlglot does not model."""
    for node in tree.find_all(exp.Func):
        if isinstance(node, exp.Connector) or isinstance(node, _FINANCE_SQL_FUNCTIONS):
            continue  # AND / OR parse as Func subclasses
        if isinstance(node, exp.Anonymous):
            name = node.name
        else:
            name = node.sql(dialect="postgres").split("(", 1)[0].strip()
        raise PermissionError(f"Access denied: SQL function {name.upper()} is not allowed in finance queries.")

# _cap_sql_rows: INSERT after the "only read-only SELECT" raise (:154), before reading the LIMIT:
    _check_sql_functions(tree)

# _readonly_sql (:244): "del grant" only (principal is now used); return annotation NamedGuard; ADD next to _check:
        def _check_rows(kwargs: dict[str, Any], result: Any) -> None:
            del kwargs
            if isinstance(result, dict) and "error" in result:
                return
            if not isinstance(result, dict):
                raise PermissionError("Access denied: the finance result has an unexpected shape.")
            shape = result.get("shape")
            total = shape.get("rows") if isinstance(shape, dict) else None
            if isinstance(total, int) and total > max_rows:
                raise PermissionError(f"Access denied: the finance result exceeds the policy limit of {max_rows} rows.")
            rows = result.get("data") if result.get("complete") else result.get("sample_rows")
            for row in rows or []:
                if not isinstance(row, dict):
                    raise PermissionError("Access denied: the finance result has an unexpected row shape.")
                if "tenant_id" in row and row["tenant_id"] != principal.tenant_id:
                    raise PermissionError("Access denied: the finance result holds rows of another tenant.")
                if any(isinstance(value, (list, dict)) for value in row.values()):
                    raise PermissionError("Access denied: the finance result packs rows into one value.")

        return NamedGuard(arguments=_check, result=_check_rows)

# ADD a third factory inside company_guard_factories:
    def _workforce_scope(grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal) -> NamedGuard:
        del grant, principal
        max_rows = max((policy.max_rows for policy in policies), default=1)

        def _check(kwargs: dict[str, Any], result: Any) -> None:
            records = [result] if isinstance(result, dict) else result
            if not isinstance(records, list) or len(records) > max_rows:
                raise PermissionError(f"Access denied: the workforce result exceeds the policy limit of {max_rows} records.")
            employee_id = kwargs.get("employee_id")
            for record in records:
                if not isinstance(record, dict) or record.get("synthetic") is not True or record.get("source") != "demo_workforce":
                    raise PermissionError("Access denied: the workforce result lacks synthetic provenance.")
                if employee_id is not None and record.get("employee_id", employee_id) != employee_id:
                    raise PermissionError("Access denied: the workforce result crosses the requested employee.")
                nested = record.get("records")
                if nested is None:
                    continue
                if not isinstance(nested, list) or len(nested) > max_rows:
                    raise PermissionError(f"Access denied: the workforce result exceeds the policy limit of {max_rows} records.")
                if employee_id is not None and any(
                    not isinstance(item, dict) or item.get("employee_id") != employee_id for item in nested
                ):
                    raise PermissionError("Access denied: the workforce result crosses the requested employee.")

        return NamedGuard(result=_check)

    return {"readonly_sql": _readonly_sql, "jql_projects": _jql_projects, "workforce_scope": _workforce_scope}
# company_guard_factories docstring: name the three guards.
```

### `agents/ontology_agent/company.ontology.yaml` (MODIFY)
```yaml
# under each of the three DemoWorkforceToolkit grants (employee_profile, employees_by_department, labor_records):
        guards: [workforce_scope]
```

### `agents/ontology_agent/skills/finance-analysis/SKILL.md` (MODIFY)
```markdown
<!-- one line after "Solo se usan `finance_actuals` y `finance_budget` …" paragraph, in Spanish: -->
Funciones SQL permitidas: SUM, COUNT, AVG, MIN, MAX, ROUND, ABS, COALESCE, NULLIF, CAST, EXTRACT, DATE_TRUNC, TO_CHAR,
UPPER, LOWER, CASE y CURRENT_DATE; se rechazan las agregaciones que empaquetan filas (json_agg, array_agg, string_agg…)
y cualquier otra función.
```

### `wiki/bots/agents/ontology-agent.md` (MODIFY)
```markdown
<!-- "### Guard factories" (:113): after the code sample, add: -->
A factory may also return `NamedGuard(arguments=..., result=...)` to check the tool's result. The company example ships
`readonly_sql` (SELECT-only, a `LIMIT` at the policy cap, an allowlist of SQL functions that refuses row-packing aggregates
such as `json_agg` and every function sqlglot does not model; on the result, the row cap, the caller's `tenant_id` on every
row and no packed cells), `jql_projects` and `workforce_scope` (synthetic provenance, the requested employee, the row cap).
<!-- "## Gotchas": add one bullet -->
- **Connected finance needs a read-only role.** The table confinement does not parse what a function runs; the function
  allowlist is defence in depth, so `COMPANY_FINANCE_DSN` must still connect as a read-only role.
```

---

## Acceptance Criteria

- [ ] AC1 (spec AC15) The finance `readonly_sql` guard refuses every function outside `_FINANCE_SQL_FUNCTIONS`, including
      every `exp.Anonymous`, with an `Access denied` message naming the function.
- [ ] AC2 (spec AC16) A finance result whose `shape.rows` exceeds the cap, with a foreign `tenant_id`, or with a list/dict
      cell is refused; an error envelope passes unchanged.
- [ ] AC3 (spec AC17) `workforce_scope` refuses missing provenance, a crossed employee (top level or nested) and over-cap results.
- [ ] AC4 (spec AC18) `company.ontology.yaml` applies `workforce_scope` to the three workforce grants;
      `company_guard_factories()` returns `readonly_sql`, `jql_projects` and `workforce_scope`.
- [ ] AC5 (spec AC19) The existing company tests (demo and connected finance, labor, Jira guardrails) stay green.
- [ ] AC6 (spec AC20) SKILL.md names the allowed functions; the wiki page documents the allowlist, the result checks and the
      read-only DSN role.
- [ ] AC7 Every Validation Command passes; `ruff check` is clean on `tools.py` and the test file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_company_agent.py -q`
- `pytest packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py -q`
- `pytest packages/ai-parrot/tests/bots/test_ontology_turn_tools.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/bots/test_ontology_company_agent.py
# test_company_named_guards: assert set(factories) == {"readonly_sql", "jql_projects", "workforce_scope"} and
#   readonly_sql = factories["readonly_sql"](sql_grant, [finance_policy], principal).arguments

def test_finance_sql_function_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    """Plain aggregates pass; row-packing aggregates, file/remote readers and unmodelled functions are refused."""
    _load_agent_module(monkeypatch)
    from ontology_agent_support.tools import company_guard_factories
    # FILL IN: principal + finance_policy (max_rows=100) + sql_grant exactly as in test_company_named_guards
    readonly_sql = company_guard_factories()["readonly_sql"](sql_grant, [finance_policy], principal).arguments
    for sql in (
        "SELECT ROUND(SUM(amount), 2), COUNT(*), AVG(amount), MIN(amount), MAX(amount) FROM finance_actuals",
        "SELECT DATE_TRUNC('month', period_start), COALESCE(SUM(amount), 0) FROM finance_actuals GROUP BY 1",
        "SELECT EXTRACT(YEAR FROM period_start), TO_CHAR(period_start, 'YYYY-MM'), CAST(amount AS numeric) FROM finance_actuals",
        "SELECT CASE WHEN category = 'revenue' THEN amount ELSE 0 END FROM finance_actuals WHERE amount > 0 AND currency = 'EUR'",
        "SELECT SUM(amount) FILTER (WHERE category = 'revenue') FROM finance_actuals",
    ):
        readonly_sql({"sql": sql})
    for sql, name in (
        ("SELECT json_agg(f) FROM finance_actuals f", "JSON_AGG"),
        ("SELECT jsonb_agg(f) FROM finance_actuals f", "JSONB_AGG"),
        ("SELECT array_agg(amount) FROM finance_actuals", "ARRAY_AGG"),
        ("SELECT string_agg(account, ',') FROM finance_actuals", "STRING_AGG"),
        ("SELECT xmlagg(account) FROM finance_actuals", "XMLAGG"),
        ("SELECT json_object_agg(account, amount) FROM finance_actuals", "JSON_OBJECT_AGG"),
        ("SELECT ARRAY(SELECT amount FROM finance_actuals)", "ARRAY"),
        ("SELECT query_to_xml('select * from finance_actuals', true, true, '')", "QUERY_TO_XML"),
        ("SELECT pg_read_file('/etc/passwd')", "PG_READ_FILE"),
        ("SELECT * FROM dblink('host=x', 'select 1') AS t(a int)", "DBLINK"),
        ("SELECT row_to_json(f) FROM finance_actuals f", "ROW_TO_JSON"),
    ):
        with pytest.raises(PermissionError, match=f"Access denied: SQL function {name} "):
            readonly_sql({"sql": sql})


def test_finance_result_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Foreign tenant rows, rows above the cap and packed cells are refused; error envelopes and clean rows pass."""
    # FILL IN: same arrange, finance_policy with max_rows=3; check = factories["readonly_sql"](...).result
    check({}, {"error": "dataset unavailable"})
    check({}, {"shape": {"rows": 2, "columns": 2}, "complete": True,
               "data": [{"tenant_id": "demo-company", "amount": "1.00"}, {"period_start": "2026-01-01", "total": "2.00"}]})
    for bad in (
        "not a dict",
        {"shape": {"rows": 4, "columns": 1}, "complete": True, "data": []},
        {"shape": {"rows": 1, "columns": 2}, "complete": True, "data": [{"tenant_id": "other-company", "amount": "1.00"}]},
        {"shape": {"rows": 1, "columns": 1}, "complete": True, "data": [{"packed": [{"amount": "1.00"}]}]},
        {"shape": {"rows": 1, "columns": 1}, "complete": False, "sample_rows": [{"packed": {"amount": "1.00"}}]},
        {"shape": {"rows": 1, "columns": 1}, "complete": True, "data": ["row"]},
    ):
        with pytest.raises(PermissionError, match="Access denied"):
            check({}, bad)


def test_workforce_result_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing provenance, crossed employees (top level or nested) and over-cap results are refused."""
    # FILL IN: principal; an hr GraphPolicy with max_rows=2; grant = ToolGrant(toolkit="DemoWorkforceToolkit",
    #   method="labor_records", principal_argument="employee_id", guards=["workforce_scope"])
    named = company_guard_factories()["workforce_scope"](grant, [hr_policy], principal)
    assert named.arguments is None
    check = named.result
    meta = {"synthetic": True, "source": "demo_workforce"}
    check({"employee_id": "E001"}, {"employee_id": "E001", "status": "ok", **meta})
    check({"department": "Finance"}, [{"employee_id": "E001", **meta}, {"employee_id": "E002", **meta}])
    check({"employee_id": "E001"}, {"employee_id": "E001", "records": [{"employee_id": "E001", **meta}], **meta})
    for kwargs, bad in (
        ({"employee_id": "E001"}, {"employee_id": "E001", "status": "ok"}),
        ({"employee_id": "E001"}, {"employee_id": "E002", **meta}),
        ({"employee_id": "E001"}, {"employee_id": "E001", "records": [{"employee_id": "E002", **meta}], **meta}),
        ({"department": "Finance"}, [{"employee_id": f"E00{i}", **meta} for i in range(3)]),
        ({"employee_id": "E001"}, {"employee_id": "E001", "records": [{"employee_id": "E001", **meta}] * 3, **meta}),
        ({}, "not a record"),
    ):
        with pytest.raises(PermissionError, match="Access denied"):
            check(kwargs, bad)
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug google-client-tech-debt --feature-id FEAT-1051`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/google-client-tech-debt.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH` naming every changed
   `packages/*/src`; collect client-package tests from their package directory (spec §4 Validation Notes)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6652 google-client-tech-debt verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6652
- Feature: google-client-tech-debt
- Implementation SHA: 24dc15efbb47fd591ad0453912f0d51cd01883a7
- Closed at (UTC): 2026-12-20T18:36:18+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 349.8s · Tokens: n/a |
