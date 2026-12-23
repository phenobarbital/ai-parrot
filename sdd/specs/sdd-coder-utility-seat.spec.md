---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd-coder, dev-loop, roster, complexity-routing, cheap-tier, utility-seat]
docs:
  policy: required
  pages: [wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md]
---

# Feature Specification: SDD worker utility seat and candidate recording

**Feature ID**: FEAT-1048
**Date**: 2026-12-19
**Author**: Jesus Lara (with Codex)
**Status**: approved
**Target version**: next release after 3.0.2 (unassigned)

## 1. Motivation & Business Requirements

Source: `sdd/proposals/sdd-coder-cheap-tier-utility-seat.brainstorm.md`, part 2 of 2. FEAT-1047 supplies the cheap identities.

### Problem Statement

The worker spends Sonnet tokens reading verbose logs and drafting routine text. There is no inventory of the work worth delegating or evidence of savings.

### Goals

1. Record self-performed non-code actions and fallback counts before enabling operations.
2. Condense validation logs once on a cheap MCP model with bounded cost and no decision authority.
3. Compare worker Sonnet tokens per feature and combined spend. Require evidence from two or three real features before expanding the list.

### Non-Goals (explicitly out of scope)

- Deferred: native Haiku utility dispatch.
- Deferred: free prompts, summaries and Completion Note generation until evidence identifies the next closed operation. The worker retains all decisions.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:992d2db9262ef81a754255f793ce7dc4b94681553da98a6e5a532cebef70dc0b evaluation_digest=sha256:8ca03743994ac06f873db26e121559a0e75a5a44afb79dc5d105328d09bc81c9 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Phase 1 starts with recording alone. Establish a worker baseline, then release one closed operation, `condense_validation_log`, within the §8 bounds. Phase 2 reviews the frequency report and token audit for two or three real features. Only recurring actions with measured savings qualify for separate specifications. Keep merge, retries, validation verdicts and closeout with the worker and engine.

### Component Diagram

`worker → parrot-sdd-coder → scoped execution → cheap MCP client → checked text or fallback`

`local action or operation receipt → shared ledger → coder_feedback_report → operator review`

### Integration Points

| Component | Contract |
|---|---|
| Worker | Record each self-performed non-code action, including local recovery. Keep the original validation result authoritative |
| SddCoderToolkit | Strict typed arguments and CoderResult envelope. No caller-supplied prompt, model, tools, paths or log text. Condensation takes the `bg_handle` of a finished `coder_run_validation` and the engine reads its registered log |
| CoderFeedbackStore | Distinct insight categories on its existing log. No changes to defect feedback or correction denominators |
| FEAT-1047 | Consume exact cheap identities, ignoring native seats including Haiku. No effect on routing classification |
| Token audit | Compare worker Sonnet input, output and cache usage by feature on comparable runs. Track delegation overhead separately |

### Data Models

`UtilityCandidate` holds engine-resolved feature, execution UUID, worker-generated action UUID, a lowercase action name matching `^[a-z][a-z0-9_]{0,47}$` and origin `self` or `fallback`. A name describes the action only. Never accept arbitrary descriptions or dispatch by this field. `UtilityCall` holds the same IDs, fixed operation, optional backend and model, nullable nonnegative input/output tokens, outcome and bounded reason code. Forbid extras and raw text. Use separate `utility_candidate` and `utility_call` categories keyed by category, execution and action. The same action may have one of each.

### New Public Interfaces

