# TASK-6767: Prepare immutable publication intents

**Feature**: FEAT-1081 - Automatic Jira tickets for new SDD work
**Spec**: `sdd/specs/sdd-jira-auto-create.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6765
**Assigned-to**: unassigned

## Context

Resolve the primary checkout from Git even for linked worktrees. Read its .parrot/config.json strictly, default missing switch/file to true and reject non-booleans or malformed JSON with a setting-specific diagnostic. Respect tracker and Jira project before preparing any intent. Keep the primary configuration read and intent encoding reusable internally for ledger producers.

## Scope

**Ladder**: | M1: Eligibility and delivery | R7 | JiraWriter at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:29`. Does NOT Exist: automatic publication or shared receipts (query: `rg -n 'sdd_jira_auto_create\|sdd-jira-receipts' packages/ai-parrot/src`) | G1–G4, AC1–AC6 | settings, intent, dispatch and reconciliation | ~260 |

TASK-6765 supplies JiraSyncSettings type mappings

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/jira_auto.py` | CREATE | Prepare immutable publication intents |
| `packages/ai-parrot/tests/sdd/test_jira_auto.py` | CREATE | Verify publication boundaries |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from pathlib import Path
from typing import Literal
from parrot.sdd.config import load_sdd_config
from parrot.sdd.scripts.brief_meta import parse_brief
from parrot.sdd.jira_auto import prepare  # defined by this task
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/config.py:356` — `def load_sdd_config(root: Path | None = None) -> SddConfig:` (load_sdd_config).
- `packages/ai-parrot/src/parrot/sdd/config.py:49` — `class JiraSyncSettings(BaseModel):` (JiraSyncSettings).
- `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:179` — `def parse_brief(doc_path: Path, *, config: SddConfig | None = None) -> BriefMeta:` (parse_brief).
- `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:148` — `def issue_ids(self) -> list[str]:` (BriefMeta.issue_ids).

### Does NOT Exist

jira_auto module and automatic preparation tests on the decomposition base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/jira_auto.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_jira_auto.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#load_sdd_config",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#JiraSyncSettings",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py#parse_brief",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py#BriefMeta.issue_ids"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Resolve the primary checkout from Git even for linked worktrees. Read its .parrot/config.json strictly, default missing switch/file to true and reject non-booleans or malformed JSON with a setting-specific diagnostic. Respect tracker and Jira project before preparing any intent. Keep the primary configuration read and intent encoding reusable internally for ledger producers.
2. Compare against published history including renames, deleted/recreated paths and source identity. Fail closed on incomplete history. Distinguish spec slugs even with a shared FEAT ID. Reuse an existing intent byte-for-byte on retry.
3. Validate namespace, identity and source confinement before writing sdd/state/jira-auto/<namespace>/<identity>.json. Bind project/type at creation, store only the approved identity, source locator and optional adopted key. Resolve Jira-sourced specs and briefs and group references for ledger repairs. Return only the created/reused path, or None when skipped. No Jira transport during preparation.
4. Create focused tests with a temporary local bare remote plus a linked worktree. Exercise absent/true/false/malformed settings, historical recreation and rename, two spec slugs sharing an ID, disabled-then-enabled work, existing Jira keys and ledger-origin briefs.
5. Exercise four default and overridden JiraSyncSettings type mappings through intent contents; check invalid switches reject before transport construction.

### `packages/ai-parrot/src/parrot/sdd/jira_auto.py` (CREATE)

```python
"""Prepare and deliver Jira publication intents."""
from pathlib import Path
from typing import Literal

from parrot.sdd.config import load_sdd_config
from parrot.sdd.scripts.brief_meta import parse_brief

def prepare(root: Path, source: Path, *, work_kind: Literal["feature", "enhancement", "hotfix"]) -> Path | None:
    """Write an eligible new artifact intent in the publishing worktree. Return its path."""
    # FILL IN: apply the configuration, history, identity and atomic-write checks above.
```

### `packages/ai-parrot/tests/sdd/test_jira_auto.py` (CREATE)

```python
"""Publication and recovery tests using local Git and a recording Jira writer."""
from pathlib import Path

from parrot.sdd.jira_auto import prepare

def test_prepare_publication(tmp_path: Path) -> None:
    """Check eligibility against published history in a temporary Git repository."""
    # FILL IN: arrange a published base, call prepare, assert intent contents and retry bytes.
```

### FILL IN checklist

- [ ] New eligible sources yield one stable intent in the publishing tree. Retry preserves its bytes. Historical or disabled work cannot become eligible retroactively.
- [ ] The primary checkout controls all producers. No setup or delivery writes are required to read configuration.

## Acceptance Criteria

- [ ] New eligible sources yield one stable intent in the publishing tree. Retry preserves its bytes. Historical or disabled work cannot become eligible retroactively.
- [ ] The primary checkout controls all producers. No setup or delivery writes are required to read configuration.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_jira_auto.py -q`

## Test Specification

Exercise four default and overridden JiraSyncSettings type mappings through intent contents; check invalid switches reject before transport construction.

## Completion Note


- Task: TASK-6767
- Feature: sdd-jira-auto-create
- Implementation SHA: b8db5ce597cce59c2fcb59365f67f225515f4f30
- Closed at (UTC): 2026-12-23T00:59:11+00:00
- Fix commits: 2a217fc7b3d3c9ae5fc915d1cd794e0bef9d1c94

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:d95869bc880531acf21888eb |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 484s · Tokens: n/a |
