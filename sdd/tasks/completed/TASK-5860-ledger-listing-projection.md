# TASK-5860: Derive and render ledger group and feature identifiers

**Feature**: FEAT-934 — Ledger Issue Group Visibility
**Spec**: `sdd/specs/featgroup-ledger-issue.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 M1 and §2 identity/rendering contracts. The CLI currently prints issue IDs only. A single pure projection and formatter prevents local and remote behavior from diverging.

## Scope

- Implement `enrich_issue_listing` and `render_issue_listing` with the exact spec signatures.
- Derive groups from all open rows using unfiltered `plan_fix_batch`; preserve row order and never mutate input dictionaries or nested values.
- Resolve exact spec provenance directly; task/review provenance uses the caller-supplied unambiguous ownership map. Unknown provenance is null.
- Render complete issue/group/feature IDs, preserve status/claim text, and append the exact hint once when a displayed group exists.
- Cover singletons, transitive grouping, mixed provenance/statuses, input immutability and legacy rows.

**NOT in scope**: filesystem reads, service integration, CLI changes, new group hashing or planner rules.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py` | CREATE | Pure enrichment and shared text renderer |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_listing.py` | CREATE | Projection and exact rendering contract tests |

## Codebase Contract (Anti-Hallucination)

Reverified on 2026-12-02 against `b902eb1cf35f4fc93c3051bd958a191b90e8ac4d`. Existing anchors and counts were
checked from source; predecessor-created imports are explicitly labeled below.

### Verified Imports

```python
from __future__ import annotations
import re
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any
import pytest
from parrot.knowledge.wiki.ledger.fix_planner import plan_fix_batch
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:230

# Created by this task, imported only by its tests after implementation:
from parrot.knowledge.wiki.ledger.listing import enrich_issue_listing, render_issue_listing
```

### Existing Signatures to Use

- `plan_fix_batch(issues: Sequence[Mapping[str, Any]], *, kind=None, severity=None, lane_override=None, parent_index_status=None, generated_at=None) -> FixPlan` is verified at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:230`; the full typed signature is in spec §6.
- `FixPlan.groups`, `FixGroup.group_id`, `FixGroup.issues` and `FixIssue.issue_id` exist at that file's lines 71, 58 and 33. The planner does not filter status: supply only rows whose status is open.
- `_issue_dict` at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:132` supplies the existing row fields, including `status`, `discovered_from` and `claimed_by`.
- Standard-library imports are runtime-provided. pytest is already declared in `pyproject.toml:64`.
- New listing module and test path are absent at verification; both are owned exclusively by this task.

### Does NOT Exist

A persisted feature_group field; a stored historical group ID; an existing ledger.listing module; a planner feature-ID selector.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_ledger_listing.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py#plan_fix_batch",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py#FixPlan",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py#FixGroup",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py#FixIssue",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#_issue_dict"
  ]
}
```

## Implementation Notes

- Follow spec §2 and the task's acceptance criteria; preserve the fixed signatures and file ownership.
- Use only existing dependencies. Python changes use strict type hints, Google-style docstrings, black and ruff.
- Blueprint gaps are planning instructions only: remove every FILL IN and unimplemented stub from completed files.
- Parallelism: Creates ledger/listing.py and its isolated tests using the existing plan_fix_batch contract; no predecessor or shared-state mutation.
- No Delegation Contract is emitted: implementation and test bodies remain bounded blueprint work for the normal implementer.
- Keep validation logs in `artifacts/logs/FEAT-934/TASK-5860/`; do not commit logs.

## Implementation Blueprint

### Steps (in order)

1. Build copies from the complete input snapshot and call the existing planner on open rows only — because both filtering before grouping and including claimed rows change copyable IDs.
2. Attach source features using exact full-string matching and the supplied ownership map — because features describe each issue's provenance, not its group's provenance.
3. Render each row and the single optional hint using the spec's exact text — because both transports will consume this function.
4. Implement the synthetic test matrix without filesystem or live-ledger access — because the module's pure boundary is part of the contract.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py` (CREATE)

```python
"""Pure ledger listing metadata and text rendering."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from parrot.knowledge.wiki.ledger.fix_planner import plan_fix_batch


def enrich_issue_listing(
    rows: Sequence[Mapping[str, Any]], *, task_features: Mapping[str, str]
) -> list[dict[str, Any]]:
    """Copy issue rows and add canonical open-pool group and source feature IDs.

    Args:
        rows: Complete issue snapshot before display filtering.
        task_features: Unambiguous task-to-feature ownership mapping.

    Returns:
        Rows in original order with nullable fix_group_id and feature_id.
    """
    # FILL IN: planner reuse, copied rows and exact provenance; bounded by AC1–AC3.
    raise NotImplementedError


def render_issue_listing(rows: Sequence[Mapping[str, Any]]) -> str:
    """Render issue rows and one optional group-fix hint without a trailing newline.

    Args:
        rows: Display-selected rows; legacy rows may lack the additive keys.

    Returns:
        Spec §2 text, or 'No matching issues.' when empty.
    """
    # FILL IN: exact formatting, nullable fields and one hint; bounded by AC4–AC5.
    raise NotImplementedError
```

