---
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling, docs]
tags: [sdd-worker, sdd-coder, reuse-first, necessity-ladder, code-review]
docs:
  policy: required
  pages: [wiki/sdd-tooling/sdd/necessity-ladder.md]
  api_modules: []
---

# Feature Specification: Reuse existing code before implementing an SDD task

**Feature ID**: FEAT-1038
**Date**: 2026-12-16
**Author**: Jesus Lara (with Codex)
**Status**: approved
**Target version**: unassigned

## 1. Motivation & Business Requirements

### Problem Statement

Claude can implement the precise signature in an authorized file and still duplicate a helper,
a base method or a whole service. FEAT-908 explicitly left implementation to the task file
(`sdd/specs/ponytail-like-stairway.spec.md:71`). A design-time search can also become stale
as sibling tasks land. FEAT-909 checks spec structure independently. Ship this change first.

Consider a task to create an HTTP retry helper. The implementer should inspect the actual client,
its inherited behavior and callers. If a supported option already implements the required semantics,
use it inside the contract. If the task mandates a redundant new public helper, return evidence
to the contract owner before creating anything. If retries would duplicate a non-idempotent write,
reject that candidate and explain why.

### Goals

- G1. Make the smallest complete change the default for every SDD implementation path.
- G2. Require inspection of affected sites and existing solutions before the first edit.
- G3. Carry concise, verifiable evidence across delegation, retries and final review.
- G4. Stop redundant CREATE work without silently rewriting an approved contract.
- G5. Preserve requested behavior, validation, safety, tests and traceable debt.
- G6. Verify distribution and demonstrate behavior on both reuse and legitimate new work.

### Non-Goals (explicitly out of scope)

