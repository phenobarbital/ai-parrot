# TASK-6979: Generate and commit the three conventions copies and receipt

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6975, TASK-6976, TASK-6977, TASK-6978, TASK-6974, TASK-6967, TASK-6964, TASK-6966
**Assigned-to**: unassigned

## Context

§3 M12 · ai-parrot migration. Use the CLI to generate the entire file so there is no hand-built ordering.

TASK-6975 supplies the stack note files consumed by the index and migration. TASK-6976 supplies the tooling note files consumed by the index and migration. TASK-6977 supplies the reuse note files consumed by the index and migration. TASK-6978 supplies the layout note files consumed by the index and migration. TASK-6974 supplies --regenerate-conventions for the isolated migration. TASK-6967 supplies standing index and lint. TASK-6964 supplies marker removal and shared test_conventions.py. TASK-6966 supplies M8 prompt integration for the real migrated rules. The receipt, three rules and checkpoint inputs must move together. Run the isolated regeneration alone.

## Scope

**Ladder**: R7 · reuses the generator (M7) and the lint (M9). Does NOT Exist `sdd/standing/` (query: `ls sdd`) · est. ~0 LOC

- Generate the complete project index.
- Point generation at the package copy.
- Correct only the outdated TID251 comment.
- Replace the whole file from one installer render.
- Replace the whole file from one installer render.
- Replace the whole file from one installer render.
- Merge exactly the three generated hashes and selected packs.
- Update only the package fallback assertion.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/standing/INDEX.md` | CREATE | Generate the complete project index |
| `sdd/config.json` | MODIFY | Point generation at the package copy |
| `ruff.toml` | MODIFY | Correct only the outdated TID251 comment |
| `.agent/rules/codebase-conventions.md` | MODIFY | Replace the whole file from one installer render |
| `.claude/rules/codebase-conventions.md` | MODIFY | Replace the whole file from one installer render |
| `packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md` | MODIFY | Replace the whole file from one installer render |
| `sdd/.sdd-installed.json` | MODIFY | Merge exactly the three generated hashes and selected packs |
| `packages/ai-parrot/tests/flows/test_conventions.py` | MODIFY | Update only the package fallback assertion |
| `tests/sdd_scripts/test_necessity_ladder_contract.py` | MODIFY | Added during review: drop the section-order assertion (see the note below) |

> **Added during review (approved by Jesus Lara).** This row was not in the task as planned. The spec (§7)
> makes the rendered sections alphabetical, so the assertion that "Reuse first" comes before
> "Repository layout" failed after the render. Review fix `1de368c711` removes that one assertion.

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

No new imports. Use the existing file context and the listed commands.

### Existing Signatures to Use

- `packages/ai-parrot/tests/flows/test_conventions.py:43` · `test_conventions_without_cwd_use_package_copy` · `def test_conventions_without_cwd_use_package_copy():`
- `packages/ai-parrot/src/parrot/flows/conventions.py:61` · `load_project_conventions` · `def load_project_conventions( cwd: str | os.PathLike[str] | None = None, *, names: Sequence[str] = CODER_RULE_NAMES, ) -> str:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:1846` · `install_sdd_integration` · `def install_sdd_integration( root: Path, hosts: Sequence[str] = ("claude",), *, keep_edits: bool = False, dry_run: bool = False, portable: bool | None = None, base_branch: str | None = None, push_base: bool = False, hotfix_base: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True, agy_permissions: bool = True, ) -> list[str]:`

### Does NOT Exist

- The receipt has no generated ownership baseline. No rule belongs in the asset manifest.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "sdd/standing/INDEX.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/config.json",
      "action": "MODIFY"
    },
    {
      "path": "ruff.toml",
      "action": "MODIFY"
    },
    {
      "path": ".agent/rules/codebase-conventions.md",
      "action": "MODIFY"
    },
    {
      "path": ".claude/rules/codebase-conventions.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/.sdd-installed.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/test_conventions.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/flows/test_conventions.py#test_conventions_without_cwd_use_package_copy",
    "sym:packages/ai-parrot/src/parrot/flows/conventions.py#load_project_conventions",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#install_sdd_integration"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Run exclusively. The receipt, three rules and checkpoint inputs must move together. Run the isolated regeneration alone.

## Implementation Blueprint

### Steps (in order)

1. Capture the original bullet and table inventory from 10806db002 before changing the copies so coverage can be checked against the original. Set the extra target and update only the obsolete ruff comment.
2. In an isolated primary clone with an empty HOME and PYTHONPATH pointing at that clone’s packages/ai-parrot/src, run wikitoolkit standing index and lint. Then run parrot sdd install --host claude --regenerate-conventions. Import only the three copies, generated hashes and packs metadata from this run. Preserve all unrelated receipt fields and exclude installer side effects.
3. Verify four packaged packs, three identical files at most 8,000 UTF-8 bytes and matching SHA-256 hashes. Confirm every surviving fingerprint, package fallback and neutral behavior. Stop for owner review on content loss or cap failure. Never loosen caps.
4. Verify an ordinary reinstall after a note edit in a disposable copy and another unchanged install. Commit projections and receipt together because review checkpoints hash the rules.
5. Exercise each prompt builder against the migrated sections to verify that host delivery uses the generated markers.

### `sdd/standing/INDEX.md` (CREATE)

```markdown
<!-- generated by `wikitoolkit standing index` — do not edit -->
<!-- FILL IN: replace this line with the exact render_index projection. -->
```

**Why** — Use the CLI to generate the entire file so there is no hand-built ordering.

### `sdd/config.json` (MODIFY)

- `sdd/config.json:17` · occurrences: 1 (verified with `grep -Fc` for ``"fix_max_workers": 5,``).

```text
  "conventions_extra_targets": ["packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md"],
