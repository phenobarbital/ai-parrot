---
description: Research-first proposal generator. Takes a source (Jira ticket, inline text, or file), investigates the codebase, synthesizes findings with confidence-graded reasoning, and produces a grounded proposal document that feeds into /sdd-spec or /sdd-brainstorm.
---

# /sdd-proposal — Research-First Feature Proposal

Take a thin source — typically a sparse Jira ticket like *"Nextstop module no genera el PDF"* —
and produce a proposal document that is **grounded in the codebase before any human Q&A**.

The pipeline inverts `/sdd-brainstorm`: instead of asking the user to fill the gaps,
the agent investigates the repo first, builds a confidence-graded synthesis, and only
then asks targeted questions about genuine unknowns.

```
/sdd-proposal <source>
  → Phase 0: source resolution
  → Phase 1: research plan generation (gate)
  → Phase 2: agentic codebase research (budgeted)
  → Phase 3: synthesis (chain-of-thought, evidence-grounded)
  → Phase 4: review gate (human validates synthesis)
  → Phase 5: targeted Q&A (only for material unknowns)
  → Phase 6: enriched proposal rendering
  → Phase 7: commit + next-command recommendation
```

## Usage

```
/sdd-proposal PROJ-123                          # Jira key
/sdd-proposal "Nextstop no genera el PDF"       # inline text
/sdd-proposal path/to/notes.md                  # file path
/sdd-proposal PROJ-123 --mode=investigation     # force mode
/sdd-proposal PROJ-123 --mode=enrichment
/sdd-proposal PROJ-123 --no-gate                # skip user gates (autopilot mode)
/sdd-proposal --resume FEAT-156                 # resume interrupted run
/sdd-proposal PROJ-123 --budget=loose           # tight | default | loose
/sdd-proposal PROJ-123 --no-parallel
```

## Guardrails

- **Wiki-first, then grep, then ask.** The codebase knowledge graph
  (``wikitoolkit``) is the fastest orientation source. Query it before
  grep/glob/read. The codebase itself is the primary evidence source.
  Never ask the user something the repo or wiki can answer.
- **No fabricated paths or symbols.** Every code reference in the proposal must
  trace to a finding ID. Validated by the synthesis linter (Step 3.5).
- **Honest confidence.** If research is thin, the proposal must say so — not
  inflate certainty. `overall_confidence` is bounded by the budget consumed.
- **Tri-mode source resolution** mirrors `/sdd-fromjira` (Jira / inline / file).
- **Always commit the proposal file** so worktrees can see it.
- **Do NOT generate implementation code.** Output is a proposal, not a spec.
- **State persists** under `$RESEARCH/<FEAT-ID>/` for resumability and audit.

### Private files

Resolve these roots on entry, on resume and in each independent shell that uses them.

```bash
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
```

Before each write or move, check every selected path, including the final file.
Reject traversal, symlinks (including dangling links) and non-directory parents.
For research use `owner="$PRIMARY"` and for scratch use `owner="$CHECKOUT"`.
Require an owner-relative path under the corresponding root, a successful
`git -C "$owner" check-ignore -q -- "$relative"` and a successful
`git -C "$owner" --literal-pathspecs ls-files -- "$relative"` with **empty** output.
Stop on unsafe paths or Git failure and report the path without its contents.

Keep resume, handoff and audit evidence in `$RESEARCH` from the start. Only disposable
inputs may use `$SCRATCH/<run-id>/`. Create each new run with exclusive `mkdir` after
checking its parents. The operator cleans scratch. Never copy a scratch tree, depend
on it for resume, stage private files, send them to logs or upload them to CI.
Restate technical facts in public documents without customer names, email addresses
or data rows. Private paths are optional local audit information only.

## Steps

### 0. Save Repo Path
```bash
REPO_ROOT=$(pwd)
```
You must be on `dev`, `staging`, or the integration branch when starting. The
`base_branch` for the proposal defaults to `dev` for `type: feature` flows and to
`main` for `type: hotfix` flows. `staging` is valid as a `base_branch` for
`type: feature` during a release freeze (FEAT-187).

**Validation:** if `TYPE == "feature"` and `BASE_BRANCH == "main"`, abort:
```
⚠️  type='feature' cannot base on the hotfix base branch. Features land on the
   configured base_branch (default) or staging_branch (during a release freeze).
   For changes that must base on the hotfix base, set type='hotfix' in the document frontmatter.
```

