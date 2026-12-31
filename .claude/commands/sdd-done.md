---
model: haiku
description: Verify that a feature's tasks were implemented, check for merge blockers, snapshot ledger issues, push the branch, and clean up the worktree.
---

# /sdd-done — Verify, Check Blockers, Snapshot, Push, and Cleanup a Feature

Verify that a feature's tasks were implemented in its worktree, check for merge
blockers scoped to the current feature, snapshot ledger issues on base branch,
ensure the branch is pushed, and clean up the worktree.

**This command runs on the spec's `base_branch`** — read from the spec's
YAML frontmatter (FEAT-145). For `type: feature` that is the `base_branch` (default)
or the `staging_branch` (during a release freeze); for `type: hotfix` that is the `hotfix_base` — all from `sdd/config.json`.
It may be invoked from the main repo or from inside the feature worktree, but
**always on the host — never from inside a sandboxed `sdd-worker` session**: pushing needs
`github.com`, which that sandbox deliberately cannot reach. It looks INTO the worktree to
verify work, but modifies state only on `base_branch`.

## Usage
```
/sdd-done FEAT-014
/sdd-done videoreel-visual-changes
/sdd-done FEAT-014 --dry-run           # show what would change, don't change anything
/sdd-done FEAT-014 --merge             # direct merge into base_branch (checks blockers)
/sdd-done FEAT-014 --force             # mark done even if some checks fail, bypass blockers
/sdd-done FEAT-014 --sync-down         # for hotfixes: after the user merges the PR
                                       # to the hotfix base, propagate the change to staging + integration
                                       # (mostly redundant with a sync-down automation, if you run one)
/sdd-done FEAT-014 --sync-dev          # deprecated alias for --sync-down
```

## Guardrails
- **Targets the spec's `base_branch`** (read from spec frontmatter — the configured `base_branch` for features, the `hotfix_base` for hotfixes). From the main repo it must be checked out on that branch; from inside the feature worktree (`IN_WORKTREE=1`, Step 1) every primary-checkout path goes through `$MAIN_ROOT` / `$WORKTREES_DIR`.
- Do NOT mark tasks as done unless evidence exists in the worktree (commits, files).
- Do NOT modify the spec — only task statuses and task files.
- If a task has no evidence of implementation, flag it explicitly.
- Always show a verification report before making changes.
- **Required E2E evidence (FEAT-581) is checked in Step 4.6, before any
  stamp/push/PR/merge/cleanup.** Missing, stale, tampered, blocked or failed
  required evidence aborts the whole command. `--force` bypasses per-task
  partial/missing evidence (Step 6) and ledger merge blockers (Step 9) —
  it never bypasses a required E2E gate (spec AC9).
- **Acceptance (FEAT-1093):** on an index with `acceptance_contract: "required"`, this host command alone
  first stamps the feature `completed_at`, and only after Steps 5.1 and 6.1 are clear. `--force` never
  clears an acceptance blocker.

> **CRITICAL — `/sdd-done` NEVER pushes to the `hotfix_base` and NEVER merges into it (FEAT-145, FEAT-698).**
> It opens the PR itself in every flow, against the flow's `base_branch` — the `hotfix_base` for a
> hotfix brief, the `base_branch`/`staging_branch` for a feature. Merging a hotfix-base PR is the human act:
> `--merge` with `BASE_BRANCH == $HOTFIX_BASE` is refused before anything is pushed, under every
> flag combination — including `--force`. After a `main` PR merges,
> any sync-down automation your repo runs propagates it to the staging and integration branches; if it
> fails or you are offline, re-run with `--sync-down`. (`--sync-dev` is a deprecated alias.)

## Steps

## Durable review boundary (FEAT-584)
Before feature review, settle owned attempts and supervised validations and close execution.
Unknown activity is a blocker, never evidence of an idle worktree. Persist the checkpoint,
record actual supported compaction outcome once per checkpoint/context, revalidate and start
a fresh reviewer. Unsupported contexts continue from checkpoint with an explicit reason.
Keep review criteria, adversarial checks, full lint, integration validation and ledger gates.
Changes after checkpoint require new hashes/evidence and invalidate old review coverage.
For sdd-done, preserve existing verification stamping, approval and push/merge policy;
do not run task closure again on base_branch and do not clean worktrees with unknown activity.

### 1. Verify We're on the Base Branch (FEAT-145)

Read the spec's frontmatter to discover `BASE_BRANCH`:

```bash
META=$(parrot sdd docs parse "<spec-path>")
TYPE=$(echo "$META" | awk '{print $1}')
BASE_BRANCH=$(echo "$META" | awk '{print $2}')
# Branch names come from sdd/config.json: hotfix_base, staging_branch, base_branch
HOTFIX_BASE=<hotfix_base>; STAGING_BRANCH=<staging_branch>; INTEGRATION_BRANCH=<base_branch>
CURRENT_BRANCH=$(git branch --show-current)

# /sdd-done runs either from the main repo or from inside the feature worktree
# (the sdd-worker agent runs it from its own worktree). Resolve the primary
# checkout once and address it ONLY through these variables afterwards.
MAIN_ROOT=$(cd "$(git rev-parse --path-format=absolute --git-common-dir)/.." && pwd)
WORKTREES_DIR=$(parrot sdd worktree root --root "$MAIN_ROOT") || exit $?
IN_WORKTREE=0
if [[ "$(git rev-parse --path-format=absolute --git-dir)" != "$(git rev-parse --path-format=absolute --git-common-dir)" ]]; then
    IN_WORKTREE=1
fi
```

If `IN_WORKTREE=0` and `CURRENT_BRANCH != BASE_BRANCH`, abort:
```
⚠️  /sdd-done must run on the spec's base_branch (got <CURRENT_BRANCH>, expected <BASE_BRANCH>).
   Switch: git checkout <BASE_BRANCH>
```

If `IN_WORKTREE=1`, the current branch is the feature branch — that is expected,
skip the base-branch check. Only the PR flow is available from here: `--merge`
and `--sync-down` are refused in Steps 9.2 / 9.5 because they need a writable
checkout of `BASE_BRANCH`. The worktree sandbox keeps the primary checkout
read-only except its `.git` and `$WORKTREES_DIR`, so: never `cd` to
`$MAIN_ROOT`, never write anywhere else under it, and reference every
primary-checkout path through `$MAIN_ROOT` / `$WORKTREES_DIR` (never relative
to the worktree's cwd). Ledger writes that need the primary checkout fall back
to `(NOT filed: shared ledger is read-only)` as documented in `sdd-worker`.

### 1.1. Retry Prepared Closures (FEAT-1031)

Ledger issues close through one host coordinator (`parrot sdd closeout resolve-issues`): **assert** → **prepare**
(Step 8.1) → **confirm** after integration (Step 9.4). Preparing never closes an issue, and nothing here uses
`ledger close --force`. At host entry, finish closures an earlier run left pending, once. Skip it under `--dry-run`:

```bash
parrot sdd closeout resolve-issues --action retry --root "$MAIN_ROOT"
```

It needs no worktree: the prepared evidence is durable. Exit 4 (pending) and exit 3 (blocked or conflict) are
reported in Step 12 with their operation IDs; neither stops this closeout, and there is no retry loop.

### 2. Resolve the Feature
1. Glob `sdd/tasks/index/*.json` (excluding `_orphans.json`) and find the
   per-spec index whose header matches the user's input. Match against:
   - `feature_id` — exact match (e.g., `"FEAT-014"`)
   - `feature` — exact match (e.g., `"videoreel-visual-changes"`)
   - `feature_id` — numeric suffix (e.g., `"014"` → `"FEAT-014"`)
   - `feature` — substring match (e.g., `"videoreel"` → `"videoreel-visual-changes"`)
   If no match, list available features (one per per-spec index file) and ask the user to clarify.
2. Read the spec file referenced by the per-spec index header.
3. The list of tasks for this feature is the `tasks[]` array in the matched per-spec index file.

### 2b. Brief Lane (FEAT-698)

A brief (`/sdd-brief`) has no FEAT/TASK ids and lives only in its worktree, so it
gets its own lane instead of conditionals threaded through the feature lane.

1. If the input is not a `FEAT-*` id/slug, treat it as a brief KEY or slug. Scan
   `$WORKTREES_DIR` for `hotfix-*` / `fix-*` worktrees containing
   `sdd/briefs/<slug>.index.json`. This works from inside the worktree and from the
   main repo **on any branch** — the brief lane never checks out `BASE_BRANCH` and
   never runs `git checkout` in the shared checkout.
2. Read `base_branch` and `ledger_issue` from the frontmatter of the document the index header names in `spec`
   (`sdd/briefs/<slug>.brief.md`, or `<slug>.plan.md` for a `/sdd-brief --plan` run). Set `BASE_BRANCH` accordingly and `BRANCH` to the worktree's branch.
3. Verify every task in the per-brief index is `done`, then run the brief's
   `## Validation Commands` from the worktree root. Any failure aborts.
   Apply the host reconciliation and environment-error rules in Step 4.7 before verifying a required check. When `test_command` is set, run it once from the worktree root too. An outstanding or failed required check stops the brief as in Step 6.
4. Skip `parrot sdd task close`, the ledger snapshot (Step 9.1) and E2E (as `TYPE == hotfix`
   does). Briefs close in place — there is no `active/` → `completed/` move.
5. Continue at Step 8 / 9.2 using `$BRANCH` for every push and PR head.
6. **Fix-group issues (FEAT-965, FEAT-1031).** Read `ledger_issues` (fallback `[ledger_issue]`) and `claim_actor`
   from the brief frontmatter. A brief without `ledger_issue` skips this step.
   - When every check of step 3 passed, stamp the verified tasks and commit only the brief index. A `partial` or
     `forced` stamp is preserved:
     ```bash
     BRIEF_INDEX="$WORKTREE_PATH/sdd/briefs/<slug>.index.json"
     jq '(.tasks[] | select(.status == "done") | .verification) |= (. // "verified")' \
       "$BRIEF_INDEX" > "$BRIEF_INDEX.tmp" && mv "$BRIEF_INDEX.tmp" "$BRIEF_INDEX"
     git -C "$WORKTREE_PATH" add -- "$BRIEF_INDEX"
     git -C "$WORKTREE_PATH" diff --cached --quiet || git -C "$WORKTREE_PATH" commit -m "sdd: verify brief tasks — <slug>"
     ```
   - Before any push, plan the closures. The plan is read-only:
     ```bash
     parrot sdd closeout resolve-issues --action plan --worktree "$WORKTREE_PATH" \
       --index sdd/briefs/<slug>.index.json --base "origin/$BASE_BRANCH"
     ```
     Handle each candidate as Step 7.1 says, then prepare at Step 8.1 with this index and confirm at Step 9.4.
     Under `--dry-run`, run only the plan.

### 3. Locate the Worktree
Find the feature's worktree:
```bash
git worktree list | grep "feat-<FEAT-ID>"
```
Extract the worktree path. If no worktree found:
```
⚠️  No worktree found for FEAT-<ID>.
   Looking for branch feat-<FEAT-ID>-<slug> in remote...
```
Fall back to checking remote branches.

### 4. Gather Evidence from the Worktree
For each task in the feature, check the WORKTREE for implementation evidence:

**a) Git history check (in the worktree):**
```bash
git -C <worktree-path> log --oneline --grep="TASK-<NNN>"
git -C <worktree-path> log --oneline --grep="<task-slug>"
```

