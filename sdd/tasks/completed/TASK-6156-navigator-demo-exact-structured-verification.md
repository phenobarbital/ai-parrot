# TASK-6156: Navigator graph demo — verify an exact, structured list of people

**Feature**: FEAT-978 — Schema graph — FEAT-938 review gaps: SQL subset, column rights, legacy origin, demo and search_path proof
**Spec**: `sdd/specs/schema-graph-runtime-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

**Discovered-from**: `issue:da8bcf2c5f6c`

---

## Context

The Navigator graph demo reports "verified" when every expected name occurs at least as often as listed in the
free-text answer (`_contains_expected`, `navigator_graph_agent.py:99`): extra people pass and `"Alex Smithson"`
counts as `"Alex Smith"` (`issue:da8bcf2c5f6c` item 4). Implements spec §3 Module 4, rule **R-D1**.

---

## Scope

**Ladder**: R2 · reuses `Counter` (`navigator_graph_agent.py:23`) and `DatabaseAgent.ask(structured_output=...)` · est. ~30 LOC

- Add a demo-local pydantic model `_AccessAnswer` and ask for it with `structured_output=_AccessAnswer`.
- Replace `_contains_expected` with an exact multiset check on `answer.explicit`.
- Print the structured answer as JSON (or the raw output when there is none).
- Update `_Boundary` and `test_demo_main_reports_only_verified_success`; add the `extra-person`, `substring` and
  `missing-structured-output` cases.

**NOT in scope**: the prompt text (`_DOMAIN_PROMPT`); verifying the implicit (superuser) list; any change to
`DatabaseAgent`, the graph runtime or other demos.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/examples/database/navigator_graph_agent.py` | MODIFY | `_AccessAnswer`, structured ask, exact check |
| `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py` | MODIFY | `_Boundary` and the parametrized demo test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from collections import Counter            # navigator_graph_agent.py:23 (already imported)
from pydantic import BaseModel             # pydantic v2 is a core dependency; not yet imported in the demo
```

### Existing Signatures to Use
```python
# packages/ai-parrot/examples/database/navigator_graph_agent.py
_DOMAIN_PROMPT = """..."""        # :45 — asks for explicit access and, separately, implicit (superuser) access
def _contains_expected(answer: str, expected: tuple[str, ...]) -> bool  # :99-101 — to be removed
def _host_expectations(payload) -> tuple[int, tuple[str, ...]]          # :79 — expected_people tuple
async def main() -> None:                                               # :146
    # :176 runtime = GraphQueryRuntime(...); :177 agent = DatabaseAgent(...)
    # :185 response = await agent.ask(prompt)
    # :186 answer = str(response.output)
    # :187 sys.stdout.write(f"{answer}\n")
    # :188-193 if not expected: warning / elif blocking or not _contains_expected(answer, expected): failed / else info

# packages/ai-parrot/src/parrot/models/responses.py
class AIMessage:   # output: Any (:99); structured_output: Optional[Any] (:191)
# packages/ai-parrot/src/parrot/bots/database/agent.py
class DatabaseAgent:
    async def ask(self, question, ..., structured_output: Optional[Any] = None, ...)  # :598; graph mode forwards it (:643)

# packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py
def _load_demo(name: str) -> ModuleType          # :503
class _Boundary:                                 # :527
    def __init__(self, answer: str, *, failures=None, error=None) -> None   # :530; self.prompts (:534)
    # nested Agent.ask(self, prompt: str) -> SimpleNamespace  (:560) returns SimpleNamespace(output=boundary.answer) (:562)
def _host_policy(tmp_path, **extra) -> Path      # :572
async def test_demo_main_reports_only_verified_success(tmp_path, monkeypatch, caplog, capsys, answer, build, expected, outcome)  # :609, parametrize :597-608
```

### Does NOT Exist
- ~~`_AccessAnswer`~~ — new in this task (demo-local).
- ~~`expected_superusers`~~ — not added (spec non-goal).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/examples/database/navigator_graph_agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/database/agent.py#DatabaseAgent.ask"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Fail closed: no structured answer, a clarification, any blocking failure or any multiset difference → NOT verified,
  exit 1 when `expected_people` is configured.
- Logs never contain names or exception messages (the test asserts `"Alex Smith" not in logged` and
  `"secret detail" not in logged`).
- Keep `test_demo_prompt_has_no_schema_shortcuts` green (prompt unchanged).

---

## Implementation Blueprint

### `navigator_graph_agent.py` (MODIFY)
```python
# occurrences: 1 (verified: :27)
# BEFORE — insert above `from parrot.bots.database import DatabaseAgent` (third-party import, own group):
from pydantic import BaseModel

```
```python
# occurrences: 1 (verified: :99-101)
# REPLACE the whole `_contains_expected` function with:
class _AccessAnswer(BaseModel):
    """Structured final answer: people with explicit access, implicit (superuser) access, or a clarification."""

    explicit: list[str]
    implicit: list[str]
    clarification: str | None = None


def _structured_answer(response: Any) -> _AccessAnswer | None:
    """Return the agent's structured answer, or None when the provider produced none."""
    for value in (getattr(response, "structured_output", None), getattr(response, "output", None)):
        if isinstance(value, _AccessAnswer):
            return value
    return None