### 1. Parse Input & Allocate FEAT-ID

Extract from the user's invocation:
- **source**: Jira key (regex `^[A-Z]+-\d+$`), inline string, or path to file.
- **flags**: `--mode`, `--no-gate`, `--resume`, `--budget`, `--no-parallel`.

If `--resume <FEAT-ID>` is set, jump to **Step R** at the bottom.

Otherwise, allocate a new FEAT-ID:
- Read existing IDs in `sdd/specs/`, `sdd/proposals/`, `$RESEARCH/`.
- Take `max(existing) + 1`. Start at `FEAT-001` if none exist.

For a new feature, validate the ID against `^FEAT-[0-9]+$` and check the paths above.
If another run claims the ID, stop and allocate again. Keep all relative lane files,
findings, audit records, sources and synthesis under `STATE_DIR`.

```bash
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
STATE_DIR="$RESEARCH/${FEAT_ID:?missing feature ID}"
mkdir -p "$RESEARCH" && mkdir "$STATE_DIR" && mkdir "$STATE_DIR/findings" || exit 1
```

Initialize `${STATE_DIR}/state.json` per the schema in
`sdd/templates/state.schema.json`. Set:
- `phase: "source_resolved"` (will update at end of step)
- `started_at`: now
- `mode`: from `--mode` flag, or `"auto"` if not specified
- `budget`: per `--budget` profile (see table below)

| `--budget`  | files_read | grep_calls | git_calls | depth | wall_seconds |
|-------------|-----------:|-----------:|----------:|------:|-------------:|
| `tight`     |         15 |         10 |         5 |     1 |          120 |
| `default`   |         40 |         25 |        10 |     2 |          300 |
| `loose`     |        100 |         60 |        20 |     3 |          900 |

#### Per-lane allocation (parallel research, FEAT-708)

When Phase 2 runs in parallel (§4a), each of the three research lanes gets a
fixed slice of the profile. All fractions use `floor()` so the lanes together
never exceed the profile; unused quota in one lane is **not** reclaimable by
another.

| Lane | files_read | grep_calls | git_calls | depth | wall_seconds |
|------|-----------:|-----------:|----------:|------:|-------------:|
| codebase | `floor(0.60 × files_read)` | `floor(0.80 × grep_calls)` | 0 | profile | `floor(0.85 × wall_seconds)` |
| git      | `floor(0.20 × files_read)` | 0 | `git_calls` | 1 | `floor(0.85 × wall_seconds)` |
| wiki     | `floor(0.20 × files_read)` | `floor(0.20 × grep_calls)` | 0 | profile | `floor(0.85 × wall_seconds)` |

Wiki queries remain free against the budget, as specified by the Phase 2
iteration rule.

The remaining `wall_seconds − floor(0.85 × wall_seconds)` (~15%) is the
**merge window**, reserved for join + dedup + checkpoint (§4c).

Phase 2 runs **sequentially** (no lanes, no forks) when any of:
- `--budget=tight` — fork overhead is not justified for 15 files / 120 s;
- any non-standard (custom) budget — per-lane custom limits are not supported;
- `--no-parallel` was passed;
- the Agent tool is unavailable (detected at dispatch, §4a).

### 2. Phase 0 — Resolve Source

#### 2a. Jira source

Use the same access strategy as `/sdd-fromjira`:
- **MCP path**: `jira_get_issue(issue_key=<KEY>)` if available.
- **curl fallback**: load `JIRA_INSTANCE`, `JIRA_USERNAME`, `JIRA_API_TOKEN`
  via navconfig (see `/sdd-fromjira` for the eval snippet).

Capture: summary, description, comments, components, labels, status, priority,
acceptance criteria field, linked issues.

#### 2b. Inline source

Take the entire string as the body. No fetch needed.

#### 2c. File source

Read the file. If it has frontmatter, extract metadata; otherwise treat the
whole file as body text.

#### 2d. Persist source

Write the raw source to `${STATE_DIR}/source.md` with a small frontmatter:
```yaml
---
kind: jira | inline | file
jira_key: NAV-XXXX | null
fetched_at: <ISO timestamp>
summary_oneline: <≤120 chars one-line summary>
---
```