**b) File existence check (in the worktree):**
Read the task file and extract the "Files to create/modify" section.
```bash
test -f <worktree-path>/<filepath>
```

**Note:** Per-task test runs are recorded (FEAT-695) and aggregated in §4.7 — this step does not run tests.

### 4.5. Full Lint Pass (once per feature)

Per-task lint is engine-owned. This step is the ONE place the feature's lint is applied,
through the shared diff-scoped command; it never runs `ruff --fix`/`black` directly and
never stages or commits formatter output itself. Use the feature index's own `base_branch`:

```bash
WT="<worktree-path>"
# Normal run: apply only verified edits to lines this feature changed, committed by the command.
parrot sdd lint apply --worktree "$WT" --base "origin/<base_branch>"
# --dry-run: report only; check never writes source, index or commits.
parrot sdd lint check --worktree "$WT" --base "origin/<base_branch>"
```

Read the JSON report on EVERY exit, including exit 1: `skipped`, `errors`, `residual` and
`tool_error`. Exit 2, or a failure-class skip (`scope_unavailable`, `invalid_config`,
`dirty_worktree`, `stale_snapshot`, `tool_unavailable`, `tool_failed`, `interrupted_pass`,
`deadline_exceeded`) even with exit 1, is NOT a performed lint pass: report it under Lint residual
and do not claim success. Findings on lines this feature did not change are residual debt, never
something to clean up deliberately. Correctness errors (`E9`, `F63`, `F7`, `F82`) are merge blockers:
they turn Step 6 into the "issues" branch. Refresh checkpoint/review evidence after any commit the
command made, and keep the tool-failure handling that already exists.

#### Hook-context helper (FEAT-764)

The hook-context writer is used by §4.6, §4.8 and later abort paths.
Define it once, before the first call site:

```bash
# Hook-context writer (FEAT-764). $1 = abort_reason ("" when not aborting).
write_hook_context() {
  HOOKS_DIR="${SDD_HOOKS_ARTIFACT_ROOT:-/tmp/claude-$(id -u)/sdd-hooks}/$FEAT_ID"; mkdir -p "$HOOKS_DIR"
  FEAT_ID="$FEAT_ID" BRANCH="$BRANCH" BASE_BRANCH="$BASE_BRANCH" WORKTREE_PATH="$WORKTREE_PATH" \
  SPEC_PATH="${SPEC_PATH:-sdd/specs/<feature-slug>.spec.md}" TEST_REPORT_MD="${TEST_REPORT_MD:-}" \
  GATE_JSON="${GATE_JSON:-}" PR_URL="${PR_URL:-}" MERGE_SHA="${MERGE_SHA:-}" \
  HOOK_ABORT_REASON="$1" DRY_RUN="${DRY_RUN:-}" parrot sdd closeout context "$HOOKS_DIR/context.json"
}
```

### 4.6. Verify E2E Evidence (FEAT-581)

Before any closeout mutation — Step 5's report is descriptive, but Step 7's
index stamp, Step 8's push, Step 9's merge-blocker check, Step 9.2's PR/merge
and Step 11's cleanup are not — the E2E evidence gate runs as **code**, not as
instructions (FEAT-703). It is **read-only**: it never runs pytest, a target,
or the ordinary task test suite; it only checks evidence a prior run already
produced (the dev-loop QA E2E stage, TASK-3542, or a manual `parrot e2e run`).
It also never reads an `e2e-exploration.json` report — exploratory-tier
scenarios can never satisfy or count toward this gate (spec §2/M8: exploration
cannot supply gate `passed`).

```bash
GATE_JSON=$(parrot sdd tests e2e-closeout \
    --spec "<spec-path>" --feat-id "$FEAT_ID" --worktree "$WORKTREE_PATH")
GATE_EXIT=$?
```

The gate reads the spec's `e2e.policy`, resolves the worktree-scoped plan at
`sdd/tasks/e2e/<feature-slug>.md`, and runs the same read-only validator the
Codex twin (`.agents/skills/sdd-done/SKILL.md`) consumes. Its stdout is one
JSON object: `policy`, `status`, `gate_satisfied`, `reason_codes`, `allowed`.

- **`GATE_EXIT` is 0** — record the `E2E: <policy> — <status>` line from
  `GATE_JSON` and continue. This covers `none` (exempt — no execution expected
  or fabricated), `optional` (**advisory only**: a failed, blocked or missing
  optional result never blocks closeout, but it is reported honestly in Step 5
  and Step 12, never silently upgraded to a pass), and `required` satisfied.
- **`GATE_EXIT` is non-zero** — **abort the entire command now**, before
  Step 5's report is even built:
  ```
  ⚠️  Required E2E evidence is <status> for FEAT-<ID> (reason: <reason_codes>).
     /sdd-done cannot stamp, push, open a PR, merge or clean up this feature
     until `parrot e2e verify --plan sdd/tasks/e2e/<feature-slug>.md` reports
     PASS with gate_satisfied: true.
     This is NOT bypassed by --force: --force only overrides per-task
     partial/missing evidence (Step 6) and ledger merge blockers (Step 9),
     never a required E2E gate (spec AC9).
  ```
  Exit nonzero. `--dry-run` still shows this refusal and stops the same way
  it stops after Step 5 — it never proceeds to a mutating step.
  Before exiting, run the `on_failure` hooks (FEAT-764; non-blocking, never changes this abort, exit code ignored):
  `write_hook_context "E2E gate <status>"; parrot sdd closeout run --event on_failure --context "$HOOKS_DIR/context.json" --root "$WORKTREE_PATH" || true`

The decision table itself — policy resolution (a missing `e2e` key defaults to
`optional`; a present but malformed value is never coerced to a safe default),
missing plans, validator errors, and an uninstalled `ai-parrot-server` — lives
in `parrot.sdd.scripts.check_e2e_closeout`. Do not restate or
re-derive it here: **the exit code is the contract**, and the gate takes no
`--force` argument, so there is nothing for a generic force to bypass.

Carry `GATE_JSON` into Step 5's report and Step 12's output as an `E2E:` line.

### 4.6b. Documentation Check (FEAT-801)

Run the documentation check. This step never blocks closeout; `--force` has nothing to bypass.

```bash
DOCS_JSON=$(parrot sdd techwiki check --spec "$SPEC_PATH" --root "$WORKTREE_PATH" --json 2>/dev/null) || true
```

Record the result:
- Exit 0 with JSON → `Docs: <policy> — <status>[ (missing: <pages>)]`
- Exit 2 → `Docs: invalid — <reason_codes>` (malformed `docs:` block or usage error) — continue
- Any other failure → `Docs: check failed (exit $?) — see output` — continue

Carry the `Docs:` line into Step 5's report, the PR body Evidence section and Step 12's output.
No exit code of `techwiki check` aborts closeout.

### 4.7. Test Report (FEAT-695)

Run the host checks against the feature worktree, including its import paths. Read sandbox-deferred IDs and prerequisites from the Completion Notes (the `host_deferred` row `finalize` renders, or the hand-written note). Verify commands and selectors against project-owned test configuration before running them. Reconcile the normal host run with the deferred list using per-test results: a skip, deselection, cached worker result or zero collection does not establish host execution. Run the outstanding IDs or bounded suite on the host. Run every deferred ID explicitly unless per-test output (`-rA` or a junit report) shows it ran and passed. Record each command, affected tests, exit status when run and outcome. Report a confirmed missing prerequisite as an environment error with a rerun command. An assertion or unexplained import/collection error remains a failure, including when another test lacked configuration. A required check that never ran stays pending and blocks verification. Preserve the nonzero configured-command merge blocker and omit credential values from evidence.

When `test_command` in `sdd/config.json` is set (non-blank), skip `select_tests` and `test_report` and run that command once from the feature worktree root instead: record the command, its exit code and the tail of its output, and treat a non-zero exit as a merge blocker. When it is null, the FEAT-699 steps below run unchanged. If the run executed zero tests (no `pytest` invocation, or 0 collected), report "⚠️ not run — no tests selected", never ✅ — even when `test_report render` prints its ✅ gate line.

