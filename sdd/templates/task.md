# TASK-<NNN>: <Title>

**Feature**: FEAT-<NNN> — <Feature Title>
**Spec**: `sdd/specs/<feature-slug>.spec.md`
**Status**: pending
**Priority**: high | medium | low
**Estimated effort**: S (< 2h) | M (2-4h) | L (4-8h) | XL (> 8h)
**Depends-on**: TASK-<X>, TASK-<Y>   *(or "none")*
**Assigned-to**: unassigned

---

## Context

> Why this task exists. Its role in the broader feature.
> Reference the spec section it implements.
>
> Restate each necessary fact inline. Leave out customer names, email addresses and data rows.
> Keep each claim and its minimal sanitized evidence together.
> A local research path is optional audit information. Readers must be able to proceed without it.

---

## Scope

> Precisely what this task must implement. Nothing more.
> Use imperative language: "Implement X", "Add Y", "Refactor Z".

**Ladder**: <rung> · reuses <evidence> · est. <n> LOC   <!-- the module's row in the spec's §3 Necessity Ladder; omit when the spec has no table -->

- Implement ...
- Add ...
- Write tests for ...

**NOT in scope**: (list things that might seem related but belong to other tasks)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `parrot/path/to/new_file.py` | CREATE | Main implementation |
| `tests/unit/test_new_file.py` | CREATE | Unit tests |
| `parrot/path/to/existing.py` | MODIFY | Add import / register component |

> **Numbered migrations**: a `CREATE` path may carry one literal `<NNN>` in its **file name**
> (e.g. `migrations/<NNN>_add_users.sql`), matching ASCII digits (`[0-9]+`). The rest of the path stays exact: no globs
> (`*`, `?`, `[]`, `{}`), no `<NNN>` in a directory, no second `<NNN>`, never on `MODIFY`. Each placeholder covers at
> most one changed file, exact declarations win, and protected paths (`sdd/tasks/`, `sdd/ledger/`, `.claude/` agent
> config) stay refused. Serialize tasks that declare `<NNN>` in the same directory (`depends_on` or `parallel: false`).

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
<!-- Exact import statements. Use these VERBATIM — do not guess alternatives. -->
```python
from parrot.module import ClassName  # verified: parrot/module/__init__.py:NN
```

### Existing Signatures to Use
<!-- Classes/methods this task extends, calls, or integrates with.
     Include the file path and line number for each. -->
```python
# parrot/path/to/file.py:NN
class ExistingClass(BaseClass):
    attribute: Type  # line NN
    async def method(self, param: Type) -> ReturnType:  # line NN
```

### Does NOT Exist
<!-- Things the agent might assume exist but DO NOT. Prevents hallucination. -->
- ~~`parrot.module.NonExistentThing`~~ — does not exist
- ~~`ClassName.phantom_attribute`~~ — not a real attribute

---

## Complexity Contract

> **MANDATORY.** Declares the measurable targets and contract symbols used for
> deterministic complexity routing (FEAT-561) before any coder is dispatched.
> This is a declaration, not a hand-authored score — the evaluator computes
> classification from measured evidence, never from this section's prose.
> Legacy tasks without this section remain parseable but route conservatively
> (unknown symbol coverage requires the complex-task route until upgraded).
>
> `targets` MUST match the "Files to Create / Modify" table exactly after
> normalization (same paths, uppercase `"CREATE"` / `"MODIFY"` actions).
> `contract_symbols` MUST list every exact `sym:<repo-relative-path>#<qualname>`
> identifier the Codebase Contract above verified as an existing reference —
> use `[]` (not `null`) when there are none; `null` means legacy/unknown
> coverage and is only for tasks predating this section. Include **every** existing symbol the task edits, at the narrowest
> qualname: the method, not its class. Only symbols in a `MODIFY` file count towards the blast radius.

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "parrot/path/to/new_file.py",
      "action": "CREATE"
    },
    {
      "path": "parrot/path/to/existing.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:parrot/path/to/existing.py#ExistingClass"
  ]
}
```

---

## Delegation Contract

> **OPTIONAL.** Include this section ONLY when the task is
> delegation-eligible: the design is COMPLETE (every target file listed,
> every implementation block containing the already-decided code, no open
> questions), hashes were computed at `/sdd-task` time, and they are
> re-verified at execution time. `design_complete: true` is a declaration
> the author signs — the validator checks structure, the thinking model
> verifies semantics.
>
> **Remove this section entirely if the task is not delegation-eligible.**
> A task without it takes the normal implementation route, which is the
> default and is never a failure.

```json
{
  "schema_version": 1,
  "task_id": "TASK-<NNN>",
  "spec_path": "sdd/specs/<feature>.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "pkg/greeter.py",
      "action": "create",
      "expected_sha256": null,
      "planned_changes": "New module with greet()",
      "blocks": ["impl-greeter"]
    },
    {
      "path": "pkg/__init__.py",
      "action": "modify",
      "expected_sha256": "<sha256 — MUST BE REPLACED with the real digest>",
      "planned_changes": "Export greet",
      "blocks": ["impl-init"]
    }
  ],
  "references": [
    {
      "path": "pkg/__init__.py",
      "sha256": "<sha256 — MUST BE REPLACED with the real digest>",
      "start_line": 1,
      "end_line": 3,
      "purpose": "existing exports"
    }
  ],
  "implementation_blocks": ["impl-greeter", "impl-init"],
  "acceptance_criteria": ["pytest tests/test_greeter.py passes"],
  "validation_commands": [["pytest", "tests/test_greeter.py", "-q"]]
}
```

Compute every digest for real — the `<sha256 …>` placeholders above are
**rejected** by the validator as `invalid_packet`, which is the intended
safety net against shipping an unverified packet:

```bash
sha256sum pkg/__init__.py
# or, without coreutils:
python3 -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" pkg/__init__.py
```

A `create` target MUST have a block tagged with `path=<target>`; that block
IS the new file's content. A `modify` target's blocks describe the decided
edit and MUST carry `expected_sha256`.

```python id=impl-greeter path=pkg/greeter.py
def greet(name: str) -> str:
    """Return a greeting."""
    return f"hello {name}"