Update `state.json`:
- `source.*` fields populated
- `phase: "source_resolved"`

### 3. Phase 1 — Generate Research Plan

#### 3a. Check wiki availability

Before generating the plan, probe whether the knowledge graph is built:
```bash
wikitoolkit status 2>&1
```
If the output contains "Wiki not built", set `wiki_available: false` in
`state.json` and inform the planner so it omits `wiki_*` query types.
Otherwise set `wiki_available: true`.

#### 3b. Run the planner prompt

Invoke the prompt at `sdd/templates/research_plan.prompt.md`, passing:
- contents of `${STATE_DIR}/source.md`
- the budget block
- `wiki_available` flag (so the planner knows whether to emit wiki queries)
- repository top-level structure (`ls -la` of repo root, plus `find . -type d -maxdepth 3`)

The planner produces a JSON document in the format defined by the
prompt's "Output format" section (there is no separate schema file) — a
list of `queries` with intent, type (`wiki_query | wiki_page |
wiki_related | grep | glob | read | git_log | tree`), parameters, and
priority.

Persist to `${STATE_DIR}/research_plan.json`.

#### 3b. Present plan to user (gate)

Unless `--no-gate` is set, print:

```
🔍 Research Plan for <FEAT-ID> — <one-line summary>

Mode (detected): investigation | enrichment

Queries (N=<count>):
  Q001  [grep]      "nextstop"                    → locate module
  Q002  [grep]      "generate_pdf|render_pdf"     → find PDF entrypoints
  Q003  [glob]      "**/nextstop/**"              → list module files
  Q004  [git_log]   app/modules/nextstop/         → recent activity
  Q005  [read]      tests/nextstop/test_pdf.py    → existing test coverage
  ...

Budget: <profile> (max 40 files, 25 greps, 10 git, depth 2, 300s)

Proceed? [y / edit / abort]
```

- `y`: continue to Phase 2.
- `edit`: open the plan in `$EDITOR`, re-validate against schema, then continue.
- `abort`: mark `state.json` as `phase: "failed"` with `errors[].message: "user abort"`.

Update `state.json`:
- `phases.plan.approved_by_user: true`
- `phase: "plan_approved"`

### 4. Phase 2 — Execute Research

#### 4.0 Dispatch — parallel lanes or sequential (FEAT-708)

Decide the execution mode first. Run **sequentially** (skip to §4a, record
`phases.research.parallel = {"enabled": false, "fallback_reason": "<why>"}`)
when the per-lane allocation in §1 says so (tight, custom, `--no-parallel`).
Otherwise:

1. **Partition** the approved plan by query `type`:

   | Lane | Prefix | Query types |
   |---|---|---|
   | codebase | `FC` | `grep`, `glob`, `read`, `tree` |
   | git | `FG` | `git_log` |
   | wiki | `FW` | `wiki_query`, `wiki_page`, `wiki_related` |

   A query with a `parent_id` stays in its parent's lane, so `wiki_query → wiki_page`
   chains never split. An empty lane is not dispatched (status `completed`, 0 findings).
2. **Allocate** each lane its quota from the §1 per-lane table.
3. **Dispatch** all non-empty lanes in ONE message — one `Agent` call per lane:

   ```
   Agent({
     subagent_type: "fork",
     description: "<lane> research lane",
     prompt: "Lane: <lane>. Prefix: <FC|FG|FW>. STATE_DIR: <abs path>.
              Limits: <lane quota JSON>. Queries: <lane query list JSON>.
              Follow §4a of /sdd-proposal for each query. Write findings ONLY as
              ${STATE_DIR}/findings/<PREFIX>-<NNN>-<slug>.md. Do NOT write state.json.
              Record any follow-up that belongs to another lane as a Notes line
              `[cross-lane: type=<type>, intent=<text>]`. End with a JSON line:
              {\"lane\":..., \"queries_executed\":N, \"queries_skipped\":N,
               \"files_read\":N, \"grep_calls\":N, \"git_calls\":N, \"findings\":[ids]}"
   })
   ```

   The prompt carries no `source.md`/Jira text — forks read the state dir on disk.
   **If the Agent call errors** (tool unavailable, fork not supported), this IS the
   capability probe: record `fallback_reason: "agent-unavailable"` and run §4a sequentially.