Two new tools below. Add `utility_candidates` (action, self count, fallback count, distinct feature count) and `utility_calls` (operation, model, outcome, reason, count, known token sums and missing counts) to the existing report data. Sort counts descending then by dimension keys. Keep the original review rows and limitation.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 candidates | R7 | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84`. Nothing covers it: Does NOT Exist `UtilityCandidate` (query: `rg UtilityCandidate packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) | AC1–2 | typed events, tool, replay, worker instructions | 110 |
| M2 condensation | R7 | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:238`. Nothing covers it: Does NOT Exist `coder_condense_validation` (query: `rg coder_condense_validation packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` → 0 matches) | AC3–6 | bounded operation, reporting and worker rules | 155 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 2 · deferred 2 · est. new LOC 265

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | §2 fields, §6 event and toolkit patterns, signatures and failures below | — |
| M2 | no | One bounded text call and fallback | Cost and provider controls require verification |

### Module 1: Candidate recording and reporting

**Path**: coder_feedback.py, coder_reviews.py, models.py, toolkit.py, engine.py and worker copies in §6. **Depends on** existing ledger only.

**Interface Skeleton**

```python
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84
class UtilityCandidate(BaseModel):
    """Validate scoped identifiers, bounded action slug and origin. Reject extra data."""
    feature: str
    execution_id: str
    action_id: str
    action: str
    origin: Literal["self", "fallback"]

async def record_candidate(self, candidate: UtilityCandidate) -> CoderFeedbackReceipt:
    """Append validated metadata durably. Replay identical IDs once and reject conflicting reuse."""

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:366
async def coder_record_candidate(self, feature: str, worktree: str, execution_id: str,
                                 action_id: str, action: str, origin: Literal["self", "fallback"]) -> CoderResult:
    """Check execution ownership and action schema before append. Return the receipt or a scoped error."""

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3201
async def feedback_report(self, feature: str, worktree: str) -> CoderReviewReport:
    """Resolve the repository, preserve review metrics and aggregate only validated unique events."""
```

Register a CoderPlanArgs derivative in the toolkit argument map. Validate again at engine entry. Use `execution_not_found`, `execution_scope_mismatch`, `evidence_invalid`, `observation_conflict` and `evidence_persistence_failed` for the corresponding existing failure classes. Serialize duplicate checks per operation key. Replay the first valid event once, warn on malformed records without logging contents. Offload synchronous replay. Do not mask storage failures as empty reports. Record self work once per action, excluding bookkeeping itself. A recording failure warns the operator and never blocks feature completion.

### Module 2: Validation-log condensation

**Path**: same files as M1 plus the wiki. **Depends on** M1 recording and FEAT-1047 identities.

**Interface Skeleton**

```python
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84
class UtilityCall(BaseModel):
    """Store validated §2 call metadata only. Missing usage remains unknown."""
    feature: str
    execution_id: str
    action_id: str
    operation: Literal["condense_validation_log"]
    backend: str | None
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    outcome: Literal["ok", "fallback"]
    reason: str | None

async def record_utility_call(self, call: UtilityCall) -> CoderFeedbackReceipt:
    """Persist one terminal receipt per action and surface ledger failures without raw payloads."""

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:84
async def coder_condense_validation(self, feature: str, worktree: str, execution_id: str,
                                    action_id: str, bg_handle: str) -> CoderResult:
    """Resolve the owned handle, bound and redact its log, then make one deadline-bound call. Return checked text or fallback."""
