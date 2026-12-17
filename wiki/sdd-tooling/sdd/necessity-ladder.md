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
decision process and records the evidence in the required format.

### R2 Reuse — existing helper with verified semantics

A task requires an HTTP client with automatic retry on rate limits. The implementer inspects
the existing `HTTPService` class and its callers.

```text
Reuse Assessment | HTTP retry helper | base: HTTPService — verified: `parrot/interfaces/http.py:143` | callers: `parrot/clients/base.py:356`, `parrot/flows/dev_loop/_subagent_defs.py:92`; risks: async behavior, error handling
Decision | R2 | `HTTPService` — verified: `parrot/interfaces/http.py:143`. No wrapper needed; existing `retry_on_rate_limit` covers the requirement. | `HTTPService` in `parrot/interfaces/http.py` | full fit — no new code
Close | omitted: none | unverified: none | residual risk: none
```

The spec's Necessity Ladder table records `M1: HTTP retry helper | R2 | `HTTPService` — verified: `parrot/interfaces/http.py:143` | AC 1 | none | 0`.

### R7 Gap — no existing solution, rejected alternatives

A task requires a chat channel notifier. The implementer checks the existing notifiers and
searches for chat-specific implementations.

```text
Reuse Assessment | chat channel notifier | base: AbstractNotifier — verified: `parrot/notify/base.py:NN` | affected sites: `parrot/notify/`; risks: partial coverage, new channel semantics
Decision | R7 | `AbstractNotifier` — verified: `parrot/notify/base.py:NN`. R2: no chat-specific helper exists. R3: stdlib has no chat protocol. R4: platform has no chat support. R5: no declared dependency covers chat. R6: no single edit at an existing site suffices. Query: `rg -rn "class.*ChannelNotifier" parrot/notify/` → 0 hits. | Does NOT Exist `notify.chat.ChannelNotifier` | minimal new class, 1 method, ~40 LOC
Close | omitted: none | unverified: none | residual risk: none
```

The spec's Necessity Ladder table records `M1: Channel notifier | R7 | `AbstractNotifier` — verified: `parrot/notify/base.py:NN`. Nothing covers chat channels: Does NOT Exist `notify.chat.ChannelNotifier` (query: `rg -rn "class .*ChannelNotifier" parrot/notify/` → 0 hits) | AC 1 | 1 class, 1 method | ~40`.

### Conflicting CREATE — mandatory module duplicates existing service

A task mandates creating a new HTTP client helper. The implementer inspects the existing
`HTTPService` and its callers, finding it already covers the required semantics.

```text
Reuse Assessment | HTTP client helper | base: HTTPService — verified: `parrot/interfaces/http.py:143` | callers: `parrot/clients/base.py:356`, `parrot/flows/dev_loop/_subagent_defs.py:92`; risks: duplicate logic, inconsistent behavior
Decision | R2 | `HTTPService` — verified: `parrot/interfaces/http.py:143`. No wrapper needed; existing methods cover the requirement. | `HTTPService` in `parrot/interfaces/http.py` | full fit — no new code
Close | omitted: none | unverified: none | residual risk: none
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

## Related

- [Decision Audit](./decision-audit.md) — its consequence gate (`/sdd-spec` §5b) runs right after the
  Lean Review (§5a); a module a governing decision requires is never cut by the ladder.
- [Validation Contract](./test-selection-validation-contract.md) — how a spec names the tests that pin
  it; this feature's text is pinned by `tests/sdd_scripts/test_necessity_ladder_contract.py`.
- [SDD Reuse First](../sdd-tooling/sdd/necessity-ladder.md) — the procedure for inspecting
  an SDD task and reporting the first safe reuse option before editing.
