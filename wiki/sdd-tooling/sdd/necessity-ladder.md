---
title: Necessity Ladder (FEAT 908)
summary: How the SDD flow decides whether a module has to be written at all, and how that decision binds tasks and review.
---

# Necessity Ladder (FEAT-908)

## Purpose

The code a feature produces is fixed by its spec: `/sdd-task` and the coders build only what the
spec's Interface Skeletons name. The Necessity Ladder is the check, applied while the spec is
written, that each module is needed and that nothing already in reach does the job.
Each candidate module walks the rungs in order and stops at the first one that fully covers it:

| Rung | Question | Evidence the spec must carry |
|---|---|---|
| R1 | Does a Goal or acceptance criterion need it? | If not: a `Deferred:` line in §1 Non-Goals |
| R2 | Is it already in this repository? | `verified: path:NN`, also in §6 |
| R3 | Does the standard library do it? | The symbol |
| R4 | Is it a feature of a platform already in the stack? | The symbol + one `path:NN` where it is used |
| R5 | Does a declared dependency do it? | The manifest line + the symbol |
| R6 | Can it be one change at an existing site? | Its MODIFY row in §6 Edit Sites |
| R7 | None of the above: write the minimum | A §6 "Does NOT Exist" entry + the query that came back empty |

## Public API

- Spec template §3 `#### Necessity Ladder` table: `Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC`, then a `Totals:` line.
- Spec template §1 `- Deferred: <thing> — <what would justify building it>`; §7 optional `### Known Shortcuts`.
- `/sdd-spec` §4c builds the table, §5a Lean Review (checks L1–L10) checks it, §7 prints a `Ladder:` line.
- `/sdd-proposal` and `/sdd-brainstorm` state *If not built* for every new capability and list the rest as deferred.
- Tasks open their `## Scope` with `**Ladder**: <rung> · reuses <evidence> · est. <n> LOC`.

## Configuration & Parameters

No flag: the ladder always runs. Rung R5 reads the repository's reuse list, `sdd/CONVENTIONS.md`
§ Reuse first (ai-parrot keeps its list in `codebase-conventions.md`: `asyncdb`, `navconfig`,
`navigator-auth`, `navigator-eventbus`).

## Usage Examples

A hypothetical feature, "post to a chat channel when a report finishes". The paths are made up,
so line numbers stay `NN`; in a real spec each one is a verified location.

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Report-finished hook | R2 | `ReportRunner.on_complete` — verified: `src/reports/runner.py:NN` | AC 1 | none | 0 |
| M2: Retry on rate limits | R5 | `backoff.on_exception` — `pyproject.toml:NN` | AC 2 | one decorator | ~3 |
| M3: Channel notifier | R7 | `AbstractNotifier` — verified: `src/notify/base.py:NN`. Nothing covers chat channels: Does NOT Exist `notify.chat.ChannelNotifier` (query: `grep -rn "class .*ChannelNotifier" src/` → 0 hits) | AC 3 | 1 class, 1 method | ~40 |

Totals: 3 modules — reuse 1 · stdlib/platform 0 · dependency 1 · single change 0 · new 1 · deferred 0 · est. new LOC 43

## Gotchas

- Never cut: validation at trust boundaries, error handling that prevents data loss, security,
  accessibility, anything a governing decision or the user requires.
- A capability the brainstorm, proposal or intake requires is kept; doubting it opens a §8 question.
- "Est. LOC" is a reference: around twice the estimate is a review finding to explain, never a blocker.
- A deliberately limited solution carries `# shortcut: <limit>, <when to upgrade>` in code and a
  Known Shortcuts row in the spec; the reviewer flags one without the other.

## Implementation Examples

These examples show how the Necessity Ladder applies in practice. Each walks through the
decision process and records the evidence in the required format. The paths below were
checked against this checkout; recheck any citation you copy after a rebase.

### R2 Reuse — existing service with verified semantics

A task asks for a new RSS-style feed fetcher. The implementer inspects `HTTPService` and an
existing subclass before writing anything.