4. **Collect** each fork's completion. The parent stops waiting at
   `floor(0.85 × wall_seconds)`; a lane still running at that point is failed. Keep
   completed lanes' findings. Stop the timed-out fork (TaskStop) or move its `<PREFIX>-*` files to `findings/.audit/partial/` first, so late writes are never double-counted. Re-run a failed or timed-out lane's queries sequentially
   through §4a; if that retry also fails, set the lane `status: failed`,
   `error: <msg>`, and continue.
5. **Checkpoint** `state.json` (parent only): set `phases.research.parallel.lanes.<lane>`
   (`lane_record`), add every lane's counters into `consumed.*`, then go to §4c (merge).

**Resume.** On `--resume` in Phase 2: a lane whose `<PREFIX>-*` findings exist AND whose
`lanes.<lane>.completed_at` is set is skipped; a lane with findings but no
`completed_at` is re-dispatched (its partial `<PREFIX>-*` files are moved to
`findings/.audit/partial/` first).

#### 4a. Iteration loop

This loop is the sequential path and the per-lane procedure each fork follows.

For each query in the approved plan, in priority order:

1. **Budget check.** Compare `consumed` vs `budget`. If any limit will be
   exceeded by this query, skip it and record `queries_skipped++`.
   **Wiki queries (`wiki_query`, `wiki_page`, `wiki_related`) are free —
   always execute them regardless of budget.**
2. **Execute** the query using the appropriate tool:
   - `wiki_query` → `wikitoolkit query "<question>"` — returns ranked
     page stubs with IDs, scores, and summaries. Record page IDs for
     follow-up `wiki_page`/`wiki_related` queries.
   - `wiki_page` → `wikitoolkit page <id>` — returns full page content
     (file summary, API outline, content). Use the page ID returned by
     a prior `wiki_query`.
   - `wiki_related` → `wikitoolkit related <id>` — returns typed edges
     (`contains`, `references`) to neighbouring files/modules. Use to
     discover integration points and dependencies.
   - `grep` / `glob` → use the agent's search tools
   - `read` → read the target file (or specified line range)
   - `git_log` → `git log --follow --since=<window> -- <path>`
   - `tree` → `find <path> -type f -maxdepth N`
3. **Persist a digest** at `${STATE_DIR}/findings/F<NNN>-<slug>.md` using the
   format in `sdd/templates/finding.md`. Inside a fork, use
   `${STATE_DIR}/findings/<PREFIX>-<NNN>-<slug>.md` instead. `<slug>` is
   lowercase `[a-z0-9-]` only (the title with every other character replaced
   by `-`): `:`, `*`, `|`, quotes and similar break every Windows checkout, and
   the repository's portable-path CI check fails on them. The digest is
   **compact** — never inline full file content; cite line ranges and excerpts
   only. For wiki findings, cite the wiki page ID and score alongside file paths.
4. **Decide on recursion.** If a finding surfaces a new file/symbol that
   strongly warrants exploration AND `depth_reached < max_depth`, add a
   follow-up query to the plan with `parent_id: F<NNN>` and re-enter the loop.
5. **Update `state.json`** after each query: `consumed.*`, `phases.research.*`.
   Inside a fork, do NOT write `state.json`; the parent is the sole state writer.

#### 4b. Stop conditions

- All planned queries executed.
- Budget exhausted (set `truncated: true` and `truncation_reason`).
- Hard timeout reached (`max_wall_seconds`).

Update `state.json`:
- `phase: "research_complete"`
- `phases.research.completed_at`, `duration_seconds`, `files_read`, etc.

#### 4c. Merge lane findings (parallel mode only)

Skip when Phase 2 ran sequentially (findings are already `F<NNN>`).

1. Read every `${STATE_DIR}/findings/{FC,FG,FW}-*.md` and extract each
   citation as a `(path, symbol, line_range)` tuple from its `## Citations`.
2. **Group by citation identity**: two findings merge when they share a
   `(path, symbol)` and their line ranges overlap. Same path but different
   symbols → separate findings (never merge on path alone).
   Findings with **no** citations (e.g. a pure wiki overview): define them as never merging —
   each stays its own canonical finding (bounded by "never merge on path alone").
