---
name: sdd-spec
description: Convert a brainstorm, proposal, or direct feature request into a formal SDD specification with verified codebase contracts and flow metadata.
---

# SDD Spec

## Full procedure and host adaptations

Before executing, read the [full sdd-spec procedure](../../../.claude/commands/sdd-spec.md)
and your host's adaptation contract: the [Codex adaptation contract](../../../docs/sdd/CODEX.md#codex-adaptation-contract)
on Codex, or the [Antigravity adaptation contract](../../../docs/sdd/AGY.md#antigravity-adaptation-contract) on Google Antigravity (`agy`).
Follow the full procedure for details omitted from this summary. The adaptation
contract and the Codex-specific instructions below override Claude runtime syntax
and legacy shell examples; retain all workflow gates and evidence requirements.

Use this skill when the user asks to run `sdd-spec`, create a formal SDD
specification, or convert a brainstorm/proposal into a spec.

Codex invocation: `$sdd-spec [<feature-slug>] [--type feature] [--base-branch <branch>] [--interview | --no-interview] [--resume [<staging-dir>]] [--research full|light|none] [--no-gate] [--budget tight|default|loose] [-- <notes>]`.

## Purpose

Create `sdd/specs/<feature-slug>.spec.md`, the single source of truth for a
feature. Hotfixes are not specs: use `$sdd-brief <source>` (FEAT-698).

## Guardrails

- Do not implement code.
- Use `sdd/templates/spec.md`.
- Preserve YAML frontmatter.
- If prior exploration exists, consume it before asking the user questions.
- Never re-ask brainstorm questions marked `[x]`; carry answers forward
  verbatim and route them into the correct spec sections.
- Build a verified Codebase Contract with file paths and line numbers.
- Identify delegation-eligible modules (see the workflow note below).
- Commit only the spec and this run's promoted design-research/intake artifacts.
- Least new code: every §3 module passes the Necessity Ladder (R1–R7) and has one row in the
  spec's `#### Necessity Ladder` table; a module is new code only when a recorded search shows
  nothing existing covers it. Never cut validation at trust boundaries, error handling that
  prevents data loss, security, accessibility or anything explicitly requested.

## Workflow

#### Identify delegation-eligible modules

While writing §3 Module Breakdown, fill the "Delegation-eligible modules"
sub-table: for each module state whether its design is complete enough that
implementing it is mechanical, and record the decided patterns and exact
contracts (signatures, error codes, file layout). Architecture decisions
stay with the thinking model — eligibility never delegates a design choice.

1. Parse:
   - feature slug
   - free-form notes after `--`
   - optional `--type`
   - optional `--base-branch`
   - intake flags (FEAT-577): with no brainstorm/proposal and no notes (or
     with `--interview`), run intake mode by following
     `sdd/templates/intake.procedure.md`; never in a non-interactive run.
2. Locate prior exploration:
   - `sdd/proposals/<feature-slug>.brainstorm.md`
   - `sdd/proposals/<feature-slug>.proposal.md`
3. If a brainstorm exists, treat it as authoritative:
   - Problem Statement -> Motivation
   - Constraints -> Goals and Acceptance Criteria
   - Recommendation -> Architectural Overview
   - Feature Description -> Overview, Integration Points, Risks
   - Capabilities -> Module Breakdown
   - Impact table -> Integration Points
   - Code Context -> Codebase Contract, after re-verification
   - Libraries -> External Dependencies
   - Parallelism Assessment -> Worktree Strategy
   - Open Questions -> preserve `[x]` and `[ ]`
4. Resolve flow metadata with `parrot.sdd.scripts.sdd_meta.resolve_flow()`:
   - explicit flags win
   - exploration frontmatter is next
   - default is `type: feature` with the `base_branch` from `sdd/config.json`
5. Validate:
   - `--type hotfix` or `type: hotfix` exploration frontmatter: abort with
     `⚠️  /sdd-spec no longer scaffolds hotfixes — use /sdd-brief <source> (FEAT-698).`
   - feature must not use `main`
6. Sync base branch:
   - refuse if `git rev-parse --git-dir` differs from `--git-common-dir` (a linked worktree)
   - refuse dirty worktree
   - `git checkout <base_branch>`
   - `git pull --ff-only origin <base_branch>`
7. Ask clarifying questions only for real blockers:
   - missing target version/status/author preferences
   - unresolved questions that block design
   - contradictions discovered during codebase research
7b. Consult experts (optional, advisory — FEAT-890):
   - Run `parrot sdd experts consult --doc <source-doc> [--feature <FEAT-ID>]`, where `<source-doc>` is the brainstorm or proposal the spec derives from (the spec itself does not exist yet).
   - This is optional and non-blocking — it gathers advisory contributions from domain experts
     before drafting the spec. The command writes findings to `sdd/state/.contributions/<doc-slug>/`.
   - List findings: read each `<expert>.json` in the contributions directory.
   - Record each decision with `parrot sdd experts triage <contribution> <finding-id> confirm|reject|escalate --reason "..."`;
     a confirmed finding can later become an unreviewed decision with `parrot sdd experts promote <contribution> <finding-id>`.
   - Triage each finding as CONFIRM, REJECT, or ESCALATE:
     - CONFIRM: fold the finding into the spec with a reference to the contribution file.
     - REJECT: note the rejection reason in a brief comment; do not include in spec.
     - ESCALATE: move the finding to Open Questions — it requires human clarification.
   - Promote contributions (if FEAT-ID is known): after triage, promote
     `sdd/state/.contributions/<doc-slug>/` to `sdd/state/<FEAT-ID>/contributions/`
     like design research.
8. Research codebase:
   - run `wikitoolkit query "<focused question>"` before source scans
   - inspect at least one wiki result when available
   - use `rg`
   - read every file before citing imports, methods, classes, signatures, or
     paths
   - record plausible things that do not exist
   - Build the Necessity Ladder (full procedure §4c): walk each candidate module R1–R7 and stop
     at the first rung that fully covers it.
8b. Optional independent design research, before drafting the spec:
   - when prior exploration is accepted or intake reached `rounds_complete`,
     follow the full procedure's collaborative research step using
     `sdd/templates/design_research.prompt.md` and its schema
   - supply only accepted input and verified code anchors, never your draft or
     preferred conclusion; use a separate read-only reviewer, not this session
   - bound execution, validate affected paths for repository containment and
     existence, and disposition every suggestion as CONFIRM/REJECT/ESCALATE
   - persist the brief, raw output and triage in run-scoped staging; fill §9
     Design Research Cross-Check, or record the concrete skip reason
   - this optional step never blocks spec creation when the capability fails
9. Resolve identity before reserving:
   - For `type: feature`, first check whether this slug already owns an ID in
     `sdd/specs/<feature-slug>.spec.md` and its per-spec index. Preserve that
     existing FEAT-ID on regeneration; never reserve a replacement. If the
     spec and index disagree, stop and report the mismatch.
   - If frontmatter has `reuse_feature_id`, use it only for an intentional
     multi-spec split, document the reuse, and skip reservation.
   - Only for a new feature without an existing or explicitly reused ID, call:
     `parrot sdd ids reserve --kind feature --count 1 --base-branch <base_branch> --label <feature-slug>`.
   - Use the returned `FEAT-NNN` verbatim.
   - Do not fall back to hand-computed IDs.
9b. Retrieve governing decisions (FEAT-784), before drafting §2:
   - write the draft spec with frontmatter (`projects`, `tags`) and §1 first
   - run `wikitoolkit spec governing <spec>` and design within the listed decisions
   - changing one requires an explicit `supersedes:` / `contradicts:` entry in `## Decisions`
   - skip when it prints `decision audit not configured in this repository`
10. Write the spec:
   - frontmatter `type` and `base_branch`
   - frontmatter `projects` and `tags`, carried from the exploration doc (FEAT-576)
   - Documentation chapter (FEAT-801): for `type: feature` write the `docs:` frontmatter (`policy: required`,
     `pages: [wiki/...]`, optional `api_modules`) and `## 10. Documentation`; for hotfix/`/sdd-brief` use
     `policy: none`. Informational — never blocks closeout.
   - Feature ID
   - date
   - architecture and module breakdown
   - Interface Skeletons for every module: public signatures and docstrings,
     with `verified: path:NN` anchors for existing code, and no implementation
     bodies. `$sdd-task` derives its Implementation Blueprints from these.
   - an Edit Sites table in §6 for every file the modules modify: the verbatim
     attachment anchor, `path:NN`, and its occurrence count verified with
     `grep -c`. Record the base commit used for verification. When an anchor
     is non-unique, include two or three lines of surrounding context; list
     only actual module files. For created files, record the path only.
   - tests and acceptance criteria
   - §5 criteria numbered `AC1`, `AC2`, ... with stable IDs (gate: step 10c)
   - mandatory Codebase Contract
   - Worktree Strategy
   - `### Validation Contract` in §4 (FEAT-699): explicit pytest operands or `none — fallback` (repos with `test_command` set in `sdd/config.json`: write `none — fallback`)
     — or the FEAT-709 `runners:` form (pytest/vitest/cargo/parrot-e2e blocks; kinds, tiers and settings from
     `.parrot/test_runners.toml`; `parrot-e2e` never at task tier). The flat form is lifted on read to one pytest runner.
   - optional `e2e` frontmatter and `### E2E Scenarios` subsection (FEAT-581)
     only when the feature exercises the deterministic E2E gate: `policy`
     must be exactly `required`, `optional` or `none` (never coerced when
     invalid — the loader fails plan loading closed instead); a `required`
     policy needs at least one required, codified (non-exploratory,
     node-bearing) scenario; live and exploratory scenarios are listed
     separately from deterministic ones and are never called
     "deterministic" — exploratory scenarios can never be `required`.
     Omit both entirely for a feature with no E2E surface (absence defaults
     the later-generated plan's policy to `optional`); the complete
     `sdd/tasks/e2e/<feature-slug>.md` plan is generated later, at task decomposition,
     once pytest node IDs are frozen
   - Open Questions with resolved/unresolved state preserved
   - Run the Lean Review (full procedure §5a, checks L1–L10) before the consequence gate; never
     set `**Status**: approved` while a check fails. Print the `Ladder:` line in the output.
     Write the table's `Totals` line, then start with `parrot sdd spec ladder <spec>` (exit 0
     pass/skipped · 1 findings · 2 invalid); re-run it after any fix that changes the table.
10b. Consequence gate (FEAT-784):
   - `parrot sdd spec consequences <spec> --render`, then the same without `--render`
   - exit 0 pass/skipped · 1 conflict · 2 invalid · 3 incomplete/stale/missing
   - refuse `**Status**: approved` on any non-zero exit; `skipped` proceeds
10c. Acceptance criteria gate (FEAT-1093), on every new feature spec before approval:
   - `parrot sdd spec criteria <spec> --json`
   - exit 0 valid · 1 §5 findings (fix §5) · 2 unreadable spec (correct the input)
   - show every finding (line, code, message) before asking for approval; refuse
     `**Status**: approved` on any non-zero exit
   - keep an ID when its statement is revised or reordered; retire a removed ID, never reuse it
   - a legacy spec (index without `acceptance_contract`) stays advisory: report findings, do not
     renumber or block unless the user asks to migrate it
   - the ladder, consequence and publication checks stay as they are
11. Commit:
   - on first publication, before staging, run `parrot sdd jira prepare "$spec" --work-kind "$work_kind"` and capture its optional stdout path as `$intent` (a configuration error reports the setting and keeps source publication); stage exactly `"$intent"` with the spec when a path is returned
   - preserve unrelated staging; stop before committing if it is outside this run's scope
   - stage `sdd/specs/<feature-slug>.spec.md`, only this run's promoted artifacts and the returned Jira intent path, if any
   - promote design research into `sdd/state/<FEAT-ID>/design_research/`
   - for intake, set `feat_id`, `phase: committed` and `updated_at` in
     `intake.json`, then promote into `sdd/state/<FEAT-ID>/intake/`
   - never overwrite existing promoted directories; retain staging and report
     the collision for inspection; preserve source artifacts until copying succeeds
   - verify cached names
   - commit `sdd: add spec for FEAT-NNN - <feature-slug>`
   - publish the base branch: `git pull --no-rebase --no-edit origin <base_branch> && git push origin <base_branch>`
     — worktrees are created from `origin/<base_branch>`, so an unpushed spec is invisible to the
     next implementation run; on failure never force, stop and print that exact command
   - after a successful push run `parrot sdd jira dispatch --ref "$published_branch"` in the same checkout, then `git pull --ff-only origin "$published_branch"`; report pending/conflict status with the retry command and continue the handoff. A failed push stops before dispatch

## Output

```text
Spec created and committed: sdd/specs/<feature-slug>.spec.md
Feature ID: FEAT-NNN
Isolation: per-spec|mixed
Next: review, mark approved, run $sdd-task sdd/specs/<feature-slug>.spec.md
```

## References

- `sdd/templates/spec.md`
- `sdd/WORKFLOW.md`
- `parrot.sdd.scripts.sdd_meta`
- `parrot.sdd.scripts.reserve_ids`
