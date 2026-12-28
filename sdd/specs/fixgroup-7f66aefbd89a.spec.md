---
jira: NAV-11028
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd-coder, fidelity, migrations, bugfix]
docs:
  policy: none
---

# Feature Specification: Fidelity Gate `<NNN>` Migration Placeholder Support

**Feature ID**: FEAT-1085
**Date**: 2026-12-23
**Author**: Jesus Lara / Antigravity
**Status**: approved
**Target version**: next patch

Ledger issue: `issue:4eb8fe5cb5db` (group `fixgroup:7f66aefbd89a`, discovered from `session:bedrock-seats-dropped-2026-12-23`).

---

## 1. Motivation & Business Requirements

### Problem Statement
`check_fidelity` (`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`) compares declared and changed file paths by exact string equality. When a task declares a numbered migration such as `migrations/<NNN>_name.sql`—because the concrete migration number is only known when the coder writes it—`check_fidelity` flags the delivered file (e.g. `migrations/201_name.sql`) as `unexpected`, rejecting a valid delivery and wasting the attempt. FieldSync observed at least 9 tasks rejected this way between 18 and 22 December 2026.

Other consumers of `parse_task_files` and task-declared targets (`engine.py`, `recovery.py`, `antigravity_remote.py`, `complexity.py`, `complexity_collectors.py`, `check_task_graph.py`, `lint_scope.py`, `finalize_task.py`) either compare declared paths by exact string equality or pass declared paths directly to `git` or the filesystem, which would pass a literal `<NNN>` path to `git ls-files`, `ruff`, or `Path.exists()`.

### Goals
- G1: Allow the literal token `<NNN>` in the file name of a declared task path, matching one or more ASCII digits (`[0-9]+`) while keeping the rest of the path exact, with no general globbing and no placeholder in a directory component.
- G2: Enforce at-most-one changed file per placeholder entry and exact-declaration precedence over placeholders.
- G3: Keep all protected paths (`sdd/tasks/`, `sdd/ledger/`, host-applied agent configuration) unconditionally refused even if a placeholder would match them.
- G4: Resolve `<NNN>` identically across every consumer of `parse_task_files` / `check_fidelity` (merge gate, `finalize_task`, lint scope, declared test files, recovery capture, remote dispatcher, and complexity collectors) so a literal `<NNN>` path never reaches `git` or the filesystem.
- G5: Detect independent parallel tasks that declare `<NNN>` placeholders in the same directory so duplicate migration numbers are surfaced at task-graph validation time.
- G6: Document the `<NNN>` placeholder in `sdd/templates/task.md` and the `/sdd-task` instructions (plus their packaged `_assets/` copies).