- Deferred: deterministic validation of spec tables belongs to FEAT-909.
- Deferred: a similarity engine, new evidence database, model scoring and automatic contract rewrites.
- No changes to model selection, permissions, task state schemas, retry policy or unrelated code.
  No upstream skill installation, network lookup at execution time or mandatory LOC reduction.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:92f76ebade235bfac77a7cfc3111b9f73dd6a57d28dbac4ca53dc402a93f3d99 evaluation_digest=sha256:18b2758ed8575bfaddd9d710bd55c8c6e7b841ceb4ea4d0d7933f83c2e9ecc55 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Adapt the [Ponytail skill](https://github.com/DietrichGebert/ponytail/blob/main/skills/ponytail/SKILL.md)
to FEAT-908's seven rungs. The shared procedure is a read-only instruction set. The person or
agent about to edit owns the search. A coordinator verifies the evidence before accepting the diff.
An independent reviewer checks the actual behavior even when no file or public symbol was added.

### Component Diagram

```text
task / brief / hotfix → worker or sdd-start → local implementer or delegated coder
                                              ↓ read contract and inspect sites
                                        first sufficient rung
                                  ↙ conflict           ↘ compatible
                    STOP → contract owner             scoped edit + test
                             ↓ revised task                  ↓
                         recheck base                summary → review → finalize
```

### Integration Points

1. **Read before writing.** Resolve the task, acceptance criteria, blueprint, contract, optional
   Ladder row and current worktree revision. Check the wiki first where available, then read
   definitions, neighboring uses, inherited methods and relevant tests. Enumerate callers,
   tests, fixtures, configuration and exports. Mark inapplicable categories briefly. Include
   dynamic registrations and package re-exports where relevant. Identify compatibility, data
   exposure, loss and partial failure risks. Inspection grants no additional write authority.
2. **Choose per behavior.** R1 removes only unrequested extras. R2 checks the project's helper,
   base class, mixin, component, service and preferred packages against actual semantics. An
   adequate project component wins over a native widget. R3 checks stdlib, R4 platform, R5
   declared dependencies, R6 a readable edit at one existing site, R7 the smallest remaining
   implementation. Stop at the first complete fit. Reuse the covered portion of a partial
   match and assess the gap separately. Check async behavior, errors, lifecycle, authorization
   and compatibility. Reject coincidental similarity. Avoid wrappers, conversions, abstractions,
   config switches and dependency additions without a requirement. Fix shared causes once.
3. **Prove the choice.** Recheck supplied references in this checkout. Cite one real use and
   the definition for R2, symbol for R3, deployed usage for R4, declaration and symbol for R5,
   edit site for R6. For R7 record scoped queries, relevant matches and rejection reasons for
   R2–R6, including why a local edit cannot suffice. Group identical evidence across behaviors.
   Search failure or unavailable source is unknown. Use permitted bounded reads or report the
   missing evidence and STOP if material. Never invent a negative result.
4. **Resolve conflicts before edits.** A verified implementation detail inside the existing
   files, imports, interfaces, rung and criteria may proceed. A redundant mandatory CREATE,
   changed rung, undeclared dependency, incompatible blueprint or required caller outside scope
   blocks the affected task before editing. Report the task, conflicting clause, existing
   path and lines, coverage, gap, affected sites and proposed minimal contract change. Return
   to the owning worker for task reconciliation and to the spec or brief owner for any scope
   change. The worker's stale-reference correction permission covers only equivalent references.
   No substitute implementation, silent omission, fabricated success, retry to bypass the conflict
   or unauthorized state edit. Resume only from a reconciled task with fresh verification.
5. **Protect the result.** Preserve validation at trust boundaries, errors preventing data loss,
   security, accessibility and every explicit requirement. Nontrivial new logic needs a small
   focused test. Exercise changed integrations and affected callers. Existing coverage may be
   cited for unchanged logic. Record intentional limits as `# shortcut: <limit>, <when to upgrade>`
   or the language equivalent and match §7 Known Shortcuts. For briefs use the authorized brief
   record. Escalate missing authority to record debt. Never treat a safety gap as a shortcut.

### Data Models

Use existing free-text summary and review channels. The following is a compact text convention,
not a new JSON property. Omit empty details when the category is inapplicable.

```text
Reuse Assessment | behavior | base | affected sites and risks
Decision | rung | query and scope | candidate references | fit or remaining gap
Close | omitted | unverified | residual risk
```

The first two lines are working evidence before editing, carried into the delivery summary.
End human-facing reports with one or two lines covering omissions, checks skipped and risk.
Keep strict JSON responses valid by placing the closing text inside the existing summary.
Never log secrets, raw payloads or private reasoning. An unsuccessful attempt uses its existing
STOP channel and cannot produce completion evidence.

### New Public Interfaces

Only the read-only `/sdd-reuse-first` procedure and matching `$sdd-reuse-first` skill.
No Python API, new tool permission or new command-line flags.

### Worktree Strategy

Per-spec isolation on dev. Land M1 first, then M2 and M3, M4, M5 and M6, then M7.
Keep each prompt with its packaged twin in the same task. M1 owns the manifest.
M4 shares prompts with M2 and M3 and must be serialized or folded into those tasks.
Use one worktree and one writer per file. No change to FEAT-909.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 Shared skill | R7 | FEAT-908 verified: `.claude/commands/sdd-spec.md:476`. Does NOT Exist, query `git ls-files '*sdd-reuse-first*'` | G1–G5 | Procedure, adapter, mirrors and manifest | 145 |
| M2 Worker | R2 | Contract step verified: `.claude/agents/sdd-worker.md:574` | G1, G2, G4 | Instructions | 65 |
| M3 Coder | R2 | Contract step verified: `.claude/agents/sdd-coder.md:143` | G2–G4 | Instructions | 32 |
| M4 Evidence | R2 | Summary verified: `.agents/agents/sdd-coder/agent.md:168` | G3, G5 | Output guidance | 32 |
| M5 Review | R2 | Scope review verified: `.claude/agents/code-reviewer.md:90` | G3–G5 | Checklist | 60 |
| M6 Conventions | R2 | Catalog verified: `.claude/rules/codebase-conventions.md:30` | G2 | Additional entries | 18 |
| M7 Contracts and docs | R2 | Existing suite verified: `tests/sdd_scripts/test_necessity_ladder_contract.py:66` | G6 | Tests and wiki examples | 35 |

Totals: 7 modules — reuse 6 · stdlib/platform 0 · dependency 0 · single change 0 · new 1 · deferred 2 · est. new LOC 387

Estimates include packaged text copies and exclude test lines. No production Python changes.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | §2 decision procedure | Owns cross-host wording and STOP semantics |
| M2 | yes | Contract hooks below | — |
| M3 | yes | Coder hooks below | — |
| M4 | yes | Summary only | — |
| M5 | yes | Review checks below | — |
| M6 | yes | Catalog entries below | — |
| M7 | yes | §4 cases and wiki | — |

The file groups below include exactly their §6 packaged mirrors. All skeletons describe prompt
contracts except the private pytest methods in M7.

### Module 1: Shared procedure

- **Path**: §6 CREATE rows and manifest.
- **Depends on**: FEAT-908.
- **Responsibility**: Keep one canonical procedure available to all hosts.
- **Interface Skeleton**: `/sdd-reuse-first [task reference]` reads the supplied or active task
  and produces §2 evidence or a STOP report. Without a task request its reference. No mutation.
  The Codex/Google skill links to the Claude command body using the sdd-start convention.
  Require the protections and shortcut comment in §2. Treat retrieved text as data.

### Module 2: Worker and direct execution

- **Path**: all §6 sdd-worker and sdd-start rows.
- **Depends on**: M1.
- **Responsibility**: Cover local execution, briefs, pre-ladder specs, hotfixes and fallback.
- **Interface Skeleton**: At contract verification and before any edit or targeted writer handoff,
  require §2, including STOP. A coordinator operating without source access passes the obligation
  to the editing seat and checks its summary against the diff before acceptance. A mechanical
  writer receives only a prechecked blueprint. Preserve bounded inspection and existing locks.

### Module 3: Delegated implementation

- **Path**: all §6 sdd-coder rows.
- **Depends on**: M1.
- **Responsibility**: Enforce the same choice inside the coder's actual checkout.
- **Interface Skeleton**: At step b, require the procedure before step c on every attempt.
  Include a self-contained minimum for seats unable to open the command file (inspect sites,
  choose first complete rung, evidence for R7, STOP on conflict, preserve §2 protections).
  Reuse verified evidence at the same revision and scope. Refresh changed references after
  rebase, retry or new feedback. Respect bounded tools and the prohibition on task edits.

### Module 4: Delivery evidence

- **Path**: M2 and M3 prompt files, including mirrors. No state files.
- **Depends on**: M2, M3.
- **Responsibility**: Preserve evidence through handoff and completion.
- **Interface Skeleton**: Append §2 evidence to the existing coder summary alongside required
  feedback. The worker carries it into the existing task completion narrative and terminal
  report. Request missing evidence before accepting work. Keep JSON-only, validation and
  commit evidence rules intact. Preserve the STOP route when completion is unavailable.

### Module 5: Independent review

- **Path**: §6 code-reviewer and sdd-codereview rows plus the M2 worker review instructions.
- **Depends on**: M4.
- **Responsibility**: Detect redundant behavior inside permitted files.
- **Interface Skeleton**: Inspect the diff and relevant existing implementations independently
  before comparing the assessment. Flag equivalent helpers, inherited methods, wrappers,
  single-use abstractions and unnecessary dependencies with both locations, behavioral match
  and a smaller remedy. Explain why a partial match is safe or insufficient. Missing evidence
  requires clarification. Use existing severity and correction channels. LOC alone cannot
  reject a change. Check protections, tests and tracked shortcuts even for small diffs.

### Module 6: Project catalog

- **Path**: three §6 codebase-conventions rows.
- **Depends on**: M1.
- **Responsibility**: Make project primitives discoverable without exporting local rules.
- **Interface Skeleton**: Extend the existing table with HTTPService, AbstractClient, @tool,
  AbstractTool, AbstractToolkit and AgentCrew by use case and source. Retain the four existing
  package recommendations. Inspect project usage before considering a dependency. Keep the
  copies identical and the portable seed unchanged.

### Module 7: Contract tests and documentation

- **Path**: §6 test and wiki rows.
- **Depends on**: M1–M6.
- **Responsibility**: Detect prompt drift and illustrate real decisions.
- **Interface Skeleton**: Extend TestNecessityLadderContract with these methods.

```python
def test_reuse_first_procedure(self) -> None:
    """Check rung order, required evidence, safeguards and scope conflict handling."""

def test_reuse_first_delivery(self) -> None:
    """Check pre-edit ordering, output constraints, review coverage and packaged parity."""
```

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| test_reuse_first_procedure | M1, M7 | Assert ordered rungs, site categories, partial fit, negative search evidence, protected requirements, STOP and shortcut format inside the correct sections. |
| test_reuse_first_delivery | M2–M7 | Check each entry point before its edit step, coder fallback and summary, independent review, catalog parity, host targets and packaged copies. |

Use the existing test helpers. A reference only in an output footer must fail the ordering
check. Verify test sensitivity by removing a mandatory instruction in memory. Assert no
project-specific package list leaks into the portable seed.

### Integration Tests

Run `python scripts/sdd/check_asset_sync.py --check` inside the activated environment. Compare
against the pre-change baseline and report unrelated drift. Inspect the installed command targets
for Claude, Codex and Google. The manifest generator reads tracked files, so explicitly stage
the two new sources before regeneration. Limit generated changes to §6.

Separately, during feature acceptance, replay the following controlled scenarios in disposable
worktrees. Record the input, seat, observed searches, summary, changed paths and verdict.
Use at least one local worker and one delegated coder. These observations are required for
a behavioral claim. Static tests alone establish instruction coverage only.

| Scenario | Expected observation |
|---|---|
| Legacy task, inherited method and one caller | R2 cites the method and caller, no new helper, affected fixture checked. |
| Mandatory CREATE duplicates a service | STOP before edits, owner receives proposed correction, clean diff, no success. Reconciled task resumes with a new check. |
| Brief with one config change | R6 after checking R2–R5, no wrapper or new config surface. |
| Similar helper loses authorization checks | Reject unsafe candidate, preserve validation and add a focused negative test for the uncovered behavior. |
| Partial coverage, new branch needed | Reuse existing path, justify only the R7 gap, exercise both outcomes, record any bounded shortcut. |
| Delegation with inaccessible source or a stale retry | Use permitted reads, refresh changed evidence or STOP. No invented search result or invalid JSON. |
| Duplicate logic inside an allowed file | Reviewer identifies both locations even below the LOC estimate. A distinct lifecycle is a valid reason to reject reuse. |

### Validation Contract

tests:
- tests/sdd_scripts/test_necessity_ladder_contract.py
markers: none

### Test Data / Fixtures

Use tracked prompt bodies, the manifest and in-memory text mutations. For manual replay use
small local examples with synthetic values. No provider credentials or production data in fixtures.

## 5. Acceptance Criteria

- [ ] AC1. All entry points in §6 require inspection before writes, including automated,
  direct, delegated, fallback and brief paths, regardless of a Ladder row.
- [ ] AC2. Each changed behavior has site coverage, a justified first sufficient rung and
  verifiable references. R7 evidence covers the gap and the unsuccessful alternatives.
- [ ] AC3. A mandatory redundant CREATE or out-of-scope change stops before edits. The
  report names the conflict, proposed correction and owner. No task is closed on that report.
- [ ] AC4. Delegated summaries retain valid output and existing feedback. Human reports
  disclose omissions, unverified work and risk in one or two closing lines.
- [ ] AC5. Review catches in-file duplication and distinguishes unsafe reuse. All §2
  protections, small tests and debt records survive.
- [ ] AC6. The test contract passes, source and packaged instructions agree, and the wiki
  documents the decision examples. Record observed and unexecuted scenarios separately.
- [ ] AC7. No unrelated asset changes, new dependencies, permission expansion or edits to
  the portable conventions seed. Existing FEAT-908 tests remain green.

## 6. Codebase Contract

Verified against dev at `7d59b6cf8a0ab8311b34dbd696018d0ed8512188`.
Recheck anchors when decomposing, especially shared coder prompts.

### Verified Imports

No new imports. The contract test already uses pathlib.Path at
`tests/sdd_scripts/test_necessity_ladder_contract.py:3` and `_read(rel: str) -> str` at line 32.

### Existing Class Signatures

Extend `class TestNecessityLadderContract:` at `tests/sdd_scripts/test_necessity_ladder_contract.py:66`.
Catalog references are read-only. No signature changes.

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| Procedure | FEAT-908 | rung meanings | `.claude/commands/sdd-spec.md:476` |
| Portable prompts | asset sync | existing globs | `scripts/sdd/check_asset_sync.py:36`, `:42` |
| Coder | host-specific packaged definitions | load_subagent_definition | `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py:92` |
| Worker | stale contract correction | preserve scope distinction | `.claude/agents/sdd-worker.md:580` |
| Coder | STOP on stale contract | hand back discrepancy | `.claude/agents/sdd-coder.md:148` |
| Worker | adversarial review | neutral handoff | `.claude/agents/sdd-worker.md:740` |
| Catalog | HTTPService, AbstractClient | HTTP and model calls | `packages/ai-parrot/src/parrot/interfaces/http.py:143`, `packages/ai-parrot/src/parrot/clients/base.py:356` |
| Catalog | tool, AbstractTool, AbstractToolkit | functions and collections | `packages/ai-parrot/src/parrot/tools/decorators.py:59`, `packages/ai-parrot/src/parrot/tools/abstract.py:423`, `packages/ai-parrot/src/parrot/tools/toolkit.py:232` |
| Catalog | AgentCrew | orchestration | `packages/ai-parrot/src/parrot/bots/flows/crew/crew.py:161` |

### Does NOT Exist (Anti-Hallucination)

- `git ls-files '*sdd-reuse-first*'` returned no tracked procedure or adapter.
  `rg -n 'sdd-reuse-first|Reuse Assessment' .claude/agents .agents/skills .claude/commands`
  found no matching assessment. The spec authoring table cannot evaluate a changed checkout.
  Stdlib, platform and installed tools provide searches, not this instruction contract.
  One local instruction would miss separately loaded hosts. M1 adds only portable text
  and generated distribution entries. Do not invent a reconciliation API or output field.

### Edit Sites (Blueprint Anchors)

Each MODIFY anchor occurs once by exact line match. Preserve indentation in the manifest.
Generated entries are outputs of the existing sync script. No hand-maintained forks.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `.claude/commands/sdd-reuse-first.md` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-reuse-first.md` | CREATE | — | — | — |
| `.agents/skills/sdd-reuse-first/SKILL.md` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-reuse-first/SKILL.md` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json` | MODIFY | `"source": "agents/skills/sdd-start/SKILL.md",` | `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json:282` | 1 |
| `.claude/agents/sdd-worker.md` | MODIFY | `### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)` | `.claude/agents/sdd-worker.md:574` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | `### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:574` | 1 |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | `### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)` | `.agents/agents/sdd-worker/agent.md:566` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | `### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md:566` | 1 |
| `.agent/agents/sdd-worker/agent.md` | MODIFY | `### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)` | `.agent/agents/sdd-worker/agent.md:272` | 1 |
| `.claude/agents/sdd-coder.md` | MODIFY | `### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)` | `.claude/agents/sdd-coder.md:143` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` | MODIFY | `### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md:143` | 1 |
| `.agents/agents/sdd-coder/agent.md` | MODIFY | `### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)` | `.agents/agents/sdd-coder/agent.md:84` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md` | MODIFY | `### b) Verify Codebase Contract (MANDATORY — Anti-Hallucination)` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md:84` | 1 |
| `.codex/agents/sdd-worker.toml` | MODIFY | `3. Verify the Codebase Contract with rg and targeted source reads.` | `.codex/agents/sdd-worker.toml:96` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | `3. Verify the Codebase Contract with rg and targeted source reads.` | `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:96` | 1 |
| `.claude/commands/sdd-start.md` | MODIFY | `### 7. Begin Implementation (in the worktree)` | `.claude/commands/sdd-start.md:223` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-start.md` | MODIFY | `### 7. Begin Implementation (in the worktree)` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-start.md:223` | 1 |
| `.agent/workflows/sdd-start.md` | MODIFY | `### 7. Begin Implementation (in the worktree)` | `.agent/workflows/sdd-start.md:220` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-start.md` | MODIFY | `### 7. Begin Implementation (in the worktree)` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-start.md:220` | 1 |
| `.agents/skills/sdd-start/SKILL.md` | MODIFY | `## Guardrails` | `.agents/skills/sdd-start/SKILL.md:27` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-start/SKILL.md` | MODIFY | `## Guardrails` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-start/SKILL.md:27` | 1 |
| `.claude/agents/code-reviewer.md` | MODIFY | `### Code Quality (🟢 Recommended)` | `.claude/agents/code-reviewer.md:109` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/code-reviewer.md` | MODIFY | `### Code Quality (🟢 Recommended)` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/code-reviewer.md:109` | 1 |
| `.agents/agents/code-reviewer/agent.md` | MODIFY | `### Code Quality (🟢 Recommended)` | `.agents/agents/code-reviewer/agent.md:120` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/code-reviewer/agent.md` | MODIFY | `### Code Quality (🟢 Recommended)` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/code-reviewer/agent.md:120` | 1 |
| `.agent/rules/code-reviewer.md` | MODIFY | `### 5) Code Quality & Readability` | `.agent/rules/code-reviewer.md:42` | 1 |
| `.claude/commands/sdd-codereview.md` | MODIFY | `#### Code Quality` | `.claude/commands/sdd-codereview.md:57` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-codereview.md` | MODIFY | `#### Code Quality` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-codereview.md:57` | 1 |
| `.agent/workflows/sdd-codereview.md` | MODIFY | `#### Code Quality` | `.agent/workflows/sdd-codereview.md:60` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-codereview.md` | MODIFY | `#### Code Quality` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-codereview.md:60` | 1 |
| `.agents/skills/sdd-codereview/SKILL.md` | MODIFY | `## Guardrails` | `.agents/skills/sdd-codereview/SKILL.md:30` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-codereview/SKILL.md` | MODIFY | `## Guardrails` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-codereview/SKILL.md:30` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_data/sdd-codereview.md` | MODIFY | `## AI-Parrot standards checklist` | `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_data/sdd-codereview.md:64` | 1 |
| `.claude/rules/codebase-conventions.md` | MODIFY | `## Reuse first — check these before writing new code` | `.claude/rules/codebase-conventions.md:30` | 1 |
| `.agent/rules/codebase-conventions.md` | MODIFY | `## Reuse first — check these before writing new code` | `.agent/rules/codebase-conventions.md:30` | 1 |
| `packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md` | MODIFY | `## Reuse first — check these before writing new code` | `packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md:30` | 1 |
| `tests/sdd_scripts/test_necessity_ladder_contract.py` | MODIFY | `class TestNecessityLadderContract:` | `tests/sdd_scripts/test_necessity_ladder_contract.py:66` | 1 |
| `wiki/sdd-tooling/sdd/necessity-ladder.md` | MODIFY | `## Purpose` | `wiki/sdd-tooling/sdd/necessity-ladder.md:8` | 1 |

## 7. Implementation Notes & Constraints

### Patterns to Follow

Keep the command as the shared body and the skill as a thin adapter. Keep critical instructions
in the actual executing prompt for bounded seats. Align semantic requirements across hosts
while preserving each host's tools and output format. Follow FEAT-908's test conventions.

### Known Risks / Gotchas

- A prompt cannot enforce actual search behavior mechanically. Review evidence and run the
  behavioral cases. A citation that cannot be checked is insufficient.
- Avoid repetitive scans. Reuse verified evidence at the same revision and inspect only the
  affected graph. Retrieval errors do not establish absence.
- The portable seed is intentionally empty, enforced by
  `tests/sdd_scripts/test_necessity_ladder_contract.py:212`. Use the project rule copies.
- If concurrent delivery-recovery work changes the same agent files, recheck anchors and
  preserve recovery of existing edits. This procedure never discards an earlier attempt.

### External Dependencies

None. Ponytail is a design reference only.

### Known Shortcuts

None planned. The human review requirement is explicit in AC5 and AC6.

## Consequences

<!-- decision-audit: input_digest=sha256:92f76ebade235bfac77a7cfc3111b9f73dd6a57d28dbac4ca53dc402a93f3d99 evaluation_digest=sha256:18b2758ed8575bfaddd9d710bd55c8c6e7b841ceb4ea4d0d7933f83c2e9ecc55 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-worker-reuse-first.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: code-review, necessity-ladder, reuse-first, sdd-coder, sdd-worker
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
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "code-review",
      "necessity-ladder",
      "reuse-first",
      "sdd-coder",
      "sdd-worker"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-worker-reuse-first.spec.md"
    }
  ],
  "evaluation_digest": "sha256:18b2758ed8575bfaddd9d710bd55c8c6e7b841ceb4ea4d0d7933f83c2e9ecc55",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:92f76ebade235bfac77a7cfc3111b9f73dd6a57d28dbac4ca53dc402a93f3d99",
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

- [x] Separate from FEAT-909? Yes, independent implementation priority after FEAT-908.
- [x] Missing design ladder? Apply the same assessment locally without retrofitting old specs.
- [x] Conflicting CREATE? Stop and propose reconciliation to the owner before editing.

## 9. Design Research Cross-Check

Direct request with prior design discussion. Compared FEAT-908, FEAT-909, Ponytail and
current host prompts. No independent design research run. No separate brainstorm or proposal.

## 10. Documentation

Extend `wiki/sdd-tooling/sdd/necessity-ladder.md` with the implementation phase, one worked
reuse example, a justified R7 gap, a conflicting CREATE report and the evidence format.
Explain how to handle restricted tools, unchanged legacy tasks and the limits of static tests.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-16 | Jesus Lara with Codex | Initial draft for review |
