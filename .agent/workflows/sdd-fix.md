---
description: Drain the SDD work ledger — plan-fix, claim, route to the Fast or SDD lane, close by evidence, release the rest.
---

# /sdd-fix — Ledger-Driven Fix Lane

Drain the SDD work ledger: plan a severity-ordered, file-grouped batch with
`wikitoolkit ledger plan-fix --json`, claim the selected issues, route each group to the
Fast lane (branch → PR) or the SDD lane (spec → tasks → worktree), close by evidence once the fix is
integrated and release the rest. The twins never re-implement ordering, grouping or lane rules — the plan is
the contract (`planner_version` is checked before use).

**Read-only ledger**: the ledger resolves to the main checkout. If a sandbox makes it read-only,
report `shared ledger is read-only`, do not request broader filesystem access, do not create a
worktree-local ledger, and exit non-zero WITHOUT claiming anything.

## Usage
/sdd-fix                          # interactive picker, severity-ordered
/sdd-fix <issue-id>               # non-interactive: that issue's whole group
/sdd-fix fixgroup:<12 lowercase hex>  # non-interactive: that exact whole open group, as `ledger list` shows it
/sdd-fix --top N                  # non-interactive: first N groups
/sdd-fix ... --kind K --severity S --lane fast|sdd   # --lane fast is REFUSED (exit 1) for critical or vulnerability groups
                                  # a fixgroup: target is never combined with --kind/--severity/--top/--lane
/sdd-fix ... --inline             # build every selected group in this session (pre-FEAT-965 behaviour)

## Steps
1. **Plan** — `wikitoolkit ledger plan-fix --json` (for the picker, issue-id and `--top` forms, pass
   `--kind/--severity/--lane` through). Parse stdout as a FixPlan.
   **Group target** — an argument that starts with `fixgroup:` is a group target, copied from the `group=` field of
   `wikitoolkit ledger list`. Before planning, the whole argument must satisfy
   `re.fullmatch(r"fixgroup:[0-9a-f]{12}", target)`; otherwise stop with an error and claim nothing. Combining a group
   target with `--kind`, `--severity`, `--top` or `--lane` is refused with a non-zero exit before anything is claimed:
   the group's full membership and computed lane are used, and a filter or override would change what the ID names.
   Then run `wikitoolkit ledger plan-fix --json` with no filter and no lane override — a fresh unfiltered plan, never a
   cached, earlier or filtered one. A group target is not an issue ID: never pass it through `normalize_issue_id()`,
   and never match it by prefix, slug, `suggested_slug` or feature ID.
   Schema (exact keys — do not guess): top level `planner_version`, `generated_at`, `total_open`, `groups`, `filters`;
   each group `group_id`, `issues`, `files`, `max_severity`, `lane`, `lane_reason`, `suggested_slug`, `parents`,
   `execution`, `execution_reason`;
   each issue `issue_id` (NOT `id`), `title`, `kind`, `severity`, `discovered_from`, `about`, `files`.
   Stdout may start with a navconfig banner, so parse from the first `{`. Use these snippets instead of ad-hoc ones:
   `plan = json.loads(raw[raw.index("{"):])`, then for an issue target
   `hits = [(g, i) for g in plan["groups"] for i in g["issues"] if i["issue_id"] == target]`,
   and for a group target exactly this selection expression (`group_id` equality and nothing else):

   ```python
   matches = [g for g in plan["groups"] if g["group_id"] == target]
   ```

   Require a successful exit and `planner_version == "2"` before selecting or claiming anything.
   Reject missing/unsupported versions or malformed output; never re-implement ordering, grouping or lane rules.
   For a group target, the plan is also malformed when `groups` is not a list or a group lacks a string `group_id` or
   a non-empty `issues` list: stop with an error before evaluating the selection expression.
   `--lane fast` is refused for critical or vulnerability groups; stop on that planner error.
   The plan presents severity-ordered groups with metadata: group_id, max_severity, lane assignment with reason,
   suggested_slug, and the list of issues/files per group. In interactive mode, render a table showing each group's
   key attributes for selection.
2. **Select** — picker, or deterministic resolution from the arguments (issue-id → its whole group; `fixgroup:` ID →
   the single group in `matches`; --top N → first N groups).
   Require a positive N. An empty plan or an issue absent from it is a no-op with an explanation, never a guessed selection.
   For a group target, check `len(matches)` before selecting anything:
   - `0`: a no-op, not an error. The ID is stale or unavailable (the group's membership changed, or its issues were
     claimed or closed after the listing). Say so, ask the user to rerun `wikitoolkit ledger list` for a current ID,
     and claim nothing.
   - more than `1`: a malformed or ambiguous plan. Stop with an error and claim nothing.
   - exactly `1`: select every issue of that group and nothing from any other group. Selection only schedules the
     members together; the per-issue claims of step 3 still decide what this session owns.