```

**Why** — This keeps cwd=None usable without a local repository.

### `ruff.toml` (MODIFY)

- `ruff.toml:125` · occurrences: 1 (verified with `grep -Fc` for ``[lint.flake8-tidy-imports.banned-api]``).

```toml
# TID251 enforces forbidden imports. Each banned-api entry names its replacement.
```

**Why** — The three import rows leave the prompt, while the enforcement policy stays intact.

### `.agent/rules/codebase-conventions.md` (MODIFY)

- `.agent/rules/codebase-conventions.md:4` · occurrences: 1 (verified with `grep -Fc` for ``# AI-Parrot codebase conventions``).

```markdown
---
trigger: always_on
---
<!-- generated by `parrot sdd install` — edit sdd/standing/notes/, not this file -->
# Codebase conventions
<!-- FILL IN: use only actual generated bytes, including all sections and markers. -->
```

**Why** — Byte parity requires a single packaged-only run for all three targets.

### `.claude/rules/codebase-conventions.md` (MODIFY)

- `.claude/rules/codebase-conventions.md:4` · occurrences: 1 (verified with `grep -Fc` for ``# AI-Parrot codebase conventions``).

```markdown
---
trigger: always_on
---
<!-- generated by `parrot sdd install` — edit sdd/standing/notes/, not this file -->
# Codebase conventions
<!-- FILL IN: use only actual generated bytes, including all sections and markers. -->
```

**Why** — Byte parity requires a single packaged-only run for all three targets.

### `packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md:4` · occurrences: 1 (verified with `grep -Fc` for ``# AI-Parrot codebase conventions``).

```markdown
---
trigger: always_on
---
<!-- generated by `parrot sdd install` — edit sdd/standing/notes/, not this file -->
# Codebase conventions
<!-- FILL IN: use only actual generated bytes, including all sections and markers. -->
```

**Why** — Byte parity requires a single packaged-only run for all three targets.

### `sdd/.sdd-installed.json` (MODIFY)

- `sdd/.sdd-installed.json:100` · occurrences: 1 (verified with `grep -Fc` for ``  "schema_version": 1,``).

```text
# FILL IN: merge generated[target] = SHA-256 of exact target bytes for each copy.
# Set packs[name] = {"version": version, "origin": "package"} from that same run.
# Preserve schema_version and all unrelated receipt entries.
```

**Why** — The next checkout must recognize ownership without a force flag.

### `packages/ai-parrot/tests/flows/test_conventions.py` (MODIFY)

- `packages/ai-parrot/tests/flows/test_conventions.py:45` · occurrences: 1 (verified with `grep -Fc` for ``    assert "AI-Parrot codebase conventions" in load_project_conventions(None)``).

```python
    text = load_project_conventions(None)
    assert "# Codebase conventions" in text
    assert "navigator-api" in text
    assert "<!-- standing:section" not in text
```

**Why** — Distinguish package rules from a neutral missing-rule response without hard-coding the old title.

### FILL IN checklist

- [ ] `INDEX.md` — Generate the complete project index. Follow M12 and the criteria below.
- [ ] `codebase-conventions.md` — Replace the whole file from one installer render. Follow M12 and the criteria below.
- [ ] `codebase-conventions.md` — Replace the whole file from one installer render. Follow M12 and the criteria below.
- [ ] `codebase-conventions.md` — Replace the whole file from one installer render. Follow M12 and the criteria below.
- [ ] `.sdd-installed.json` — Merge exactly the three generated hashes and selected packs. Follow M12 and the criteria below.

## Acceptance Criteria

Covers: AC28, AC29, AC30, AC40, AC42

- [ ] In this repository the three copies of `codebase-conventions.md` are generated, byte-identical and at most 8,000 bytes.
- [ ] Every bullet and table row of the pre-migration conventions file is present in the regenerated file, except the three import rows of "Forbidden", which are listed as retired.
- [ ] This repository's `sdd/standing/` passes lint with no error.
- [ ] The tracked receipt matches all three migrated copies and records the selected packs. In a fresh checkout a changed note refreshes all copies and hashes without regeneration flags and preserves unrelated receipt entries.
- [ ] The package fallback includes `# Codebase conventions` and an ai-parrot-specific rule. A checkout without a local rule still receives the neutral block.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_rules_parity.py -q`
- `pytest packages/ai-parrot/tests/flows/test_conventions.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checkpoint.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py -q`

## Test Specification

Exercise each prompt builder against the migrated sections to verify that host delivery uses the generated markers.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6979
- Feature: memory-design-standing
- Implementation SHA: cf4081c238ebab2a2808557f1ae557e6583992c5
- Closed at (UTC): 2027-01-01T01:36:54+00:00
- Fix commits: 1de368c711b2030829df9bd54afc6e983de1c649

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 (first stopped: render over the 8,000-byte cap) · Duration: 256s · Tokens: n/a |