Aggregate the per-task test results recorded during implementation into a `## Tests` section for the PR body.
Rendering the report never blocks closeout and never changes an exit code (a missing or corrupt record is reported, not fatal). An outstanding or failed required check does block (Step 6).

```bash
IDX="sdd/tasks/index/<feature-slug>.json"
TEST_REPORT_MD="${SDD_TEST_REPORT_DIR:-/tmp/claude-$(id -u)/sdd-tests}/FEAT-<ID>/pr-tests.md"
mkdir -p "$(dirname "$TEST_REPORT_MD")"

# FEAT-699: the feature tier always re-runs FRESH at the final HEAD (contract-driven, cheap); decide-rerun
# prints `rerun` for any non-empty index. Gate = new reds (+ unknowns) vs origin/<base_branch>.
DECISION=$(parrot sdd tests report decide-rerun --index "$IDX")
```

If `DECISION` is `rerun`, run the feature-tier suite once at the final HEAD in the background
(`run_in_background: true`), with every task file of the index and without writing to the ledger:

```bash
timeout -k 10 1800 parrot sdd tests select --tier feature --base origin/<base_branch> \
  --worktree "$WT" --index "$IDX" $(printf -- '--task-file %s ' <every task file of the index>) \
  --feature FEAT-<ID> --report-task _rerun --no-ledger --timeout 300 --run
```

The feature tier is driven by the index's `test_contract` and always runs fresh (`--fresh` is the feature-tier
default). The rendered table has **New red**, **Baseline red** and **Unknown** columns, a `cached` line for
unchanged green targets, and a gate line: the PR is blocked only by new reds or unknowns; baseline reds are
reported, not blocking. Rows are labeled `<runner>:<distribution>` with `n/a` for cache/baseline for non-pytest runners.

Then render the section (always, even when the re-run was skipped or failed):

```bash
parrot sdd tests report render --index "$IDX" --worktree "$WT" --out "$TEST_REPORT_MD"
```

`render` always writes `$TEST_REPORT_MD` and exits 0 — an unusable index yields a visible
`## Tests — no data` section instead of an error, so no later step can fail on a missing file
(issue:326c8c0da36c). Only a malformed invocation exits 2.

### 4.8. Closeout Hooks — pre_pr (FEAT-764)

Repository-defined hooks from `.parrot/sdd_hooks.toml` (absent file ⇒ only the built-in `secret-leaks` check). The dispatcher is
code; **its exit code is the contract** — do not re-derive it here. A blocking `pre_pr` failure is
never bypassed by `--force`. `pre_pr` runs under `--dry-run` too. The dispatcher prints one JSON
object on stdout (`event`, `results[]`, `pending_agents[]`, `blocking_failed`, `evidence_md`).

The hook context is one JSON file written by `write_hook_context` (defined in the
Hook-context helper section above §4.6). Fields not yet known at early call sites
(`test_report_md`, `pr_url`, `merge_sha`) are null.

```bash
write_hook_context ""
HOOKS_OUT=$(parrot sdd closeout run --event pre_pr \
    --context "$HOOKS_DIR/context.json" --root "$WORKTREE_PATH" ${DRY_RUN:+--dry-run})
HOOKS_EXIT=$?
```

`DRY_RUN` is `1` when the command was invoked with `--dry-run`, otherwise empty.

| `HOOKS_EXIT` | Meaning | Action |
|---|---|---|
| `0` | every blocking hook passed (non-blocking failures allowed) | `EVIDENCE_MD=$(jq -r '.evidence_md' <<<"$HOOKS_OUT")`; count `results[]` by status for Step 12's `Hooks:` line; continue to §5 |
| `3` | agent hooks pending | run the agent loop below |
| `1` | a `blocking` pre_pr hook failed | run on_failure (below), then abort before Step 7 |
| `2` | config or usage error (a malformed `.parrot/sdd_hooks.toml` fails closed) | run on_failure, then abort before Step 7 |

**Agent loop (exit 3).** For each entry of `pending_agents[]` in `HOOKS_OUT`, in order:
1. Launch it: `Agent(subagent_type=<agent>, prompt=<prompt>)`.
2. Record its outcome:
   ```bash
   parrot sdd closeout run --event pre_pr --feat-id "$FEAT_ID" --root "$WORKTREE_PATH" \
       --record "<name>" --status pass|fail --summary "<one line>"
   ```
After all entries are recorded, finalize (unrecorded pending hooks become failures):
```bash
HOOKS_OUT=$(parrot sdd closeout run --event pre_pr --feat-id "$FEAT_ID" --root "$WORKTREE_PATH" --finalize)
HOOKS_EXIT=$?
```
`--finalize` returns `0` (continue as above) or `1` (abort as below).

**Abort (exit 1 or 2 after finalize):** `write_hook_context "pre_pr blocking hook failed"` (or the
config-error reason), then
`parrot sdd closeout run --event on_failure --context "$HOOKS_DIR/context.json" --root "$WORKTREE_PATH" || true`,
and stop. `on_failure` never changes the abort; its exit code is ignored.

The `EVIDENCE_MD` value is appended to the PR body in §9.2 as `## Evidence` when non-empty.

### 5. Build Verification Report
Classify each task:

- **✅ VERIFIED** — commit found AND files exist AND no required check is outstanding or failed.
- **⚠️ PARTIAL** — commit found but some files missing, or a required check is outstanding or failed.
- **❌ NO EVIDENCE** — no matching commits, files don't exist.

Present the report:
```
📋 Verification Report: FEAT-<ID> — <title>

Worktree: .parrot/worktrees/feat-<ID>-<slug>
Branch: feat-<ID>-<slug>
Commits found: <N>
Tasks: <total> total, <verified> verified, <partial> partial, <missing> missing
Lint: <autofixed files> auto-fixed, <fixed> hand-fixed, <residual> residual (<blocking> blocking)
E2E: <policy> — <status> (gate_satisfied: <bool>)
Tests: <passed>/<tests> (<failed> failed) — re-run: done

  ✅ TASK-096 — Scene Editor Refactor
     Commits: feat(videoreel): TASK-096 — Scene Editor Refactor (abc1234)
     Files: src/lib/components/SceneEditor.svelte ✅

  ⚠️ TASK-097 — Visual Transitions
     Commits: feat(videoreel): TASK-097 — Visual Transitions (def5678)
     Files: src/lib/components/Transitions.svelte ✅ | src/lib/utils/transitions.ts ❌

  ❌ TASK-098 — Export Pipeline
     Commits: none found
     Files: src/lib/utils/export.ts ❌
```

#### 5.1. Acceptance Check (FEAT-1093)

Feature flows only: **never call `converge` for briefs or hotfixes**. Run it after the host checks
(§4.7) and the existing gates (§4.6, §4.8), with the Step 5 classifications in hand and before any
acceptance mutation or confirmation. It adds a gate and replaces none of the existing ones.

The index header sets the policy. `acceptance_contract: "required"` **enforces** the result. Without
the key the feature is **legacy**: print the rows and diagnostics as warnings, never apply, never
block on any exit code, and close as before. Any other value is invalid and blocks.

**Build the host input** (schema 1) from this run, outside the worktree's tracked files:

```bash
ACCEPT_DIR="${SDD_HOOKS_ARTIFACT_ROOT:-/tmp/claude-$(id -u)/sdd-hooks}/$FEAT_ID"; mkdir -p "$ACCEPT_DIR"
INDEX="sdd/tasks/index/${FEATURE_SLUG}.json"
# Digest used for index_sha (the parsed index) and command_sha (the argument vector).
digest_index() { jq -cjS . "$1" | sha256sum | cut -d' ' -f1; }
digest_command() { printf '%s\n' "$@" | jq -cjRn '[inputs]' | sha256sum | cut -d' ' -f1; }
digest_index "$WORKTREE_PATH/$INDEX"      # index_sha, computed before any host edit
digest_command pytest <test path> -q      # the words of one backticked Validation Command of a task
git -C "$WORKTREE_PATH" rev-parse HEAD    # head_sha
```

Write `$ACCEPT_DIR/verification.json` with exactly these keys (arrays are explicit, even when empty):

```json
{"schema_version": 1, "feature_id": "FEAT-<ID>", "head_sha": "<full HEAD>", "index_sha": "<digest>",
 "tasks": [{"task_id": "TASK-<NNN>", "verification": "verified", "commits": ["<full sha>"],
            "files": ["<declared path>"],
            "required_checks": [{"check_id": "<test id, suite or command_sha>", "outcome": "passed"}],
            "runs": [{"task_id": "TASK-<NNN>", "head_sha": "<revision run>", "command_sha": "<digest>",
                      "outcome": "passed", "passed": 3, "failed": 0, "errors": 0, "skipped": 0,
                      "source": "host", "check_ids": []}]}]}
```

- One verdict for **every** task in the index, including pending ones.
- `verification`: `verified` (✅), `partial` (a required check is outstanding or failed), `forced`, or
  `missing` (no evidence, or declared files absent). `partial` without a `required_checks[]` entry
  makes the input invalid.
- `commits[]` are full local commit IDs; `files[]` are exactly the paths of the task's "Files to
  Create / Modify".
- `required_checks[]` come from the task's `host_deferred` lines and Validation Commands. A
  `check_id` is the test ID or suite a `host_deferred` line names, or a command's `command_sha`.
  `outcome` is `passed`, `failed` or `pending`.