```

```python id=impl-init
# Apply to pkg/__init__.py: add after the existing imports
from .greeter import greet

__all__ = [*__all__, "greet"]
```

Block ids match `^[a-z0-9][a-z0-9._-]{0,63}$` and must be unique in the
file. Blocks must contain no placeholders (`...` on its own line, `TODO`,
`FIXME`, `XXX`, `<angle placeholders>`, `raise NotImplementedError`) — the
validator rejects them as `placeholder_code`.


## Implementation Notes

> Technical guidance for the executing agent.

### Pattern to Follow
```python
# Reference implementation pattern from existing code
# e.g. copy this structure from parrot/loaders/base.py
class ExistingPattern(AbstractBase):
    async def method(self) -> Result:
        ...
```

### Key Constraints
- Must be async throughout
- Use Pydantic for all data models
- Follow existing naming conventions in the module
- Add `self.logger` calls at key points

### References in Codebase
- `parrot/path/reference1.py` — pattern to follow
- `parrot/path/reference2.py` — integration point

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block below to its declared
> path nearly verbatim, then complete every `# FILL IN:` marker. Blocks were derived
> from the spec's Interface Skeletons and re-verified against the Codebase Contract
> above when this task was written. This is NOT the full implementation:
> business-logic branches, edge cases and test bodies are `FILL IN` stubs by design.
> Never change a signature, class name, or file path the blueprint fixes.

### Steps (in order)
1. <imperative step> — *why*: <one sentence>
2. <imperative step> — *why*: <one sentence>

### `parrot/path/to/new_file.py` (CREATE)
```python
"""<module docstring>."""
from __future__ import annotations

from parrot.module import ClassName  # verified: parrot/module/__init__.py:NN


class NewComponent(ClassName):
    """<one-line purpose>."""

    async def method(self, param: Type) -> ReturnType:
        """<what it returns and when it raises>."""
        self.logger.debug("method: %s", param)
        # FILL IN: <the exact decision left to you> — bounded by <constraint | AC-N>
        raise NotImplementedError
```
**Why this shape**: <2–4 sentences: which spec decision each block implements; what must NOT change>

### `parrot/path/to/existing.py` (MODIFY)
```python
# occurrences: <N> (verified: grep -c '<verbatim anchor line>' parrot/path/to/existing.py)
# AFTER — insert below `<verbatim anchor line>` (verified: parrot/path/to/existing.py:NN)
<new lines>
```
**Why**: <1–2 sentences>. If `<N>` > 1: replace the block above with
`# FILL IN: disambiguate — quote enough surrounding context (2–3 lines) to make the
anchor unique` instead of a bare one-line anchor.

### FILL IN checklist
- [ ] `new_file.py::NewComponent.method` — <decision>; bounded by <constraint | AC-N>

---

## Acceptance Criteria

Covers: AC1, AC3

<!-- Exactly one Covers line: replace the example with the spec §5 IDs this task owns, matching
     `acceptance_criteria` in the per-spec index. Several tasks may own one ID. Briefs and hotfixes omit it.
     The bullets below are this task's own definition of done, not the spec-level list; runnable commands
     belong in Validation Commands. -->

- [ ] Implementation complete per scope
- [ ] All tests pass: `pytest <test_path> -v`
- [ ] No linting errors from the linters the repository configures (e.g. `ruff check <path>` when it configures ruff)
- [ ] Imports work: `from parrot.<module> import <Component>`
- [ ] Criterion N

---

## Validation Commands

> Commands a registered test runner recognises — `pytest`, `vitest`, `cargo test`, `parrot e2e` or an
> `[extensions]` entry in `.parrot/test_runners.toml`. pytest: file-level only — no directories, no package roots.

- `pytest <tests>/path/test_module.py -q`
- `pytest <tests>/path/test_module.py::test_case -q`

---

## Test Specification

> Minimal test scaffold. The agent must make these pass.
> Add more tests as needed.

```python
# tests/unit/test_<module>.py
import pytest
from parrot.<module> import <Component>


@pytest.fixture
def component():
    return <Component>(config={...})


class Test<Component>:
    def test_initialization(self, component):
        """Component initializes with valid config."""
        assert component is not None

    def test_main_behavior(self, component):
        """Describe main expected behavior."""
        result = component.method(input)
        assert result == expected

    async def test_async_operation(self, component):
        """Test async operations."""
        result = await component.async_method(input)
        assert result.status == "success"

    def test_error_handling(self, component):
        """Component handles invalid input gracefully."""
        with pytest.raises(ValueError, match="expected message"):
            component.method(invalid_input)
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug <feature-slug> --feature-id FEAT-<NNN>`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/<feature-slug>.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/<feature-slug>.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-<NNN> <feature-slug> verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