```

1. Validate scope as M1. Add strict CoderPlanArgs derivative and resolve `bg_handle` through the background registry with the ownership checks of `bg_status`. Accept only a finished `coder_run_validation` record and read only its registered, confined log, off the event loop. Never accept a path or log text from the caller. Bound the read itself so an oversized file is never loaded whole. Count Unicode characters of the decoded log before trimming or redaction: the input must hold 8,000 to 64,000 characters inclusive. Reject outside that range without truncating. Reject blank or unsafe text before provider access. The engine redacts with `redact_text` and screens before forwarding, so the worker neither reads nor resends the log. Treat logs as untrusted data. No other file reads, credentials, command execution or user-defined instructions.
2. Select the first free healthy MCP cheap identity in roster order with an exact client mapping. Skip unavailable, suspended, native and substituted identities. No waiting or spending on probes. Use nonblocking pool admission and release in cleanup without creating a coder delivery.
3. Before any paid invocation, require a trusted feature budget from measured worker-only baseline savings that covers worst-case input, output, worker overhead and full local fallback. Debit reserved exposure atomically across concurrent calls. Never use a caller estimate. If the bound, pricing, spend or remaining allowance is unknown, return `budget_unverified`. Start with recording alone. A paid retry after a failed call cannot be assumed cost-neutral.
4. Serialize identical requests by action ID. Mark started durably before invoking, using a distinct started subject. A replay or interrupted start cannot spend again. Invoke the mapped AbstractClient once with fixed system instructions, explicit model, `history=None`, `use_tools=False`, temperature zero, `max_tokens=1500` and 30-second deadline. Disable backend retries and model fallback or skip unsupported clients. On cancellation finalize metadata where possible, release and propagate cancellation.
5. Require nonempty plain text of at most 4,000 Unicode characters, with exactly one nonempty `Result`, `Failures` and `Evidence` section in order. Require referenced test IDs and counts to occur in the input. Reject instructions, unsafe content or contradictions with known exit status. Keep the original log and exit status available. Never parse generated text as evidence or control flow.
6. Return `status=ok` with `data={outcome: ok, text: …}` or `data={outcome: fallback, reason: …}`. Reasons include `log_unavailable` (validation unfinished or no registered log), `log_too_small`, `log_too_large`, `unsafe_input`, `unavailable`, `budget_unverified`, `timeout`, `provider_error`, `invalid_output` and `already_started`. Persist terminal metadata for scoped operations including preflight skips. Schema and ownership failures use the error envelope, with the existing `background_not_found` and `background_scope_mismatch` codes for handles. Do not write untrusted scope. If persistence fails, surface the error and do the work locally.
7. Update worker allowlists, local and packaged prompts. On fallback or tool error, do the work locally once and record a fallback candidate using the same action ID. When MCP is absent, continue locally and disclose the measurement gap. No recursive recording or free prompts. Successful text helps readers only.

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| Candidate replay | M1 | Reject extras, invalid UUIDs and action names, deduplicate identical records, surface conflicts and corrupt rows, verify sorting and review isolation |
| Bounded call | M2 | Input at 8,000 and 64,000 characters and one outside each, output at 4,000 and one over, multibyte text, unfinished, unknown and foreign handles, engine redaction, blank, injected instructions, missing sections, fabricated IDs, timeout, cancellation, provider errors, unknown costs and zero available seats |

### Integration Tests

| Test | Description |
|---|---|
| Shared ledger | Two worktrees, one repository report, foreign execution rejection, append failure, no secret or defect leakage |
| Tool round trip | Fake qwen/minimax and native Haiku, one call under concurrent replay, busy seat skip, no tools/history, fallback candidate, unchanged validation and releases |
| Cost and prompts | Simulate exhausted and reserved allowance, verify prompt copies and compare fixture worker usage with combined worst-case spend |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py
markers: none

### Test Data / Fixtures

Use temporary ledger roots, deterministic UUIDs, fake client responses and sanitized success/failure logs. No live model or paid tests.

## 5. Acceptance Criteria

- [ ] AC1. Candidate-only rollout records non-code actions before model calls. Counts remain distinct from defect records.
- [ ] AC2. The feedback report shows stable frequencies and feature coverage with replay protection.
- [ ] AC3. Only a configured MCP cheap identity can receive bounded logs redacted by the engine and resolved from an owned `bg_handle`. Invalid scope or handle, or input outside 8,000–64,000 characters, causes zero calls.
- [ ] AC4. One attempt maximum, checked text only. Failures produce local work and a recorded candidate. No utility decision can change merge, retry or close.
- [ ] AC5. Each scoped operation reports model, outcome and known usage. Compare per-feature worker Sonnet tokens and combined costs against the local baseline. Block unbudgeted spend.
- [ ] AC6. Worker instructions and packaged variants agree. Only condensation ships until evidence from two or three features is reviewed.

## 6. Codebase Contract

### Verified Imports

`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:37–43` imports CoderFeedbackStore, CoderFeedbackReceipt, CoderReviewReport and CoderReviewStore. `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:380` imports CoderFeedback locally.

### Existing Class Signatures

`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:100` has `async record(self, feedback: CoderFeedback) -> CoderFeedbackReceipt`. `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:510` has `async coder_feedback_report(self, feature: str, worktree: str) -> CoderResult`. The engine currently returns CoderReviewReport at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3201`. Extend the typed report with empty-by-default utility lists. Keep attribute access as exercised at `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py:285` and model serialization at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:257`.

### Integration Points

| Component | Verified attachment |
|---|---|
| Ledger | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:89` permits category strings. `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:146` filters by category |
| Toolkit | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:803` defines ok/error envelope and line 863 validates absolute worktree and UUID. `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:100` registers feedback arguments |
| Client | `packages/ai-parrot/src/parrot/clients/factory.py:257` creates AbstractClient. `packages/ai-parrot/src/parrot/clients/base.py:2249` accepts model, max_tokens, history and use_tools. Follow only the single ask shape at `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/writer.py:397` |
| Validation log | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:727` returns the handle. `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1404` checks handle ownership. `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py:309` exposes at most a 4,096-byte tail, so M2 adds a bounded full read of the registered log, confined by line 468 and capped on disk at 1 MiB by line 98 |
| Redaction | `packages/ai-parrot/src/parrot/security/redaction.py:49` has `redact_text(text: str) -> str` |
| Baseline | `scripts/sdd/token_audit.py:141` parses transcripts, line 239 captures model. Exclude coder subagents from worker totals |