- Every `runs[]` entry must use a declared Validation Command of that task; any other `command_sha`
  makes the **whole input** invalid. `outcome` is `passed`, `failed`, `timed_out` or `unavailable`;
  `source` is `host` or `task`; counts come from the actual output. To prove a deferred test or suite,
  run the declared command with per-test output and list the `check_id` in that run's `check_ids[]`
  only when the output shows it ran and passed.
- Never attribute the feature-tier re-run or a configured `test_command` result to a task. A repair
  alone does not clear an original failure: run the original task's declared commands at HEAD too.
- No raw output, environment or secrets.

**Finish an interrupted publication first (required feature, never under `--dry-run`).** A crash between
writing and committing leaves tracked files dirty, so `check` would only answer stale:

```bash
JOURNAL="$(git -C "$WORKTREE_PATH" rev-parse --path-format=absolute --git-common-dir)/parrot-acceptance/$FEAT_ID.json"
jq -e '.files' "$JOURNAL" >/dev/null 2>&1 && jq -r .report_id "$JOURNAL"
```

When it prints a report ID, run the `apply` call below with that ID and `"packets": []` before `check`.
It republishes the journaled files and pauses; show the result and stop.

**Check** (read-only):

```bash
parrot sdd converge check --feature "$FEAT_ID" --worktree "$WORKTREE_PATH" --json \
    < "$ACCEPT_DIR/verification.json" > "$ACCEPT_DIR/report.json"
ACCEPT_EXIT=$?
```

**Present the table before any write**: every row of `rows[]` with its state, all covering tasks,
reasons and the proposed `actions[]`, followed by `diagnostics[]`, `head_sha` and `report_id`:

```
| Criterion | State       | Tasks              | Reasons                      | Action |
|-----------|-------------|--------------------|------------------------------|--------|
| AC1       | evidenced   | TASK-096           | passed validation <sha>      | none   |
| AC2       | unevidenced | TASK-097           | lacks attributable evidence  | warn   |
| AC3       | uncovered   | —                  | No task owns this criterion. | plan_owner |
| AC4       | failed      | TASK-098, TASK-099 | unsuccessful validation      | repair |
```

`evidenced` means the listed owners have attributable passing checks, not that the mapping is right:
review the criterion text against the task IDs. Also write these rows, the warnings, the evaluated
HEAD, the `report_id` and the evidence references as a `## Acceptance` section to
`$ACCEPT_DIR/acceptance.md`. **`--dry-run` ends here**: no apply, IDs, issues or round counting.

| `ACCEPT_EXIT` (required feature) | Meaning | Action |
|---|---|---|
| `0` | clear, possibly with `unevidenced` warnings | record a passed recheck (below), continue to Step 6; recheck in 6.1 |
| `1` | actionable gaps | apply (below), then stop |
| `2` | invalid input or mapping | no writes; report the diagnostics, stop, correct and rerun |
| `3` | stale HEAD, index, spec mapping or dirty tracked files | no writes; rebuild the input from a fresh verification |

**Exits 1, 2 and 3 block the release, even with `--force`.** A blocked run never pushes the feature,
opens a PR, stamps completion or removes the worktree. Before stopping, run the `on_failure` hooks
(non-blocking, exit code ignored): `write_hook_context "acceptance check blocked"; parrot sdd closeout run --event on_failure --context "$HOOKS_DIR/context.json" --root "$WORKTREE_PATH" || true`

**Record a passed recheck (exit 0, required feature, never under `--dry-run`).** `check` writes nothing,
so a repaired failure stays open in `acceptance_rounds` until `apply` records it:

```bash
jq '[.acceptance_rounds // [] | group_by(.obligation_key)[] | last | select(.outcome != "passed")] | length' \
    "$WORKTREE_PATH/$INDEX"
```

On a nonzero count with `completed_at` unset, run the `apply` call below with `"packets": []` and this
report ID. It commits only the recheck events (`paused`, no `task_ids`). That commit moves HEAD, so run
the declared commands again, rebuild the input and check once more before continuing. If `apply` answers
`No blocked plan to apply.`, nothing could be recorded: keep it as a warning and continue.

**Apply (exit 1, never under `--dry-run`)** needs no confirmation. Write
`$ACCEPT_DIR/apply.json` as `{"verification": <the same input>, "packets": [...]}`, then:

```bash
REPORT_ID=$(jq -r '.report_id' "$ACCEPT_DIR/report.json")
parrot sdd converge apply --feature "$FEAT_ID" --worktree "$WORKTREE_PATH" \
    --base-checkout "$MAIN_ROOT" --report-id "$REPORT_ID" --json < "$ACCEPT_DIR/apply.json"
```

- `--base-checkout` is a clean checkout of the index's `base_branch`, not the feature worktree; ID
  reservation runs there. If it is dirty or on another branch, report that and stop.
- A packet is `{"obligation_key", "title", "task_markdown", "depends_on": []}`, one per obligation
  that needs a **new** task (the writer reuses open work by itself). Send `packets: []` first when
  unsure: a `missing` list names the keys to supply, with nothing reserved. Send that second call
  with the same report ID.
- Build packets only from approved sources, following the `/sdd-task` rules. `task_markdown` starts
  with a `# ` title line and has nonempty `## Files to Create / Modify`,
  `## Implementation Blueprint`, `## Acceptance Criteria` (one `Covers:` line) and
  `## Validation Commands`. Paths come from the spec or the original task; commands are the original
  task's or a `pytest` call scoped to the spec's test operands. Never derive a command from criterion
  prose, and never name a protected path. If the sources cannot support a complete task, name the
  missing scope and stop.

Show the JSON result and stop, whatever it says:

| `disposition` | What to show |
|---|---|
| `paused` | `task_ids` (created and reused); implement them with `/sdd-start <TASK-ID>` in the feature worktree, then rerun `/sdd-done FEAT-<ID>` |
| `escalated` | two unsuccessful rounds: the `escalated` keys and `task_ids`; a human decides, no further tasks |
| `routed` | the feature was already completed and is unchanged: `issue_ids`; hand off with `/sdd-fix <issue-id>` |
| `stale`, `invalid`, `failed` | the `message`, plus `journal` / `task_ids` / `missing` for reconciliation; never retry an uncertain reservation or filing |

### 6. Confirm
If all tasks are ✅ VERIFIED:
```
All tasks verified. Proceed with closing? (Y/n)
```

If any tasks are ⚠️ PARTIAL or ❌ NO EVIDENCE:
```
<N> task(s) have issues. Options:
  1. Close verified tasks only (mark others as "pending")
  2. Close all with --force (mark partial as "done-with-issues")
  3. Abort — fix issues first
```

**Outstanding or failed required checks.** A task closed `partial` for a deferred check stays so until the host run of that check passes; then stamp it `verified`. While one is outstanding or failed, stop before closing anything. `--force` overrides the stop but stamps those tasks `forced`, never `verified`, lists the checks in the PR body and is refused together with `--merge`.

If `--dry-run`, show the report and STOP.
If `--force`, close all tasks regardless — except that it never passes a blocked acceptance check (Step 5.1).

#### 6.1. Acceptance Recheck (FEAT-1093)

Required features only. After confirmation and **immediately before Step 7 changes anything**, run the
check again on the identical input and compare the report IDs:

```bash
parrot sdd converge check --feature "$FEAT_ID" --worktree "$WORKTREE_PATH" --json \
    < "$ACCEPT_DIR/verification.json" > "$ACCEPT_DIR/recheck.json"
RECHECK_EXIT=$?
[[ $RECHECK_EXIT -eq 0 && "$(jq -r .report_id "$ACCEPT_DIR/recheck.json")" == "$(jq -r .report_id "$ACCEPT_DIR/report.json")" ]] \
    || { echo "⚠️  Acceptance changed after confirmation (exit $RECHECK_EXIT). Nothing was stamped."; exit 1; }
```

A nonzero exit or a different ID voids the confirmation: stop and start again from verification.
Any implementation change after the evaluated HEAD needs a new check.

### 7. Close & Stamp Verification (on feature branch)

Close every task being closed ON THE FEATURE BRANCH, then stamp verification
metadata in the worktree's per-spec index. Normally the implementing lane
(`sdd-worker` / `sdd-start`) already moved the file `active/` → `completed/`
and set `status: "done"`, so this step only adds the `verification` field and
the feature-level `completed_at`.

> **Verified is not closed.** Some lanes commit code but never close the task
> (the `/sdd-fix` SDD lane, a worker that died before `finalize_task`, code
> written by hand). Such a task shows up here as ✅ VERIFIED while its file is
> still in `active/` and its index entry is still `pending`/`in-progress`;
> stamping only `verification` would merge it into `base_branch` stalled in
> `active/` forever. So a task that is not closed yet is closed here with
> `parrot sdd task close` — **inside the worktree, on the feature branch**.
> Never run it on `base_branch`: that creates duplicate state that conflicts on
> merge (FEAT-414). A task the lane already closed is left untouched, so its
> original `completed_at` is preserved.

