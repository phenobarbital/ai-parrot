---
type: feature
base_branch: dev
projects: [sdd, wiki]
tags: [jira, ledger, automation]
docs:
  policy: required
  pages: [wiki/sdd-tooling/sdd/ledger-jira-sync.md]
---
# Feature Specification: Automatic Jira tickets for new SDD work

**Feature ID**: FEAT-1081
**Date**: 2026-12-22
**Author**: AI-Parrot maintainers
**Status**: approved
**Target version**: next SDD release

## 1. Motivation & Business Requirements

SDD authors currently publish specs and briefs separately from their Jira tickets. The manual ledger exporter creates an Epic for each feature and a Task for each issue. Automatic creation needs a different unit of work.

- G1. Link each newly published spec or hotfix brief to one Jira ticket of the requested kind.
- G2. Create one Bug when a ledger feature group first appears, regardless of issue count.
- G3. Enable this by default for Jira-configured repositories, with a repository switch and a forward-only activation boundary.
- G4. Preserve source work and prevent duplicate writes across retries and concurrent publishers.

Out of scope: importing historical work, automatic subtasks, status synchronization, and changing the existing explicit Jira export commands.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:493b2bd59140c2ddffae00bb30e5e98ed99f097bae3cfdddd72e90e5e556c124 evaluation_digest=sha256:03faf046c6693c0665348db3fd08abdbfb6519af32c00b8807d3815e3a12d3f1 rules_version=1 status=pass -->

## 2. Architectural Design

Capture eligibility at creation. Publish a small immutable intent with the first artifact commit or shared ledger delivery. After a successful push, dispatch pending intents through the existing Jira writer. A failed Jira request must leave the published source and intent recoverable.

| Source | Creation boundary | Identity within repository | Default Jira type |
|---|---|---|---|
| Feature spec | First publication of a new spec path | spec slug (a split can reuse a FEAT ID) | Feature |
| Enhancement spec | Same boundary, explicit work kind `enhancement` | spec slug | Enhancement |
| Hotfix | First publication of a new hotfix brief | brief key | Hotfix |
| Ledger | First issue opening for a named source feature on the shared destination | feature_id | Bug |

Preserve intake work kind separately from flow `type: feature`. For a direct spec allow an explicit enhancement classification, otherwise use feature. Projects with different Jira schemes can override ticket type names in the existing `sdd/config.json` Jira settings. A rejected type reports the project and requested type. A spec originating in Jira or a brief with an existing Jira source key adopts that key. Ledger-generated repair briefs refer to the group Bug(s) and never trigger per-issue creation. Unassigned issues have no feature group.

Read `{"sdd_jira_auto_create": true}` from the primary checkout's `.parrot/config.json`, including when the producer runs in a linked worktree. Missing file or key means true. False suppresses new intents and pauses dispatch. Malformed JSON or a non-boolean value reports a configuration error and suppresses writes. Preserve other keys. Respect the existing Jira tracker/project selection and keep credentials in the environment. This configuration file is local and Git-ignored.

**Historical boundary.** Only producers running the new creation path can stamp an intent. Regeneration, approval, decomposition, checkout, import, closeout and manual export cannot stamp one. For ledger openings, attach an optional eligibility marker when the event originates, before sealing or export. Legacy or disabled openings remain ineligible on later delivery. Compare group membership with the destination's complete pre-batch history, including archive and terminal states. Apply new openings in delivery order, reserving first membership even for an ineligible opening. Duplicate openings, later members and reopenings never make an old group eligible. Use the existing source-feature resolver for spec, task and review references. Unresolvable ownership produces a diagnostic without guessing. Recompute on a non-fast-forward retry. Incomplete history or unresolved historic membership that can affect the decision must defer eligibility resolution.

**Delivery and recovery.** Store intents at `sdd/state/jira-auto/<namespace>/<identity>.json` in the same commit as the qualifying source. Store only source identity, target project/type, source path or event ID, and existing key when supplied. Validate identifiers before using them in paths or Jira labels. Carry only the title, identifier and concise description to Jira. A repository-scoped deterministic label separates spec, brief and group from legacy Epic and Task labels. Read the source by its immutable commit when delivering. Reuse an existing matching key, diagnose multiple matches, and never interpret a failed search as an empty result.