3. **Merge** a group: union of citations (overlapping ranges collapsed),
   summaries concatenated, the deeper `depth` kept, `## Notes` combined
   (cross-lane notes preserved verbatim).
4. **Renumber** the merged set `F001`, `F002`, … in lane order codebase → git → wiki,
   then by original number. Write them to `${STATE_DIR}/findings/F<NNN>-<slug>.md`.
5. **Archive** the lane originals: move every `FC-*`, `FG-*`, `FW-*` to
   `${STATE_DIR}/findings/.audit/`.
6. **Validate**: no two canonical findings share a `(path, symbol)`; IDs run
   `F001..F<N>` with no gaps. A failure here is fixed before Phase 3, never skipped.
7. **Checkpoint** `phases.research.parallel.merge` = `{started_at, completed_at,
   input_count, output_count, merged_count: input_count − output_count,
   audit_dir: "findings/.audit"}`, then set `phase: "research_complete"`.

#### 4d. Citation probe (FEAT-708)

Extract every citation from `${STATE_DIR}/findings/F*.md` (`## Citations`),
dedupe across findings, and map each to an `sdd-contract-probe` check
(`file` for `path:NN`, `symbol` for a cited class/function — keep the cited
signature as `expected` — `anchor` for a quoted line, `import` for an import,
`absent` for a "does not exist" claim; ids `c0, c1, …`, keep a
check-id → finding-id map). Launch the probes in ONE message
(≤ ~40 checks each, grouped by file), each with only the repository root and its
probe sheet:
- Claude Code: `Agent({subagent_type: "sdd-contract-probe", description: "Verify finding citations",
  prompt: "Repository root: <abs path>\nProbe sheet: <JSON array>"})`;
- Antigravity: ask the `sdd-contract-probe` subagent
  (`.agents/agents/sdd-contract-probe/agent.md`) with that same prompt;
- any other host (Codex included) has no probe agent: verify inline.
Then continue with §5a — that assembly is **provisional**, because §5b re-runs it
over the tagged findings. With fewer than ~10 citations, or when your host cannot
launch the probe, run the same checks inline.

### 4e. Consult experts (optional, advisory — FEAT-890)

Run `parrot sdd experts consult --doc <source-doc> [--feature <FEAT-ID>]`, where `<source-doc>` is the existing document the proposal is built from; skip this step when the request has no document yet.
Triage only paths printed by this invocation of `parrot sdd experts consult`.
Ignore diagnostics and counts. On failure or empty output, skip triage and promotion.
Verify the returned JSON files belong to one run under `$RESEARCH`. Keep that exact
run ID for handoff. Never select by time or scan siblings.

- **Record each decision** with `parrot sdd experts triage <contribution> <finding-id> confirm|reject|escalate --reason "..."`;
  a confirmed finding can later become an unreviewed decision with `parrot sdd experts promote <contribution> <finding-id>`.
- **Triage each finding** as CONFIRM, REJECT, or ESCALATE:
  - CONFIRM: fold the finding into the synthesis with sanitized evidence inline.
  - REJECT: note the rejection reason in a brief comment; do not include in synthesis.
  - ESCALATE: move the finding to §8 Open Questions — it requires human clarification.

Once the feature ID is known, move only the returned run from
`$RESEARCH/.contributions/<doc-slug>/<run-id>/` to `$RESEARCH/<FEAT-ID>/contributions/<run-id>/`.
Skip promotion for empty, failed or already feature-scoped runs. Never move a parent or sibling.
For every promotion use a same-filesystem no-replace move after validating both paths and
creating the destination parent. With GNU `mv -nT --no-copy -- "$src" "$dst"`, check both
the exit status and whether the source remains (a skipped move can return success).
On collision, failure or missing no-replace support, warn and preserve both sides.
Never fall back to copying, merging or deleting files.

### 5. Phase 3 — Synthesis

#### 5a. Build the synthesis input

If §4d probes are running, assemble the input now as a **provisional** pass; §5b
collects the probes, tags the findings, and then re-runs this concatenation to
produce the input the synthesis prompt actually receives.

Concatenate, in order:
- `${STATE_DIR}/source.md` content
- `${STATE_DIR}/research_plan.json` content
- All `${STATE_DIR}/findings/F<NNN>-*.md` digests (never `findings/.audit/`), wrapped in `<finding id="F00N">` tags
- A `<budget_status>` block with `consumed`, `truncated`, `truncation_reason`
- A `<mode>` block with the resolved mode (forced or auto-detected)