```bash
WORKTREE_PATH="$WORKTREES_DIR/feat-<FEAT-ID>-<slug>"   # absolute: valid from the main repo and from inside the worktree
INDEX="sdd/tasks/index/${FEATURE_SLUG}.json"
NOW="$(date -u +%Y-%m-%dT%H:%M:%S+00:00)"

# Close (if the lane did not) and stamp verification on each task being closed.
# Use "verified" for ✅ VERIFIED tasks, "partial" for ⚠️ PARTIAL, "forced" for --force.
for TASK_ID in "${TASK_IDS[@]}"; do
  STATUS=$(jq -r --arg id "$TASK_ID" '.tasks[] | select(.id == $id) | .status' "$WORKTREE_PATH/$INDEX")
  if [[ -z "$STATUS" ]]; then
    echo "⚠️  $TASK_ID is not in $INDEX — skipping (check TASK_IDS)." >&2
    continue
  fi
  if compgen -G "$WORKTREE_PATH/sdd/tasks/active/${TASK_ID}-*.md" >/dev/null \
     || [[ "$STATUS" != "done" && "$STATUS" != "done-with-issues" ]]; then
    # git mv active → completed, index status/completed_at/file, hard-verified.
    (cd "$WORKTREE_PATH" && parrot sdd task close "$TASK_ID" "$FEATURE_SLUG" "$VERIFICATION")
    # parrot sdd task close always writes status "done"; keep Step 6's distinction.
    if [[ "$VERIFICATION" != "verified" ]]; then
      jq --arg id "$TASK_ID" '(.tasks[] | select(.id == $id) | .status) = "done-with-issues"' \
        "$WORKTREE_PATH/$INDEX" > tmp && mv tmp "$WORKTREE_PATH/$INDEX"
    fi
  fi
  jq --arg id "$TASK_ID" --arg ver "$VERIFICATION" '
    (.tasks[] | select(.id == $id) | .verification) = $ver
  ' "$WORKTREE_PATH/$INDEX" > tmp && mv tmp "$WORKTREE_PATH/$INDEX"
done

# Reap any active/ copy of a task that is already done with a completed/ twin
# (e.g. brought back by a base-branch merge). Runs for BOTH the PR flow and
# --merge: the PR flow previously had no sweep at all.
(cd "$WORKTREE_PATH" && parrot sdd task heal "$FEATURE_SLUG")

# Required acceptance only (after a clear 6.1): a task the accepted report took as `verified` is done.
jq '
  if .acceptance_contract == "required"
  then (.tasks[] | select(.verification == "verified") | .status) = "done" else . end
' "$WORKTREE_PATH/$INDEX" > tmp && mv tmp "$WORKTREE_PATH/$INDEX"

# Stamp feature-level completed_at if all tasks are done; an earlier timestamp is preserved.
jq --arg now "$NOW" '
  if all(.tasks[]; .status == "done") then .completed_at //= $now else . end
' "$WORKTREE_PATH/$INDEX" > tmp && mv tmp "$WORKTREE_PATH/$INDEX"

# Sync is advisory. Export runs in the feature worktree and returns one newly-created shared definition path.
# Stage only that returned path; never stage the whole lessons directory.
(cd "$WORKTREE_PATH" && parrot sdd experience sync) || echo "warning: experience sync skipped"
EXPERIENCE_EXPORT="$(cd "$WORKTREE_PATH" && parrot sdd experience export)"
if [[ -n "$EXPERIENCE_EXPORT" ]]; then
  case "$EXPERIENCE_EXPORT" in
    "$WORKTREE_PATH"/sdd/experience/lessons/*.jsonl)
      git -C "$WORKTREE_PATH" add -- "$EXPERIENCE_EXPORT"
      ;;
    *)
      echo "refusing unexpected experience export path: $EXPERIENCE_EXPORT" >&2
      exit 2
      ;;
  esac
fi

# Commit on the feature branch (inside the worktree) — never on base_branch.
git -C "$WORKTREE_PATH" add "$INDEX" sdd/tasks/completed/
git -C "$WORKTREE_PATH" diff --cached --name-only   # sanity-check: index, this feature's task files, and returned experience export only
git -C "$WORKTREE_PATH" commit -m "sdd: close tasks for FEAT-<ID> — <slug>"
```

### 7.1. Check Ledger Resolution Assertions (FEAT-1031)

The `/sdd-fix` SDD lane hands an issue's closure to this command. An issue is linked to the feature by the
index's `ledger_issue` / `ledger_issues` / `discovered_from`, a task's `**Discovered-from**: \`issue:<id>\``
line, or `issue:<id>` in the spec's frontmatter (spec *body* mentions are context, never linked). Nothing is
closed here. Plan read-only, after Step 7 (also the preview under `--dry-run`):

```bash
git -C "$WORKTREE_PATH" fetch -q origin "$BASE_BRANCH"
parrot sdd closeout resolve-issues --action plan --worktree "$WORKTREE_PATH" \
    --index "$INDEX" --base "origin/$BASE_BRANCH"
```

Parse from the first `{`. Before validation exists, every candidate says `eligible: false`; a row whose only
reason is `missing_validation` is ready for Step 8.1. No candidates means no ledger work: skip 8.1 and 9.4.

