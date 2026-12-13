# TASK-6047: Ergo rows in the Amazon model tables

**Feature**: FEAT-964 — Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat
**Spec**: `sdd/specs/amazon-ergo-code-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

The first step the requester set: make Amazon Ergo 1.0 a known Bedrock model. Spec §3 Module 1.
`translate()` is driven by the tables `PUBLIC_TO_BEDROCK` and `REQUIRES_REGION_PREFIX`; the
`AmazonModel` enum is documentation. Ergo is served only through inference profiles
(`global.amazon.ergo-1.0`, `us.amazon.ergo-1.0`); the base id `amazon.ergo-1.0` cannot be invoked
in-region, so the default prefix is `global`.

---

## Scope

**Ladder**: R6 · reuses `translate()` / `_repair_unprefixed_id` driven by the tables — verified `models.py:83`, `:152`, `:402` · est. 4 LOC

- Add `"ergo-1.0": "global"` to `REQUIRES_REGION_PREFIX`.
- Add `"ergo-1.0": "amazon.ergo-1.0"` to `PUBLIC_TO_BEDROCK`.
- Add `ERGO_1_0 = "ergo-1.0"` to `AmazonModel`.
- Add the class `TestAmazonErgo` (three tests) to `test_bedrock_models.py`.

**NOT in scope**: any change to `translate()` or its helpers; the live tests (TASK-6050); the
dev-loop route (TASK-6048); pricing and the roster (TASK-6053).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | MODIFY | three table rows |
| `packages/ai-parrot/tests/models/test_bedrock_models.py` | MODIFY | add `TestAmazonErgo` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already imported at the top of the test file (test_bedrock_models.py:17-23):
from parrot.clients.amazon.models import (
    AmazonModel,
    PUBLIC_TO_BEDROCK,
    REQUIRES_REGION_PREFIX,
    _is_bedrock_id,
    translate,
)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py
REQUIRES_REGION_PREFIX: dict[str, str] = {   # line 74; last row "llama4-maverick-17b-instruct": "us" at line 83
PUBLIC_TO_BEDROCK                            # last row "nova-2-lite": "amazon.nova-2-lite-v1:0" at line 152
class AmazonModel(...):                      # last member NOVA_2_LITE = "nova-2-lite" at line 402
def translate(public_id: str, region_prefix: str | None = None) -> str:   # line 249
def _repair_unprefixed_id(model_id: str, region_prefix: str | None) -> str | None:  # line 196
#   branch (b): an exact base id whose public id is in REQUIRES_REGION_PREFIX gets the default prefix

# packages/ai-parrot/tests/models/test_bedrock_models.py
class TestNewMapEntries:                     # line 144 — the new class goes ABOVE it
```

Verified on a scratch copy with the two table rows added (2026-12-04):
`translate("ergo-1.0") == "global.amazon.ergo-1.0"`, `translate("amazon.ergo-1.0") == "global.amazon.ergo-1.0"`,
`translate("global.amazon.ergo-1.0")` and `translate("us.amazon.ergo-1.0")` unchanged,
`translate("ergo-1.0", region_prefix="us") == "us.amazon.ergo-1.0"`.

### Does NOT Exist
- ~~any `ergo` id in the repository~~ — none before this task.
- ~~`AmazonModel.ERGO`~~, ~~`AmazonModel.AMAZON_ERGO_1_0`~~ — the member name is `ERGO_1_0`.
- ~~`amazon.ergo-1.0-v1:0`~~ — Ergo's base id has no `-vN:0` suffix.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/models/test_bedrock_models.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#translate",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#AmazonModel",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#_repair_unprefixed_id"
  ]
}
```

---

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6047",
  "spec_path": "sdd/specs/amazon-ergo-code-seat.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py",
      "action": "modify",
      "expected_sha256": "79afb1e69bedd4a33e84e65e54bb668ca3991bd2a4bc1f2b5422dee35e763da6",
      "planned_changes": "Add the Ergo row to REQUIRES_REGION_PREFIX, PUBLIC_TO_BEDROCK and AmazonModel",
      "blocks": ["impl-ergo-tables"]
    },
    {
      "path": "packages/ai-parrot/tests/models/test_bedrock_models.py",
      "action": "modify",
      "expected_sha256": "a702a881472649640520cbd64ce82d62a766522cda25db1755881a3493a7c17a",
      "planned_changes": "Add class TestAmazonErgo above class TestNewMapEntries",
      "blocks": ["impl-ergo-tests"]
    }
  ],
  "references": [
    {
      "path": "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py",
      "sha256": "79afb1e69bedd4a33e84e65e54bb668ca3991bd2a4bc1f2b5422dee35e763da6",
      "start_line": 74,
      "end_line": 84,
      "purpose": "REQUIRES_REGION_PREFIX table"
    }
  ],
  "implementation_blocks": ["impl-ergo-tables", "impl-ergo-tests"],
  "acceptance_criteria": ["pytest packages/ai-parrot/tests/models/test_bedrock_models.py passes"],
  "validation_commands": [["pytest", "packages/ai-parrot/tests/models/test_bedrock_models.py", "-q"]]
}
```