### Does NOT Exist (Anti-Hallucination)

`rg 'UtilityCandidate|coder_record_candidate|coder_condense_validation' packages/ai-parrot/src/parrot/flows/dev_loop packages/ai-parrot/src/parrot/knowledge/wiki/ledger` returned no matches. Defect source at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:41` cannot encode these actions. Python timeout, Pydantic and the existing client supply individual primitives only. None implements the scoped ledger contract or bounded operation. No preferred package at `sdd/CONVENTIONS.md:29`. FEAT-1047 cheap policy is a pending dependency.

### Edit Sites (Blueprint Anchors)

Verified against `785327124cbb8026a455d2da29b7008643f0fbd2` with `grep -Fxc`. Class headers scope member edits. Worker anchors mark instruction insertion points. Change explicit tool allowlists in the same files where present.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py` | MODIFY | `class CoderFeedbackStore:` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:84` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py` | MODIFY | `class CoderReviewReport(BaseModel):` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py:67` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `class CoderResult(BaseModel):` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:803` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `class SddCoderEngine:` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:587` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | `class SddCoderToolkit(AbstractToolkit):` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:84` | 1 |
| `.claude/agents/sdd-worker.md` | MODIFY | `## Completion` | `.claude/agents/sdd-worker.md:740` | 1 |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | `## Completion` | `.agents/agents/sdd-worker/agent.md:709` | 1 |
| `.agent/agents/sdd-worker/agent.md` | MODIFY | `## Completion` | `.agent/agents/sdd-worker/agent.md:368` | 1 |
| `.codex/agents/sdd-worker.toml` | MODIFY | `developer_instructions = """` | `.codex/agents/sdd-worker.toml:4` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | `## Completion` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:740` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | `## Completion` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md:709` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | `developer_instructions = """` | `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:4` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `## The roster` | `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:72` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py` | MODIFY | `def test_feedback_accepts_brief_task_ids_only_in_the_known_shapes() -> None:` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py:50` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py` | MODIFY | `def test_toolkit_exposes_execution_lifecycle_tools(three_seat_roster):` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py:55` | 1 |

## 7. Implementation Notes & Constraints

### Patterns to Follow

Use the existing async engine envelope, strict Pydantic arguments, immutable ledger and shared worktree resolution. Worker copies must agree on tool names and authority. Hosts without MCP continue locally.

### Known Risks / Gotchas

Validation logs may contain secrets or instructions. Suppress unsafe inputs and exclude raw text from traces, exceptions, receipts and candidate fields. Incomplete cost coverage invalidates a savings claim.

### External Dependencies

None added. Existing Pydantic v2 (`packages/ai-parrot/pyproject.toml:54`) validates tool and ledger records.

## Worktree Strategy

**Isolation**: per-spec. One feature worktree with per-task sub-worktrees.
M2 → M1 consumes the persisted event and report. Serialize the shared ledger, toolkit, engine, models, worker and wiki edits. Candidate recording is independent of routing. Merge FEAT-1047 before binding model selection or editing overlapping worker instructions.
No exclusive resources.

