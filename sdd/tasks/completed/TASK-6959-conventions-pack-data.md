# TASK-6959: Author the four packaged language packs

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

§3 M4 · Rule packs. Use only the generic Python content of .agent/rules/codebase-conventions.md so it transfers to other repositories.

Independent work on packages/ai-parrot/src/parrot/sdd/conventions/packs/python.yaml using the approved M4 contract.

## Scope

**Ladder**: R7 · reuses `yaml` (PyYAML) — `packages/ai-parrot/pyproject.toml:58`; `importlib.resources.files` — verified: `packages/ai-parrot/src/parrot/flows/conventions.py:57`. Does NOT Exist `parrot/sdd/conventions/` (query: `ls packages/ai-parrot/src/parrot/sdd`) · est. ~110 LOC

- Python language rules.
- Cython language rules.
- Rust (PyO3 + Maturin) language rules.
- TypeScript + Svelte language rules.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/conventions/packs/python.yaml` | CREATE | Python language rules |
| `packages/ai-parrot/src/parrot/sdd/conventions/packs/cython.yaml` | CREATE | Cython language rules |
| `packages/ai-parrot/src/parrot/sdd/conventions/packs/rust-pyo3.yaml` | CREATE | Rust (PyO3 + Maturin) language rules |
| `packages/ai-parrot/src/parrot/sdd/conventions/packs/svelte5-typescript.yaml` | CREATE | TypeScript + Svelte language rules |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
import yaml
```

### Existing Signatures to Use

No existing Python declaration needs an edit. Use the §3 interfaces and the dependencies listed above.

### Does NOT Exist

- There is no conventions pack directory or manifest entry for these packs. Leave project paths and policy to M12.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/conventions/packs/python.yaml",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/conventions/packs/cython.yaml",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/conventions/packs/rust-pyo3.yaml",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/conventions/packs/svelte5-typescript.yaml",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

### Steps (in order)

1. Read the four original language sections before migration. Split generic bullets into notes with globally distinct ids, single-line rules up to 160 characters and continuation bodies.
2. Use v1 and the signal sets below. Supply every Template default and double literal dollar signs so Svelte syntax survives a single substitution.
3. Check all four YAML mappings with yaml.safe_load and compare their contents to the source sections. Run the asset check to keep packs out of the install manifest.

### `packages/ai-parrot/src/parrot/sdd/conventions/packs/python.yaml` (CREATE)

```yaml
name: python
version: 1
title: Python
detect:
  signals: ["python"]
  any_files: []
applies_to: ["**/*.py"]
params: {"line_length": "120", "format_command": "black", "lint_command": "ruff check", "test_command": "pytest"}
notes:
  - id: python-style
    # FILL IN: Parameterize line length and format, lint and test commands. Keep documentation, typing, naming, resource handling and CPU guidance.
```

**Why** — Use only the generic Python content of .agent/rules/codebase-conventions.md so it transfers to other repositories.

### `packages/ai-parrot/src/parrot/sdd/conventions/packs/cython.yaml` (CREATE)

```yaml
name: cython
version: 1
title: Cython
detect:
  signals: ["cython"]
  any_files: []
applies_to: ["**/*.pyx", "**/*.pxd", "**/*.pxi"]
params: {}
notes:
  - id: cython-style
    # FILL IN: Preserve cimport, typed syntax, declaration files, setup.py builds and PEP 8.
```

**Why** — Use only the generic Cython content of .agent/rules/codebase-conventions.md so it transfers to other repositories.

### `packages/ai-parrot/src/parrot/sdd/conventions/packs/rust-pyo3.yaml` (CREATE)

```yaml
name: rust-pyo3
version: 1
title: Rust (PyO3 + Maturin)
detect:
  signals: ["rust", "pyo3"]
  any_files: []
applies_to: ["**/*.rs", "**/Cargo.toml"]
params: {}
notes:
  - id: rust-pyo3-style
    # FILL IN: Keep the five Rust bullets including Bound, PyResult, GIL guidance and the two test layers.
```

**Why** — Use only the generic Rust (PyO3 + Maturin) content of .agent/rules/codebase-conventions.md so it transfers to other repositories.

### `packages/ai-parrot/src/parrot/sdd/conventions/packs/svelte5-typescript.yaml` (CREATE)

```yaml
name: svelte5-typescript
version: 1
title: TypeScript + Svelte
detect:
  signals: ["svelte5", "typescript"]
  any_files: []
applies_to: ["**/*.svelte", "**/*.ts"]
params: {}
notes:
  - id: svelte5-typescript-style
    # FILL IN: Keep Svelte 5 runes and strict types. Escape literal $$state, $$derived, $$props, $$effect, $$lib and $$app in pack text only.
```

**Why** — Use only the generic TypeScript + Svelte content of .agent/rules/codebase-conventions.md so it transfers to other repositories.

### FILL IN checklist

- [ ] `python.yaml` — Python language rules. Follow M4 and the criteria below.
- [ ] `cython.yaml` — Cython language rules. Follow M4 and the criteria below.
- [ ] `rust-pyo3.yaml` — Rust (PyO3 + Maturin) language rules. Follow M4 and the criteria below.
- [ ] `svelte5-typescript.yaml` — TypeScript + Svelte language rules. Follow M4 and the criteria below.

## Acceptance Criteria

Covers: AC7, AC41

- [ ] Each named pack is safe YAML with a unique set of generic rules, the specified signals and globs, and defaults for all actual parameters.
- [ ] Svelte literals are escaped in both rules and bodies. No project-only policy or generated file enters the pack assets.

## Validation Commands

- `pytest tests/sdd_scripts/test_check_asset_sync.py::test_repo_assets_in_sync -q`

## Test Specification

Check all four YAML mappings with yaml.safe_load and compare their contents to the source sections. Run the asset check to keep packs out of the install manifest.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6959
- Feature: memory-design-standing
- Implementation SHA: 64cae5a08489cdb89de8a4550cb34296591fde8b
- Closed at (UTC): 2026-12-31T19:53:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 2 (1 codex gpt-5.6-luna, work adopted) · Duration: unknown · Tokens: n/a |