#### 5b. Run the synthesis prompt

**First, collect the §4d probes.** Verify each report with `/sdd-task` §3's
rules for `sdd-contract-probe`, classify every check:

| Probe result | Claim status |
|---|---|
| `import` `found`/`reexported`; `file` `found`; `anchor` `found`; `absent` `absent` | `verified` (evidence = `path:lines[0]`) |
| `symbol` `found` and `signature` == `expected` (whitespace-normalized) | `verified` |
| `symbol` `found` and `signature` ≠ `expected` | `stale` (evidence = actual `signature` + line) |
| `anchor` `ambiguous`; `absent` `present` (the "missing" thing exists) | `stale` |
| `import` `missing`/`module-missing`; `symbol`/`file`/`anchor` `missing`; `file` `short` | `missing` |

and for each `stale` or `missing` check append
`[citation-check: stale|missing] <path:line> — <evidence>` to the owning
finding's `## Notes`. **Then re-run §5a** over the tagged findings and use that
second assembly as the synthesis input; the provisional one is discarded, never
patched in place.

Invoke `sdd/templates/synthesis.prompt.md`. The agent produces a JSON object
conforming to the synthesis output schema embedded in that prompt.

Persist the **JSON only** (not the `<thinking>` block) to
`${STATE_DIR}/synthesis.json`.

#### 5c. Lint the synthesis

Validate `synthesis.json` against the rules:

1. Every `path` and `symbol` mentioned in `localization` and `constraints`
   appears in at least one finding's `citations`.
2. Every `evidence` array contains finding IDs that exist.
3. `overall_confidence` ≤ minimum of (median claim confidence, localization
   confidence, hypothesis-1 / scope confidence).
4. If `truncated: true`, `overall_confidence` ≤ `medium` and
   `recommended_next_command` ≠ `sdd-task`.
5. `unknowns.length ≤ 5`.
6. In enrichment mode, every NEW item has a non-empty `if_not_built`; an item without one is
   moved to the deferred list, never kept as NEW.

If any rule fails, **re-prompt the synthesis once** with the violations
appended as a corrective addendum. If it still fails, surface the error to
the user and stop with `phase: "failed"`.

Update `state.json`:
- `phase: "synthesis_complete"`
- `phases.synthesis.*` populated from the JSON

### 6. Phase 4 — Review Gate

Print a human-readable summary of the synthesis:

```
🧠 Synthesis Summary — <FEAT-ID>

Mode: investigation | enrichment
Overall confidence: high | medium | low

Localization (N=<count>):
  app/modules/nextstop/pdf.py::generate_pdf  (lines 47-89) — entrypoint  [F001, F003]
  app/modules/nextstop/pdf.py::render_chunk  (lines 142-160) — chunk renderer  [F003]
  ...

Top hypothesis:
  → "<hypothesis 1 statement>"
    Confidence: medium
    Supporting: F002, F005
    Reasoning: <one sentence>

Confidence map:
  ✓ <claim> [high]   ← directly cited
  ✓ <claim> [high]
  ◐ <claim> [medium] ← inferred
  ◐ <claim> [medium]
  ◌ <claim> [low]    ← weakly supported

Unknowns the codebase couldn't answer (<count>):
  U1: <question>
  U2: <question>

Budget: <consumed>/<budget> (<truncated|complete>)

Validate? [y / refine-research / refine-synthesis / abort]
```

- `y`: continue.
- `refine-research`: jump back to Phase 1 with prior plan as seed; user can
  add queries.
- `refine-synthesis`: re-run synthesis prompt with user's free-form notes
  appended as `<user_correction>...</user_correction>`.
- `abort`: mark failed.

Update `state.json`: `phase: "review_gate"` (and `qa_pending` after).

### 7. Phase 5 — Targeted Q&A (Conditional)

Only run if `synthesis.unknowns.length > 0` AND `--no-gate` is not set.

For each unknown, ask **one** question:

```
❓ U<N>: <question text>

Context: this would resolve claim(s) <Cx, Cy>.

Plausible answers (pick one or write your own):
  a) <answer-1>
  b) <answer-2>
  c) <answer-3>
  d) (other — type your answer)
```