Serialize dispatch across clones through a fast-forward compare-and-swap on a dedicated shared Git journal branch (`sdd-jira-receipts`, one record per identity). Persist a sending claim before POST. Competing senders refetch and respect that claim. On success record the returned Jira key. A timeout after POST or a lost response leaves a reconcilable claim. Subsequent runs may adopt a uniquely matching Jira issue but require explicit reconciliation before sending another POST if the outcome is unknown. A definitive pre-write failure is retryable. Include receipt and recovery status in the command output. Project configuration and credentials must be available before claiming. Existing manual spec export must recognize the automatic key through the spec's existing `jira` metadata. Write that link (or `jira_issue_key` for a brief) in a focused follow-up commit on the artifact branch, retrying independently from ticket creation. Group links stay group-scoped. Dispatch pending eligible intents on the next successful publication and expose explicit retry for the affected ref. Never reconstruct intents by scanning old sources for missing keys.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Eligibility and delivery | R7 | JiraWriter at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:29`. Does NOT Exist: automatic publication or shared receipts (query: `rg -n 'sdd_jira_auto_create\|sdd-jira-receipts' packages/ai-parrot/src`) | G1–G4, AC1–AC6 | settings, intent, dispatch and reconciliation | ~260 |
| M2: Ledger integration | R7 | MergePlan at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:38`. Does NOT Exist: first-group eligibility in the shared delivery plan (query: `rg -n 'jira_auto_create' packages/ai-parrot/src/parrot/knowledge/wiki/ledger`) | G2, G3, AC3–AC5 | eligibility flag and batch integration | ~75 |
| M3: Authoring procedures | R2 | Spec and brief commit steps at `.claude/commands/sdd-spec.md:733`, `.claude/commands/sdd-brief.md:163` | G1, AC1–AC2 | invoke the shared entry point at publication | ~20 |

Totals: 3 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 0 · new 2 · deferred 0 · est. new LOC 355

#### Delegation-eligible modules

| Module | Eligible | Contract |
|---|---|---|
| M1 | No | Requires concurrency and crash-window review. |
| M2 | No | Requires verification of historical group ownership and delivery races. |
| M3 | Yes | Prepare on first add, stage intent with source, dispatch only after successful push. Mirror installed procedures. |

### Module 1: Eligibility and delivery

- **Path**: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`, `packages/ai-parrot/src/parrot/sdd/config.py`, `packages/ai-parrot/tests/sdd/test_jira_auto.py`
- **Interface Skeleton**:
  ```python
  def prepare(root: Path, source: Path, *, work_kind: Literal["feature", "enhancement", "hotfix"]) -> Path | None:
      """Write an eligible new artifact intent in the publishing worktree. Return its path."""
  async def dispatch(root: Path, ref: str, *, identity: str | None = None) -> int:
      """Publish or reconcile eligible intents. Return 0 for handled/skipped, 1 for pending or conflict."""
  def main(argv: Sequence[str] | None = None) -> int:
      """Expose prepare SOURCE --work-kind KIND and dispatch --ref REF [--identity ID] via python -m."""
  ```
  Add type-name defaults to JiraSyncSettings. Resolve a brief's existing Jira source and ledger references before selecting creation. Prepare must verify newness against published history including renames and source identity, and retain the original intent on a retry.

### Module 2: Ledger integration

- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`, `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`, `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- **Interface Skeleton**:
  ```python
  # IssueOpenedPayload
  jira_auto_eligible: bool | None = None
  # LedgerIntegrator, internal helper
  def _stage_group_intents(self, root: Path, prior: Sequence[LedgerEvent], added: Sequence[LedgerEvent]) -> list[Path]:
      """Stage eligible first group intents beside the shared log in the destination checkout."""
  ```
  Omit the optional field from legacy event serialization when absent. Existing event identities and bytes must round trip unchanged. Dispatch after the shared push is verified, independently of ledger acknowledgement. Failed Jira delivery must not cause ledger redelivery.

### Module 3: Authoring procedures