3. **Claim** — first mint this session's actor ONCE: `ACTOR=agent:sdd-fix:<8 hex>` from
   `od -An -N4 -tx1 /dev/urandom | tr -d ' \n'`, and reuse that literal string for every claim, binding and release
   below (a constant `agent:sdd-fix` cannot tell this session's claims from a parallel session's). Then, immediately
   before executing, use the atomic claim action once per issue:
   ```bash
   parrot sdd closeout resolve-issues --action claim --root <root> --issue <issue-id> --actor <ACTOR> \
       --execution-key <execution-key> --supervisor-pid <supervisor-pid> --binding-file <binding.json>
   ```
   The action claims only an open issue and writes its first binding at the same lifecycle revision.
   The claim is authoritative: a non-zero exit DROPS that issue and continues.
   Exit `3` with `status: "claimed_unbound"` means the ledger claim succeeded but its first binding was not saved,
   so the issue may remain claimed and unbound at the returned `revision`. Do not assume it stayed open: report the
   issue and `revision` for operator recovery (`--action audit-claims --root <root>`).
   `<supervisor-pid>` is this agent session's own long-lived process (`$PPID` in a tool-run shell; check with
   `ps -o pid,comm -p $PPID`). Give every issue its own new binding file, such as `binding-<issue-short-id>.json`:
   the action refuses a file that already exists.
   The execution key is `inline:<run_id>` for a Fast-lane group built in this session
   (choose the fresh UUID `<run_id>` first) and `BRIEF-<issue-short-id>` for a delegated brief. For later transitions,
   edit the phase in the saved binding and use `--action bind-claim`; never use it to create a first binding. For an
   SDD-lane group, use `<ACTOR>` as the execution key until the reserved or reused feature ID is known. Then edit
   `execution_key` to that `FEAT-<NNN>` in the saved `running` binding, run `--action bind-claim` with the same
   supervisor, and keep the newest binding file for `--owner-binding`. If the first binding fails,
   report that claim as unbound. Never close an issue merely because an earlier plan listed it. Skip groups with no
   successful claims; preserve the planned lane for remaining issues.
   **Scope is fixed at claim time**: the issues this session claimed are its whole scope. Never widen it afterwards (a group
   sibling, a QA follow-up, "fix the whole group?") — and never offer to — without first claiming each added issue with the
   same actor; one whose claim fails belongs to another session and is dropped, never fixed or closed here.
   **Worker cap (FEAT-965)**: before claiming a group whose `execution` is `delegated` (and no `--inline`), run
   `parrot sdd launch workers --json`. When `available` is `0`, claim nothing more and list every remaining group
   as `not started (worker cap)`; the next run picks them up. Inline groups use no slot.