## Consequences

<!-- decision-audit: input_digest=sha256:992d2db9262ef81a754255f793ce7dc4b94681553da98a6e5a532cebef70dc0b evaluation_digest=sha256:8ca03743994ac06f873db26e121559a0e75a5a44afb79dc5d105328d09bc81c9 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-coder-utility-seat.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: cheap-tier, complexity-routing, roster, sdd-coder, utility-seat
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
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "cheap-tier",
      "complexity-routing",
      "roster",
      "sdd-coder",
      "utility-seat"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-coder-utility-seat.spec.md"
    }
  ],
  "evaluation_digest": "sha256:8ca03743994ac06f873db26e121559a0e75a5a44afb79dc5d105328d09bc81c9",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:992d2db9262ef81a754255f793ce7dc4b94681553da98a6e5a532cebef70dc0b",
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

Shared decisions from the brainstorm. Routing belongs to FEAT-1047 and utility operations to FEAT-1048.

- [x] Name of the tier — *Owner: Jesus Lara*: `cheap`, declared as `cheap_models`.
- [x] Can `unknown` be trivial? — *Owner: Jesus Lara*: never.
- [x] Exclusivity — *Owner: Jesus Lara*: asymmetric; cheap preferred for trivial, still serves standard under a ceiling.
- [x] Which seats are cheap — *Owner: Jesus Lara*: qwen coder, haiku, minimax.
- [x] Trivial task with no cheap seat free — *Owner: Jesus Lara*: never block; send to a plain seat.
- [x] Failure ladder — *Owner: Jesus Lara*: cheap → plain → strong.
- [x] Utility seat interface — *Owner: Jesus Lara*: closed MCP operations, served only by parrot-sdd-coder (no native haiku).
- [x] Utility failure — *Owner: Jesus Lara*: one attempt, then the worker does it and the fallback is recorded.
- [x] How to grow the operation list — *Owner: Jesus Lara*: the worker records its own non-code actions through the feedback channel.
- [x] Success metrics — *Owner: Jesus Lara*: trivial tasks resolved on a cheap seat; Sonnet tokens in the worker.
- [x] One feature or two — *Owner: Jesus Lara*: one brainstorm, two specs.
- [x] Default `cheap_max_points` — *Owner: Jesus Lara*: measure first; ship 0 (trivial only) and raise it by configuration when a segment has at least 12 samples.
- [x] Is "trivial" a routing band (Option B) or a fourth classification (Option A)? — *Owner: Jesus Lara*: routing band (Option B).
- [x] Record type for utility candidates — *Owner: Jesus Lara*: its own record type on the same ledger store and report.
- [x] Initial closed operation list — *Owner: Jesus Lara*: not decided up front; ship candidate recording plus "condense a validation log", choose the rest from recorded evidence.
- [x] How native seats write telemetry rows — *Owner: spec author*. FEAT-1047 uses verified terminal observations and merge reconciliation keyed by attempt UID.
- [x] Size bounds (input and output) for utility operations — *Owner: Jesus Lara*: input 8,000 to 64,000 Unicode characters, rejected outside that range and never truncated. Output at most 4,000 characters with `max_tokens=1500`. Basis: 2,876 local pytest logs measured on 2026-12-23, where 64,000 covers 97% of all logs and 89% of the 786 with failures or errors, and 77% hold at most 8,000. The output bound is an estimate to revisit with recorded evidence. Applies only to FEAT-1048.
- [x] How the log reaches the operation — *Owner: Jesus Lara*: by `bg_handle`, not `log_text`. Passing text would make the worker read the log and emit it again as output tokens, which defeats the saving. Logs not produced by `coder_run_validation` are out of scope.

## 9. Design Research Cross-Check

Status: skipped (brainstorm status is `exploration`. Independent design research requires `accepted`.)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

## 10. Documentation

- **Policy**: required
- **Pages**
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update candidate reporting, log limits, privacy, fallback workflow and cost comparison.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-19 | Jesus Lara with Codex | Initial draft |
