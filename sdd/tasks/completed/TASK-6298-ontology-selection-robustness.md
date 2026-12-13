# TASK-6298: Ontology selection robustness — today's date, blank arguments, decision discriminator

**Feature**: FEAT-1003 — Ontology agent and IntentRouterMixin fixes
**Spec**: `sdd/specs/ontology-intent-router-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Two defects in the ontology agent's selection step (spec §1 KI-1, KI-2; §3 Module 6; goal G4):
- **KI-1** — the selection prompt carries no current date, so "el mes pasado" resolved to 2023-10.
- **KI-2** — for Jira operations Gemini returns `clarification` together with `operation_id`, and empty
  strings for unused fields (`employee_id: ""`, `start_date: ""`). `CompanySelection`'s XOR validator
  and `CompanyArguments`' pattern/date types reject the whole selection, so the Operations chapter is
  unreachable.

The fix: add today's ISO date and a relative-period rule to the prompt; map blank strings to `None`
before `CompanyArguments` validation; give `CompanySelection` a required, first-declared
`decision: Literal["operation", "clarification"]` that keeps only the side it names. Authorization is
untouched (catalog membership, exact argument set, `AuthorizationChecker`).

---

## Scope

**Ladder**: R7 · reuses `CompanyArguments` / `CompanySelection` (`agents/ontology_agent_support/models.py:33`, `:53`); date from stdlib `datetime.date.today` (R3) · est. ~35 LOC

- Add `CompanyArguments._blank_strings_to_none` (`mode="before"`).
- Rewrite `CompanySelection`: `decision` declared first, `operation_id`/`clarification` default `None`,
  `_validate_decision` replaces `_validate_operation_xor_clarification`.
- Add `from datetime import date` and three prompt lines to `_select_operation`.
- Add `decision=` to every `CompanySelection(...)` in the two ontology test files and rewrite the XOR
  assertions at `test_ontology_company_policy.py:83-94` for the new contract.
- Add the M6 tests from spec §4.

**NOT in scope**:
- The agent constructor, `PromptBuilder`, `extra_rag_rules` (TASK-6301 edits the same file afterwards).
- `_selection_arguments_complete`, `_ARGUMENT_CONTRACTS`, policies, the executor — unchanged.
- The workforce fixture (TASK-6299).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `agents/ontology_agent_support/models.py` | MODIFY | blank-string validator; `CompanySelection.decision` |
| `agents/ontology_agent.py` | MODIFY | `date` import; today's date + relative-period + decision lines in the selection prompt |
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | MODIFY | `decision=` in 11 selections; `test_selection_prompt_has_today`, `test_recorded_jira_payload_parses` |
| `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` | MODIFY | `decision=` in 11 selections; new-contract assertions; `test_arguments_blank_strings_become_none`, `test_selection_decision_discriminator` |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` @ `21c7341b19` on 2026-12-09.

### Verified Imports
```python
from typing import Any, Literal  # verified: agents/ontology_agent_support/models.py:7
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator  # verified: models.py:9
from datetime import date  # stdlib; models.py:5 already imports it; ontology_agent.py does NOT yet (add after line 7)
from ontology_agent_support.models import CompanyAgentConfig, CompanyPolicy, CompanySelection  # verified: agents/ontology_agent.py:36
```

### Existing Signatures to Use
```python
# agents/ontology_agent_support/models.py
class CompanyArguments(BaseModel):   # line 33; model_config extra="forbid" (36)
    employee_id: str | None = Field(default=None, pattern=r"^E[0-9]{3}$")   # 38
    department: str | None = None; start_date: date | None = None; end_date: date | None = None; project: str | None = None
    record_kind: Literal["contracts", "time_entries", "leave_balances", "absences"] | None = None   # 43
    @model_validator(mode="after")
    def _validate_date_range(self) -> "CompanyArguments":   # 45-50
class CompanySelection(BaseModel):   # line 53 — operation_id: str | None (58), arguments: CompanyArguments (59), clarification: str | None (60)
    @model_validator(mode="after")
    def _validate_operation_xor_clarification(self) -> "CompanySelection":   # 62-71 — replaced by this task

# agents/ontology_agent.py
from contextvars import ContextVar   # line 7
class CompanyOntologyAgent(IntentRouterMixin, OntologyRAGMixin, BasicAgent):   # line 64
async def _select_operation(self, query: str, policies: dict[str, CompanyPolicy]) -> CompanySelection | None:  # line 417; prompt 429-435
    # result = await self.get_client().invoke(prompt, output_type=CompanySelection, use_tools=False)   436-441
@staticmethod
def _selection_arguments_complete(selection: CompanySelection) -> bool:   # line 449 — model_dump(mode="json", exclude_none=True)

# Tests
# test_ontology_company_agent.py: _load_agent_module(monkeypatch) line 24; _SelectionClient line 41 (self.invoke = AsyncMock(...),
#   records prompts via invoke.await_args); _configured_agent(tmp_path, monkeypatch) line 100; CompanySelection( at
#   129,158,168,178,188,231,239,257,293,323,328; test_four_chapters_end_to_end line 150
# test_ontology_company_policy.py: _load_support(monkeypatch) → (bootstrap, models) line 38; test_company_models_and_assets line 57;
#   CompanySelection( at 83,89,355,369,404,431,447,541,693,781,825
```