### Non-Goals (explicitly out of scope)
- General globbing (`*`, `?`, `[]`, `{}`), regexes, or arbitrary template tokens in declared paths.
- Placeholders inside directory components (e.g. `migrations/<NNN>/up.sql`) or multiple `<NNN>` tokens in a single file name.
- Automatic runtime renumbering of two parallel tasks that independently choose the same migration number with distinct filenames (surfaced at planning time via `check_task_graph`'s `parallel-placeholder-collision` warning; identical-filename collisions already fail `git merge`).
- Modifying host-protected `.claude/commands/sdd-task.md` from a coder task (the packaged asset `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` is updated by the task and applied to `.claude/commands/sdd-task.md` from the host via `parrot sdd install`).
- Deferred: `<NNN>` support for `MODIFY` targets — a `MODIFY` target edits an already-existing file whose exact number is known at planning time; only `CREATE` targets have unknown numbers.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:4b8954e0b346fa2f37ac2adc6075497d89f352c234c9b34549e5a9413bfc8626 evaluation_digest=sha256:39811257669ed294002892b5a8b6f21095e7c1145f9410466f8b4927c7767747 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview
Introduce a single pure path-matching layer in `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` so every SDD consumer shares identical `<NNN>` semantics without duplicating regexes or matching rules:

1. **Syntax**: `PATH_PLACEHOLDER_TOKEN = "<NNN>"`. A path has a valid placeholder iff `<NNN>` appears once in its final path segment (file name, after the last `/`) and never in any parent directory segment. When valid, `<NNN>` matches `[0-9]+` (one or more ASCII digits only, `re.ASCII`) and every other character in the path is matched literally (`re.escape`).
2. **Matching & Precedence (`match_declared_paths`)**: Given `expected` and `candidates`, partition `expected` into exact paths and valid placeholder paths. Match exact declarations first (`candidate in exact_set` — never consumes a placeholder slot). For remaining unmatched candidates (in first-seen order), match against available placeholder slots using 1-to-1 bipartite matching so each placeholder entry authorizes at most one unique changed file and a single declaration never authorizes multiple migrations.
3. **Protected Paths**: `check_fidelity` continues to evaluate `is_protected_sdd_path(p)` and `is_protected_agent_config(p)` on every changed path `p`, so protected paths fail `ok` even if a placeholder matches them.
4. **No Literal `<NNN>` on Git or Filesystem**: Every consumer that queries `git ls-files`, `ruff`, or `Path.exists()` partitions declared paths via `partition_declared_paths(declared)`. Exact paths behave as before; placeholder paths either query only their concrete parent directory (for ignored-file discovery in `engine.py` / `recovery.py`) or are skipped for pre-creation filesystem/baseline/syntax checks (`antigravity_remote.py`, `complexity_collectors.py`), and rejected in `lint_scope.py --path` and pytest validation operands (`check_task_graph.py`).
5. **Parallel Collision Detection**: `check_task_graph.py` validates every declared path with `validate_path_placeholder`, rejects literal `<NNN>` in validation/test-contract operands, uses `is_declared_path` when checking whether a validation operand is declared, and emits a `parallel-placeholder-collision` warning when two independent tasks (neither is an ancestor of the other and neither is exclusive `parallel: false`) declare `<NNN>` placeholders in the same parent directory.

### Component Diagram
```
fidelity.py (single source of truth for <NNN> validation & 1-to-1 matching)
 ├── check_fidelity() ──→ engine.py (_consolidate_inner, _reviewed_seed, _transfer_reviewed)
 │                    ├── finalize_task.py (finalize_task)
 │                    └── inspection.py (delivery_report)
 ├── match_declared_paths() / partition_declared_paths() / is_declared_path()
 │                    ├── engine.py (_contract_problems, _delivered_paths,
 │                    │              _commit_declared_changes, _recovery_target)
 │                    ├── recovery.py (_inventory, _capture_locked)
 │                    └── antigravity_remote.py (build_baseline, validate_remote_diff)
 └── has_path_placeholder() / validate_path_placeholder() / is_declared_path()
                      ├── complexity.py (_normalize_path)
                      ├── complexity_collectors.py (_collect_all_evidence, _collect_ruff_syntax,
                      │                             _collect_ruff_cyclomatic)
                      ├── check_task_graph.py (_check_validation_contract, _check_test_contract, check_graph)
                      └── lint_scope.py (main)
```

### Integration Points
| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot.flows.dev_loop.sdd_coder.fidelity` | modifies | Adds `<NNN>` validation/matching helpers and updates `check_fidelity` |
| `parrot.flows.dev_loop.sdd_coder.engine` | uses | Contract validation, ignored-file discovery, staging, recovery classification |
| `parrot.flows.dev_loop.sdd_coder.recovery` | uses | Safe ignored-file inventory and capture without passing literal `<NNN>` to git |
| `parrot.flows.dev_loop.dispatchers.antigravity_remote` | uses | Baseline skip for placeholders and 1-to-1 matching in `validate_remote_diff` |
| `parrot.flows.dev_loop.sdd_coder.complexity` | uses | Rejects invalid `<NNN>` placement in `_normalize_path` |
| `parrot.flows.dev_loop.sdd_coder.complexity_collectors` | uses | Never touches filesystem or spawns ruff on literal `<NNN>` targets; rejects MODIFY `<NNN>` |
| `parrot.sdd.scripts.check_task_graph` | uses | Validates placeholders, resolves declared operands, warns on parallel same-dir `<NNN>` |
| `parrot.sdd.scripts.lint_scope` | uses | Refuses literal `<NNN>` passed via `--path` before `run_lint_pass` |
| `parrot.sdd.scripts.finalize_task` | reuses | Already calls `check_fidelity(parse_task_files(...), changed_files)` |
| `parrot.flows.dev_loop.sdd_coder.inspection` | reuses | Already calls `check_fidelity(parse_task_files(...), changed)` |

### Data Models
No new Pydantic models are needed. `FidelityReport` (`fidelity.py:32`) keeps its exact existing schema (`ok`, `expected`, `changed`, `unexpected`, `sdd_touched`, `host_protected`).

### New Public Interfaces
Exported from `parrot.flows.dev_loop.sdd_coder.fidelity`:
- `PATH_PLACEHOLDER_TOKEN: str = "<NNN>"`
- `has_path_placeholder(path: str) -> bool`
- `validate_path_placeholder(path: str) -> Optional[str]`
- `matches_declared_path(declared: str, candidate: str) -> bool`
- `match_declared_paths(expected: Sequence[str], candidates: Sequence[str]) -> dict[str, str]`
- `partition_declared_paths(declared: Sequence[str]) -> tuple[list[str], list[str]]`
- `is_declared_path(path: str, declared: Sequence[str]) -> bool`

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Path Placeholder Matcher & Fidelity Gate | R7 | `is_protected_sdd_path` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:27`, `is_protected_agent_config` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:22`. Nothing covers `<NNN>` placeholder matching: Does NOT Exist `parrot.flows.dev_loop.sdd_coder.fidelity.match_declared_paths` (query: `rg -n "match_declared_paths\|PATH_PLACEHOLDER_TOKEN\|has_path_placeholder\|validate_path_placeholder" packages/ai-parrot/src/`) | G1, G2, G3, AC 1–6 | 6 pure helpers + `check_fidelity` update | ~85 |
| M2: Engine & Recovery Placeholder Resolution | R2 | `fidelity.py` helpers (M1), `_contract_problems` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:236`, `_delivered_paths` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3964`, `_commit_declared_changes` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4047`, `_inventory` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:179` | G4, AC 7–9 | call sites + parent-dir ignored lookup | ~55 |
| M3: Complexity Collectors & Antigravity Remote Resolution | R2 | `fidelity.py` helpers (M1), `_normalize_path` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py:41`, `build_baseline` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py:110` | G4, AC 10–11 | call sites + placeholder guards | ~45 |
| M4: Task Graph, Lint Scope & Finalize Verification | R2 | `fidelity.py` helpers (M1), `check_graph` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:608`, `lint_scope.main` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py:97`, `finalize_task` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:684` | G4, G5, AC 12–14 | call sites + collision warning | ~55 |
| M5: Task Template & sdd-task Documentation | R6 | `sdd/templates/task.md:35`, `.agents/skills/sdd-task/SKILL.md:155`, `.agent/workflows/sdd-task.md:270` | G6, AC 15 | documentation notes in template, workflows, and `_assets/` copies | ~0 |

Totals: 5 modules — reuse 3 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · deferred 1 · est. new LOC 240

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Path Placeholder Matcher & Fidelity Gate | no | Pure helper signatures fixed in §3 | Bipartite 1-to-1 matching edge cases best verified interactively |
| M2: Engine & Recovery Placeholder Resolution | no | Exact call sites fixed in §6 | Touches git plumbing in `engine.py` and `recovery.py` |
| M3: Complexity Collectors & Antigravity Remote Resolution | no | Exact call sites fixed in §6 | Spans complexity validation and remote manifest diffing |
| M4: Task Graph, Lint Scope & Finalize Verification | no | Exact call sites fixed in §6 | Adds new graph diagnostic codes (`invalid-path-placeholder`, `parallel-placeholder-collision`) |
| M5: Task Template & sdd-task Documentation | no | Exact doc edits fixed in §6 | Multi-file asset parity across template and command variants |

### Module 1: Path Placeholder Matcher & Fidelity Gate
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`
- **Responsibility**: Define `<NNN>` placeholder validation, exact-first 1-to-1 matching, path partitioning, and integrate into `check_fidelity`.
- **Depends on**: existing `is_protected_sdd_path` (`fidelity.py:27`) and `is_protected_agent_config` (`protected_paths.py:22`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py (modifies :23, :70)
  PATH_PLACEHOLDER_TOKEN: str = "<NNN>"

  def has_path_placeholder(path: str) -> bool:
      """Return True when `path` contains the literal `<NNN>` token."""

  def validate_path_placeholder(path: str) -> Optional[str]:
      """Return None when `path` has no `<NNN>` or one `<NNN>` in its file name only; else an error string."""

  def matches_declared_path(declared: str, candidate: str) -> bool:
      """Return True when concrete `candidate` matches `declared` (exact, or single filename `<NNN>` -> `[0-9]+`)."""

  def match_declared_paths(expected: Sequence[str], candidates: Sequence[str]) -> Dict[str, str]:
      """Match `candidates` against `expected` (exact wins over placeholder; each placeholder matches at most one unique path)."""

  def partition_declared_paths(declared: Sequence[str]) -> Tuple[List[str], List[str]]:
      """Split `declared` into `(exact_paths, placeholder_paths)` preserving declaration order."""

  def is_declared_path(path: str, declared: Sequence[str]) -> bool:
      """Return True when concrete `path` matches any entry in `declared`."""

  def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport:  # verified: fidelity.py:70
      """ok ⇔ every changed path matches `expected` (exact-first, 1-to-1 per `<NNN>` placeholder) and no protected sdd/ or agent config path is touched."""
  ```

### Module 2: Engine & Recovery Placeholder Resolution
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py`
- **Responsibility**: Validate `<NNN>` placement in `_contract_problems`, prevent literal `<NNN>` from reaching `git ls-files` / `git add` in `_delivered_paths`, `_commit_declared_changes`, `_inventory`, and `_capture_locked`, and resolve `<NNN>` in `_recovery_target`'s `classify(path)`.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py (modifies :236, :3964, :4047, :4922)
  def _contract_problems(task_md: str) -> List[str]:  # verified: engine.py:236
      """Reject invalid `<NNN>` placement (directory component or multiple tokens) alongside existing path checks."""

  # SddCoderEngine._delivered_paths (verified: engine.py:3964)
  # SddCoderEngine._commit_declared_changes (verified: engine.py:4047)
  # SddCoderEngine._recovery_target -> classify(path) (verified: engine.py:4922)

  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py (modifies :179, :557)
  async def _inventory(path: str, declared: Sequence[str]) -> str:  # verified: recovery.py:179
      """Query exact paths literally and placeholder parent directories only; never pass literal `<NNN>` to git."""
  ```

### Module 3: Complexity Collectors & Antigravity Remote Resolution
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py`, `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py`
- **Responsibility**: Validate `<NNN>` placement in `complexity._normalize_path`; prevent `complexity_collectors` from checking `worktree / target.path` or passing `<NNN>` to `ruff` (and reject `<NNN>` on `MODIFY` targets); skip placeholder paths in `antigravity_remote.build_baseline` and match them 1-to-1 in `validate_remote_diff`.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py (modifies :41)
  def _normalize_path(path: str) -> str:  # verified: complexity.py:41
      """Validate `<NNN>` placement via `validate_path_placeholder` and raise ComplexityContractError when invalid."""

  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py (modifies :263, :578)
  # _collect_all_evidence: skip filesystem lookup for CREATE `<NNN>` (hash None); raise ComplexityContractError for MODIFY `<NNN>`.
  # _collect_ruff_syntax: exclude `has_path_placeholder(target.path)` from `python_paths`.

  # packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py (modifies :110, :236)
  def build_baseline(cwd: str, *, writable: Sequence[str], read_only: Sequence[str]) -> RemoteManifest:  # verified: antigravity_remote.py:110
      """Validate `<NNN>` placement (raise unsafe_path if invalid) and omit valid `<NNN>` CREATE entries from baseline filesystem hashing."""
  ```

### Module 4: Task Graph, Lint Scope & Finalize Verification
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py`, `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py`
- **Responsibility**: Validate `<NNN>` syntax in `check_graph`, emit `parallel-placeholder-collision` warning when two independent non-exclusive tasks declare `<NNN>` placeholders in the same directory, reject literal `<NNN>` in validation/test-contract operands and `lint_scope --path`, resolve declared paths via `is_declared_path`, and verify `finalize_task` with `<NNN>` migration tasks.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py (modifies :395, :515, :608, :685)
  # check_graph: emit error `invalid-path-placeholder` for invalid `<NNN>` placement; emit warning `parallel-placeholder-collision`
  # when two independent non-exclusive tasks declare `<NNN>` placeholders in the same parent directory.
  # _check_validation_contract & _check_test_contract: reject literal `<NNN>` operands and match declared files with `is_declared_path`.

  # packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py (modifies :97)
  # main(): reject any explicit `--path` containing `<NNN>` with exit code 2 before calling `run_lint_pass`.
  ```

### Module 5: Task Template & sdd-task Documentation
- **Path**: `sdd/templates/task.md`, `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md`, `.agents/skills/sdd-task/SKILL.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md`, `.agent/workflows/sdd-task.md`, `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md`, `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md`
- **Responsibility**: Document the `<NNN>` migration filename placeholder rule (filename only, ASCII digits, 1-to-1 match, exact wins, `CREATE` only, serialize parallel tasks sharing a migration directory) in the task template and `/sdd-task` instructions plus their packaged `_assets/` mirrors.
- **Depends on**: none
- **Interface Skeleton**:
  ```text
  Prose-only update to `## Files to Create / Modify` guidance in `sdd/templates/task.md` and `/sdd-task`
  instructions (plus their packaged `_assets/` mirrors). No Python interfaces added or modified.
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_fidelity_placeholder_match` | M1 | `migrations/<NNN>_name.sql` matches `migrations/201_name.sql` (and single/multi-digit ASCII numbers) |
| `test_fidelity_placeholder_wrong_name` | M1 | `migrations/<NNN>_name.sql` rejects `migrations/201_other.sql` and wrong parent directory |
| `test_fidelity_placeholder_two_files_one_declaration` | M1 | One `migrations/<NNN>_name.sql` rejects delivery of both `201_name.sql` and `202_name.sql` |
| `test_fidelity_placeholder_exact_wins` | M1 | Exact `migrations/201_name.sql` + placeholder `migrations/<NNN>_name.sql` accepts `201_name.sql` and `202_name.sql` |
| `test_fidelity_placeholder_non_digits_and_unicode` | M1 | Rejects `migrations/abc_name.sql`, `migrations/_name.sql`, and non-ASCII Unicode digits |
| `test_fidelity_placeholder_directory_rejected` | M1 | `migrations/<NNN>/name.sql` never matches `migrations/201/name.sql`; `validate_path_placeholder` returns error |
| `test_fidelity_placeholder_protected_paths` | M1 | `sdd/tasks/<NNN>_x.md`, `sdd/ledger/<NNN>.jsonl`, and `.claude/agents/<NNN>.md` stay refused (`ok=False`) |

### Integration Tests
| Test | Description |
|---|---|
| `test_engine_commit_and_merge_placeholder_migration` | `SddCoderEngine` stages, commits, delivers, and merges a task declaring `migrations/<NNN>_init.sql` when the coder writes `migrations/201_init.sql`, rejects two migrations for one placeholder, and never passes literal `<NNN>` to `git` |
| `test_recovery_inventory_and_capture_with_placeholder` | `RecoveryStore` captures a worktree whose declared files include `<NNN>` without passing literal `<NNN>` to `git ls-files` |
| `test_complexity_collectors_and_antigravity_remote_placeholder` | `collect_complexity_evidence` handles `CREATE` `<NNN>` targets without touching disk or passing `<NNN>` to `ruff` and rejects `MODIFY` `<NNN>`; `antigravity_remote` skips `<NNN>` in `build_baseline` and enforces 1-to-1 matching in `validate_remote_diff` |
| `test_finalize_task_and_check_task_graph_and_lint_scope_placeholder` | `finalize_task` accepts `migrations/201_init.sql` for `migrations/<NNN>_init.sql`; `check_task_graph` flags invalid `<NNN>` placement and parallel same-directory `<NNN>` collision; `lint_scope` refuses `--path` with `<NNN>` |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py
- packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py
- packages/ai-parrot/tests/sdd/test_lint_scope_contract.py
- packages/ai-parrot/tests/sdd/test_scripts_task_state.py
- packages/ai-parrot/tests/sdd/test_optional_command_refs.py
markers: none

### Test Data / Fixtures
Reuse existing fixtures in `test_fidelity.py`, `test_engine_plan_merge.py` (`git_sandbox_feature`), `test_complexity_collectors.py`, `test_antigravity_remote_manifest.py`, `test_finalize_task.py`, `test_lint_scope_contract.py`, and `test_scripts_task_state.py`.

---

## 5. Acceptance Criteria

- [ ] AC 1: A declared path with literal `<NNN>` in its file name matches one or more ASCII digits (`[0-9]+`) while keeping every other character and directory component exact.
- [ ] AC 2: General glob characters (`*`, `?`, `[]`, `{}`), directory-level `<NNN>` placeholders, and multiple `<NNN>` tokens in one file name are rejected and never act as wildcards.
- [ ] AC 3: Each `<NNN>` placeholder entry authorizes at most one unique changed file; delivering two matching files for one placeholder fails fidelity.
- [ ] AC 4: An exact declaration wins over a placeholder without consuming the placeholder slot.
- [ ] AC 5: Protected paths (`sdd/tasks/`, `sdd/ledger/`, host-applied agent configuration under `.claude/`) remain refused even when matched by a `<NNN>` placeholder.
- [ ] AC 6: Unit tests cover match, wrong name, two files for one placeholder, exact-wins, non-digits/Unicode digits, directory placeholder, and protected paths.
- [ ] AC 7: `SddCoderEngine._contract_problems` rejects invalid `<NNN>` placement before seat allocation.
- [ ] AC 8: `SddCoderEngine._delivered_paths`, `_commit_declared_changes`, `_recovery_target`, and `_consolidate_inner` resolve `<NNN>` identically and never pass a literal `<NNN>` path to `git`.
- [ ] AC 9: `RecoveryStore._inventory` and `_capture_locked` never pass a literal `<NNN>` path to `git ls-files` and capture ignored files matching `<NNN>`.
- [ ] AC 10: `complexity._normalize_path` rejects invalid `<NNN>` placement; `complexity_collectors` never checks `worktree / target.path` or passes literal `<NNN>` to `ruff` for `CREATE` placeholders and rejects `<NNN>` on `MODIFY` targets.
- [ ] AC 11: `antigravity_remote.build_baseline` omits valid `<NNN>` targets from filesystem hashing and `validate_remote_diff` enforces 1-to-1 `<NNN>` matching.
- [ ] AC 12: `finalize_task` accepts a concrete migration matching `<NNN>` and refuses two migrations or wrong names.
- [ ] AC 13: `check_task_graph` validates `<NNN>` placement (`invalid-path-placeholder`), rejects literal `<NNN>` in validation/test-contract operands, resolves declared operands via `is_declared_path`, and warns (`parallel-placeholder-collision`) when two independent non-exclusive tasks declare `<NNN>` in the same directory.
- [ ] AC 14: `lint_scope.main` rejects explicit `--path` containing literal `<NNN>` with exit code 2.
- [ ] AC 15: `sdd/templates/task.md` and `/sdd-task` instructions (plus their packaged `_assets/` mirrors) document the `<NNN>` placeholder rules.
- [ ] AC 16: All Validation Contract tests pass with zero ruff/lint regressions and no public symbol, file, or dependency beyond §3, §6, and §7.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.flows.dev_loop.protected_paths import is_protected_agent_config  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:22
from parrot.flows.dev_loop.sdd_coder.fidelity import (  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:23,27,43,70
    PROTECTED_SDD_PREFIXES,
    FidelityReport,
    check_fidelity,
    is_protected_sdd_path,
    parse_task_files,
)
from parrot.flows.dev_loop.sdd_coder.complexity import ComplexityContractError, _normalize_path  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py:23,41
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py
PROTECTED_SDD_PREFIXES: tuple[str, ...] = ("sdd/tasks/", "sdd/ledger/")  # line 23
def is_protected_sdd_path(path: str) -> bool: ...  # line 27
class FidelityReport(BaseModel): ...  # line 32
def parse_task_files(task_md: str) -> List[str]: ...  # line 43
def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport: ...  # line 70

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
def _contract_problems(task_md: str) -> List[str]: ...  # line 236
async def _delivered_paths(self, ctx: _FeatureCtx, task: PlannedTask, *, branch: str, path: str) -> List[str]: ...  # line 3964
async def _commit_declared_changes(self, task: PlannedTask, expected: List[str], *, branch: str, path: str, feature: str) -> Optional[TaskResult]: ...  # line 4047
def classify(path: str) -> str: ...  # line 4922 (inside _recovery_target)

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py
async def _inventory(path: str, declared: Sequence[str]) -> str: ...  # line 179
async def _capture_locked(self, *, attempt_uid: str, task_id: str, branch: str, path: str, base_ref: str, declared: List[str], execution_id: str) -> RecoverySnapshot: ...  # line 485

# packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py
def build_baseline(cwd: str, *, writable: Sequence[str], read_only: Sequence[str]) -> RemoteManifest: ...  # line 110
def validate_remote_diff(diff: RemoteDiff, baseline: RemoteManifest, remote: RemoteManifest, *, writable: Sequence[str], max_files: int, max_bytes: int) -> List[str]: ...  # line 174

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py
def _normalize_path(path: str) -> str: ...  # line 41

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py
async def _collect_all_evidence(worktree: Path, task_file: Path, index_path: Path, contract: ComplexityContract, policy: ComplexityPolicy, semaphore: asyncio.Semaphore): ...  # line 240
async def _collect_ruff_syntax(worktree: Path, contract: ComplexityContract, policy: ComplexityPolicy, semaphore: asyncio.Semaphore): ...  # line 572

# packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py
def check_graph(index_path: Path, root: Path) -> GraphReport: ...  # line 556

# packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py
def main(argv: list[str] | None = None) -> int: ...  # line 30

# packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py
def finalize_task(*, evidence: TaskCompletionEvidence, worktree: Path, expected_head: str) -> dict[str, object]: ...  # line 637 (calls check_fidelity at :686)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `match_declared_paths` | `check_fidelity` | direct call | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:70` |
| `validate_path_placeholder` | `_contract_problems` | direct call | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:236` |
| `partition_declared_paths` / `match_declared_paths` | `_delivered_paths`, `_commit_declared_changes` | direct call | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3964,4047` |
| `is_declared_path` | `_recovery_target.classify` | direct call | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4922` |
| `partition_declared_paths` / `match_declared_paths` | `_inventory`, `_capture_locked` | direct call | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:179,557` |
| `has_path_placeholder` / `validate_path_placeholder` / `match_declared_paths` | `build_baseline`, `validate_remote_diff` | direct call | `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py:110,236` |
| `validate_path_placeholder` | `complexity._normalize_path` | direct call | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py:41` |
| `has_path_placeholder` | `_collect_all_evidence`, `_collect_ruff_syntax` | direct call | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py:263,578` |
| `has_path_placeholder` / `validate_path_placeholder` / `is_declared_path` | `check_task_graph` | direct call | `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:395,515,608,685` |
| `has_path_placeholder` | `lint_scope.main` | direct call | `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py:97` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.flows.dev_loop.sdd_coder.fidelity.PATH_PLACEHOLDER_TOKEN`~~ — does not exist yet (added by M1)
- ~~`parrot.flows.dev_loop.sdd_coder.fidelity.match_declared_paths`~~ — does not exist yet (added by M1)
- ~~`parrot.flows.dev_loop.sdd_coder.fidelity.has_path_placeholder`~~ — does not exist yet (added by M1)
- ~~`parrot.flows.dev_loop.sdd_coder.fidelity.validate_path_placeholder`~~ — does not exist yet (added by M1)
- ~~`parrot.flows.dev_loop.sdd_coder.fidelity.resolve_task_files`~~ — does not exist; use `match_declared_paths` / `partition_declared_paths`

### Edit Sites (Blueprint Anchors)
Verified against: `961934f4ce`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | `def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport:` | `fidelity.py:70` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` | MODIFY | `async def test_unparsable_delivery_is_not_labelled_a_banned_import(tmp_path):` | `test_fidelity.py:134` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `def _contract_problems(task_md: str) -> List[str]:` | `engine.py:236` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `async def _delivered_paths(self, ctx: _FeatureCtx, task: PlannedTask, *, branch: str, path: str) -> List[str]:` | `engine.py:3964` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `async def _commit_declared_changes(` | `engine.py:4047` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `def classify(path: str) -> str:` | `engine.py:4922` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | `async def _inventory(path: str, declared: Sequence[str]) -> str:` | `recovery.py:179` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | `        declared_set = set(declared)` | `recovery.py:557` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` | MODIFY | `async def test_engine_merge_names_declared_files_left_unchanged(git_sandbox_feature, noop_probe, deliver_both):` | `test_engine_plan_merge.py:1231` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py` | MODIFY | `def _normalize_path(path: str) -> str:` | `complexity.py:41` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` | MODIFY | `        target_path = worktree / target.path` | `complexity_collectors.py:263` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` | MODIFY | `            python_paths = [target.path for target in contract.targets if target.path.endswith((".py", ".pyi"))]` | `complexity_collectors.py:578` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py` | MODIFY | `def test_extract_task_id_without_an_id_still_raises():` | `test_complexity_collectors.py:1445` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py` | MODIFY | `def build_baseline(cwd: str, *, writable: Sequence[str], read_only: Sequence[str]) -> RemoteManifest:` | `antigravity_remote.py:110` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py` | MODIFY | `    declared = set(writable)` | `antigravity_remote.py:236` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py` | MODIFY | `def test_validate_diff_accepts_declared_changes(tmp_path: Path) -> None:` | `test_antigravity_remote_manifest.py:156` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | `                elif not candidate.exists() and operand not in task.files:` | `check_task_graph.py:395` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | `        elif not (root / file_part).exists() and file_part not in declared:` | `check_task_graph.py:515` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | `    for i, a in enumerate(ids):` | `check_task_graph.py:608` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | `        protected = [path for path in task.files if is_protected_agent_config(path)]` | `check_task_graph.py:685` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py` | MODIFY | `    for raw in paths:` | `lint_scope.py:97` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py` | MODIFY | `def test_malformed_host_deferred_is_refused_before_mutation(` | `test_finalize_task.py:913` | 1 |
| `packages/ai-parrot/tests/sdd/test_lint_scope_contract.py` | MODIFY | `def test_lint_cli_skip_reason_ignores_detail_text() -> None:` | `test_lint_scope_contract.py:227` | 1 |
| `packages/ai-parrot/tests/sdd/test_scripts_task_state.py` | MODIFY | `def test_worktree_status_main_takes_argv() -> None:` | `test_scripts_task_state.py:47` | 1 |
| `sdd/templates/task.md` | MODIFY | `## Files to Create / Modify` | `task.md:35` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/task.md` | MODIFY | `## Files to Create / Modify` | `task.md:35` | 1 |
| `.agents/skills/sdd-task/SKILL.md` | MODIFY | `#### Complexity Contract (mandatory, per task)` | `SKILL.md:155` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md` | MODIFY | `#### Complexity Contract (mandatory, per task)` | `SKILL.md:155` | 1 |
| `.agent/workflows/sdd-task.md` | MODIFY | `### 4. Generate Tasks` | `sdd-task.md:270` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md` | MODIFY | `### 4. Generate Tasks` | `sdd-task.md:270` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` | MODIFY | `### 4. Generate Tasks` | `sdd-task.md:274` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keep all placeholder matching logic pure, synchronous, standard-library-only (`re`, `posixpath`) inside `fidelity.py`.
- Use `re.ASCII` with `[0-9]+` so non-ASCII Unicode digits (e.g. Arabic-Indic `٢`) never match `<NNN>`.
- Use `re.escape` on all literal parts before and after `<NNN>` so regex metacharacters (`.`, `+`, `(`, `)`) in filenames are matched literally.
- Keep `check_fidelity`'s existing contract for exact protected paths (`r.unexpected == []`, `r.sdd_touched` / `r.host_protected` non-empty, `r.ok == False`).

### Known Risks / Gotchas
- **Host-protected `.claude/commands/sdd-task.md`**: `check_task_graph.py` refuses any task that lists `.claude/commands/sdd-task.md` as a write target (`host-protected-target`). Module 5 updates `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` (and the non-protected `.agents/skills/sdd-task/SKILL.md`, `.agent/workflows/sdd-task.md`, `sdd/templates/task.md`, and their `_assets/` copies); the host applies `_assets/claude/commands/sdd-task.md` to `.claude/commands/sdd-task.md` via `parrot sdd install` at closeout.
- **Git pathspec safety**: `git ls-files --others --ignored --exclude-standard -z -- <path>` fails or matches nothing if passed a literal `<NNN>` path. Always partition with `partition_declared_paths` and query only unique parent directories (or `.` for root-level files) for placeholder entries, then filter returned concrete paths with `match_declared_paths`.
- **Two parallel tasks picking the same migration number**: When two parallel tasks declare distinct filenames in the same directory (e.g. `migrations/<NNN>_a.sql` and `migrations/<NNN>_b.sql`), both sub-worktrees see the same highest existing number and may both pick `201`. `check_task_graph` emits `parallel-placeholder-collision` (warning) so task authors serialize them via `depends_on` or `parallel: false`. Identical-filename collisions fail `git merge` cleanly.
- **Duplicate entries in `changed`**: `match_declared_paths` deduplicates candidate paths when assigning placeholder slots so passing the same concrete path twice does not falsely exhaust a single placeholder slot.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| *(none)* | — | Standard library only (`re`, `posixpath`) |

---

## Worktree Strategy

- **Isolation**: One feature worktree (`feat-FEAT-1085-fixgroup-7f66aefbd89a`); the `sdd-coder` engine runs each task in its own sub-worktree.
- **Module dependency graph**:
  - Wave 1: M1 (`fidelity.py`) and M5 (template + `/sdd-task` docs) run concurrently — zero shared files.
  - Wave 2: M2 (`engine.py`, `recovery.py`), M3 (`complexity.py`, `complexity_collectors.py`, `antigravity_remote.py`), and M4 (`check_task_graph.py`, `lint_scope.py`, `finalize_task` tests) each depend on M1 because they import M1's new helpers from `fidelity.py`, and run concurrently with each other — zero shared files across M2, M3, M4.
- **Shared files**: None across parallel tasks.
- **Exclusive resources**: None (no compiled extensions, lockfiles, or shared DDL).
- **Cross-feature dependencies**: None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:4b8954e0b346fa2f37ac2adc6075497d89f352c234c9b34549e5a9413bfc8626 evaluation_digest=sha256:39811257669ed294002892b5a8b6f21095e7c1145f9410466f8b4927c7767747 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/fixgroup-7f66aefbd89a.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: bugfix, fidelity, migrations, sdd-coder
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "bugfix",
      "fidelity",
      "migrations",
      "sdd-coder"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/fixgroup-7f66aefbd89a.spec.md"
    }
  ],
  "evaluation_digest": "sha256:39811257669ed294002892b5a8b6f21095e7c1145f9410466f8b4927c7767747",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:4b8954e0b346fa2f37ac2adc6075497d89f352c234c9b34549e5a9413bfc8626",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

---

## 9. Design Research Cross-Check

Model: none · Status: skipped (ledger-driven `/sdd-fix` bugfix without prior exploration doc)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none` (bugfix spec; template and `/sdd-task` command documentation is delivered directly in Module 5 per `issue:4eb8fe5cb5db`).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-23 | Jesus Lara / Antigravity | Initial draft for FEAT-1085 (`issue:4eb8fe5cb5db`) |
