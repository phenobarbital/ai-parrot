---
name: sdd-proposal
description: Convert a thin Jira issue, inline request, or notes file into a research-grounded SDD proposal with persisted findings and confidence-graded synthesis.
---

# SDD Proposal

## Full procedure and host adaptations

Before executing, read the [full sdd-proposal procedure](../../../.claude/commands/sdd-proposal.md)
and your host's adaptation contract: the [Codex adaptation contract](../../../docs/sdd/CODEX.md#codex-adaptation-contract)
on Codex, or the [Antigravity adaptation contract](../../../docs/sdd/AGY.md#antigravity-adaptation-contract) on Google Antigravity (`agy`).
Follow the full procedure for details omitted from this summary. The adaptation
contract and the Codex-specific instructions below override Claude runtime syntax
and legacy shell examples; retain all workflow gates and evidence requirements.

Use this skill when the user asks to run `sdd-proposal`, turn a ticket into a
proposal, research a bug report before spec writing, or resume proposal
research.

Codex invocation: `$sdd-proposal <source> [--mode=investigation|enrichment] [--budget=tight|default|loose] [--no-gate] [--no-parallel]`.

## Purpose

Produce a proposal document grounded in repository evidence before broad human
Q&A.

Pipeline:

```text
source -> research plan -> budgeted research -> synthesis -> review gate -> targeted Q&A -> proposal
```

## Guardrails

- Wiki first, then `rg`, then source reads, then questions.
- Do not invent paths, symbols, classes, packages, or imports.
- Every code claim must cite a persisted finding ID.
- Keep confidence honest; do not inflate certainty when research is thin.
- Persist state under `$RESEARCH/<FEAT-ID>/`.
- Do not write implementation code.
- Commit only the proposal and any applicable Jira intent.
- Fill frontmatter `projects` (parts of the codebase, vocabulary: the project areas in `sdd/CONVENTIONS.md` (§ Project areas), or the `projects` list in `sdd/config.json` when set; unknown values warn) and `tags` (2–6 kebab-case keywords) — FEAT-576.

## Inputs

Accept:

- Jira key: `^[A-Z]+-\d+$`
- inline text
- file path
- `--resume FEAT-NNN`
- `--mode=investigation|enrichment`
- `--budget=tight|default|loose`
- `--no-gate`

Budget profiles:

| Profile | Files | Greps | Git | Depth | Seconds |
|---|---:|---:|---:|---:|---:|
| tight | 15 | 10 | 5 | 1 | 120 |
| default | 40 | 25 | 10 | 2 | 300 |
| loose | 100 | 60 | 20 | 3 | 900 |

`default`/`loose` may split Phase 2 into codebase/git/wiki lanes on hosts with
forks (Claude Code). Codex has no forks: research always runs sequentially and
`--no-parallel` is accepted as a no-op.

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

## Workflow

1. Resolve or resume:
   - For `--resume`, read `$RESEARCH/<FEAT-ID>/state.json` and continue from
     its phase. Stop on a missing or mismatched checkpoint. Resume needs no scratch.
   - Otherwise allocate the next `FEAT-NNN` from existing specs, proposals, and
     state directories for proposal state identity only. Formal feature IDs for
     specs are still reserved later by `$sdd-spec`.
2. For a new run validate `FEAT_ID` against `^FEAT-[0-9]+$` and exclusively create
   `STATE_DIR="$RESEARCH/${FEAT_ID}"`. On collision stop and allocate again.
   Keep the research plan, lane outputs and audit records here alongside:
   - `$RESEARCH/<FEAT-ID>/state.json`
   - `$RESEARCH/<FEAT-ID>/source.md`
   - `$RESEARCH/<FEAT-ID>/findings/`
3. Resolve source:
   - Jira: prefer available Jira MCP tools; fallback to `JIRA_INSTANCE`,
     `JIRA_USERNAME`, and `JIRA_API_TOKEN` only when configured.
   - Inline: preserve the exact input.
   - File: read and preserve the source file body and frontmatter.
4. Build a research plan:
   - Probe `wikitoolkit status`.
   - Use `sdd/templates/research_plan.prompt.md` (its "Output format"
     section defines the plan JSON; there is no separate schema file).
   - Include wiki, grep, read, git log, and tree queries as appropriate.
   - Present the plan unless `--no-gate` was supplied.
5. Execute research:
   - Sequential here (no forks). Findings are `FNNN`; no lane merge step.
   - Wiki queries are free against the budget.
   - Use `rg` for grep-style searches.
   - Read files before citing symbols.
   - Persist compact findings as
     `$RESEARCH/<FEAT-ID>/findings/FNNN-<slug>.md` using
     `sdd/templates/finding.md`; `<slug>` is lowercase `[a-z0-9-]` only
     (`:`, `*`, `|`, quotes break Windows checkouts and fail
     the repository's portable-path CI check).
5b. Consult experts (optional, advisory — FEAT-890):
   - Run `parrot sdd experts consult --doc <source-doc> [--feature <FEAT-ID>]`, where `<source-doc>` is the existing document the proposal is built from; skip this step when the request has no document yet.
   - Triage only paths printed by this invocation of `parrot sdd experts consult`.
     Ignore diagnostics and counts. On failure or empty output, skip triage and promotion.
     Verify the returned JSON files belong to one run under `$RESEARCH`. Keep that exact
     run ID for handoff. Never select by time or scan siblings.

   - Record each decision with `parrot sdd experts triage <contribution> <finding-id> confirm|reject|escalate --reason "..."`;
     a confirmed finding can later become an unreviewed decision with `parrot sdd experts promote <contribution> <finding-id>`.
   - Triage each finding as CONFIRM, REJECT, or ESCALATE:
     - CONFIRM: fold the finding into the synthesis with sanitized evidence inline.
     - REJECT: note the rejection reason in a brief comment; do not include in synthesis.
     - ESCALATE: move the finding to Open Questions — it requires human clarification.

   - Once the feature ID is known, move only the returned run from
     `$RESEARCH/.contributions/<doc-slug>/<run-id>/` to `$RESEARCH/<FEAT-ID>/contributions/<run-id>/`.
     Skip promotion for empty, failed or already feature-scoped runs. Never move a parent or sibling.
     For every promotion use a same-filesystem no-replace move after validating both paths and
     creating the destination parent. With GNU `mv -nT --no-copy -- "$src" "$dst"`, check both
     the exit status and whether the source remains (a skipped move can return success).
     On collision, failure or missing no-replace support, warn and preserve both sides.
     Never fall back to copying, merging or deleting files.
6. Synthesize:
   - Use source, plan, findings, and budget status.
   - Produce `$RESEARCH/<FEAT-ID>/synthesis.json`.
   - Enrichment scope: every new item states what happens if it is not built; items without that
     justification are listed as `Deferred:` under Non-Goals.
   - Lint the synthesis:
     - every path/symbol is backed by a finding
     - every evidence ID exists
     - confidence is bounded by research quality
     - truncated research cannot recommend jumping directly to tasks
     - unknowns are limited to five
7. Review gate:
   - Show localization, top hypothesis or scope, confidence map, unknowns, and
     budget use.
   - Allow user choices: proceed, refine research, refine synthesis, abort.
8. Targeted Q&A:
   - Ask only material unknowns that the repo could not answer.
   - Persist answers into `synthesis.json`.
9. Render:
   - Read `sdd/templates/proposal.md`.
   - Write `sdd/proposals/<slug>.proposal.md`.
   - Set status to `discussion`, `review`, or `accepted` based on unresolved
     unknowns and explicit user acceptance.
10. Commit:
   - preserve unrelated staging; stop before committing if it is outside this run's scope
   - stage only `sdd/proposals/<slug>.proposal.md` and any Jira intent returned for this publication
   - verify cached names and stop on staging or commit failure before marking the proposal committed
   - commit `sdd: research-grounded proposal for <FEAT-ID> - <summary>`

## Output

Report:

```text
Proposal saved and committed: sdd/proposals/<slug>.proposal.md
FEAT-ID: FEAT-NNN
Mode: investigation|enrichment
Confidence: high|medium|low
Audit: $RESEARCH/FEAT-NNN/
Next: $sdd-spec <slug> or $sdd-brainstorm <slug>
```

## References

- `sdd/templates/proposal.md`
- `sdd/templates/state.schema.json`
- `sdd/templates/research_plan.prompt.md`
- `sdd/templates/synthesis.prompt.md`
- `sdd/templates/finding.md`
- `sdd/WORKFLOW.md`
