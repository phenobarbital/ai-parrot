# TASK-6966: Scope all four coder prompts to their task files

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6964, TASK-6965
**Assigned-to**: unassigned

## Context

§3 M8 · File scoping. Import inside _build_codex_prompt before building the prompt to avoid eager dispatcher cycles.

TASK-6964 supplies load_project_conventions(files=). TASK-6965 supplies task_files_for_brief.

## Scope

**Ladder**: R7 · reuses `load_project_conventions` — verified: `packages/ai-parrot/src/parrot/flows/conventions.py:61`; `parse_task_files` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:207`; `re` (stdlib). Does NOT Exist a `files` parameter (query: `sed -n '61,65p' packages/ai-parrot/src/parrot/flows/conventions.py`) · est. ~75 LOC

- Scope CodexCodeDispatcher prompt rules.
- Scope LLMCodeDispatcher prompt rules.
- Scope GoogleAntigravityDispatcher prompt rules.
- Scope GoogleCodingDispatcher prompt rules.
- Regression cases for codex prompt scopes conventions by task files.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex.py` | MODIFY | Scope CodexCodeDispatcher prompt rules |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py` | MODIFY | Scope LLMCodeDispatcher prompt rules |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` | MODIFY | Scope GoogleAntigravityDispatcher prompt rules |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` | MODIFY | Scope GoogleCodingDispatcher prompt rules |
| `packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py` | MODIFY | Regression cases for codex prompt scopes conventions by task files |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from parrot.flows.dev_loop.sdd_coder.fidelity import task_files_for_brief
from pathlib import Path
from parrot.flows.dev_loop.dispatchers.google_antigravity import GoogleAntigravityDispatcher
from parrot.flows.dev_loop.dispatchers.llm import LLMCodeDispatcher
from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile
from parrot.flows.dev_loop.models import LLMCodeDispatchProfile
from parrot.flows.conventions import load_project_conventions
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex.py:643` · `CodexCodeDispatcher._build_codex_prompt` · `def _build_codex_prompt( self, profile: CodexCodeDispatchProfile, brief: BaseModel, output_model: Type[BaseModel], *, cwd: str = "", ) -> str:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py:1111` · `LLMCodeDispatcher._initial_messages` · `def _initial_messages( self, profile: LLMCodeDispatchProfile, brief: BaseModel, output_model: Type[BaseModel], *, cwd: str = "", ) -> List[Dict[str, Any]]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py:90` · `LLMCodeDispatcher` · `class LLMCodeDispatcher:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py:97` · `GoogleAntigravityDispatcher._initial_messages` · `def _initial_messages( self, profile: GoogleAntigravityDispatchProfile, brief: BaseModel, output_model: Type[BaseModel], *, cwd: str = "", ) -> List[Dict[str, Any]]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py:61` · `GoogleAntigravityDispatcher` · `class GoogleAntigravityDispatcher(LLMCodeDispatcher):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py:586` · `GoogleCodingDispatcher._build_agy_prompt` · `def _build_agy_prompt( self, profile: GoogleCodingDispatchProfile, brief: BaseModel, output_model: Type[BaseModel], *, cwd: str = "", ) -> str:`
- `packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py:13` · `_brief` · `def _brief() -> TaskScopedBrief:`
- `packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py:25` · `test_codex_prompt_carries_the_conventions` · `def test_codex_prompt_carries_the_conventions(tmp_path):`
- `packages/ai-parrot/src/parrot/flows/conventions.py:61` · `load_project_conventions` · `def load_project_conventions( cwd: str | os.PathLike[str] | None = None, *, names: Sequence[str] = CODER_RULE_NAMES, ) -> str:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/models/google_antigravity.py:12` · `GoogleAntigravityDispatchProfile` · `class GoogleAntigravityDispatchProfile(LLMCodeDispatchProfile):`
- `packages/ai-parrot/src/parrot/flows/dev_loop/models/llm.py:10` · `LLMCodeDispatchProfile` · `class LLMCodeDispatchProfile(BaseModel):`

### Does NOT Exist

- The dispatchers receive BaseModel and cwd, with no task Markdown. Claude reads host rules separately.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex.py#CodexCodeDispatcher._build_codex_prompt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher._initial_messages",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py#GoogleAntigravityDispatcher._initial_messages",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py#GoogleAntigravityDispatcher",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py#GoogleCodingDispatcher._build_agy_prompt",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py#_brief",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py#test_codex_prompt_carries_the_conventions",
    "sym:packages/ai-parrot/src/parrot/flows/conventions.py#load_project_conventions",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/models/google_antigravity.py#GoogleAntigravityDispatchProfile",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/models/llm.py#LLMCodeDispatchProfile"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Insert each local import at method entry. Replace only the indicated call, preserving the surrounding preamble and existing user/system message order.
