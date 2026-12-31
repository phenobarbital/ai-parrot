---
name: sdd-done
description: Verify a completed SDD feature worktree, check for merge blockers, snapshot ledger issues, stamp task verification, push or open the PR, optionally sync hotfixes down, and clean the worktree.
---

# SDD Done

**Run it on the host, never from inside a sandboxed `sdd-worker` session** — pushing needs
`github.com`, which that sandbox deliberately cannot reach.

## Full procedure and host adaptations

Before executing, read the [full sdd-done procedure](../../../.claude/commands/sdd-done.md)
and your host's adaptation contract: the [Codex adaptation contract](../../../docs/sdd/CODEX.md#codex-adaptation-contract)
on Codex, or the [Antigravity adaptation contract](../../../docs/sdd/AGY.md#antigravity-adaptation-contract) on Google Antigravity (`agy`).
Follow the full procedure for details omitted from this summary. The adaptation
contract and the Codex-specific instructions below override Claude runtime syntax
and legacy shell examples; retain all workflow gates and evidence requirements.

Use this skill when the user asks to run `sdd-done`, close a feature, push an
SDD worktree, open the feature PR, or clean up a completed SDD worktree.

Codex invocation: `$sdd-done FEAT-NNN [--dry-run] [--merge] [--force] [--sync-down]`.

## Purpose

Verify evidence in the feature worktree, check for merge blockers scoped to
the current feature, snapshot ledger issues on base branch, stamp verification
on the feature branch, push it, open or describe the PR, and remove the worktree
when safe.

## Guardrails

- Run from the main repo on the spec's `base_branch`, or from the feature
  worktree for the PR flow. `--merge` and `--sync-down` require the main repo.
- Do not modify the spec.
- Do not mark tasks done unless there is evidence in the worktree.
- Always show a verification report before writing closeout state.
- Never push directly to the `hotfix_base` and never merge into it (`--merge` with that base is refused before any push).
- `$sdd-done` opens the PR itself in every flow against `base_branch`, the `hotfix_base` included; on `gh` failure keep the worktree/branch, print the manual command and exit non-zero.
- A brief (`sdd/briefs/<slug>.index.json`, no FEAT id) uses its own lane: resolve by scanning worktrees, verify the per-brief index + Validation Commands, close in place, never check out a branch in the shared checkout; close its ledger issues only through the revision-guarded coordinator once integration is observed. For a fix-group brief (FEAT-965, FEAT-1031) read `ledger_issues` and `claim_actor`, stamp the verified brief tasks, and before any push run `parrot sdd closeout resolve-issues --action plan` over the per-brief index; record missing assertions with `--action record-resolution` only when the implementer or owner makes them; then prepare, push and confirm as in steps 8.1, 9 and 12.2.
- During brief validation, apply the host reconciliation and environment-error rules in the test report step before verifying a required check. When `test_command` is set, run it once from the worktree root too; an outstanding or failed required check stops the brief.
- Use `--sync-down` only after the hotfix PR has merged to the `hotfix_base`.
- Use `--sync-dev` only as a deprecated alias for `--sync-down`.
- Merge gate checks apply only to `--merge` flag, not PR flow. An outstanding or failed required check is a merge blocker: `--merge` is refused.
- Ledger snapshots use throwaway worktrees and never modify active worktrees.
- Hotfixes skip ledger snapshots.
- Bounded retry for rejected pushes (max 3 attempts).
- Required E2E evidence (FEAT-581) is checked before any index stamp, push,
  PR, merge or cleanup. Missing, stale, tampered, blocked or failed required
  evidence aborts closeout. `--force` bypasses per-task partial/missing
  evidence and ledger merge blockers only — it never bypasses a required
  E2E gate (spec AC9).
- On an index with `acceptance_contract: "required"`, only this host closeout first stamps feature
  completion; `--force` never clears an acceptance blocker.
- The E2E check is read-only (`parrot e2e verify`); it never reruns the
  ordinary task test suite and never reads an exploration report —
  exploratory-tier scenarios can never satisfy the gate.

## Workflow

## Durable review boundary (FEAT-584)
Before feature review, settle owned attempts and supervised validations and close execution.
Unknown activity is a blocker, never evidence of an idle worktree. Persist the checkpoint,
record actual supported compaction outcome once per checkpoint/context, revalidate and start
a fresh reviewer. Unsupported contexts continue from checkpoint with an explicit reason.
Keep review criteria, adversarial checks, full lint, integration validation and ledger gates.
Changes after checkpoint require new hashes/evidence and invalidate old review coverage.
For sdd-done, preserve existing verification stamping, approval and push/merge policy;
do not run task closure again on base_branch and do not clean worktrees with unknown activity.

0. Unless `--dry-run`, retry prepared closures once (FEAT-1031): `parrot sdd closeout resolve-issues --action retry
   --root <MAIN_ROOT>`; report pending and blocked operations and continue.
1. Resolve feature:
   - scan `sdd/tasks/index/*.json`, excluding `_orphans.json`
   - match `feature_id`, numeric suffix, exact feature slug, or slug substring
   - read `feature`, `feature_id`, `spec`, `type`, and `base_branch`
2. Verify branch and location:
   - resolve `MAIN_ROOT` from the absolute `git-common-dir` parent and
     `WORKTREES_DIR` as the output of `parrot sdd worktree root --root <MAIN_ROOT>`
   - compare absolute `git-dir` and `git-common-dir` to detect `IN_WORKTREE`
   - in the main checkout, current branch must equal `base_branch`
   - in a linked worktree, verify it is the selected feature's worktree;
     refuse `--merge` and `--sync-down` (including `--sync-dev`)
   - address primary-checkout paths through `MAIN_ROOT` / `WORKTREES_DIR`;
     never change to the primary checkout to bypass worktree restrictions
3. Locate worktree:
   - prefer `git worktree list` match for `feat-<FEAT-ID>` or hotfix branch
   - if missing, check remote/local branches and report next steps
4. Gather evidence per task:
   - commits matching task ID or slug in the worktree
   - files listed in each task's "Files to Create / Modify" table exist in the
     worktree
   - do not rerun the whole test suite here; tests should have run during task
     execution
4.5. Full lint pass, once per feature, through the shared diff-scoped command (never direct `ruff --fix`/`black`,
   never your own staging or commit of formatter output). Use the feature index's own `base_branch`:
   - normal: `parrot sdd lint apply --worktree <wt> --base origin/<base_branch>`
   - `--dry-run`: `parrot sdd lint check --worktree <wt> --base origin/<base_branch>` (writes nothing)
   - read `skipped`, `errors`, `residual` and `tool_error` on every exit, including exit 1; exit 2, or a
     failure-class skip (`scope_unavailable`, `invalid_config`, `dirty_worktree`, `stale_snapshot`,
     `tool_unavailable`, `tool_failed`, `interrupted_pass`, `deadline_exceeded`), is not a performed pass
   - findings on lines the feature did not change are residual debt, not deliberate cleanup
   - residual `E9`, `F63`, `F7` or `F82` errors block normal closeout and enter the issues/confirmation path;
     refresh checkpoint/review evidence after any commit the command made
4.6. Verify E2E evidence (FEAT-581/FEAT-703), before any stamp/push/
   merge-blocker/PR/merge/cleanup step below — the gate is code, not prose:
   - run `parrot sdd tests e2e-closeout --spec <spec-path>
     --feat-id <FEAT-ID> --worktree <worktree>`; it reads the spec's
     `e2e.policy`, resolves the worktree-scoped plan at
     `sdd/tasks/e2e/<feature-slug>.md`, and runs the same read-only validator
     the Claude twin uses — it never executes pytest or a target, only
     validates a previously persisted verdict, and never reads an
     `e2e-exploration.json` report (exploration can never satisfy this gate)
   - exit 0: record `E2E: <policy> - <status> (gate_satisfied: <bool>)` from
     the JSON on stdout and continue; `none` is exempt (no execution expected
     or fabricated) and `optional` outcomes are advisory only — never
     blocking, always reported with their real status, never upgraded to a pass
   - exit non-zero: abort the entire command now, before building the
     verification report — `--force` does not bypass this (spec AC9); it only
     overrides per-task partial/missing evidence and ledger merge blockers
     - before exiting, run the `on_failure` hooks (FEAT-764): write the hook context
       (step 4.8 fields, `abort_reason` = "E2E gate <status>") to
       `${SDD_HOOKS_ARTIFACT_ROOT:-/tmp/claude-$(id -u)/sdd-hooks}/<FEAT-ID>/context.json`, then
       `parrot sdd closeout run --event on_failure --context <ctx> --root <worktree> || true`;
       non-blocking, its exit code is ignored and it never changes the abort
   - the decision table itself (policy resolution, where a missing `e2e` key
     defaults to `optional` and a malformed value is never coerced; missing
     plans; validator errors; an uninstalled `ai-parrot-server`) lives in
     `parrot.sdd.scripts.check_e2e_closeout`, not here — the exit code is the
     contract, and the gate takes no `--force` argument at all
4.6b. Documentation check (FEAT-801), after 4.6 and before 4.7's test report:
   - run `parrot sdd techwiki check --spec <spec> --root <worktree> --json || true`; it never blocks
     closeout and `--force` has nothing to bypass
   - record `Docs: <policy> — <status>[ (missing: <pages>)]`; exit 2 → `Docs: invalid — <reason_codes>`
     and continue; any other failure → `Docs: check failed` and continue
   - carry the `Docs:` line into the report, the PR body Evidence section and the final output;
     no exit code of `techwiki check` aborts closeout
4.8. Closeout hooks — pre_pr (FEAT-764), after 4.7's test report and before step 6:
   - write the hook context JSON (`feat_id`, `spec_path`, `branch`, `base_branch`, `worktree`,
     `test_report_md` as the rendered report text, `e2e_gate` as the step 4.6 JSON object,
     `abort_reason` null, `dry_run`) to `${SDD_HOOKS_ARTIFACT_ROOT:-/tmp/claude-$(id -u)/sdd-hooks}/<FEAT-ID>/context.json`
   - run `parrot sdd closeout run --event pre_pr --context <ctx> --root <worktree>`
     (add `--dry-run` when `$sdd-done --dry-run`; pre_pr runs under dry-run). Its stdout JSON carries
     `results[]`, `pending_agents[]`, `blocking_failed` and `evidence_md`
   - exit 0: continue; keep `evidence_md` for the PR body (`## Evidence`) and the step 12 `Hooks:` line
   - exit 3 (agent hooks pending): for each `pending_agents[]` entry, native subagent dispatch is
     unavailable on Codex, so record it as unsupported: `parrot sdd closeout run --event pre_pr --feat-id <FEAT-ID> --root <worktree> --record <name> --status fail --summary "agent hooks unsupported on this host"`
     (run inline instead only if the host can actually run it); then
     `parrot sdd closeout run --event pre_pr --feat-id <FEAT-ID> --root <worktree> --finalize`
     and continue on exit 0; exit 1 from `--finalize` means an unrecorded
     blocking agent hook was resolved as a failure — treat it the same as
     a direct exit 1 (abort before step 8, run `on_failure` hooks)
   - exit 1 (a blocking pre_pr hook failed) or exit 2 (config/usage error, e.g. malformed
     `.parrot/sdd_hooks.toml`): abort before step 8. Run the `on_failure` hooks as in step 4.6
     (`--event on_failure`, `abort_reason` set, `|| true`). `--force` does not bypass this
   - the pre_pr hook decision is the exit code; never re-derive it here
5. Classify:
   - `VERIFIED`: commit found, files exist and no required check is outstanding or failed
   - `PARTIAL`: commit found but files are missing, or a required check is outstanding or failed
   - `NO EVIDENCE`: neither commits nor files support completion
6. Present verification report:
   - worktree
   - branch
   - commit count
   - task count by status
   - task-by-task evidence
   - E2E policy/status/gate_satisfied recorded in step 4.6
   - Run the host checks against the feature worktree, including its import paths. Read sandbox-deferred IDs and prerequisites from the Completion Notes (the `host_deferred` row `finalize` renders, or the hand-written note). Verify commands and selectors against project-owned test configuration before running them. Reconcile the normal host run with the deferred list using per-test results: a skip, deselection, cached worker result or zero collection does not establish host execution. Run the outstanding IDs or bounded suite on the host. Run every deferred ID explicitly unless per-test output (`-rA` or a junit report) shows it ran and passed. Record each command, affected tests, exit status when run and outcome. Report a confirmed missing prerequisite as an environment error with a rerun command. An assertion or unexplained import/collection error remains a failure, including when another test lacked configuration. A required check that never ran stays pending and blocks verification. Preserve the nonzero configured-command merge blocker and omit credential values from evidence.
   - Test report (FEAT-695): the FEAT-699 report below never blocks; a configured `test_command` does. When `test_command` in `sdd/config.json` is set (non-blank), skip `select_tests` and `test_report` and run that command once from the feature worktree root instead: record the command, its exit code and the tail of its output, and treat a non-zero exit as a merge blocker. When it is null, the FEAT-699 steps below run unchanged. If the run executed zero tests (no `pytest` invocation, or 0 collected), report "⚠️ not run — no tests selected", never ✅ — even when `test_report render` prints its ✅ gate line. Otherwise run
     `parrot sdd tests report decide-rerun --index sdd/tasks/index/<feature-slug>.json`;
     when it says `rerun`, run in the background
     `timeout -k 10 1800 parrot sdd tests select --tier feature --base origin/<base_branch> --worktree <wt> --index <idx> $(printf -- '--task-file %s ' <every task file of the index>) --feature FEAT-<ID> --report-task _rerun --no-ledger --timeout 300 --run`;
     then `parrot sdd tests report render --index <idx> --worktree <wt> --out "$TEST_REPORT_MD"`
     (always writes the file and exits 0; an unusable index renders a visible `## Tests — no data`
     section rather than failing — issue:326c8c0da36c) (a path under the report root). Report `Tests: <passed>/<tests> (<failed> failed) - re-run: done`. The feature tier always re-runs fresh at the final HEAD, driven by the index's `test_contract`; the table has New red / Baseline red / Unknown columns and a `cached` line, and the PR is blocked only by new reds or unknowns; baseline reds are reported, not blocking; rows are labeled `<runner>:<distribution>` with `n/a` for cache/baseline for non-pytest runners
   - lint residuals and any missing review evidence
   **Outstanding or failed required checks.** A task closed `partial` for a deferred check stays so until the host run of that check passes; then stamp it `verified`. While one is outstanding or failed, stop before closing anything. `--force` overrides the stop but stamps those tasks `forced`, never `verified`, lists the checks in the PR body and is refused together with `--merge`.
6.5. Acceptance check (FEAT-1093), after the host checks and existing gates, before any acceptance
   mutation or confirmation. Feature flows only: never call `converge` for briefs or hotfixes. Full input
   shape and packet rules: Step 5.1 of the full procedure.
   - `acceptance_contract: "required"` in the index header enforces the result; without the key the
     feature is legacy: print the findings as warnings, never apply, never block; any other value blocks
   - write the schema-1 input (`schema_version`, `feature_id`, `head_sha`, `index_sha`, `tasks[]`) outside
     tracked files, computing `index_sha` from the parsed index before any host edit; one verdict per
     indexed task (`task_id`, `verification` as verified/partial/forced/missing, `commits[]` full IDs,
     `files[]` exactly the declared paths, `required_checks[]`, `runs[]`); `partial` needs a required check
   - `index_sha` and `command_sha` are SHA-256 of `json.dumps(value, sort_keys=True, separators=(",", ":"),
     ensure_ascii=False)`; `command_sha` hashes the `shlex.split` argument vector
   - every `runs[]` entry uses a declared Validation Command of its task, or the whole input is invalid;
     list a `check_id` in `check_ids[]` only when per-test output of a run of that command shows it ran and
     passed; never attribute the feature re-run or `test_command` to a task
   - before `check` (required feature, not `--dry-run`): if `<git-common-dir>/parrot-acceptance/<FEAT>.json`
     exists and has `files`, run the `apply` call below with its `report_id` and `"packets": []`, show the
     result and stop (an interrupted publication leaves the tree dirty, so `check` would only answer stale)
   - run `parrot sdd converge check --feature <FEAT> --worktree <worktree> --json` with the input on stdin
   - present every criterion row (state, all covering tasks, reasons, proposed action), diagnostics,
     HEAD and `report_id` before any write, and save them as a `## Acceptance` section for the PR body
   - `--dry-run` ends here: no apply, IDs, issues or round counting
   - on a required feature exit 0 continues (with any `unevidenced` warnings); exits 1, 2 and 3 block
     even with `--force`: no feature push, PR, completion stamp or worktree removal; run the `on_failure`
     hooks as in step 4.6 before stopping
   - exit 2 (invalid) or 3 (stale): no writes and no allocation; correct the input and verify again
   - `check` writes nothing: on exit 0 of a required feature (not `--dry-run`, `completed_at` unset), if the
     latest `acceptance_rounds` event of any `obligation_key` lacks `outcome: passed`, run the `apply` call
     below with `"packets": []` to record it, then verify again at the new HEAD and re-run `check`; a
     `No blocked plan to apply.` answer means nothing could be recorded, so warn and continue
   - exit 1: send `{"verification": <same input>, "packets": [...]}` on stdin to
     `parrot sdd converge apply --feature <FEAT> --worktree <worktree> --base-checkout <base-checkout> --report-id <digest> --json`
     (`<base-checkout>`: a clean checkout of `base_branch`, not the feature worktree; a `missing` result
     names the obligation keys still needing a packet, with nothing reserved). Build only scoped, complete
     packets from the spec and original task; if they cannot support one, name the missing scope and pause
   - stop after apply and show the result: `paused` (task IDs; implement with `$sdd-start`, then rerun
     `$sdd-done`), `escalated` (two unsuccessful rounds; no third batch), `routed` (completed feature left
     unchanged; hand the issue IDs to `$sdd-fix`), otherwise the message and any journal
7. Respect flags:
   - `--dry-run`: stop after the report
   - `--force`: allow forced closeout with partial/no evidence noted
   - otherwise ask before closing if any task is not verified
7.5. Acceptance recheck (required features): after confirmation and immediately before step 8 changes
   anything, run `converge check` again on the identical input; a nonzero exit or a different
   `report_id` voids the confirmation and nothing is stamped
8. Stamp verification in the worktree branch (closing any task the lane left open):
   - require staging to contain only this feature's owned changes before the
     close step stages its moves; never reset unrelated staging
   - verified is not closed: for each task being closed whose file is still in
     `sdd/tasks/active/` or whose index status is not `done`/`done-with-issues`
     (lanes such as `/sdd-fix` commit code without closing), run
     `parrot sdd task close <TASK-ID> <feature-slug> <verification>` inside
     the worktree — never on `base_branch` (FEAT-414), then set its status to
     `done-with-issues` when verification is `partial`/`forced`; leave tasks
     the lane already closed untouched, and skip (with a warning) any id not in
     the index
   - set each task `verification` to `verified`, `partial`, or `forced` in
     `sdd/tasks/index/<feature>.json` inside the worktree
   - set feature `completed_at` only when all tasks are done, and keep an earlier timestamp; with
     required acceptance, stamp only after a clear 7.5, first setting tasks the accepted report took as
     `verified` to `done`
   - run `parrot sdd task heal <feature-slug>` inside the worktree
     (PR flow and `--merge` alike)
   - stage only the index and this feature's task files, verify cached names
   - close out experience inside the feature worktree: run
     `parrot sdd experience sync` (advisory; warn and continue on failure),
     then `parrot sdd experience export`, which returns one newly-created
     `sdd/experience/lessons/<digest>.jsonl` path; stage only that returned
     path with `git -C "$WORKTREE_PATH" add -- <path>`;
     never stage the whole lessons directory
   - commit `sdd: close tasks for FEAT-NNN - <feature-slug>`
8.1. Check ledger resolution assertions (FEAT-1031; full Step 7.1), after step 8; nothing closes here:
   - links: the index `ledger_issue`/`ledger_issues`/`discovered_from`, a task's `**Discovered-from**: \`issue:<id>\``
     line, or `issue:<id>` in the spec frontmatter (never the spec body)
   - run `parrot sdd closeout resolve-issues --action plan --worktree <worktree> --index <index> --base origin/<base_branch>`
   - each candidate needs an explicit `resolved`/`partial`/`deferred` assertion from the implementer or owner; record it
     with `--action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>` and
     commit the index; never infer one from a status, a message or a file overlap
   - no candidates: skip 8.2 and 12.2; excluded candidates are accounted for in 12.2 and never fail `$sdd-done`
9. Push feature branch:
   - First run `wikitoolkit ledger outbox status --repo-root <worktree> --json`; on exit 4 report the
     `contaminated_paths` and point to `wiki/sdd-tooling/sdd/ledger-outbox.md` § Legacy feature diff — do not restore or
     drop them and do not block the code PR
   - Never use `git remote set-url --push` or `git config remote.origin.pushurl` to get past the guard: from a worktree they write the shared `.git/config` and block every checkout (issue:d0c89274743b). If `push-protection disable` refuses, stop and report its message to the operator.
   - Then, comparing HEAD before and after, `parrot sdd worktree push-protection disable <worktree>` (FEAT-813: removes
     the `no_push` guard a sandboxed worker left; idempotent). Stop on failure or a set or unreadable
     `parrot-sdd.signingDeferred` marker. If HEAD was rewritten, have the owner re-attest the signed commits with
     `record-resolution`, then rerun the applicable gates (acceptance included) without re-stamping.
8.2. Prepare closures (FEAT-1031; full Step 8.1, which holds the verdict and validation-file script), on the final HEAD:
   - write the closeout review, run the test selector for the required tier with `--verdict --fresh`, stop if HEAD
     or a tracked file changed, and build the validation file under `sdd/state/.closure/<key>/`; never synthesize a verdict
   - `parrot sdd closeout resolve-issues --action prepare --worktree <worktree> --index <index> --base origin/<base_branch> --validation-file <validation.json>`
     Run `prepare` with `--dry-run` first. If no row is eligible, report the `reason_codes` and skip preparation.
     The dry run skips ownership checks. Read the actual receipt even on a nonzero exit and save its `operation_id`.
     If `unowned_claims` is present, keep the worktree and report each excluded issue and reason.

     - `prepared` without an `error_code` is durable, including exit 3 with `unowned_claims`. Compare the dry run's
       eligible IDs with the exclusions in `issue_results`. If any remain, push the branch and confirm the operation
       after opening the PR or pushing the merge. If all were excluded, skip confirmation, keep the worktree (brief and
       inline runs too) and report that nothing will close. Confirming or retrying an empty operation returns `blocked` with `no_eligible_issues`.
     - Keep the operation ID. After integration, use `confirm` or `--action retry` with it (`--action status` lists the saved IDs); do not
       run `prepare` again. An earlier rerun can already have returned an existing receipt, including `pending_merge`
       at exit 4 or exit 3 with `unowned_claims`: resume with that operation and PR.
       For `confirmed`, `applied` or `pending_delivery`, use `--action retry --operation <operation_id> --root <root>`.
       Report `complete` from the receipt. Never reopen a `blocked` or `superseded` operation.
     - On a blocked or superseded receipt, failed preparation or missing receipt, keep the worktree and report
       the error, details and any applicable retry command. A blocked receipt may include issues that did close: read
       `issue_results` and `event_ids` before reporting. An unreadable record is reported to the owner;
       `--action quarantine` is the owner's decision.
   - compare HEAD again, stop on drift, then `git -C <worktree> push origin <branch>`; if stopping unpushed, restore a
     previously enabled guard with `push-protection enable <worktree>`
10. Check merge blockers (feature flows only):
    - If `--merge` flag is set and not a hotfix, run `wikitoolkit ledger blockers <FEAT-ID>`
    - The command prints plain-text blocker lines (never JSON) and exits non-zero
      exactly when blockers exist — gate on the **exit code**, not on parsing its output
    - If blockers found and not `--force`, refuse merge and list the blockers
      (`wikitoolkit ledger acknowledge <ISSUE-ID> --reason "..." --actor human:<name>`
      is how a human resolves one); before refusing, run the `on_failure` hooks
      (`abort_reason` = "merge blocked by critical ledger issues", `|| true`, exit code ignored)
    - If `--force`, warn but proceed with merge

11. Deliver ledger events (FEAT-758), for every flow type including hotfixes:
    - Ledger events never travel in the feature PR; the destination is always the ledger branch (`ledger_branch` in `sdd/config.json`, else its `base_branch`), never the `hotfix_base`,
      regardless of `<BASE_BRANCH>`
    - Run `wikitoolkit ledger outbox prepare --repo-root <worktree>` then
      `wikitoolkit ledger outbox integrate --repo-root <worktree>`
    - Exit 0: continue; report the receipt and any remaining pending events
    - Exit 2/3/4: set `LEDGER_DELIVERY_PENDING=1`, print the batch location and the exact retry command
      `wikitoolkit ledger outbox integrate --repo-root <worktree> --batch-id <id>`; an already-open code PR
      stays open, nothing is rolled back
    - The integrator works in its own temporary checkout of the ledger branch, retries a rejected push on a fresh
      base (max 3), never force-pushes and never rotates logs (rotation is an explicit maintenance command)

12. Integrate:
    - If `base_branch` is the `hotfix_base` (from `sdd/config.json`) and `--merge` is set, refuse before any push; merging a hotfix-base PR is the human act.
      Before refusing, run the `on_failure` hooks (`abort_reason` = "--merge into <hotfix_base> refused", `|| true`, exit code ignored).
    - Without `--merge` (every flow, the `hotfix_base` included), run `gh pr create --base <base_branch> --head <branch>`; the PR body includes the
      rendered `## Tests` section (`$(cat "$TEST_REPORT_MD" 2>/dev/null)`) after `<N>/<total> tasks verified.`, followed by the
      pre_pr `evidence_md` as `## Evidence` when it is non-empty.
      Include the step 6.5 `## Acceptance` section (criterion table, warnings, evaluated HEAD, evidence
      references). Commits after that HEAD may only be closeout metadata under `sdd/`; anything else needs
      a new check.
      Guard any `--body-file "$TEST_REPORT_MD"` fallback with `[ -s "$TEST_REPORT_MD" ]`.
    - If `gh` is missing, not authenticated or fails, keep the worktree/branch, print the manual command and exit non-zero.
    - If feature and `--merge`, merge into `base_branch`, run
      `parrot sdd task heal <feature-slug>`, commit any staged orphan
      cleanup, and push `base_branch`.
12.1. Closeout hooks — post_pr (FEAT-764), after step 12 and skipped under `--dry-run`:
    - set `pr_url` (PR flow) or `merge_sha` (`--merge`, the HEAD of the main repo after the merge)
      in the hook context, then run `parrot sdd closeout run --event post_pr --context <ctx> --root <worktree>`
    - agent hooks follow the same loop as 4.8 (`--event post_pr`, record unsupported as `fail`, then `--finalize`)
    - post_pr never aborts closeout; report its outcome in the step 12 output only
    - the Jira transition is now the opt-in `jira.transition` builtin in `.parrot/sdd_hooks.toml`
      (a `post_pr` hook); it skips with a note when the spec has no Jira key
12.2. Confirm closures (FEAT-1031; full Step 9.4), feature, brief and inline alike:
    - for operations with issues awaiting confirmation, run
      `parrot sdd closeout resolve-issues --action confirm --root <MAIN_ROOT> --operation <operation> --pr <number>`
      (`--merge`: no `--pr`); exit 4 `pending_merge` is expected for a PR-only finish, so report pending
    - account for every excluded claim: active handoff, explicit `release-claim` of a positively inactive owner, or a
      reported blocker; never `ledger unclaim`, `--force` or `--reviewed-orphan` as an automatic fallback
    - a worker started by hand after a failed launch is recorded by the owner with `--action adopt-worker`.
    - an unwritable ledger is reported as `(NOT closed: shared ledger is read-only)`; the claim stays
13. Hotfix sync-down:
    - only with `--sync-down` or deprecated `--sync-dev`
    - verify feature branch is ancestor of `origin/<hotfix_base>`
    - merge into the `staging_branch`, abort cleanly on conflict
    - merge into the `base_branch` (integration), abort cleanly on conflict
    - leave user on the `hotfix_base`
15. Cleanup:
    - retain the worktree for failed preparation, blocked or superseded receipts, any `unowned_claims`, or an
      operation whose issues were all excluded
    - first run one more `wikitoolkit ledger outbox prepare` + `integrate` pass (captures closures recorded
      after step 11); remove the worktree ONLY when both passes exited 0 and `LEDGER_DELIVERY_PENDING` is
      unset, otherwise retain it and report "closeout incomplete: ledger delivery pending"
    - remove the worktree only after successful push/PR or merge path
    - for FEAT closeout only, after successful delivery and a clean tracked-file check,
      before parking untracked files (including any `.sdd-coder/` journals), run
      `parrot sdd closeout prune-branches "$FEAT_ID" --root "$WORKTREE_PATH" --apply`.
      Report deleted and retained coder branches with reasons. On refusal warn and continue
      without manual deletion. Skip this step for briefs and `--dry-run`.
    - untracked leftovers (e.g. logs or scratch files a tool left behind) are parked under
      `${SDD_HOOKS_ARTIFACT_ROOT:-/tmp/claude-$(id -u)/sdd-hooks}/<FEAT-ID>/worktree-leftovers/` before
      `git worktree remove`; changes to tracked files stop the cleanup and are reported — never `--force`
    - if running inside it, leave the feature worktree for an allowed directory
      before removing it; if host restrictions prevent this, report cleanup pending
    - if uncommitted changes exist in the worktree, ask before force removal
    - prune stale metadata if the worktree was already removed
    - delete local feature branch only when safe and merged/pushed

## Output

Report:

```text
FEAT-NNN - <title>: <closed>/<total> tasks closed
Branch pushed: <branch>
PR opened: <url> or manual command printed
Ledger: pending issue:<id> (operation <id>, confirm command) / excluded issue:<id> - <reason>, <claim state>
E2E: <policy> - <status> (gate_satisfied: <bool>)
Acceptance: <evidenced>/<total> evidenced, <n> warnings at <HEAD> (or: legacy, advisory)
Hooks: pre_pr <n pass / m fail>, post_pr <n pass / m fail, or skipped (--dry-run)>
Hook evidence: <absolute artifact paths from evidence_md, or none>
Tests: <passed>/<tests> (<failed> failed) - re-run: done
Worktree removed: .parrot/worktrees/<name>
```

## References

- `sdd/tasks/index/<feature>.json`
- `sdd/tasks/active/`
- `sdd/tasks/completed/`
- `parrot.sdd.scripts.sdd_meta`
- `parrot sdd task heal`
- `sdd/WORKFLOW.md`
- `sdd/tasks/e2e/<feature-slug>.md` (E2E plan, FEAT-581); validator:
  `parrot e2e verify --plan <path>` (`ai-parrot-server`, optional install)