```python id=impl-ergo-tables
# Apply to packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py

# 1. Insert directly below the line `    "llama4-maverick-17b-instruct": "us",` (line 83):
    # Amazon Ergo 1.0 is served only through inference profiles (global. / us.);
    # its base id cannot be invoked in-region.
    "ergo-1.0": "global",

# 2. Insert directly below the line `    "nova-2-lite": "amazon.nova-2-lite-v1:0",` (line 152):
    # ── Amazon Ergo ───────────────────────────────────────────────────────
    "ergo-1.0": "amazon.ergo-1.0",

# 3. Insert directly below the line `    NOVA_2_LITE = "nova-2-lite"` (line 402):
    # Amazon Ergo
    ERGO_1_0 = "ergo-1.0"
```

```python id=impl-ergo-tests
# Apply to packages/ai-parrot/tests/models/test_bedrock_models.py:
# insert directly ABOVE the line `class TestNewMapEntries:` (line 144), followed by two blank lines.
class TestAmazonErgo:
    """Amazon Ergo 1.0 — inference-profile only, default global prefix (FEAT-964)."""

    def test_ergo_public_id_translates_to_global_profile(self):
        assert translate("ergo-1.0") == "global.amazon.ergo-1.0"
        assert translate("ergo-1.0", region_prefix="us") == "us.amazon.ergo-1.0"
        assert AmazonModel.ERGO_1_0.value == "ergo-1.0"
        assert PUBLIC_TO_BEDROCK["ergo-1.0"] == "amazon.ergo-1.0"
        assert REQUIRES_REGION_PREFIX["ergo-1.0"] == "global"

    def test_ergo_prefixed_ids_pass_through(self):
        assert translate("global.amazon.ergo-1.0") == "global.amazon.ergo-1.0"
        assert translate("us.amazon.ergo-1.0") == "us.amazon.ergo-1.0"

    def test_ergo_bare_base_id_gets_default_prefix(self):
        # The base id is not invocable in-region; the repair path adds the default prefix.
        assert translate("amazon.ergo-1.0") == "global.amazon.ergo-1.0"
```

## Implementation Notes

### Pattern to Follow
Commit `4cc517feca` (claude-fable-5-2): one row each in `REQUIRES_REGION_PREFIX`,
`PUBLIC_TO_BEDROCK` and `AmazonModel`, plus a pinned test in `TestNewMapEntries`.

### Key Constraints
- Do not edit `translate()` or any helper. If `translate("amazon.ergo-1.0")` does not return
  `global.amazon.ergo-1.0`, stop and report it (spec §7) — do not patch `translate()`.
- Run tests from the worktree with `PYTHONPATH=packages/ai-parrot-client-amazon/src:packages/ai-parrot/src`,
  or they import the main checkout's module.

### References in Codebase
- `packages/ai-parrot/tests/models/test_bedrock_models.py:164` — `test_bedrock_translate_fable_5_2`, same shape.

---

## Implementation Blueprint

### Steps (in order)
1. Apply block `impl-ergo-tables` — *why*: `translate()` reads only the two tables; the enum mirrors them.
2. Apply block `impl-ergo-tests` — *why*: AC1 is pinned by these three assertions.
3. Run the Validation Command with the worktree `PYTHONPATH` — *why*: a bare `pytest` in a worktree tests the main checkout.

### `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    "llama4-maverick-17b-instruct": "us",' models.py)
# occurrences: 1 (verified: grep -c '    "nova-2-lite": "amazon.nova-2-lite-v1:0",' models.py)
# occurrences: 1 (verified: grep -c '    NOVA_2_LITE = "nova-2-lite"' models.py)
# See block impl-ergo-tables above: three insertions, one below each anchor.
```
**Why**: the `global` default is what makes the bare public id and the bare base id both resolve to an
invocable inference profile.

### `packages/ai-parrot/tests/models/test_bedrock_models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class TestNewMapEntries:' test_bedrock_models.py)
# BEFORE — insert above `class TestNewMapEntries:` (verified: test_bedrock_models.py:144)
# See block impl-ergo-tests above.
```
**Why**: keeps all 2026-generation map tests together, using names already imported by the file.

### FILL IN checklist
- [ ] none — both blocks are complete; only apply and run.

---

## Acceptance Criteria

- [ ] AC1: `translate("ergo-1.0") == "global.amazon.ergo-1.0"`, `AmazonModel.ERGO_1_0` exists, `translate("amazon.ergo-1.0") == "global.amazon.ergo-1.0"`.
- [ ] All tests in `test_bedrock_models.py` pass.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/models/test_bedrock_models.py -q`

---

## Test Specification

See block `impl-ergo-tests` — the three tests are complete.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug amazon-ergo-code-seat --feature-id FEAT-964`).
2. Read the spec; verify the Codebase Contract (re-run the three `grep -c`; re-hash the two files).
3. Set `"in-progress"` in `sdd/tasks/index/amazon-ergo-code-seat.json` and commit only that file.
4. Apply the blocks, run the Validation Command, commit only the two files.
5. Close with `parrot sdd task close TASK-6047 amazon-ergo-code-seat verified` (from a worktree, use `close_task.sh` with absolute paths), fill the Completion Note, commit.

---

## Completion Note


- Task: TASK-6047
- Feature: amazon-ergo-code-seat
- Implementation SHA: edac11ffffbda360627c3feeadec970f8e1b04c0
- Closed at (UTC): 2026-12-04T20:41:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 151.452s · Tokens: n/a |