4. **Prime** — `wikitoolkit ledger context <group.files…> --max-tokens 3000` (full repo-relative paths from the plan, never basenames).
5. **Route** by `group.lane`:
   - NEVER switch the main checkout's branch and never require it to be clean; every lane
     works inside a worktree provisioned by `parrot sdd worktree ensure`.
     If execution cannot proceed, release successful claims in step 7.
   - **Fast lane** (`lane == "fast"`): one worktree and one PR per group.
     When `group.execution == "inline"` or `--inline` was given, build the fix in this session as below.
     Otherwise delegate: provision the same `fix-<issue-short-id>-<suggested_slug>` worktree with the `ensure`
     command below and, inside it, write a one-task brief by following `/sdd-brief` steps 5–11 in no-interview,
     light-research mode (KEY = `<issue-short-id>`, slug = `<suggested_slug>`, step 4 skipped: the issues are
     already claimed). Brief frontmatter: `ledger_issue` = the first claimed issue, `ledger_issues` = every claimed
     issue of the group, `claim_actor` = this session's `<ACTOR>`. The task carries one
     `` **Discovered-from**: `issue:<id>` `` line per claimed issue. Pass `--max-severity <group.max_severity>` and
     one `--kind <kind>` per issue kind to `parrot sdd brief write-index`. If the research floor is not met, write
     no brief and withdraw the group's claims with that reason (step 7). Once the brief is committed and pushed,
     persist `launch_pending` bindings, run `parrot sdd launch worker <issue-short-id> --host google --tmux --detach`, then bind
     the worker for the same claims (`handed_off`), as in `/sdd-brief` step 12. Edit no source, open no PR, close
     nothing: the hand-off rule of step 7 applies. The rest of this bullet is the inline path.
     `parrot sdd worktree ensure --json --slug <suggested_slug> --brief-key <issue-short-id> --base-branch <base_branch>`
     plans `fix-<issue-short-id>-<suggested_slug>` off `origin/<base_branch>` and returns `<wt>`;
     `--base-branch <base_branch>` is what selects the `fix-` prefix. Edit inside `<wt>`, then test from `<wt>`:
     when `sdd/config.json` sets `test_command`, run it once; otherwise run the affected package's tests, with
     `PYTHONPATH` set to the worktree's package source when the repository's shared venv is editable-installed
     against the main checkout (a bare `pytest` there imports the main checkout). Commit the fix with `git -C <wt> commit`, then run
     `parrot sdd lint apply --worktree <wt> --base origin/<base_branch>` (it edits only lines you changed and
     commits them itself); read its report (`skipped`, `errors`, `residual`, `tool_error`) and re-run the
     tests on the final post-lint HEAD, then record, validate and prepare the closures (step 6) **before**
     `git -C <wt> push -u origin fix-<issue-short-id>-<suggested_slug>` (the tree has no
     upstream by design), then `gh pr create --base <base_branch> --title … --body …`.
     ALWAYS a PR — there is no direct-push path. If step 6 excluded every issue, keep the worktree and report why.
     Otherwise, once step 6 has durably prepared the group's closures, reap the tree with
     `/remove-worktree` for `fix-<issue-short-id>-<suggested_slug>`
     — never `--force`, never `--delete-branch` (the PR needs the remote branch). A refusal
     means something is uncommitted or unpushed: keep the tree and report it.
   - **SDD lane** (`lane == "sdd"`): if any `group.parents[].open` is true, reuse that parent spec (`/sdd-task <spec> --from-issue …` per issue);
     otherwise `parrot sdd ids reserve --kind feature --count 1 --base-branch <base_branch> --label <suggested_slug>`, author
     `sdd/specs/<suggested_slug>.spec.md` from the group, `/sdd-task`, then
     `parrot sdd worktree ensure --slug <suggested_slug> --feature-id FEAT-<NNN>`. `/sdd-done <FEAT-ID>` closes it out, including the issues its verified tasks resolve.
     For a new spec, the slug comes from `suggested_slug`; never re-derive it. For a reused parent,
     use that parent index's existing slug, feature_id, spec and base_branch when provisioning the worktree.
     Task creation alone is not resolution: implement and validate the task in that worktree before step 6.
     Every task filed for an issue MUST carry `` **Discovered-from**: `issue:<id>` `` — that link is how
     `/sdd-done` finds the issue to close. If implementation does not finish in this session, hand the claim off (step 7).
     Unless `--inline`, after `/sdd-task` launch `parrot sdd launch worker FEAT-<NNN> --host google --tmux --detach` instead of
     implementing here; the hand-off rule of step 7 applies. Persist `launch_pending` bindings before the launch and
     bind the worker (`handed_off`) after it, as in `/sdd-brief` step 12.
6. **Close** — assert, prepare, confirm. A delegated or SDD-lane issue is never closed here: `/sdd-done` prepares and
   confirms it. For a Fast-lane group built in this session:
   1. Create the run's ignored index, exclusively and under real directories, and never stage it:
      `mkdir -p <wt>/sdd/state/.brief && mkdir <wt>/sdd/state/.brief/<run_id>`, then write
      `closure.index.json` there (`set -C` before the redirect) with exactly `type: "inline"`,
      `feature_id: "inline:<run_id>"`, `base_branch`, `claim_actor: <ACTOR>`, `ledger_issues` (the claimed issues),
      `tasks: []` and `issue_resolutions: {}`.
   2. Record one explicit assertion per claimed issue, `resolved`, `partial` or `deferred` (`task_ids` is empty;
      full `commit_shas` and the `resolution_files` they changed):
      ```bash
      parrot sdd closeout resolve-issues --action record-resolution --worktree <wt> \
          --index sdd/state/.brief/<run_id>/closure.index.json --resolution-file <resolution.json>
      ```
      A file outside the issue's `files` is valid evidence when the `reason` explains the relation; an overlap
      without an assertion closes nothing.
   3. Review the final diff, then validate and prepare on the final HEAD with `/sdd-done` Step 8.1 (tier `merge`,
      this index):
      ```bash
      parrot sdd closeout resolve-issues --action plan --worktree <wt> \
          --index sdd/state/.brief/<run_id>/closure.index.json --base origin/<base_branch>
      parrot sdd closeout resolve-issues --action prepare --worktree <wt> \
          --index sdd/state/.brief/<run_id>/closure.index.json --base origin/<base_branch> \
          --validation-file <validation.json>
      ```
   4. If `prepare` excluded every issue, skip confirmation and keep the worktree. Otherwise, after `gh pr create`,
      record the PR on the operation:
      `parrot sdd closeout resolve-issues --action confirm --root <root> --operation <operation> --pr <number>`.
      It reports `pending_merge` (exit 4) until the PR merges. An opened PR never closes an issue.
      Keep the operation ID for recovery after integration.