- **Path**: the six authoring files and six distributed mirrors in §6.
- **Interface Skeleton**: invoke M1's `prepare` before the initial commit, include only its returned path in staging, then invoke `dispatch --ref <published-ref>`. Preserve work kind from direct notes or intake. Consume the result on all three supported hosts. Keep existing manual Jira export available.

## 4. Test Specification

### Unit Tests

| Test | Module | Assertion |
|---|---|---|
| test_dispatch_ambiguous | M1 | Search-only recovery after a lost response. |
| test_prior_feature_membership | M2 | Archived and terminal members suppress new group creation. |

### Integration Tests

| Case | Expected observation |
|---|---|
| Missing file/key, true, false, malformed flag, missing project | Correct gating before transport construction, including from a linked worktree |
| New drafts of all three kinds, changed/recreated historical artifact, existing Jira source, shared FEAT ID | Correct typed creates, adoption and distinct per-spec identities |
| Two new issues in one group, concurrent batches, task/review source, unassigned row | One Bug for the named group, stable across replay |
| Closed or archived historic group gets a member, old batch delivered late, disabled then enabled | Zero historical tickets, including after index rebuild |
| Search error, type rejection, two label matches, lost create response, failure writing the link | Actionable durable state and no duplicate POST |
| Independent clones race, fresh-base retry, failed source push, later retry | No external write before publication, one claim and one linked key |
| Existing manual export after automatic publication | Reuses the recorded key, manual ledger plan retains its existing semantics |

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_jira_auto.py
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py
markers: none

### Test Environment

Use temporary local bare Git remotes, two checkouts, sealed ledger batches and a recording fake JiraWriter. Exercise prepare, publication, dispatch and link recovery through their normal entry points. No live Jira project required.

## 5. Acceptance Criteria

- AC1. One Feature or Enhancement ticket appears on first spec publication with the correct source link.
- AC2. A new standalone hotfix produces one Hotfix ticket. Jira-originated artifacts adopt their ticket and ledger repair briefs reference their group.
- AC3. Three ledger issues belonging to two new named feature groups produce exactly two Bugs. Each Bug identifies its feature.
- AC4. Initial deployment, historical edits, archive import, replay, disabled creations and re-enabling produce zero retrospective tickets.
- AC5. Concurrent publication and recovery meet the request-count and durability assertions in §4.
- AC6. The switch defaults to true, an explicit false suppresses Jira writes, and configuration errors identify the affected setting.

## 6. Codebase Contract

Verified against `c2cce739a5e85bd91fdef2049c74b2c1583c26a8`.