- A candidate needs an **explicit assertion**: `resolved`, `partial` or `deferred`. The implementer or owner
  makes that judgement. Never infer it from a commit message, a task status or a file overlap. When the person
  who did the work confirms it, write `resolution.json` (`issue_id`, `outcome`, `reason`, `task_ids` = the
  candidate's `task_ids`, full 40-character `commit_shas`, `resolution_files`) and record it:
  ```bash
  parrot sdd closeout resolve-issues --action record-resolution --worktree "$WORKTREE_PATH" \
      --index "$INDEX" --resolution-file <resolution.json>
  ```
  Then commit the index only (`git -C "$WORKTREE_PATH" commit -m "sdd: record ledger resolution — <slug>" -- "$INDEX"`).
- Every other candidate (`missing_resolution`, `partial`, `deferred`, `unverified_tasks`, …) is excluded from
  the closure. Account for its claim in Step 9.4. These exclusions never fail `/sdd-done`; a claim that `prepare`
  cannot attribute to this feature (Step 8.1) keeps the worktree.

### 8. Push the Feature Branch
**Pre-push gate (FEAT-698):** a merge into the `hotfix_base` is never performed here. Refuse
**before any push**, under every flag combination:
```bash
if [[ "$BASE_BRANCH" == "$HOTFIX_BASE" && "$MERGE_FLAG" == "--merge" ]]; then
    echo "⚠️  --merge into '$HOTFIX_BASE' is refused. /sdd-done opens the PR; merging a $HOTFIX_BASE PR is the human act." >&2
    # FEAT-764: on_failure hooks run before the abort; non-blocking, exit code ignored.
    write_hook_context "--merge into $HOTFIX_BASE refused"
    parrot sdd closeout run --event on_failure --context "$HOOKS_DIR/context.json" --root "$WORKTREE_PATH" || true
    exit 1
fi
```
If the worktree branch hasn't been pushed yet (`BRANCH` is the worktree branch —
`feat-<FEAT-ID>-<slug>` for features, the brief's branch for briefs):
```bash
wikitoolkit ledger outbox status --repo-root "<worktree-path>" --json
STATUS_RC=$?
if (( STATUS_RC == 4 )); then
    echo "⚠️  Legacy ledger contamination detected. Report contaminated_paths from the status output."
    echo "See wiki/sdd-tooling/sdd/ledger-outbox.md § Legacy feature diff; do not restore or drop these paths."
fi
# Contamination is reported, not repaired here, and does not block the code PR.
# FEAT-813: a sandboxed worker left `remote.origin.pushurl=no_push` on this worktree; drop it
# (idempotent, a no-op when never enabled) so the host push below can reach origin.
# Never use 'git remote set-url --push' or 'git config remote.origin.pushurl' to get past the guard: from a worktree they write the shared '.git/config' and block every checkout (issue:d0c89274743b). If 'push-protection disable' refuses, stop and report its message to the operator.
parrot sdd worktree push-protection status "<worktree-path>"   # remember whether the guard was on
HEAD_BEFORE=$(git -C <worktree-path> rev-parse HEAD)
parrot sdd worktree push-protection disable "<worktree-path>" || { echo "⚠️  push-protection disable failed; nothing was prepared or pushed."; exit 1; }
HEAD_AFTER=$(git -C <worktree-path> rev-parse HEAD)
[[ "$HEAD_BEFORE" == "$HEAD_AFTER" ]] || echo "⚠️  Signing rewrote history: $HEAD_BEFORE -> $HEAD_AFTER"
```

Stop on a signing failure or a `parrot-sdd.signingDeferred` marker that is still set or cannot be read.
**If HEAD was rewritten**, the worker's assertions name old commits: have the owner re-attest each one against
the signed range with `record-resolution` (never substitute SHAs by subject or tree similarity), commit the
tracked index, and rerun every gate that applies on the new HEAD (tests, E2E, the Step 5.1 and 6.1 acceptance
checks). Keep the Step 7 stamps and the original evidence; never rewrite an existing receipt.

#### 8.1. Prepare Ledger Closures (FEAT-1031)

Skip when Step 7.1 (or the brief's plan) found no candidates, and under `--dry-run`. Every lane uses this step:
feature, brief and inline fix. It binds passing review and validation to the exact final HEAD.

1. Write the closeout review (Step 5 report, code-review outcome) to `<worktree>/sdd/state/.closure/<key>/review.md`
   (`<key>` = FEAT-ID, brief KEY or inline run ID). The directory is git-ignored; never stage it.
2. Run the selector once at this HEAD for the tier the closeout requires (`feature` with `--index`, `merge` for a
   brief or inline fix). Verify the flags with `parrot sdd tests select --help`. A documentation-only change
   (`.md`, `.rst`, `.adoc`) needs no run. **Never synthesize or edit a verdict.**
3. Build the validation file, then prepare:

```bash
cd "<worktree-path>"
EVIDENCE="sdd/state/.closure/<key>"
mkdir -p "$EVIDENCE" && rm -f "$EVIDENCE/verdict.raw"
HEAD_SHA=$(git rev-parse HEAD)
WT="$PWD"; IDX="<index>"; BASE_BRANCH="<base_branch>"      # shell state does not persist between tool calls
# Feature lane (add the --task-file list of Step 4.7). A brief or inline fix uses --tier merge, no --index,
# and one --task-file per brief task.
# Skip the run for a documentation-only change.
parrot sdd tests select --tier feature --base origin/<base_branch> --worktree "$WT" --index "$IDX" \
    --verdict --fresh > "$EVIDENCE/verdict.raw"
[[ "$(git rev-parse HEAD)" == "$HEAD_SHA" ]] && git diff --quiet HEAD \
    || { echo "⚠️  HEAD or a tracked file changed during validation; nothing was prepared."; exit 1; }

# Every changed path outside SDD bookkeeping, with its blob at HEAD (null when deleted).
git -c core.quotePath=false diff --no-renames --name-only "$(git merge-base "origin/$BASE_BRANCH" "$HEAD_SHA")" "$HEAD_SHA" \
  | grep -vE '^(sdd/tasks/index/.*\.json|sdd/tasks/(active|completed)/.*\.md|sdd/briefs/.*\.index\.json|sdd/briefs/(.*/)?tasks/.*\.md)$' \
  > "$EVIDENCE/paths"
CHECKED=$(while IFS= read -r p; do
    jq -n --arg p "$p" --arg b "$(git ls-tree "$HEAD_SHA" -- "$p" | awk '{print $3}')" \
      '{($p): (if $b == "" then null else $b end)}'
  done < "$EVIDENCE/paths" | jq -s 'add // {}')
if grep -qvE '\.(md|rst|adoc)$' "$EVIDENCE/paths"; then DOCS_ONLY=false; else DOCS_ONLY=true; fi

ref() {  # <file in $EVIDENCE> <media type>
  jq -n --arg n "$1" --arg m "$2" --arg p "$EVIDENCE/$1" --arg s "$(sha256sum "$EVIDENCE/$1" | awk '{print $1}')" \
    --argjson z "$(wc -c < "$EVIDENCE/$1")" '{artifact_id: $n, sha256: $s, relative_path: $p, size_bytes: $z, media_type: $m}'
}
jq -n --arg h "$HEAD_SHA" --rawfile s "$EVIDENCE/review.md" '{head_sha: $h, summary: $s}' > "$EVIDENCE/review.json"
VERDICT=null; ARTIFACTS='[]'
if [[ -s "$EVIDENCE/verdict.raw" ]] && grep -q '^{' "$EVIDENCE/verdict.raw"; then
    VERDICT=$(sed -n '/^{/,$p' "$EVIDENCE/verdict.raw")
    jq -n --arg h "$HEAD_SHA" --argjson v "$VERDICT" '{schema_version: 1, head_sha: $h, verdict: $v}' > "$EVIDENCE/verdict.json"
    ARTIFACTS=$(ref verdict.json application/vnd.parrot.closure-verdict+json | jq -s .)
elif [[ "$DOCS_ONLY" != true ]]; then
    echo "⚠️  No selector verdict for executable changes: closure cannot be prepared."; exit 1
fi
jq -n --arg h "$HEAD_SHA" --argjson c "$CHECKED" --argjson v "$VERDICT" --argjson d "$DOCS_ONLY" \
  --argjson a "$ARTIFACTS" --argjson r "$(ref review.json application/json)" \
  '{head_sha: $h, checked_files: $c, verdict: $v, documentation_only: $d, artifacts: $a, review: $r}' \
  > "$EVIDENCE/validation.json"
parrot sdd closeout resolve-issues --action prepare --worktree "$PWD" --index <index> \
    --base "origin/$BASE_BRANCH" --validation-file "$EVIDENCE/validation.json"
```

Run `prepare` with `--dry-run` first. If no row is eligible, report the `reason_codes` and skip preparation.
The dry run skips ownership checks. Read the actual receipt even on a nonzero exit and save its `operation_id`.
If `unowned_claims` is present, keep the worktree and report each excluded issue and reason.

- `prepared` without an `error_code` is durable, including exit 3 with `unowned_claims`. Compare the dry run's
  eligible IDs with the exclusions in `issue_results`. If any remain, push the branch and confirm the operation
  after opening the PR or pushing the merge. If all were excluded, skip confirmation, keep the worktree (brief and
  inline runs too) and report that nothing will close. Confirming or retrying an empty operation returns `blocked` with `no_eligible_issues`.
- Keep the operation ID. After integration, use `confirm` or `--action retry` with it (`--action status` lists the saved IDs); do not run
  `prepare` again. An earlier rerun can already have returned an existing receipt, including `pending_merge` at exit 4
  or exit 3 with `unowned_claims`: resume with that operation and PR.
  For `confirmed`, `applied` or `pending_delivery`, use `--action retry --operation <operation_id> --root <root>`.
  Report `complete` from the receipt. Never reopen a `blocked` or `superseded` operation.
- On a blocked or superseded receipt, failed preparation or missing receipt, keep the worktree and report
  the error, details and any applicable retry command. A blocked receipt may include issues that did close: read
  `issue_results` and `event_ids` before reporting. An unreadable record is reported to the owner;
  `--action quarantine` is the owner's decision.

#### 8.2. Push

Compare HEAD once more and stop on drift: a commit made after preparation needs fresh validation and a new
operation. If you stop between disabling a previously enabled guard and pushing, restore it with
`parrot sdd worktree push-protection enable "<worktree-path>"` before handing the tree back to a worker.

```bash
# <checked-head> = HEAD_SHA of 8.1, or HEAD after the guard step when 8.1 was skipped (shell state does not persist).
[[ "$(git -C <worktree-path> rev-parse HEAD)" == "<checked-head>" ]] \
    || { echo "⚠️  HEAD moved after preparation; not pushing."; exit 1; }
git -C <worktree-path> push origin "$BRANCH"
```

### 9. Check Merge Blockers (FEAT-566)

Before integrating the feature branch, check for critical unacknowledged issues
(blockers) that were discovered by this feature. Issues from other features do
not block this feature's merge.

An outstanding or failed required check (Step 6) is also a merge blocker: `--merge` is refused, with or without `--force`.

```bash
if [[ "$MERGE_FLAG" == "--merge" ]]; then
    # `ledger blockers <FEAT-ID>` prints plain text lines (one per blocker) and
    # exits 1 when any exist, exit 0 otherwise — it never emits JSON, so the
    # gate below checks the EXIT CODE, not the (human-readable) output shape.
    BLOCKERS_OUTPUT=$(wikitoolkit ledger blockers "$FEAT_ID" 2>&1)
    BLOCKERS_EXIT=$?
    if [[ $BLOCKERS_EXIT -ne 0 ]]; then
        echo "⚠️  Merge blocked by critical unacknowledged issues:"
        echo "$BLOCKERS_OUTPUT"
        echo ""
        echo "Resolve these issues or acknowledge them as accepted risks before merging."
        echo "To acknowledge an issue: wikitoolkit ledger acknowledge <ISSUE-ID> --reason \"...\" --actor human:<name>"
        if [[ "$FORCE_FLAG" != "--force" ]]; then
            echo ""
            echo "Use --force to bypass blocker checks (not recommended)."
            # FEAT-764: on_failure hooks run before the abort; non-blocking, exit code ignored.
            write_hook_context "merge blocked by critical ledger issues"
            parrot sdd closeout run --event on_failure --context "$HOOKS_DIR/context.json" --root "$WORKTREE_PATH" || true
            exit 1
        else
            echo ""
            echo "⚠️  Proceeding with --force despite blockers."
        fi
    fi
fi
```

### 9.1. Deliver Ledger Events (FEAT-758)

Ledger events never travel in the feature PR. Deliver every pending local event to the ledger branch (`ledger_branch` in `sdd/config.json`, else its `base_branch`) through the
durable outbox — for **every** flow type, hotfixes included (ledger data never goes to the `hotfix_base`). The integrator
works in its own temporary checkout of the ledger branch, retries a rejected push on a fresh base (max 3), never
force-pushes and never rotates logs. See `wiki/sdd-tooling/sdd/ledger-outbox.md`.

```bash
LEDGER_DELIVERY_PENDING=0
wikitoolkit ledger outbox prepare --repo-root "<worktree-path>"
PREP_RC=$?
wikitoolkit ledger outbox integrate --repo-root "<worktree-path>"
INTEG_RC=$?
if (( PREP_RC != 0 || INTEG_RC != 0 )); then
    LEDGER_DELIVERY_PENDING=1
    case "$INTEG_RC" in
        2) echo "⚠️  Ledger delivery pending: I/O, lock, or push retry exhaustion." ;;
        3) echo "⚠️  Ledger delivery blocked by conflict or invalid content; review is required." ;;
        4) echo "⚠️  Ledger delivery source or destination is unsupported or contaminated." ;;
        *) echo "⚠️  Ledger preparation or delivery did not complete." ;;
    esac
    echo "Retain the reported batch location and batch id."
    echo 'Retry: wikitoolkit ledger outbox integrate --repo-root "<worktree-path>" --batch-id <id>'
    echo "Closeout will stay incomplete; an existing code PR remains open and is not rolled back."
else
    echo "Ledger delivery succeeded; report the receipt and any remaining pending events."
fi
```

Pending delivery does NOT undo the code PR; it blocks Step 11 cleanup only.

### 9.2. Integrate Feature Branch (FEAT-145, flow-aware)

> **CRITICAL**: This is the step that brings the implementation code into the
> base branch. The default is to open a PR; pass `--merge` to merge directly.

**`BASE_BRANCH == $HOTFIX_BASE` (hotfix brief):** `--merge` was already refused before any
push (Step 8). The PR flow below opens the PR against `$HOTFIX_BASE` itself; merging it is the
human act, and a sync-down automation (if you run one) propagates it afterwards (`--sync-down` is the fallback).

**Acceptance (FEAT-1093):** the PR body carries `acceptance.md` from Step 5.1 (criterion table, warnings,
evaluated HEAD). Commits after that HEAD may only be closeout metadata under `sdd/`: if
`git -C <worktree-path> diff --name-only <evaluated-head> HEAD` lists anything else, stop and run
`/sdd-done` again. State in the PR that later commits are closeout metadata.

**Both lanes — default: open a PR against `$BASE_BRANCH`:**

Unless `--merge` is passed, push the feature branch and open a PR against
`BASE_BRANCH`:

```bash
# Push the feature branch (already done in Step 8, but ensure it's up to date)
git -C <worktree-path> push origin "$BRANCH"

# Open a PR against the base branch
gh pr create \
  --base "$BASE_BRANCH" \
  --head "$BRANCH" \
  --title "feat(<feature-slug>): FEAT-<ID> — <title>" \
  --body "$(cat <<EOF
## Summary

<Verification report from Step 5 — list of tasks implemented>

## Tasks

<N>/<total> tasks verified.

$(cat "$TEST_REPORT_MD" 2>/dev/null)
$(cat "$ACCEPT_DIR/acceptance.md" 2>/dev/null)
${EVIDENCE_MD:+$EVIDENCE_MD}

---
_Closed by /sdd-done_
EOF
)"
```

If `gh` is missing, unauthenticated, or fails, fail closed: keep the worktree and branch
(skip Step 11 cleanup), print the manual command, and exit non-zero:
```
ℹ️  Could not create PR automatically. Run manually:

    # --body-file only when the rendered report is present (it may be unset in a fresh shell)
    BODY=(--body "_Closed by /sdd-done_")
    [ -s "$TEST_REPORT_MD" ] && BODY=(--body-file "$TEST_REPORT_MD")
    # Keep the acceptance section: join both files into one body.
    ACCEPT_MD="${SDD_HOOKS_ARTIFACT_ROOT:-/tmp/claude-$(id -u)/sdd-hooks}/FEAT-<ID>/acceptance.md"
    if [ -s "$ACCEPT_MD" ]; then cat "$TEST_REPORT_MD" "$ACCEPT_MD" > "$ACCEPT_MD.body" 2>/dev/null; BODY=(--body-file "$ACCEPT_MD.body"); fi
    gh pr create --base "$BASE_BRANCH" --head "$BRANCH" \
      --title "feat(<feature-slug>): FEAT-<ID> — <title>" "${BODY[@]}"
```

**Brief ledger close (FEAT-698, FEAT-965, FEAT-1031):** briefs, plans and features close the same way, through
the operation prepared in Step 8.1, and only once integration is observed (Step 9.4). Opening a PR closes nothing.
For a PR-only finish, run Step 9.4's `confirm --pr` now so the operation records the PR number.

**Feature flow with `--merge` — direct merge (old behavior):**

When `--merge` is explicitly passed, perform a direct merge instead of a PR.

**Hard refusal — `IN_WORKTREE=1`:** a direct merge needs a writable checkout of
`BASE_BRANCH`, and inside the feature worktree HEAD *is* the feature branch:
the merge below would be a no-op self-merge and `git push origin "$BASE_BRANCH"`
would publish a stale base branch without the feature commits, while the
command still reports success and removes the worktree. Refuse and fall back
to the PR flow above:

```bash
if [[ "$IN_WORKTREE" == "1" && "$MERGE_FLAG" == "--merge" ]]; then
    cat <<EOF
⚠️  --merge is not available from inside the feature worktree (HEAD is the
   feature branch, and the primary checkout is read-only here).
   Either re-run /sdd-done from the main repo checked out on $BASE_BRANCH,
   or drop --merge to open a PR instead.
EOF
    # FEAT-764: on_failure hooks run before the abort; non-blocking, exit code ignored.
    write_hook_context "--merge from inside worktree refused"
    parrot sdd closeout run --event on_failure --context "$HOOKS_DIR/context.json" --root "$WORKTREE_PATH" || true
    exit 1
fi
```

```bash
# We're on $BASE_BRANCH in the main repo (verified in Step 1, IN_WORKTREE=0)
git merge --no-edit "$BRANCH"
```

If the merge has conflicts (e.g. code-level changes to the same files):
```
⚠️  Merge conflict when merging feat-<FEAT-ID>-<slug> into <BASE_BRANCH>.
   Resolve conflicts, then continue with: git merge --continue
   Or abort: git merge --abort
```
If the user aborts, STOP and do NOT proceed to cleanup.

**Self-heal — reap stalled `active/` orphans (runs after every `--merge`):**

> Only applies when `--merge` is used. In the PR flow the sweep already ran on
> the feature branch in Step 7, and CI's `parrot.sdd.scripts.check_task_state`
> fails the PR if a twin or a closed-but-active task file still reaches it.

```bash
parrot sdd task heal <feature-slug>
# If it reaped anything, commit the cleanup before pushing:
if ! git diff --cached --quiet -- sdd/tasks/active sdd/tasks/completed; then
  git commit -m "sdd: reap stalled active task orphans for FEAT-<ID> — <title>"
fi
```

After a successful merge and self-heal, push `<BASE_BRANCH>`:
```bash
git push origin "$BASE_BRANCH"
```

### 9.3. Closeout Hooks — post_pr (FEAT-764)

Runs after §9.2, once the PR URL (PR flow) or the merge SHA (`--merge`) is known. Skipped under
`--dry-run`. It **never aborts** closeout: its outcome is reported in Step 12 only. Agent hooks follow
the same dispatch loop as §4.8 (exit 3 → launch each `pending_agents[]` entry → `--record` → `--finalize`),
with `--event post_pr`.

```bash
if [[ -z "$DRY_RUN" ]]; then
    PR_URL="<PR URL printed by §9.2>"                     # PR flow
    # MERGE_SHA="$(git -C "$MAIN_ROOT" rev-parse HEAD)"   # --merge flow, after the merge
    write_hook_context ""
    HOOKS_POST_OUT=$(parrot sdd closeout run --event post_pr --context "$HOOKS_DIR/context.json" --root "$WORKTREE_PATH")
    POST_EXIT=$?   # reported only; never fails closeout
fi
```

The Jira transition is now the opt-in `jira.transition` builtin in `.parrot/sdd_hooks.toml`
(a `post_pr` hook); it skips with a note when the spec has no Jira key.

### 9.4. Confirm Ledger Closures (FEAT-1031)

For each operation with issues awaiting confirmation in Step 8.1, after the PR is opened or `--merge` has pushed `BASE_BRANCH`:

```bash
parrot sdd closeout resolve-issues --action confirm --root "$MAIN_ROOT" --operation <operation> --pr <number>
# --merge flow: no PR, so omit --pr (ancestry proves it)
```

The coordinator fetches the base and proves integration before it writes `issue.closed`, then delivers the ledger
event and runs the close-only Jira sync (advisory: a Jira failure does not undo a valid closure). Report `phase`:

| Exit / phase | Meaning |
|---|---|
| 4, `pending_merge` | Expected for a PR-only finish: nothing is closed yet. Print the `confirm` command; the Step 1.1 retry also picks it up |
| 0, `complete` | Closed and delivered |
| 4, `pending_delivery` | Closed locally, delivery pending: handle as Step 9.1 |
| 3, `blocked` or conflict | No further automatic close. Some issues may already have closed: read `issue_results` and `event_ids`, keep the evidence and report `error_code` and `detail` |

**Account for every claim not scheduled for closure.** Each excluded claimed issue is reported as exactly one of:
an active handoff (a filed task or live worker still owns it), an explicit release, or an unresolved blocker.
Audit with `--action audit-claims --root "$MAIN_ROOT"`. Release only a positively inactive claim:

```bash
parrot sdd closeout resolve-issues --action release-claim --root "$MAIN_ROOT" --issue <issue> \
    --expected-revision <lifecycle_event_id> --reason "<why>"
```

Never add `--reviewed-orphan` automatically, never fall back to `ledger unclaim` or `--force`, and never release a
claim whose closure is pending or whose handoff is live. On refusal keep the claim and report the blocker.
A worker started by hand after a failed launch is recorded by the owner with `--action adopt-worker`.
If the sandbox leaves the ledger unwritable, report `(NOT closed: shared ledger is read-only)` and leave the claim.

### 9.5. Hotfix → Sync-down (FEAT-187, only with `--sync-down`)

This sub-step runs ONLY when the user passes `--sync-down` (or the deprecated
`--sync-dev` alias) AND `TYPE == "hotfix"`. It propagates a hotfix that has just
been merged into the `hotfix_base` (via the manual PR from §9) back into `$STAGING_BRANCH` and `$INTEGRATION_BRANCH`
so both stay in sync.

**Hard refusal — `IN_WORKTREE=1`:** the sync-down below runs `git checkout
"$STAGING_BRANCH"` / `git checkout "$INTEGRATION_BRANCH"` and merges in the current checkout. Inside a
worktree those branches are checked out elsewhere (the primary checkout) and
`git checkout` fails, so refuse and point at the main repo:

```bash
if [[ "$IN_WORKTREE" == "1" ]]; then
    echo "⚠️  --sync-down must run from the main repo, not inside a worktree: cd to \$MAIN_ROOT and re-run."
    exit 1
fi
```

If `--sync-dev` is used instead of `--sync-down`, first emit:
```
ℹ️  --sync-dev is deprecated; use --sync-down. Continuing with sync-down behaviour.
```

If your repository runs a sync-down automation, it does this after every push to
the `hotfix_base`. Run this command only when that automation has failed, you have
none, or the user is operating offline.

**Branch names (from `sdd/config.json`):** `HOTFIX_BASE` = `hotfix_base`, `STAGING_BRANCH` = `staging_branch`,
`INTEGRATION_BRANCH` = `base_branch`; the commands below use these shell variables.

**Pre-flight (run once):** verify the hotfix landed on `origin/<hotfix_base>`:
```bash
git fetch origin
if ! git merge-base --is-ancestor "feat-<FEAT-ID>-<slug>" origin/$HOTFIX_BASE; then
    echo "⚠️  feat-<FEAT-ID>-<slug> is not yet an ancestor of origin/$HOTFIX_BASE."
    echo "   Open the PR and merge it first, then re-run with --sync-down."
    exit 1
fi
```

**Sync to `staging`** — optimistic auto-merge with safe abort on conflict:
```bash
git checkout "$STAGING_BRANCH"
git pull --ff-only origin "$STAGING_BRANCH"

if git merge --no-edit feat-<FEAT-ID>-<slug>; then
    git push origin "$STAGING_BRANCH"
    echo "✅ staging synced with hotfix feat-<FEAT-ID>-<slug>."
    STAGING_OK=true
else
    git merge --abort
    STAGING_OK=false
    cat <<EOF
⚠️  Conflict syncing hotfix into staging. The merge has been aborted (no changes left).

    Resolve manually:
      git checkout "$STAGING_BRANCH"
      git merge feat-<FEAT-ID>-<slug>
      # ...resolve conflicts in your editor...
      git commit
      git push origin "$STAGING_BRANCH"

EOF
fi
```

**Sync to `dev`** — optimistic auto-merge with safe abort on conflict
(independent of `staging` outcome — always attempt):
```bash
git checkout "$INTEGRATION_BRANCH"
git pull --ff-only origin "$INTEGRATION_BRANCH"

if git merge --no-edit feat-<FEAT-ID>-<slug>; then
    git push origin "$INTEGRATION_BRANCH"
    echo "✅ dev synced with hotfix feat-<FEAT-ID>-<slug>."
    DEV_OK=true
else
    git merge --abort
    DEV_OK=false
    cat <<EOF
⚠️  Conflict syncing hotfix into dev. The merge has been aborted (no changes left).

    Resolve manually:
      git checkout "$INTEGRATION_BRANCH"
      git merge feat-<FEAT-ID>-<slug>
      # ...resolve conflicts in your editor...
      git commit
      git push origin "$INTEGRATION_BRANCH"

EOF
fi
```

**Return to base:** leave the user on `$HOTFIX_BASE` (the hotfix's base branch):
```bash
git checkout "$HOTFIX_BASE"
```

**Summary and exit code:**
```bash
if $STAGING_OK && $DEV_OK; then
    echo "✅ Sync-down complete: $STAGING_BRANCH and $INTEGRATION_BRANCH are in sync with $HOTFIX_BASE."
    exit 0
else
    echo "⚠️  Sync-down partially failed. See above for failed targets."
    exit 1
fi
```

### 11. Cleanup the Worktree

A PR-only finish may reap a clean, pushed, idle worktree only when every closure it owes is durably prepared
or there is none. Keep the worktree for failed preparation, blocked or superseded receipts, any `unowned_claims`, or an operation whose issues were all excluded.

First run one more delivery pass to capture closures recorded after Step 9.1, including post-merge closures:
```bash
wikitoolkit ledger outbox prepare --repo-root "<worktree-path>"
FINAL_PREP_RC=$?
wikitoolkit ledger outbox integrate --repo-root "<worktree-path>"
FINAL_INTEG_RC=$?
# Shell state does not persist between Bash calls: treat an unset flag as unknown and re-check.
wikitoolkit ledger outbox status --repo-root "<worktree-path>" --json | grep -q '"pending_batches": 0' && STILL_PENDING=0 || STILL_PENDING=1
if (( FINAL_PREP_RC != 0 || FINAL_INTEG_RC != 0 || ${LEDGER_DELIVERY_PENDING:-0} != 0 || STILL_PENDING != 0 )); then
    echo '⚠️  Closeout incomplete: ledger delivery pending — retry with wikitoolkit ledger outbox integrate --repo-root "<worktree-path>" --batch-id <id>'
    # Retain the worktree and batch; do not run the removal block below.
else
    echo "Ledger delivery complete; removing the worktree."
    WT="$WORKTREES_DIR/feat-<FEAT-ID>-<slug>"
    # Untracked leftovers (logs or scratch files a tool left behind) are not uncommitted work, but
    # `git worktree remove` refuses them unless the path is gitignored (issue:4a534ef4f3ee). Park them
    # under the FEAT-764 hook-artifact root instead of reaching for --force.
    if git -C "$WT" status --porcelain | grep -q '^[^?]'; then
        echo "⚠️  Worktree has uncommitted changes to tracked files — not removing it."
    else
        # FEAT closeouts only, while execution journals are still available. Report kept branches and reasons.
        if [[ "$FEAT_ID" =~ ^FEAT-[0-9]+$ ]]; then
            parrot sdd closeout prune-branches "$FEAT_ID" --root "$WT" --apply || echo "⚠️  Coder branch cleanup pending"
        fi
        LEFTOVERS="${SDD_HOOKS_ARTIFACT_ROOT:-/tmp/claude-$(id -u)/sdd-hooks}/$FEAT_ID/worktree-leftovers"
        git -C "$WT" ls-files --others --exclude-standard -z | while IFS= read -r -d '' f; do
            mkdir -p "$LEFTOVERS/$(dirname "$f")" && mv "$WT/$f" "$LEFTOVERS/$f"
        done
        [ -d "$LEFTOVERS" ] && echo "Untracked leftovers parked in $LEFTOVERS"
        git worktree remove "$WT"
    fi
fi
```
The helper checks verified task tips against the pushed feature and base refs. Report its counts and reasons
in Step 12. Never force-delete retained branches or run the helper on a brief or during `--dry-run`.
The removal runs ONLY inside the `else` above, i.e. when both delivery passes exited 0 and nothing is pending.
This also works with `IN_WORKTREE=1` (git allows removing the current
worktree, and the sandbox binds `$WORKTREES_DIR` writable), but the shell's
cwd disappears with it — make this the LAST filesystem step and run any
remaining git command as `git -C "$MAIN_ROOT" ...`.

Untracked leftovers were already parked, so a refusal here means **tracked** files changed after the
last commit. Warn and ask — never add `--force` on your own:
```
⚠️  Worktree has uncommitted changes to tracked files. Force remove? (y/N)
```

If the worktree was already removed, prune stale metadata:
```bash
git -C "$MAIN_ROOT" worktree prune
```

Optionally delete the local feature branch (it's been merged):
```bash
git -C "$MAIN_ROOT" branch -d feat-<FEAT-ID>-<slug>
```

### 12. Output

**Default (PR flow):**
```
✅ FEAT-<ID> — <title>: <N>/<total> tasks closed.

Closed:
  ✅ TASK-096 — Scene Editor Refactor (verified)
  ✅ TASK-097 — Visual Transitions (verified)

Index updated and committed.
Branch pushed: feat-<ID>-<slug>
PR opened: feat-<ID>-<slug> → <BASE_BRANCH>  <PR-URL>
E2E: <policy> — <status>
Acceptance: <evidenced>/<total> evidenced, <n> warnings at <HEAD> (or: legacy, advisory)
Hooks: pre_pr <n pass / m fail>, post_pr <n pass / m fail, or skipped (--dry-run)>
Hook evidence: <absolute artifact paths from §4.8 evidence_md, or none>
Worktree removed: .parrot/worktrees/feat-<ID>-<slug>
Local branch deleted: feat-<ID>-<slug>
```

**With `--merge`:**
```
✅ FEAT-<ID> — <title>: <N>/<total> tasks closed.

Closed:
  ✅ TASK-096 — Scene Editor Refactor (verified)
  ✅ TASK-097 — Visual Transitions (verified)

Index updated and committed.
Branch pushed: feat-<ID>-<slug>
Merged into <BASE_BRANCH>: feat-<ID>-<slug> ✅
E2E: <policy> — <status>
Acceptance: <evidenced>/<total> evidenced, <n> warnings at <HEAD> (or: legacy, advisory)
Hooks: pre_pr <n pass / m fail>, post_pr <n pass / m fail, or skipped (--dry-run)>
Hook evidence: <absolute artifact paths from §4.8 evidence_md, or none>
Worktree removed: .parrot/worktrees/feat-<ID>-<slug>
Local branch deleted: feat-<ID>-<slug>
```

Ledger issues (Steps 1.1, 7.1, 8.1 and 9.4), when any are linked or were retried:
```
Ledger: pending issue:569e81756247 — operation <id> awaits merge; confirm: parrot sdd closeout resolve-issues
                                     --action confirm --root <root> --operation <id> --pr <number>
        excluded issue:0306504b9917 — unverified_tasks; claim: handed off to <FEAT-ID>
```

If ALL tasks were closed:
```
✅ FEAT-<ID> — <title>: all <N> tasks closed.

Branch pushed. PR opened → <BASE_BRANCH>.
{if --merge} Merged into <BASE_BRANCH> directly. {end if}
Worktree cleaned up. Feature branch deleted.
```

## Reference
- Per-spec index files: `sdd/tasks/index/<feature>.json` (on `<base_branch>`)
- Active tasks: `sdd/tasks/active/` (on `<base_branch>`)
- Completed tasks: `sdd/tasks/completed/` (on `<base_branch>`)
- Frontmatter parser: `parrot.sdd.scripts.sdd_meta`
- SDD methodology: `sdd/WORKFLOW.md`
- E2E plan (FEAT-581): `sdd/tasks/e2e/<feature-slug>.md` (in the worktree);
  validator: `parrot e2e verify --plan <path>` (`ai-parrot-server`, optional
  install)
