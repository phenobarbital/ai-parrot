---
name: sdd-task
description: Decompose an approved SDD spec into atomic task files, validate their contracts and dependency graph, and commit the per-spec task index.
---

# SDD Task

## Full procedure and host adaptations

Before executing, read the [full sdd-task procedure](../../../.claude/commands/sdd-task.md)
and your host's adaptation contract: the [Codex adaptation contract](../../../docs/sdd/CODEX.md#codex-adaptation-contract)
on Codex, or the [Antigravity adaptation contract](../../../docs/sdd/AGY.md#antigravity-adaptation-contract) on Google Antigravity (`agy`).
Follow the full procedure for details omitted from this summary. The adaptation
contract and the Codex-specific instructions below override Claude runtime syntax
and legacy shell examples; retain all workflow gates and evidence requirements.

Use this skill when the user asks to run `sdd-task`, decompose an approved spec,
or create SDD task artifacts.

Codex invocation: `$sdd-task sdd/specs/<feature-slug>.spec.md`.
Optional (FEAT-566): `$sdd-task sdd/specs/<feature-slug>.spec.md --from-issue <issue-id>`
seeds one task from an open ledger issue (`wikitoolkit ledger ready`) instead
of writing its Context/Scope from scratch. Promotion is always explicit —
no ledger issue is ever auto-promoted.

## Purpose

Create atomic, bounded, testable task artifacts from an approved spec and commit
them to the spec's base branch. This command creates no worktree (FEAT-552);
`$sdd-start` provisions it on the machine that implements the task.

## Guardrails

- Do not implement code.
- Only decompose an approved spec. If status is not `approved`, warn and ask
  for confirmation before proceeding.
- Must run from the main repo, not inside a linked worktree.
- Must run on the spec's `base_branch`.
- Do not hand-compute `TASK-NNN` IDs for feature work.
- Use per-spec indexes under `sdd/tasks/index/`; ignore the historical
  monolithic `sdd/tasks/.index.json`.
- Commit only the task files and the per-spec index.
- When the spec has a §3 `#### Necessity Ladder` table it is binding: copy each module's row
  into its task's `## Scope` as a `**Ladder**:` line and never add a public symbol, file or
  dependency the spec does not declare — report the gap instead.

## Workflow

1. Read spec frontmatter with `parrot.sdd.scripts.sdd_meta.parse()`:
   - `type`
   - `base_branch`
2. Validate:
   - `hotfix` requires `main`
   - `feature` must not use `main`
   - `staging` is valid for feature stabilization during release freeze
3. Sync:
   - refuse if `git rev-parse --git-dir` differs from `--git-common-dir` (a linked worktree)
   - refuse dirty worktree
   - `git checkout <base_branch>`
   - `git pull --ff-only origin <base_branch>`
4. Read the full spec:
   - status
   - Feature ID or hotfix identity
   - title and slug
   - Module Breakdown
   - Test Specification
   - Acceptance Criteria
   - Codebase Contract
   - Worktree Strategy
4b. Advisory decision-audit check (FEAT-784):
   - `parrot sdd spec consequences <spec> --advisory`
   - never refuses, always exits 0; repeat any warning in the final output and continue
5. Plan task decomposition:
   - one task per module, class, or distinct deliverable
   - target 1-4 hours per task
   - Narrow creation tasks (cheap routing): creation-only work (documentation, wiki pages, templates,
     fixtures, new directories) is its own task, scoring one point or less under the default policy:
     `CREATE + 2×MODIFY` of at most 3 across at most two parent directories, or of at most 7 inside one
     directory, and at most four acceptance criteria; a third parent directory scores two points and forces
     a plain seat, so split by directory; never add code or test edits to it, and never attach a new page to
     a code task because it is small; an edit to an existing doc line that a code task makes true stays with
     that code task
   - Documentation task (FEAT-801): when the spec's `docs.policy` is `required`, emit exactly one
     task *Documentation — <pages>* creating/updating the listed `wiki/` pages from
     `sdd/templates/techwiki-page.md`; `depends_on` every task that creates a documented symbol
     (last in the graph); validation `parrot sdd techwiki check --spec <spec> --root .`;
     `parallel: true`; its targets are only the listed `wiki/` pages and the wiki index: it is a narrow
     creation task (above), so every other file goes to the task that owns it; when the pages span more than
     two directories, emit one documentation task per group of at most two; `none`/absent policy: no task
   - `depends_on` is the only ordering: add an edge only for a consumed symbol,
     file, fixture or configuration created by another task, or overlapping
     modified files (serialize overlapping writers, lower ID first)
   - shared modules, phases and per-spec isolation do not justify a dependency
   - `parallel` defaults to `true`; `parallel: false` means exclusive execution
     for mutations of shared state outside declared files, such as compiled
     extensions, dependency manifests/lockfiles, shared DDL or loaded conftest.py
   - write per-task `parallelism_notes` naming each dependency ID and the
     consumed symbol/file, or the shared resource requiring exclusivity
5. Segment by high-impact symbol (FEAT-1040): put each edit to a symbol with blast ≥ 30 in its own minimal task; consumers, tests and docs go in separate tasks that modify other files; never split a task only to make it smaller
6. For every task, build a task-specific Codebase Contract:
   - copy relevant verified imports/signatures from the spec
   - re-read each referenced file to verify freshness
   - add task-specific references for touched files
   - include "Does NOT Exist" entries

#### Implementation Blueprint (mandatory, per task)

Populate `## Implementation Blueprint` from the spec's Interface Skeletons.
Use one block per declared file: CREATE blocks give whole-file starting points;
MODIFY blocks quote verified anchors and their occurrence counts. Disambiguate
non-unique anchors with surrounding context. Keep imports, signatures, wiring,
docstrings and types complete; every import must be in Verified Imports.
When the spec has a §6 Edit Sites table, start from its anchor rows and
re-run `grep -c` for each row used: code may have moved since spec creation.
If the count no longer matches, re-locate the anchor and correct the task
blueprint; if it is zero, stop and report drift. Derive anchors normally only
when an older spec has no Edit Sites table.
Bound remaining design decisions by their acceptance criteria. Include ordered
steps, a reason for each non-trivial instruction, and the template's FILL IN
checklist. No block should exceed about 80 lines; split oversized tasks.
Blueprint gaps are planning instructions only: completed implementation files
must contain no unfinished placeholders.

#### Validation Commands (mandatory, per task — FEAT-563)

Place `## Validation Commands` immediately after `## Acceptance Criteria`.
Use one backticked command per bullet that a registered test runner recognises (pytest, vitest, `cargo test`,
`parrot e2e` or a `.parrot/test_runners.toml` extension; `npm`/`pnpm`/`yarn test` stand for `vitest run`). Pytest
commands target test files or node IDs, never bare pytest or directory-wide operands; other runners only need a
filter (never over-broad). Set new index headers to
`"validation_contract": "required"` so missing or broad commands fail validation.
A command no registered runner (pytest, vitest, cargo, parrot-e2e, `.parrot/test_runners.toml` extensions)
recognises is an error, unless `sdd/config.json` sets `test_command`: then `check_task_graph` reports
`non-pytest-validation-command` as a warning that may stay unresolved (FEAT-633 rev 0.8 C29).

When `sdd/config.json` sets `test_command`, skip caching (and continue past a missing Validation Contract section); `cache_test_contract` itself stays strict and, when the `test_scope` kernel cannot be loaded, exits non-zero with a one-line stderr message.

Each task lists its OWN test files only; the spec-wide contract is cached once with
`parrot sdd tests contract --spec <spec> --index <index>` (never hand-write `test_contract`). It accepts the flat
and the FEAT-709 `runners:` forms and always writes schema 2 (schema 1 is lifted on read to one pytest runner);
runner kinds, tiers and settings are checked against `.parrot/test_runners.toml`, and `check_task_graph.py` flags
unknown runners, forbidden tiers, invalid settings/extensions and unrecognised validation commands.

#### Delegation Contract (optional, per task)

Emit a `## Delegation Contract` packet ONLY for a task whose design is
complete. `design_complete: true` is a declaration the task author signs.

- List every target file with its `action` (`create`/`modify`), and give each
  `modify` target a REAL `expected_sha256` — compute it, never guess:
  `sha256sum <path>` or
  `shasum -a 256 <path>` on macOS (both print the hash first; take the first field).
- Every `create` target needs a block tagged `path=<target>` holding the new
  file's full content; every referenced block id must exist in the task file.
- Never leave placeholders (`...`, `TODO`, `FIXME`, `XXX`, `<angle>`,
  `raise NotImplementedError`) in an implementation block — the validator
  rejects them and the packet is not delegated.
- Hashes are re-validated at execution time, after dependencies land. If they
  are stale then, the executor refreshes the packet in the task file FIRST and
  only then re-runs `writer_generate`.
- Omit the section entirely when the task is not eligible. Most tasks are not,
  and that is the normal, expected route.

#### Numbered migration placeholder (`<NNN>`)

- A `CREATE` target may carry one literal `<NNN>` in its **file name** (e.g. `migrations/<NNN>_add_users.sql`); it
  matches ASCII digits (`[0-9]+`). The rest of the path stays exact: no globs (`*`, `?`, `[]`, `{}`), no `<NNN>` in a
  directory component, no second `<NNN>`, never on a `MODIFY` target.
- Each placeholder authorizes at most one changed file; exact declarations win over placeholders; protected paths
  (`sdd/tasks/`, `sdd/ledger/`, `.claude/` agent config) stay refused.
- Serialize parallel tasks that declare `<NNN>` in the same directory (`depends_on` or `parallel: false`) so they cannot
  pick the same migration number (`check_task_graph` warns `parallel-placeholder-collision`).
- Never put `<NNN>` in a Validation Command or test-contract target.

#### Complexity Contract (mandatory, per task)

Every generated task MUST carry a `## Complexity Contract` section containing
a JSON block with `schema_version: 1`.
- **`targets`**: A list of objects with `path` (repo-relative path) and
  `action` (`"CREATE"` or `"MODIFY"`, uppercase) matching the "Files to
  Create / Modify" table exactly.
- **`contract_symbols`**: The exact IDs of the existing symbols this task edits or references (e.g.,
  `"sym:<src>/<pkg>/module.py#ClassName.method"`). Include **every** existing symbol the task edits, at the narrowest
  qualname: the method, not its class. Only symbols in a `MODIFY` file count towards the blast radius.
- Legacy tasks without this section default to unknown complexity.
  Natural-language assurances cannot downgrade this — the deterministic
  evaluator, not the task author's prose, decides classification.

Example:
```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "<src>/<pkg>/module.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

7. Reserve task IDs:
   - For `type: feature`, run:
     `parrot sdd ids reserve --kind task --count <N> --base-branch <base_branch> --label <feature-slug>`.
   - Use returned IDs verbatim.
   - Stop if reservation fails.
   - For `type: hotfix`, do not reserve `TASK-NNN`; use local IDs
     `HOTFIX-<JIRA-KEY>-1`, `HOTFIX-<JIRA-KEY>-2`, and so on.
   - `--from-issue <issue-id>` (FEAT-566): the promoted task still gets a
     normally-reserved `TASK-NNN` here — a ledger issue id is never used as
     a task id. Seed Context/Scope from the selected issue and
     `wikitoolkit ledger context <issue.files...>` using repo-relative paths,
     not the issue ID. Preserve the selected FixPlan/claimed issue passed by
     `$sdd-fix`; a fresh ready-work query would omit that claimed issue.
     For standalone promotion locate the issue in `wikitoolkit ledger plan-fix --json`.
     Record `` **Discovered-from**: `issue:<id>` `` (`$sdd-done` closes the issue through it). Filing a task is not resolution:
     run `wikitoolkit ledger close <issue-id>` separately only after implementation
     and validation, with the two-key evidence required by `$sdd-fix`.
     Deprecated (FEAT-572): prefer `sdd-fix <issue-id>`, which routes the issue's group to
     the Fast or SDD lane; `--from-issue` stays for one deprecation cycle only.
7. Validate the task graph and report complexity:
   - `parrot sdd task graph sdd/tasks/index/<feature-slug>.json`
   - `parrot sdd task complexity sdd/tasks/index/<feature-slug>.json` (advisory, exits 0)
   - Above 40% strong, revise the split around high-impact symbols or state the reason in the final output
   - Declare a missed symbol for each path listed as undeclared
8. Create task files:
   - directory: `sdd/tasks/active/`
   - template: `sdd/templates/task.md`
   - filename: `TASK-NNN-<slug>.md` or `HOTFIX-<KEY>-N-<slug>.md`
   - `Feature` header must include `FEAT-NNN - <title>` for features
8b. Acceptance ownership (FEAT-1093), for a new ordinary feature index (`type: feature`):
    - before writing tasks run `parrot sdd spec criteria <spec> --json`; exit 1 (fix §5) or 2 (correct the
      input) stops decomposition. A spec without numbered criteria needs §5 numbered, confirmed with the user
    - assign work from `criteria[]`: each task file has exactly one `Covers: AC1, AC3` line in
      `## Acceptance Criteria`, and its index entry lists the same canonical IDs in `acceptance_criteria`
    - every criterion needs at least one owner and every task at least one criterion (documentation
      tasks included); several tasks may own one ID
    - header: `"acceptance_contract": "required"` and `"acceptance_contract_sha"` = the report's `digest`
    - independent of `validation_contract` and `test_contract`; generate those as before
    - an index without `acceptance_contract` is legacy: never add the keys or migrate it (warnings only);
      brief and hotfix indexes omit the keys and the `Covers:` line; keep unrelated keys when appending
    - revised §5 reports `criteria-stale`: review each changed statement and every affected task's
      ownership before writing the new digest; never restamp it to silence the finding
9. Create or update `sdd/tasks/index/<feature-slug>.json`:
   - preserve existing header if present
   - new headers include `"parallel_semantics": "exclusive"`; do not retrofit
     this onto legacy indexes whose `parallel: false` had different semantics
   - include `feature`, `feature_id`, `spec`, `type`, `base_branch`,
     `created_at`, `completed_at`, and `tasks[]`
   - each task entry includes id, slug, title, feature metadata, spec, status,
     priority, effort, dependencies, parallel fields, assignment timestamps,
     and file path
10. Validate the task graph before committing:
    - run `parrot sdd task graph sdd/tasks/index/<feature-slug>.json`
    - errors block the commit: fix file overlaps without dependency paths,
      unknown dependencies, cycles, and validation-contract errors, then rerun
    - resolve every warning: justify/remove edges, check possible missing
      dependencies, and replace generic parallelism notes with task evidence
    - acceptance codes (`criterion-uncovered`, `criterion-unknown`, `criterion-invalid-id`,
      `criterion-duplicate-id`, `task-without-criterion`, `criteria-mismatch`, `criteria-stale`, §5 parser
      codes) are errors on a required index; on a legacy index they are warnings to report, not repair
    - report the task count, wave count and maximum width; justify width 1
      for multi-task features
11. Commit:
   - preserve unrelated staging; stop before committing if it is outside this run's scope
   - stage only `sdd/tasks/index/<feature-slug>.json` and new active task
     files
   - verify cached names
   - commit `sdd: add <N> tasks for FEAT-NNN - <feature-slug>`
   - publish the base branch: `git pull --no-rebase --no-edit origin <base_branch> && git push origin <base_branch>`
     — worktrees are created from `origin/<base_branch>`, so an unpushed task set is invisible to the
     next implementation run; on failure never force, stop and print that exact command

## Output

Count the delegation-eligible tasks first, so the report shows how many tasks
the targeted writer will receive when the worker runs:

```bash
grep -l '^## Delegation Contract' sdd/tasks/active/TASK-*.md | wc -l
```

Report:

```text
Generated and committed <N> tasks for FEAT-NNN - <feature-slug>
Tasks created:
  TASK-NNN - <title> [priority/effort]
Delegated: <D>/<N> tasks carry a Delegation Contract (list them, or "none")
Graph: <N> tasks, <W> waves, max width <M>
Worktree: not created; sdd-start provisions it before implementation.
Next:
  $sdd-start TASK-NNN
```

## References

- `sdd/templates/task.md`
- `sdd/WORKFLOW.md`
- `parrot.sdd.scripts.sdd_meta`
- `parrot.sdd.scripts.reserve_ids`
- `parrot.sdd.scripts.check_task_graph`