2. Test Codex, Google Coding, local LLM and Antigravity remote_sync against the same marked rule and Svelte task. Remove the task file and confirm every section returns without markers.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex.py` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex.py:652` · occurrences: 1 (verified with `grep -Fc` for ``        conventions = load_project_conventions(cwd or None)``).

```python
        from parrot.flows.dev_loop.sdd_coder.fidelity import task_files_for_brief

        conventions = load_project_conventions(cwd or None, files=task_files_for_brief(brief, cwd))
# FILL IN: Insert each local import at method entry. Replace only the indicated call, preserving the surrounding preamble and existing user/system message order.
```

**Why** — Import inside _build_codex_prompt before building the prompt to avoid eager dispatcher cycles.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py:1161` · occurrences: 1 (verified with `grep -Fc` for ``load_project_conventions(cwd or None)``).

```python
        from parrot.flows.dev_loop.sdd_coder.fidelity import task_files_for_brief

                    f"{CONVENTIONS_PREAMBLE}\n{load_project_conventions(cwd or None, files=task_files_for_brief(brief, cwd))}"
# FILL IN: Insert each local import at method entry. Replace only the indicated call, preserving the surrounding preamble and existing user/system message order.
```

**Why** — Import inside _initial_messages before building the prompt to avoid eager dispatcher cycles.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py:137` · occurrences: 1 (verified with `grep -Fc` for ``load_project_conventions(cwd or None)``).

```python
        from parrot.flows.dev_loop.sdd_coder.fidelity import task_files_for_brief

            f"{CONVENTIONS_PREAMBLE}\n{load_project_conventions(cwd or None, files=task_files_for_brief(brief, cwd))}"
# FILL IN: Insert each local import at method entry. Replace only the indicated call, preserving the surrounding preamble and existing user/system message order.
```

**Why** — Import inside _initial_messages before building the prompt to avoid eager dispatcher cycles.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py:596` · occurrences: 1 (verified with `grep -Fc` for ``        conventions = load_project_conventions(cwd or None)``).

```python
        from parrot.flows.dev_loop.sdd_coder.fidelity import task_files_for_brief

        conventions = load_project_conventions(cwd or None, files=task_files_for_brief(brief, cwd))
# FILL IN: Insert each local import at method entry. Replace only the indicated call, preserving the surrounding preamble and existing user/system message order.
```

**Why** — Import inside _build_agy_prompt before building the prompt to avoid eager dispatcher cycles.

### `packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py` (MODIFY)

- `packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py:25` · occurrences: 1 (verified with `grep -Fc` for ``def test_codex_prompt_carries_the_conventions(tmp_path):``).

```python
from pathlib import Path
from parrot.flows.dev_loop.dispatchers.google_antigravity import GoogleAntigravityDispatcher
from parrot.flows.dev_loop.dispatchers.llm import LLMCodeDispatcher
from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile
from parrot.flows.dev_loop.models import LLMCodeDispatchProfile
# FILL IN: parameterize all four builders using _brief().model_copy(update={"task_file": ...}) and a real task table.

def test_codex_prompt_scopes_conventions_by_task_files(tmp_path: Path) -> None:
    """Codex prompt scopes conventions by task files."""
    # FILL IN: the codex prompt for a Svelte task has no Cython section
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `codex.py` — Scope CodexCodeDispatcher prompt rules. Follow M8 and the criteria below.
- [ ] `llm.py` — Scope LLMCodeDispatcher prompt rules. Follow M8 and the criteria below.
- [ ] `google_antigravity.py` — Scope GoogleAntigravityDispatcher prompt rules. Follow M8 and the criteria below.
- [ ] `google_coding.py` — Scope GoogleCodingDispatcher prompt rules. Follow M8 and the criteria below.
- [ ] `test_prompt_builders_conventions.py` — Regression cases for codex prompt scopes conventions by task files. Follow M8 and the criteria below.

## Acceptance Criteria

Covers: AC22

- [ ] The codex, llm, google_coding and google_antigravity prompts for a task carry only the sections that apply to the files listed in its task file; with no readable task file they carry every section.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py -q`

## Test Specification

- `test_codex_prompt_scopes_conventions_by_task_files` — the codex prompt for a Svelte task has no Cython section

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6966
- Feature: memory-design-standing
- Implementation SHA: 6fa4a99bdcba2dfc5c434e3c93029b50c0acfa5e
- Closed at (UTC): 2026-12-31T20:05:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 183s · Tokens: n/a |