Wait for user response. Persist answers into `synthesis.json` under
`unknowns[i].user_answer`. Restate sanitized decisions in the proposal’s
"Resolved Questions" section in Phase 6.

Update `state.json`:
- `phases.qa.questions_total`, `questions_answered`
- `phase: "qa_complete"`

If `--no-gate` is set OR there are zero unknowns, set `phases.qa.status: "skipped"` with reason.

### 8. Phase 6 — Render the Enriched Proposal

#### 8a. Generate slug

Build a kebab-case slug from the source summary. For Jira sources, prepend
the key: `<jira-key>-<slug>`. Examples:
- `proj-123-pdf-generation-bug`
- `redis-token-cache-invalidation`

#### 8b. Render via template

Read `sdd/templates/proposal.md` and fill it from:
- `state.json` → frontmatter (id, title, type, mode, status, source, base_branch, confidence)
- `source.md` → §0 Origin
- `synthesis.json` → §1 Synthesis Summary, §2 Codebase Findings, §3 Hypothesis/Scope, §4 Confidence Map
- `synthesis.json.unknowns` (with user answers) → §5 Open Questions
- `synthesis.json.recommended_next_command` → §6 Recommended Next Step
- `state.json` paths → §7 Research Audit

Write to `sdd/proposals/<slug>.proposal.md`.

Set frontmatter:
- `status: discussion` if any unknowns remain unresolved
- `status: review` if all unknowns resolved but user hasn't accepted
- `status: accepted` only if the user explicitly says "accept" at the final summary
- `projects` / `tags` (FEAT-576): `projects` from §2.1 Localization paths
  (same mapping as `/sdd-brainstorm` §10; vocabulary: the project areas in `sdd/CONVENTIONS.md` (§ Project areas), or the `projects` list in `sdd/config.json` when set; unknown values warn); `tags`: 2–6 kebab-case keywords.

Update `state.json`:
- `phases.output.proposal_path: "sdd/proposals/<slug>.proposal.md"`
- `phase: "proposal_drafted"`

### 9. Phase 7 — Commit & Recommend Next

#### 9a. Commit the proposal

```bash
git diff --cached --quiet || exit 1
git add -- "sdd/proposals/<slug>.proposal.md" || exit 1
# Include only an applicable Jira intent returned for this publication, if any.
# Verify staging
git diff --cached --name-only || exit 1
# Stop if any other path appears. Preserve unrelated staging.
git commit -m "sdd: research-grounded proposal for <FEAT-ID> — <one-line>" || exit 1
```

Update `state.json`:
- `phases.output.commit_sha`: from `git rev-parse HEAD`
- `phase: "committed"`

#### 9b. Print the next-step recommendation

Use `synthesis.recommended_next_command` to render the suggestion:

```
✅ Proposal saved and committed: sdd/proposals/<slug>.proposal.md

   FEAT-ID:    FEAT-XXX
   Mode:       investigation | enrichment
   Confidence: medium
   Audit:      $RESEARCH/FEAT-XXX/

Recommended next step:
  → /sdd-spec FEAT-XXX
    Rationale: <synthesis.recommended_next_command.rationale>

Alternatives:
  → /sdd-brainstorm FEAT-XXX  (if you want to explore alternative architectures)
  → /sdd-task FEAT-XXX        (if the fix is trivial — single file)
  → manual review             (research was truncated; review state.json)
```

### Step R — Resume an Interrupted Run

If `--resume <FEAT-ID>` is set:

1. Recompute the roots above and validate the requested feature ID and path.
   Set `STATE_DIR="$RESEARCH/${FEAT_ID}"` and read `$STATE_DIR/state.json`.
   Stop if the checkpoint is absent or mismatched. Scratch is never needed.
2. Inspect `phase` and `resume_hint.next_phase`.
3. Re-enter the corresponding step:
   - `source_resolved` → Step 3 (plan generation)
   - `plan_approved` → Step 4 (research execution)
   - `research_complete` → Step 5 (synthesis)
   - `synthesis_complete` → Step 6 (review gate)
   - `qa_complete` → Step 8 (render)
   - `proposal_drafted` → Step 9 (commit)