```text
Reuse Assessment | feed fetcher over HTTP | base: HTTPService — verified: `parrot/interfaces/http.py:143`, `request` at `:696` | affected sites: `parrot/interfaces/rss.py:8` (`RSSInterface(HTTPService)`), `parrot/tools/openapitoolkit.py`; risks: async behavior, error handling
Decision | R2 | query `HTTPService` under `parrot/` | `RSSInterface(HTTPService)` is the real use; `HTTPService.request` is the definition | full fit — subclass it, no new client
Close | omitted: none | unverified: none | residual risk: none
```

### R7 Gap — no shared base, rejected alternatives

A task asks for a connection notifier for a new chat platform. The implementer checks for a
shared abstraction first.

```text
Reuse Assessment | connection notifier for a new platform | base: none shared — existing notifiers are standalone classes: `parrot/integrations/slack/notifier.py:17`, `parrot/integrations/telegram/connection_notifier.py:21`, `parrot/integrations/msteams/connections.py:124` | risks: partial coverage, platform-specific delivery
Decision | R7 | query `class .*Notif` under `packages/*/src` → the three notifiers above, none with a base class. R2: no shared base to extend. R3/R4: no stdlib or platform equivalent. R5: no declared dependency covers it. R6: no single edit at an existing site covers a new platform | candidates rejected: the three notifiers, each platform-specific | one new class following the existing pattern; any shortcut recorded as `# shortcut:`
Close | omitted: none | unverified: delivery semantics of the new platform | residual risk: no shared base, so a fourth copy of the pattern
```

### Conflicting CREATE — mandatory module duplicates an existing service

A task's CREATE row asks for a new HTTP client helper. The implementer finds that
`HTTPService` already provides the required `request` behavior.

```text
Reuse Assessment | HTTP client helper | base: HTTPService — verified: `parrot/interfaces/http.py:143` | affected sites: `parrot/interfaces/rss.py:8`; risks: duplicate logic, inconsistent behavior
Decision | R2 | query `HTTPService` under `parrot/` | `HTTPService.request` at `parrot/interfaces/http.py:696` | full fit; the CREATE row is redundant
Close | omitted: no edits made | unverified: none | residual risk: task contract must change before work resumes
```

**STOP before edits.** The task's CREATE row conflicts with the verified R2 fit. The implementer
reports the conflict to the owning worker with the proposed correction: change the task's
CREATE to a MODIFY that uses `HTTPService` directly. The worker reconciles the task and
resumes with a clean diff.

## Evidence Format

The evidence convention is a compact text format carried in delivery summaries and review
reports. Omit empty details when the category is inapplicable.

```text
Reuse Assessment | behavior | base | affected sites and risks
Decision | rung | query and scope | candidate references | fit or remaining gap
Close | omitted | unverified | residual risk
```

- **Reuse Assessment**: describes the behavior being evaluated, the base implementation
  (with verified path), and lists affected sites and potential risks (async behavior,
  errors, lifecycle, authorization, data exposure, partial failure).
- **Decision**: records the chosen rung, the search query and scope, candidate references
  (with real uses and definitions), and the fit assessment or remaining gap.
- **Close**: documents omissions (e.g., "bounded reads only"), unverified checks (e.g.,
  "reused evidence at same revision"), and residual risk (e.g., "none" or "partial
  coverage, new branch needed").

End human-facing reports with one or two lines covering omissions, checks skipped and risk.
Keep strict JSON responses valid by placing the closing text inside the existing summary.
Never log secrets, raw payloads or private reasoning. An unsuccessful attempt uses its
existing STOP channel and cannot produce completion evidence.

## Closing Lines

Human-facing reports end with one or two lines summarizing the assessment:

- **Success**: `Close | omitted: none | unverified: none | residual risk: none`
- **Bounded inspection**: `Close | omitted: bounded reads only | unverified: none | residual risk: none`
- **Partial fit**: `Close | omitted: none | unverified: new branch semantics | residual risk: partial coverage`
- **Legacy task**: `Close | omitted: legacy task, no spec update | unverified: none | residual risk: none`
- **Static test limits**: `Close | omitted: static tests only, behavioral replay pending | unverified: none | residual risk: none`

## Gotchas

- Never cut: validation at trust boundaries, error handling that prevents data loss, security,
  accessibility, anything a governing decision or the user requires.
- A capability the brainstorm, proposal or intake requires is kept; doubting it opens a §8 question.
- "Est. LOC" is a reference: around twice the estimate is a review finding to explain, never a blocker.
- A deliberately limited solution carries `# shortcut: <limit>, <when to upgrade>` in code and a
  Known Shortcuts row in the spec; the reviewer flags one without the other.
- **Static tests alone cannot verify reuse decisions.** The procedure requires inspecting
  actual implementations, callers, tests and configuration. A citation that cannot be checked
  is insufficient. Behavioral cases in disposable worktrees are required for a full claim.
- **Restricted access.** Some implementations live in private repositories or require
  special permissions. If the source is inaccessible, use permitted bounded reads or STOP.
  Report the missing evidence and proposed correction to the owning worker.
- **Legacy tasks.** Older tasks may lack a Ladder row or have stale references. Recheck
  the checkout and refresh affected references after rebase, retry or new feedback. Resume
  only from a reconciled task with fresh verification.

## Command

```bash
parrot sdd spec ladder sdd/specs/<feature-name>.spec.md [--root .] [--json]
```

The `parrot sdd spec ladder` command checks a spec's Necessity Ladder table for mechanical Lean Review findings (L1–L5 and L9) and verifies the `Totals` line. It exits with:

- `0` when the check passes or is skipped (no table)
- `1` when at least one error finding is present
- `2` when the table is invalid (unparseable or the spec file is unreadable)

### Finding Matrix

| Level | Code | Description |
|---|---|---|
| error | `module-without-row` | A `### Module N` heading has no ladder row |
| error | `row-without-module` | A ladder row names a module with no `### Module N` heading |
| error | `duplicate-row` | A module has more than one row |
| error | `unknown-rung` | The Rung cell is not one of R2–R7 |
| error | `evidence-missing` | An R2, R4 or R5 row cites no `path:NN` |
| error | `evidence-path-missing` | A cited path does not exist under `--root` |
| error | `evidence-line-out-of-range` | The cited file has fewer than `NN` lines |
| error | `evidence-not-in-contract` | An R2 row's cited path does not appear in §6 |
| error | `single-change-without-edit-site` | An R6 module has no MODIFY row in §6 Edit Sites |
| error | `new-code-without-proof` | An R7 row does not contain both `Does NOT Exist` and `query:` |
| error | `create-outside-new-module` | A CREATE row in Edit Sites belongs to no R7 module's `**Path**` list |
| error | `undeclared-dependency` | A §7 External Dependencies package is in no tracked manifest and no R7 row names it |
| warning | `new-code-without-test` | An R7 module has no §4 Unit Tests row |
| warning | `test-for-reused-code` | A §4 Unit Tests row targets an R2–R6 module |
| error | `totals-mismatch` | The `Totals` line is missing or disagrees with the rows and the `Deferred:` lines |
| warning | `manifests-unreadable` | `git ls-files` failed, so L5 was not run |
| error | `malformed-table` | The table has a row without six cells, or no rows (status `invalid`) |
| error | `unreadable-spec` | The spec file cannot be read (status `invalid`) |

### Sample Output

Run against this feature's own spec (`<repo>` stands for the absolute checkout path):

```
<repo>/sdd/specs/sdd-spec-ladder-check.spec.md: pass — 5 modules, 0 error(s), 3 warning(s)
  WARNING new-code-without-test: M4 — M4 is R7 with no §4 Unit Tests row
  WARNING new-code-without-test: M5 — M5 is R7 with no §4 Unit Tests row
  WARNING test-for-reused-code: M2 — §4 Unit Tests row targets M2 which is R6
Ladder: reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 4 · deferred 4 · est. new LOC 331
```

### Statuses

- **pass**: No error findings; warnings do not fail the check.
- **fail**: At least one error finding is present.
- **skipped**: The spec has no `#### Necessity Ladder` table.
- **invalid**: The table exists but cannot be parsed (wrong column count, no rows, or the spec file is unreadable).

## Related

- [Decision Audit](./decision-audit.md) — its consequence gate (`/sdd-spec` §5b) runs right after the
  Lean Review (§5a); a module a governing decision requires is never cut by the ladder.
- [Validation Contract](./test-selection-validation-contract.md) — how a spec names the tests that pin
  it; this feature's text is pinned by `tests/sdd_scripts/test_necessity_ladder_contract.py`.
