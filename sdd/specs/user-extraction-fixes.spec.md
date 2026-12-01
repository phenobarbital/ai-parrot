---
type: feature
base_branch: dev
projects: [core]
tags: [memory, user-memory]
docs:
  policy: none
---

# Feature Specification: Cross-Session Recall Provenance Alignment

**Feature ID**: FEAT-925
**Date**: 2026-12-01
**Author**: Antigravity
**Status**: approved

---

## 1. Motivation & Business Requirements

### Problem Statement

Resolve `issue:23138187a8dc`. On `dev`, `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py::test_user_knowledge_reaches_new_session` fails with `AssertionError: assert 'Prefiere respuestas cortas' in ''` because `context.user_knowledge` is empty.

In PR #2157 (`7ff476bcdc`, `issue:cb559d45d438`), `extract_user_knowledge()` added `_cap_provenance()` to deterministically cap any candidate whose normalized string `value` does not appear verbatim in the user-authored text to `provenance="inferred"` (`initial_status="pending"`). By design (`UserKnowledge._validate_consistency`, `UserKnowledgeCandidate.initial_status`, and `UserMemoryStore.profile()`), inferred/pending knowledge must never be surfaced into a new session's prompt context until explicitly confirmed.

In `test_cross_session_recall.py`, the session-A user message is `"Me gustan las respuestas cortas."`, while `FakeExtractionClient` returned the paraphrased third-person string `"Prefiere respuestas cortas"` with model-asserted `"provenance": "explicit"`. Because `"Prefiere respuestas cortas"` does not occur verbatim in `"Me gustan las respuestas cortas."`, `_cap_provenance()` correctly downgrades it to `"inferred"` (`pending`), which `UserMemoryStore.profile()` intentionally excludes. Additionally, `test_other_user_sees_nothing` uses a query (`"La capital de Australia es Canberra"`) that never produces an active user-knowledge record for Alice, making its cross-user `user_knowledge == ""` assertions vacuous.

### Goals

- Preserve the security invariant that inferred/pending user knowledge does not reach a new session's context (no changes to `extraction.py` or `store.py`).
- Align `FakeExtractionClient` and `test_user_knowledge_reaches_new_session` in `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py` with the verbatim-evidence provenance contract so explicit cross-session recall is verified end-to-end.
- Add end-to-end regression coverage confirming that non-verbatim model-asserted `explicit` candidates are capped to `inferred`/`pending` and do not appear in a new session's `context.user_knowledge`.
- Strengthen `test_other_user_sees_nothing` so Alice actually stores an active explicit preference before verifying that another user and another tenant receive empty `user_knowledge`.

### Non-Goals (explicitly out of scope)

- Changing `_cap_provenance()` or loosening verbatim-evidence checks in `packages/ai-parrot/src/parrot/memory/user/extraction.py`.
- Returning `pending`/`inferred` records from `UserMemoryStore.profile()` or `UserMemoryStore.recall()`.
- Modifying `UnifiedMemoryManager` recall or context-assembly logic.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a79ee61690e507c1329fae00f82b664f0771cd9de85a07542ba6bd7d68ead3c6 evaluation_digest=sha256:07c290c2b50e749f944cdc96530ea034ce5f1bbfef5d33ac3593e88e6e1bd61b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

No production code changes. The user-memory recall path and extractor provenance cap already satisfy the FEAT-892 / PR #2157 security contract:

1. `extract_user_knowledge()` caps provenance to `"inferred"` unless `_normalize(value) in _normalize(user_text)`.
2. `UserKnowledgeCandidate.initial_status` admits `"explicit"` candidates as `"active"` and `"inferred"` candidates as `"pending"`.
3. `UserMemoryStore.profile()` returns only `status = 'active'` records.

The fix is localized to `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py`:

- Parameterize `FakeExtractionClient.__init__(self, value: str = "respuestas cortas")` so the default extracted preference (`"respuestas cortas"`) appears verbatim inside `"Me gustan las respuestas cortas."` while allowing tests to pass a non-verbatim paraphrase (`"Prefiere respuestas cortas"`) to verify provenance capping end-to-end.
- Update `test_user_knowledge_reaches_new_session` to assert `"respuestas cortas" in context.user_knowledge`.
- Add `test_inferred_user_knowledge_does_not_reach_new_session` to verify that a paraphrased value (`"Prefiere respuestas cortas"`) is persisted (`receipt.knowledge_ids` non-empty) as pending and excluded from a new session's `context.user_knowledge`.
- Update `test_other_user_sees_nothing` so Alice's session-A query includes `"respuestas cortas"` (producing an active user-knowledge record for Alice, confirmed via a new-session recall check for Alice) while Bob and tenant `globex` receive empty `user_knowledge` and empty `episodic_recall`.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `extract_user_knowledge` | exercised via `UnifiedMemoryManager.record_event` | `_cap_provenance` enforces verbatim evidence |
| `UnifiedMemoryManager.prepare_context` | exercised in reopened manager | calls `UserMemoryStore.profile()` (active rows only) |

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Cross-session recall test alignment | no | Parameterized `FakeExtractionClient` + updated/new pytest cases | Single small test task implemented directly in SDD fix lane |

### Module 1: Cross-session recall test alignment

- **Path**: `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py`
- **Responsibility**: Align fake extractor fixture with `_cap_provenance` verbatim-evidence contract, add end-to-end inferred-exclusion test, and ensure cross-user isolation tests active user knowledge.
- **Depends on**: Existing `parrot.memory.user.extraction`, `parrot.memory.user.store`, and `parrot.memory.unified.manager`.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py  (modifies :17)
  class FakeExtractionClient:
      """Return fixed knowledge and record extraction prompts."""

      model = "fixture"

      def __init__(self, value: str = "respuestas cortas") -> None:
          """Initialize the recorded extraction-call list and candidate value."""

      async def ask(self, prompt: str, **kwargs: Any) -> SimpleNamespace:
          """Return a deterministic Spanish preference without network access."""

  @pytest.mark.asyncio
  async def test_user_knowledge_reaches_new_session(tmp_path: Path) -> None:
      """Reopened managers deliver active explicit preferences for unrelated questions."""

  @pytest.mark.asyncio
  async def test_inferred_user_knowledge_does_not_reach_new_session(tmp_path: Path) -> None:
      """Non-verbatim extracted preferences stay pending and are excluded from new sessions."""

  @pytest.mark.asyncio
  async def test_other_user_sees_nothing(tmp_path: Path) -> None:
      """Another user or tenant receives neither active private facts nor episodes."""
  ```

---

## 4. Test Specification

### Unit & Integration Tests

| Test | Module | Description |
|---|---|---|
| `test_user_knowledge_reaches_new_session` | `test_cross_session_recall.py` | Verbatim explicit preference `"respuestas cortas"` reaches a new session after reopening SQLite |
| `test_inferred_user_knowledge_does_not_reach_new_session` | `test_cross_session_recall.py` | Non-verbatim `"Prefiere respuestas cortas"` is capped to inferred/pending and yields `context.user_knowledge == ""` |
| `test_other_user_sees_nothing` | `test_cross_session_recall.py` | Alice stores active `"respuestas cortas"` + episode; Alice recalls it in a new session while Bob and tenant `globex` see neither |

### Validation Contract

tests:
  - packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py
  - packages/ai-parrot/tests/memory/user/test_extraction.py
  - packages/ai-parrot/tests/memory/user/test_provenance_cap.py
markers: none

---

## 5. Acceptance Criteria

- [ ] `pytest packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py -v` passes with all 5 tests green.
- [ ] `pytest packages/ai-parrot/tests/memory/user/test_extraction.py packages/ai-parrot/tests/memory/user/test_provenance_cap.py -v` passes.
- [ ] `packages/ai-parrot/src/parrot/memory/user/extraction.py` and `store.py` remain unchanged, preserving the provenance cap and active-only profile contract.
- [ ] `ruff check` and `black --check` pass on modified files with no warnings or errors.

---

## 6. Codebase Contract

Verified against `e225d5275f95e494728a2ae593d08dfc1de8d551`.

### Verified Imports

```python
from parrot.memory.agent_memory.factory import create_memory_manager  # verified: packages/ai-parrot/src/parrot/memory/agent_memory/factory.py:148
from parrot.memory.agent_memory.models import AgentMemoryConfig, MemoryEvent, MemoryRequestScope  # verified: packages/ai-parrot/src/parrot/memory/agent_memory/models.py
from parrot.memory.episodic.models import MemoryNamespace  # verified: packages/ai-parrot/src/parrot/memory/episodic/models.py
from parrot.memory.unified.manager import UnifiedMemoryManager  # verified: packages/ai-parrot/src/parrot/memory/unified/manager.py
from parrot.memory.user.extraction import _cap_provenance, extract_user_knowledge  # verified: packages/ai-parrot/src/parrot/memory/user/extraction.py:64,104
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/memory/user/extraction.py
def _cap_provenance(item: dict[str, Any], user_text: str) -> dict[str, Any]:  # line 64
async def extract_user_knowledge(
    event: MemoryEvent, *, client: AbstractClient, model: str | None = None
) -> list[UserKnowledgeCandidate]:  # line 104

# packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py
class FakeExtractionClient:  # line 17
    model = "fixture"  # line 20
    def __init__(self) -> None:  # line 22
    async def ask(self, prompt: str, **kwargs: Any) -> SimpleNamespace:  # line 26
```

### Does NOT Exist (Anti-Hallucination)

- No `include_pending` flag on `UserMemoryStore.profile()` — `profile()` intentionally filters `status = 'active'`.
- No bypass parameter on `_cap_provenance()` or `extract_user_knowledge()`.

### Edit Sites (Blueprint Anchors)

Verified against: `e225d5275f95e494728a2ae593d08dfc1de8d551`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py` | MODIFY | `class FakeExtractionClient:` | `test_cross_session_recall.py:17` | 1 |
| `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py` | MODIFY | `        assert "Prefiere respuestas cortas" in context.user_knowledge` | `test_cross_session_recall.py:104` | 1 |
| `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py` | MODIFY | `async def test_other_user_sees_nothing(tmp_path: Path) -> None:` | `test_cross_session_recall.py:151` | 1 |

---

## 7. Implementation Notes & Constraints

- Work only inside the feature worktree provisioned by `parrot sdd worktree ensure --slug user-extraction-fixes --feature-id FEAT-925`.
- Run tests with `PYTHONPATH="<worktree>/packages/ai-parrot/src"` so the shared venv imports the worktree's package sources.
- Worktree strategy: single feature worktree, single atomic task.

---

## Consequences

<!-- decision-audit: input_digest=sha256:a79ee61690e507c1329fae00f82b664f0771cd9de85a07542ba6bd7d68ead3c6 evaluation_digest=sha256:07c290c2b50e749f944cdc96530ea034ce5f1bbfef5d33ac3593e88e6e1bd61b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/user-extraction-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: memory
- Unmapped tags: user-memory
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
      "memory"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "user-memory"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/user-extraction-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:07c290c2b50e749f944cdc96530ea034ce5f1bbfef5d33ac3593e88e6e1bd61b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a79ee61690e507c1329fae00f82b664f0771cd9de85a07542ba6bd7d68ead3c6",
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
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None. The security and recall contract is unambiguously defined in `models.py`, `extraction.py`, `test_provenance_cap.py`, and `wiki/memory/user-memory.md`.

---

## 9. Design Research Cross-Check

Skipped optional design research: single-test alignment fix governed by existing FEAT-892 / PR #2157 contracts.

---

## 10. Documentation

- **Policy**: `none` (test-only fix; no public API or behavior changes; existing contract already documented in `wiki/memory/user-memory.md`).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Antigravity | Initial spec for FEAT-925 resolving `issue:23138187a8dc` |