4. If a phase is in `running` status (orphaned from a crash), restart **that
   phase** from scratch (don't try to recover partial state for it).
   Exception: Phase 2 (research) that ran in parallel resumes per lane — follow §4.0 **Resume**,
   never restart-from-scratch (that would discard completed lanes' findings).

Print:
```
↻ Resuming FEAT-XXX from phase: <phase>
  Last activity: <updated_at>
  Next action: <resume_hint.next_action>
```

## Output

```
✅ Proposal saved and committed: sdd/proposals/<slug>.proposal.md

   FEAT-ID:           FEAT-XXX
   Mode:              investigation
   Overall confidence: medium
   Findings:           11 files read, 9 grep, 3 git
   Synthesis:          4 high-confidence claims, 3 medium, 1 low
   Unknowns resolved:  2 / 2
   Projects: <list>   Tags: <list>

Next steps:
  → /sdd-spec FEAT-XXX     (recommended — high-confidence localization)
  → /sdd-brainstorm FEAT-XXX  (alternative — explore architectural options)
```

## How `/sdd-spec` and `/sdd-brainstorm` Consume This Document

The enriched proposal is designed as a drop-in replacement for either a
brainstorm or a free-form proposal in the existing pipeline. Mappings:

| Proposal section              | → `/sdd-spec` consumes as              |
|-------------------------------|----------------------------------------|
| §0 Origin                     | Spec Metadata (Jira key, source)       |
| §1 Synthesis Summary          | Spec §1 Motivation                     |
| §2.1 Localization             | Spec §6 Codebase Contract (verified)   |
| §2.2 Constraints              | Spec §5 Acceptance Criteria + §7 Patterns |
| §2.3 Recent History           | Spec §6 Codebase Contract (Recent Activity) |
| §3 Hypothesis / Scope         | Spec §2 Architectural Design           |
| §3 What's Untouched — `Deferred:` lines | Spec §1 Non-Goals (`Deferred:` lines, verbatim) |
| §4 Confidence Map             | Spec §8 Open Questions (low-confidence items) |
| §5 Open Questions (resolved)  | Spec §8 Open Questions (`[x]`)         |
| §5 Open Questions (unresolved)| Spec §8 Open Questions (`[ ]`)         |

`/sdd-spec` can verify the proposal from its inline evidence and the codebase.
The optional `research_state` field identifies a local audit directory.

## Differences from `/sdd-brainstorm` and `/sdd-fromjira`

| Aspect                  | `/sdd-brainstorm`        | `/sdd-fromjira`            | `/sdd-proposal` (this)         |
|-------------------------|--------------------------|----------------------------|--------------------------------|
| Order                   | Q&A → research           | Jira fetch → Q&A → research| Research → synthesis → Q&A     |
| When to use             | Greenfield features      | Jira-seeded brainstorm     | Sparse tickets / bugs          |
| Output                  | Brainstorm w/ 3+ options | Brainstorm w/ Jira context | Single-hypothesis proposal     |
| Hallucination defense   | Code Context section     | Code Context section       | Lint + finding ID grounding    |
| Confidence reporting    | Implicit                 | Implicit                   | Explicit confidence map        |
| Resumability            | None                     | None                       | Full state.json checkpoints    |
| Budget control          | None                     | None                       | Hard limits per profile        |
| Routes to               | `/sdd-spec`              | `/sdd-spec`                | `/sdd-spec` OR `/sdd-brainstorm` (decided by confidence) |

**When to pick which**:
- **`/sdd-proposal`** — the source is a thin Jira ticket, a bug report, or any
  request where the codebase has more context than the requester provided.
  This is the new default entry point for tickets.
- **`/sdd-brainstorm`** — truly greenfield features with no existing code to
  investigate (e.g., "add a billing module from scratch").
- **`/sdd-fromjira`** — kept for backward compatibility; superseded by
  `/sdd-proposal NAV-XXXX` for most uses.

## Reference

- Proposal template:        `sdd/templates/proposal.md`
- State schema:             `sdd/templates/state.schema.json`
- Synthesis prompt:         `sdd/templates/synthesis.prompt.md`
- Research-plan prompt:     `sdd/templates/research_plan.prompt.md`
- Finding digest template:  `sdd/templates/finding.md`
- SDD methodology:          `sdd/WORKFLOW.md`
- Worktree policy:          `sdd/WORKFLOW.md` (section "Git Configuration")