**Why**: No storage dependency belongs in this module. Only the existing planner owns membership hashing and lane rules.

### `packages/ai-parrot/tests/knowledge/wiki/test_ledger_listing.py` (CREATE)

```python
"""FEAT-934 pure listing and rendering contracts."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from parrot.knowledge.wiki.ledger.fix_planner import plan_fix_batch
from parrot.knowledge.wiki.ledger.listing import enrich_issue_listing, render_issue_listing


@pytest.fixture
def rows() -> list[dict[str, Any]]:
    """Return a synthetic open chain, singleton and non-open rows."""
    # FILL IN: complete public rows with mixed sources/statuses; bounded by §Test Specification.
    raise NotImplementedError


def test_enrichment_matches_full_open_plan(rows: list[dict[str, Any]]) -> None:
    """Match canonical planner IDs including transitive members and singletons."""
    # FILL IN: compare member-to-ID maps, then filter the enriched result.
    raise NotImplementedError


def test_source_feature_identity(rows: list[dict[str, Any]]) -> None:
    """Resolve direct and mapped sources independently of group membership."""
    # FILL IN: direct spec, mapped task/review, malformed and unknown cases.
    raise NotImplementedError


def test_input_immutability(rows: list[dict[str, Any]]) -> None:
    """Keep inputs unchanged across enrichment and rendering."""
    # FILL IN: deepcopy before calls, check values/order and separate row objects.
    raise NotImplementedError


def test_render_issue_listing(rows: list[dict[str, Any]]) -> None:
    """Render all identifiers, claim information and exactly one group hint."""
    # FILL IN: literal expected text, long title, no truncation or trailing newline.
    raise NotImplementedError


def test_render_empty_and_legacy_rows() -> None:
    """Handle no matches and missing additive keys without misleading IDs."""
    # FILL IN: exact empty text and legacy row group=- feature=-.
    raise NotImplementedError
```

**Why**: Fixtures exercise user-visible behavior and canonical IDs rather than duplicating the hash implementation.

### FILL IN checklist

- [ ] Open-only planner projection and immutable output rows (AC1–AC2).
- [ ] Exact provenance matching with null defaults (AC3).
- [ ] Exact formatting and hint conditions (AC4–AC5).
- [ ] Synthetic edge-case assertions in every test scaffold (AC6).

## Acceptance Criteria

- [ ] AC1: For the same complete snapshot, every open member's group ID equals the unfiltered planner's ID, including transitive groups and singletons.
- [ ] AC2: Non-open and planner-rejected rows have null group IDs; input rows and order are preserved.
- [ ] AC3: Direct spec/task/review provenance resolves per row; unknown or malformed references give null without inference.
- [ ] AC4: Render exact spec §2 row text with complete issue, group and feature identifiers and existing claim information.
- [ ] AC5: Emit one exact group-fix hint only when at least one displayed group exists; empty text and legacy-key behavior match the spec.
- [ ] AC6: All listed tests pass; changed Python files pass black and ruff.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_listing.py -q`

## Test Specification

Use a three-member transitive chain, a singleton and claimed/closed/superseded rows. Mix spec sources across members of one group; include task/review map hits and misses, malformed source strings and planner-invalid kind/severity rows. Compare IDs against plan_fix_batch, not a copied hash implementation. Verify long identifiers/titles, claimant text, literal hint text, empty rows and missing additive keys.



## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug featgroup-ledger-issue --feature-id FEAT-934`; do not implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/featgroup-ledger-issue.json`.
3. Reverify existing anchors and predecessor-created imports before editing. Report scope/contract drift before expanding files.
4. Implement only declared targets from the blueprints; preserve unrelated changes.
5. Activate the shared environment and set `PYTHONPATH=packages/ai-parrot/src` when testing from a worktree so imports resolve to that branch.
6. Run the Validation Commands and the task's additional content/asset checks; apply black and ruff to changed Python files.
7. Commit only task implementation files. Complete via `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD.
8. Let finalization own the Completion Note and active-to-completed move; inspect and commit the resulting SDD state. Never manually move this task or use legacy close_task.sh.

## Completion Note


- Task: TASK-5860
- Feature: featgroup-ledger-issue
- Implementation SHA: ce662df4baf7cdcbd84d405b87c3e1f2918973ab
- Closed at (UTC): 2026-12-02T13:56:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 324.7s · Tokens: n/a |