def _matches_expected(answer: _AccessAnswer, expected: tuple[str, ...]) -> bool:
    """Require exactly the expected people: no extra, missing, merged or partial names, and no clarification."""
    return (
        bool(expected)
        and answer.clarification is None
        and Counter(name.strip() for name in answer.explicit) == Counter(expected)
    )
```
```python
# occurrences: 1 each (verified: :185-187, :190)
# REPLACE:
        response = await agent.ask(prompt)
        answer = str(response.output)
        sys.stdout.write(f"{answer}\n")
# WITH:
        response = await agent.ask(prompt, structured_output=_AccessAnswer)
        answer = _structured_answer(response)
        sys.stdout.write(f"{answer.model_dump_json() if answer is not None else response.output}\n")
# REPLACE:
        elif blocking or not _contains_expected(answer, expected):
# WITH:
        elif blocking or answer is None or not _matches_expected(answer, expected):
```
Update `main`'s docstring "Raises:" line to "… does not list exactly the operator's expected people".

### `test_graph_navigator.py` (MODIFY)
```python
# occurrences: 1 (verified: :530) — REPLACE the __init__ signature line with:
    def __init__(self, answer: Any, *, failures: dict[str, str] | None = None, error: Exception | None = None) -> None:
# occurrences: 1 (verified: :534) — AFTER `        self.prompts: list[str] = []` insert:
        self.ask_options: list[dict[str, Any]] = []
# occurrences: 1 (verified: :560-562) — REPLACE the nested ask with:
            async def ask(self, prompt: str, **options: Any) -> SimpleNamespace:
                boundary.prompts.append(prompt)
                boundary.ask_options.append(options)
                structured = None if isinstance(boundary.answer, str) else boundary.answer
                return SimpleNamespace(output=boundary.answer, structured_output=structured)
```
```python
# REPLACE the parametrize block (:597-608) with:
@pytest.mark.parametrize(
    ("answer", "build", "expected", "outcome"),
    [
        ({"explicit": ["Alex Smith", "Alex Smith", "Jamie Doe"]}, {}, True, "verified"),
        ({"explicit": [], "clarification": "Which program do you mean?"}, {}, True, "failed"),
        ({"explicit": ["Alex Smith", "Jamie Doe"]}, {}, True, "failed"),
        ({"explicit": ["Alex Smith", "Alex Smith", "Jamie Doe", "Mallory Root"]}, {}, True, "failed"),
        ({"explicit": ["Alex Smithson", "Alex Smith", "Jamie Doe"]}, {}, True, "failed"),
        ("Alex Smith; Alex Smith; Jamie Doe", {}, True, "failed"),
        ({"explicit": ["Alex Smith", "Alex Smith", "Jamie Doe"]}, {"failures": {"view": "permission_denied"}}, True, "failed"),
        (None, {"error": GraphError("adapter_failed", "secret detail")}, True, "failed"),
        ({"explicit": [], "clarification": "Which program do you mean?"}, {}, False, "unverified"),
    ],
    ids=[
        "verified", "clarification", "merged-names", "extra-person", "substring",
        "missing-structured-output", "incomplete-scan", "build-error", "no-expectation",
    ],
)
```
In the test body (signature: change `answer: str` to `answer: Any`):
- after `demo = _load_demo(...)`: `payload = demo._AccessAnswer(implicit=[], **answer) if isinstance(answer, dict) else answer`
  and `boundary = _Boundary(payload, **build)`.
- keep the outcome/exit and logging assertions unchanged.
- replace the final block with:
```python
    if "error" not in build:
        # FILL IN: out = capsys.readouterr().out; for a structured payload assert
        #          json.loads(out.strip().splitlines()[-1])["explicit"] == answer["explicit"]; for a text payload
        #          assert answer in out; assert "mso_jobs" in boundary.prompts[0] and
        #          boundary.ask_options[0]["structured_output"] is demo._AccessAnswer — bounded by AC8
```
(Wrap long lines to 120 columns.)

### FILL IN checklist
- [ ] final stdout/ask-options assertions — bounded by AC8.

---

## Acceptance Criteria

- [ ] "verified" only for an exact multiset match of `explicit` with `expected_people` and no clarification (spec AC8).
- [ ] Extra person, substring name, missing structured output, clarification, blocking failure and build error each exit 1 (AC8).
- [ ] Logs carry no names; the prompt text is unchanged.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py -q`

---

## Test Specification

```python
# test_graph_navigator.py
# - test_demo_main_reports_only_verified_success (existing; nine cases, structured payloads)
# - test_demo_prompt_has_no_schema_shortcuts (existing; unchanged)
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-runtime-fixes --feature-id FEAT-978`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/schema-graph-runtime-fixes.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** from the Implementation Blueprint, completing every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH` set to every `packages/*/src` of the worktree
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6156 schema-graph-runtime-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6156
- Feature: schema-graph-runtime-fixes
- Implementation SHA: 52261cb533faded44c68b67339c5d6f9fa86cb21
- Closed at (UTC): 2026-12-05T21:41:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 221.7s · Tokens: n/a |