| Component | Verified contract |
|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:29` | JiraWriter.find_by_label and create with issue_type, summary, description, labels, parent_key. build_writer at line 516. |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:86` | plan_sync plans per-issue operations. Calling push for automatic group creation would produce the wrong granularity. |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py:35` | enrich_issue_listing accepts rows and task_features, resolves source feature separately from transient fix groups. |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:387` | LedgerIntegrator._attempt fetches a fresh destination before planning. Acceptance and outbox acknowledgement follow verification. |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py:44` | Enhancement maps to the feature flow. Retain the classification before normalization. |
| `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:89` | BriefMeta carries source, key, jira_issue_key and ledger references. |
| `.claude/commands/sdd-spec.md:733`, `.claude/commands/sdd-brief.md:163` | Separate publication boundaries for specs and brief branches. |

**Does NOT Exist**: a group-level receipt or a forward-only Jira eligibility flag. Existing issue.linked events identify individual ledger issues.

### Edit Sites (Blueprint Anchors)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/config.py` | MODIFY | `class JiraSyncSettings(BaseModel):` | `packages/ai-parrot/src/parrot/sdd/config.py:49` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | MODIFY | `class IssueOpenedPayload(BaseModel):` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:35` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | `async def open_issue(` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:271` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` | MODIFY | `async def _attempt(self, batch: LedgerBatch, attempt: int) -> LedgerDeliveryReport | None:` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:387` | 1 |
| `.claude/commands/sdd-spec.md` | MODIFY | `### 6. Commit the Spec` | `.claude/commands/sdd-spec.md:733` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md` | MODIFY | `### 6. Commit the Spec` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md:733` | 1 |
| `.agent/workflows/sdd-spec.md` | MODIFY | `### 6. Commit the Spec` | `.agent/workflows/sdd-spec.md:737` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md` | MODIFY | `### 6. Commit the Spec` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md:737` | 1 |
| `.agents/skills/sdd-spec/SKILL.md` | MODIFY | `11. Commit:` | `.agents/skills/sdd-spec/SKILL.md:186` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md` | MODIFY | `11. Commit:` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md:186` | 1 |
| `.claude/commands/sdd-brief.md` | MODIFY | `### 11. Commit and Push from the Worktree` | `.claude/commands/sdd-brief.md:163` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` | MODIFY | `### 11. Commit and Push from the Worktree` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md:163` | 1 |
| `.agent/workflows/sdd-brief.md` | MODIFY | `### 11. Commit and Push from the Worktree` | `.agent/workflows/sdd-brief.md:167` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | `### 11. Commit and Push from the Worktree` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md:167` | 1 |
| `.agents/skills/sdd-brief/SKILL.md` | MODIFY | `11. **Commit and push from `<wt>`**: stage only the brief, tasks and index; commit `sdd: add brief for <KEY> — <slug>`; `git -C <wt> push -u origin <branch>`.` | `.agents/skills/sdd-brief/SKILL.md:42` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` | MODIFY | `11. **Commit and push from `<wt>`**: stage only the brief, tasks and index; commit `sdd: add brief for <KEY> — <slug>`; `git -C <wt> push -u origin <branch>`.` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md:42` | 1 |
| `packages/ai-parrot/src/parrot/sdd/jira_auto.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_jira_auto.py` | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

Use atomic, non-forced Git updates and the existing asynchronous Jira toolkit writer. Run blocking Git and filesystem I/O off the event loop. Default Jira issue type names are deployment settings. A project missing a type should identify the rejected mapping without silently changing classification.

### External Dependencies

None added. Reuse the optional Jira toolkit and existing Git transport. Recovery must distinguish lack of authorization, a rejected create and an ambiguous transport failure. Keep credentials and full exception payloads out of committed receipts.

## Decisions

Use publication as the external creation boundary. The primary checkout supplies configuration to worktrees. Feature groups use source FEAT identity. Keep fix-group and issue IDs available as context only.

## Decision Waivers

None.

## Consequences

<!-- decision-audit: input_digest=sha256:493b2bd59140c2ddffae00bb30e5e98ed99f097bae3cfdddd72e90e5e556c124 evaluation_digest=sha256:03faf046c6693c0665348db3fd08abdbfb6519af32c00b8807d3815e3a12d3f1 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/ai-parrot-sdd-jira-forward-spec/sdd/specs/sdd-jira-auto-create.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: automation, jira, ledger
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
    "subsystems": [],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "automation",
      "jira",
      "ledger"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/ai-parrot-sdd-jira-forward-spec/sdd/specs/sdd-jira-auto-create.spec.md"
    }
  ],
  "evaluation_digest": "sha256:03faf046c6693c0665348db3fd08abdbfb6519af32c00b8807d3815e3a12d3f1",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:493b2bd59140c2ddffae00bb30e5e98ed99f097bae3cfdddd72e90e5e556c124",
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

- [x] Apply only to newly created work, including when enabling the switch again.
- [x] Keep the hotfix brief lane and distinguish enhancement from the feature flow.
- [ ] Confirm deployed Jira type names during rollout. The contract supports project-specific names.

## Worktree Strategy

Isolation: per-spec. One feature worktree. Design and review the publication and receipt contracts before parallelizing ledger and authoring changes.

## 9. Design Research Cross-Check

Direct request with concrete scope and no accepted upstream brainstorm or proposal for this change. Cross-checked the existing FEAT-986 manual exporter, brief publishing and ledger delivery paths during authoring.

## 10. Documentation

Update `wiki/sdd-tooling/sdd/ledger-jira-sync.md` with flag examples, type mapping, activation boundary, distinction from manual export and recovery of pending or ambiguous writes. Include a worked example with three issues in two feature groups.

## Revision History

2026-12-22 — Initial draft for review.