### Does NOT Exist
- ~~`CompanySelection.decision`~~ — created by this task.
- ~~`CompanySelection._validate_decision` / `CompanyArguments._blank_strings_to_none`~~ — created by this task.
- ~~a `today` / `current_date` argument on `_select_operation`~~ — the date is read inside the method.
- ~~`CompanySelection(...)` constructions outside the two test files~~ — `grep -rn 'CompanySelection(' agents packages/*/src examples` finds only the class definition.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "agents/ontology_agent_support/models.py", "action": "MODIFY"},
    {"path": "agents/ontology_agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_ontology_company_agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_ontology_company_policy.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:agents/ontology_agent_support/models.py#CompanyArguments",
    "sym:agents/ontology_agent_support/models.py#CompanySelection",
    "sym:agents/ontology_agent_support/models.py#CompanySelection._validate_operation_xor_clarification",
    "sym:agents/ontology_agent.py#CompanyOntologyAgent._select_operation",
    "sym:agents/ontology_agent.py#CompanyOntologyAgent._selection_arguments_complete"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `decision` MUST be the first declared field: structured output then makes the model commit to a side
  before filling the others.
- `model_config = ConfigDict(extra="forbid")` stays on both models (AC15: extra fields still fail).
- Blank-string mapping is `mode="before"`, dict input only, strings only; non-blank invalid values still
  fail (`employee_id="employee-1"`, AC14).
- Recorded Gemini payload (spec §4, AC16) — use verbatim in `test_recorded_jira_payload_parses`:
  ```python
  RECORDED_JIRA_SELECTION = {
      "decision": "operation",
      "operation_id": "jira_count_by_status",
      "arguments": {"project": "DEMO", "start_date": "2026-01-01", "end_date": "2026-01-31",
                    "employee_id": "", "department": "", "record_kind": None},
      "clarification": "Contaré las incidencias por estado del proyecto DEMO en enero de 2026.",
  }
  ```

---

## Implementation Blueprint

### Steps (in order)
1. Edit `models.py` — *why*: the validators are the root of KI-2.
2. Edit the prompt in `ontology_agent.py` — *why*: KI-1; the decision line tells the model about the new field.
3. Add `decision=` to all 22 test constructions, then rewrite `test_ontology_company_policy.py:83-94` — *why*: `decision` is required.
4. Add the four new tests and run both files — *why*: AC13–AC16.

### `agents/ontology_agent_support/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    record_kind: Literal["contracts", "time_entries", "leave_balances", "absences"] | None = None' agents/ontology_agent_support/models.py)
# AFTER — insert below that line (verified: models.py:43), before `    @model_validator(mode="after")` of _validate_date_range:

    @model_validator(mode="before")
    @classmethod
    def _blank_strings_to_none(cls, data: Any) -> Any:
        """Map str values that are empty after strip() to None (dict input only).

        Everything else passes through to the existing field validation unchanged.
        """
        if not isinstance(data, dict):
            return data
        return {key: None if isinstance(value, str) and not value.strip() else value for key, value in data.items()}
```
```python
# occurrences: 1 (verified: grep -c 'class CompanySelection(BaseModel):' agents/ontology_agent_support/models.py)
# REPLACE the whole class (models.py:53-71, `class CompanySelection(BaseModel):` through `return self`) with:
class CompanySelection(BaseModel):
    """One catalog operation or a clarification, chosen explicitly by ``decision``."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["operation", "clarification"]
    operation_id: str | None = None
    arguments: CompanyArguments
    clarification: str | None = None

    @model_validator(mode="after")
    def _validate_decision(self) -> "CompanySelection":
        """Keep only the side ``decision`` names; reject an empty named side."""
        operation_id = self.operation_id.strip() if self.operation_id is not None else ""
        clarification = self.clarification.strip() if self.clarification is not None else ""
        if self.decision == "operation":
            if not operation_id:
                raise ValueError("decision 'operation' requires a non-empty operation_id")
            self.operation_id, self.clarification = operation_id, None
        else:
            if not clarification:
                raise ValueError("decision 'clarification' requires a non-empty clarification")
            self.operation_id, self.clarification = None, clarification
        return self
```
**Why this shape**: fixed by the spec §3 Module 6 skeleton. A stray `clarification` next to an
`operation` decision is discarded (KI-2), while a real clarification is still a clarification (guard rail X1).

### `agents/ontology_agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from contextvars import ContextVar' agents/ontology_agent.py)
# AFTER — insert below `from contextvars import ContextVar` (verified: ontology_agent.py:7):
from datetime import date
```
```python
# occurrences: 1 (verified: grep -c 'Never derive identity or roles from the query.' agents/ontology_agent.py)
# AFTER — insert below the line ending `... Never derive identity or roles from the query.\n"` (verified: ontology_agent.py:432),
#   before `f"Authorized catalog:\n{chr(10).join(catalog_lines)}\n"` (433):
            "Set decision to 'operation' or 'clarification'.\n"
            f"Today's date: {date.today().isoformat()}.\n"
            "Resolve relative periods (this month, last month, yesterday) against today's date; "
            "never assume a year the query neither states nor implies relative to today.\n"
```
**Why**: the wording is fixed by the spec (§3 Module 6); AC13 asserts the ISO date and the rule are present.

### Test files (MODIFY)
```python
# test_ontology_company_agent.py — 11 constructions (lines 129,158,168,178,188,231,239,257,293,323,328)
# test_ontology_company_policy.py — 11 constructions (lines 83,89,355,369,404,431,447,541,693,781,825)
# FILL IN: add decision="operation" where operation_id is a non-empty string, decision="clarification" otherwise
#   — bounded by AC15 (decision is required)
# FILL IN: test_ontology_company_policy.py:83-94 — the "both sides set raises" case no longer raises with
#   decision="operation"; rewrite it to: missing decision raises; decision="operation" with operation_id="" raises;
#   the `invented=True` case still raises (give it a valid decision so it fails ONLY on the extra field) — bounded by AC15
```
```python
# New tests — FILL IN bodies, bounded by the AC named:
# test_ontology_company_agent.py:
async def test_selection_prompt_has_today(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded invoke() prompt carries today's ISO date and the relative-period rule (AC13)."""
    ...

def test_recorded_jira_payload_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded Gemini Jira payload validates and _selection_arguments_complete is True (AC16)."""
    ...

# test_ontology_company_policy.py:
def test_arguments_blank_strings_become_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """employee_id="" and start_date="  " → None; employee_id="employee-1" still fails (AC14)."""
    ...

def test_selection_decision_discriminator(monkeypatch: pytest.MonkeyPatch) -> None:
    """operation + stray clarification → clarification None; clarification + operation_id → operation_id None;
    empty named side fails; missing decision fails; extra field fails (AC15)."""
    ...
```
**Why**: `test_four_chapters_end_to_end` (the FEAT-998 integration test) keeps its flow with `decision`
added — spec §4 Integration Tests.

### FILL IN checklist
- [ ] 22 `CompanySelection(...)` constructions gain the right `decision`; bounded by AC15
- [ ] `test_ontology_company_policy.py:83-94` rewritten for the new contract; bounded by AC15
- [ ] Four new test bodies; bounded by AC13–AC16

---

## Acceptance Criteria

- [ ] AC13 — the selection prompt contains today's ISO date and the relative-period rule.
- [ ] AC14 — `CompanyArguments` turns blank strings into `None` before validation; non-blank invalid values still fail.
- [ ] AC15 — `CompanySelection` requires `decision`, keeps only the side it names, rejects an empty named
      side, and still forbids extra fields.
- [ ] AC16 — the recorded Jira payload parses into a complete selection.
- [ ] Both ontology test files pass; `ruff check` clean on the four files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_company_agent.py -q`
- `pytest packages/ai-parrot/tests/bots/test_ontology_company_policy.py -q`

---

## Test Specification

Spec §4 rows for M6: `test_selection_prompt_has_today`, `test_arguments_blank_strings_become_none`,
`test_selection_decision_discriminator`, `test_recorded_jira_payload_parses`; updated
`test_four_chapters_end_to_end`. Note (FEAT-998): `test_ontology_company_policy` resolves
`plugins/tools/nextstop/employee.py` from the local checkout — if it fails on that import in a worktree,
record it in the Completion Note as the known environment dependency (spec Non-Goals), not as a defect.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug ontology-intent-router-fixes --feature-id FEAT-1003`).
2. Run tests with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src`;
   the tests add `agents/` to `sys.path` themselves.
3. Commit only the four listed files; close with `parrot sdd task close TASK-6298 ontology-intent-router-fixes verified`.

---

## Completion Note


- Task: TASK-6298
- Feature: ontology-intent-router-fixes
- Implementation SHA: 6e89c4586526e66acbfa0b0aaad261196d8374cb
- Closed at (UTC): 2026-12-09T19:13:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 192s · Tokens: n/a |