7. **Release** — only the verified running supervisor may withdraw, and only before delegation:
   ```bash
   parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue-id> \
       --expected-revision <lifecycle_event_id> --reason "<why>" --owner-binding <binding.json>
   ```
   Withdraw every claim that gets no prepared closure and no hand-off, on every exit path, including test/push/PR
   failures or interrupted execution. A refusal (another owner, unknown identity, pending launch or closure,
   changed revision) keeps the claim: report the issue ID and the blocker, never fall back to `ledger unclaim`,
   never pass `--force` and never add `--reviewed-orphan` automatically. For separate recovery,
   `--action audit-claims --root <root>` lists each claim; `release-claim` without `--owner-binding` releases only
   a positively inactive one.
   Never leave an issue claimed silently; acknowledgement stays human-only and out of scope here.
   **SDD-lane hand-off**: an issue whose `Discovered-from` task is filed in the feature's per-spec index but not yet
   implemented STAYS claimed and is reported as `handed off to /sdd-done <FEAT-ID>`, which closes it once the task is
   verified, asserted and integrated. Release it instead when no filed task cites it.
   **Delegated hand-off (FEAT-965)**: an issue of a group handed to a detached worker STAYS claimed and is reported as
   `handed off to /sdd-done <KEY|FEAT-ID> (tmux: <session>)`, together with the recovery command for a worker that
   dies: `parrot sdd closeout resolve-issues --action audit-claims --root <root>`. Never release the claim across the
   hand-off. **Launch failure**: when `tmux` is not installed, say so and build that group inline in this session;
   on any other launch failure keep the brief (or the filed tasks) and the claim, print the exact
   `parrot sdd launch worker … --host google --tmux --detach` command for the owner to run, and report `launch pending`. Never
   retry the launch in a loop and never start a second worker for the same key.
   The original launching session records its own hand-off with `bind-claim`. If the owner starts a worker by hand
   after a failed launch, record the hand-off with:
   `parrot sdd closeout resolve-issues --action adopt-worker --root "<root>" --issue <issue-id> \
       --expected-revision <lifecycle_event_id> --tmux-session <session> --reason "<why>"`.
   Adoption must prove the live worker belongs to the binding's execution; a refusal leaves the claim in place.
   A worker started from the owner's shell can keep running after that session ends. Until adoption succeeds,
   the audit can still show `handoff_pending`. Check `tmux ls` on the launch host before starting a worker or considering
   `--reviewed-orphan`. Keep the claim if the worker is running or you cannot verify that it has stopped.
   **Network refusal (agy)**: If the launcher refuses with `network domain restrictions are not supported with --host google`, no agy worker was started:
   run the same command once without `--host google`. That starts a Claude worker, whose sandbox enforces the configured
   domains; report that a Claude worker is building, and treat a failure of that launch like any other launch failure.
   Never remove or override the configured domains to get an agy worker.
   **Fast-lane failure**: when tests, commit, push or `gh pr create` fails, KEEP the worktree,
   report its path, and withdraw every claim of that group (a prepared closure makes the withdrawal refuse:
   keep that claim and report it). Never reap a tree whose work is not on origin, and never force-push to rescue a
   rejected push.

### Closure recovery guidance (FEAT-1101)

- After integration, use `--action retry --root <root> --operation <operation>` or find the saved operation ID in
  `--action status --root <root>` output. Do not run `prepare` again.
- A blocked receipt may include issues that did close: read `issue_results` and `event_ids` before reporting.
- An unreadable record is reported to the owner; `quarantine` is the owner's decision.

## Output
Per group processed:
- Lane used (Fast/SDD)
- Branch/PR URL (Fast) or FEAT-ID + worktree path (SDD)
- Closure operations (ID, phase, confirm command) and issues closed with their resolved_by evidence
- Issues released with reason
- Issues handed off to `/sdd-done <FEAT-ID>` (SDD lane)
- Delegated groups: tmux session, `tmux attach -t <session>`, `/sdd-done <KEY|FEAT-ID>`
- Groups not started (worker cap)
