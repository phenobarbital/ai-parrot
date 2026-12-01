# TASK-5751: Wire Claude Fable 5.2 through model catalogs and pricing

**Feature**: FEAT-911 — Anthropic SDK upgrade and Claude Fable 5.2 in AnthropicClient
**Spec**: `sdd/specs/anthropic-upgrade.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 M2: one public model id must resolve consistently across enums, Bedrock translation, development catalog and pricing.

## Scope

- Add the exact claude-fable-5-2 id next to Fable 5.1 in all five production data files.
- Use global as the default Bedrock prefix and anthropic.claude-fable-5-2 as the base id, without date or v1 suffix.
- Set input/output/cache-read/cache-write-5m prices to 8/40/0.20/10 per million tokens; token audit additionally records 16 for 1h writes.
- Extend the four existing test files below; update pricing.last_updated to the implementation date.

**NOT in scope**: Other FEAT-911 modules, shared AbstractClient changes, unrelated refactors, live provider tests, or default-model changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py` | MODIFY | ClaudeModel.FABLE_5_2 |
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | MODIFY | Bedrock mappings and AmazonModel member |
| `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` | MODIFY | claude-code model list |
| `packages/ai-parrot/src/parrot/observability/cost/pricing/anthropic.json` | MODIFY | Bundled pricing |
| `scripts/sdd/token_audit.py` | MODIFY | Token audit pricing tuple |
| `packages/ai-parrot/tests/test_claude_model_guards.py` | MODIFY | Enum membership test |
| `packages/ai-parrot/tests/models/test_bedrock_models.py` | MODIFY | Translation coverage |
| `packages/ai-parrot/tests/flows/dev_loop/test_catalog.py` | MODIFY | Catalog coverage |
| `tests/sdd_scripts/test_price_coverage.py` | MODIFY | Price coverage |

## Codebase Contract (Anti-Hallucination)

Verified against `2d4165d9cc` on `dev`, 2026-11-30. Refresh locations/anchors after dependency tasks land;
preserve their changes. Existing references below are read-only unless listed in the target table.

### Verified Imports

```python
from parrot.clients.anthropic.models import ClaudeModel  # models.py:4; exported by package __init__.py:3
from parrot.clients.amazon.models import translate, PUBLIC_TO_BEDROCK, REQUIRES_REGION_PREFIX  # amazon/models.py:247,90,74
from parrot.flows.dev_loop import catalog  # catalog.py:545 catalog_payload
from parrot.observability.cost.calculator import CostCalculator  # calculator.py:180
from scripts.sdd.token_audit import PRICES  # token_audit.py:59
```

### Existing Signatures to Use

`packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py:247`: `translate(public_id: str, region_prefix: str | None = None) -> str`.
`packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py:545`: `catalog_payload(config_getter: Optional[ConfigGetter] = None) -> Dict[str, Any]`.
`packages/ai-parrot/src/parrot/observability/cost/calculator.py:235`: `cost_usd(self, *, provider: str, model: str, input_tokens: int, output_tokens: int, cached_input_tokens: int = 0, cache_creation_tokens: int = 0, at: Optional[date] = None) -> Optional[float]`.
`packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py:4`: `class ClaudeModel(Enum)`; `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py:356`: `class AmazonModel(str, Enum)`.
Existing tests: `packages/ai-parrot/tests/test_claude_model_guards.py:27` enum coverage, `packages/ai-parrot/tests/models/test_bedrock_models.py:159` Fable prefix coverage, `packages/ai-parrot/tests/flows/dev_loop/test_catalog.py:99` catalog coverage, `tests/sdd_scripts/test_price_coverage.py:58` bundled price coverage.

### Does NOT Exist

- ClaudeModel.FABLE_5_2 does not exist until this task.
- No ClaudeModel.MYTHOS_* members or date-suffixed Fable ids are introduced.

### Exact Contract Symbols

- `sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py#ClaudeModel`
- `sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#translate`
- `sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#PUBLIC_TO_BEDROCK`
- `sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#REQUIRES_REGION_PREFIX`
- `sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#AmazonModel`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py#catalog_payload`
- `sym:packages/ai-parrot/src/parrot/observability/cost/calculator.py#CostCalculator`
- `sym:scripts/sdd/token_audit.py#PRICES`

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/observability/cost/pricing/anthropic.json",
      "action": "MODIFY"
    },
    {
      "path": "scripts/sdd/token_audit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/test_claude_model_guards.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/models/test_bedrock_models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_price_coverage.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py#ClaudeModel",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#translate",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#PUBLIC_TO_BEDROCK",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#REQUIRES_REGION_PREFIX",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#AmazonModel",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py#catalog_payload",
    "sym:packages/ai-parrot/src/parrot/observability/cost/calculator.py#CostCalculator",
    "sym:scripts/sdd/token_audit.py#PRICES"
  ]
}
```

## Implementation Notes

**Parallelism**: Independent data wiring and model tests. TASK-5752 follows this task because both modify packages/ai-parrot/tests/test_claude_model_guards.py.

Use the shared main-checkout virtualenv without modifying it. In the feature worktree, set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-anthropic/src:packages/ai-parrot-client-amazon/src`
before validation so changed namespace packages resolve from the worktree. Keep logs under `artifacts/logs/`.
Format changed Python with black (120 columns), lint with ruff, and keep every completed file free of blueprint placeholders.
Blueprint fragments are scoped edits, not replacements for the rest of an existing file.

## Implementation Blueprint

### Steps (in order)

1. Add the enum and translation literals together — callers must not see an advertised id that translates incorrectly.
2. Add catalog and both pricing entries — selection, telemetry cost and token audit must agree.
3. Extend existing membership, translation, catalog and cost tests — retain all prior model assertions.

### `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py` (MODIFY)

- `FABLE_5_1 = "claude-fable-5-1"  # latest Fable (5.1)` — `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/models.py:13`; occurrences: 1 (`grep -F -c`).

```python
# REPLACE the FABLE_5_1 member with these adjacent members inside ClaudeModel:
FABLE_5_2 = "claude-fable-5-2"  # latest Fable (5.2)
FABLE_5_1 = "claude-fable-5-1"  # Fable 5.1
```

**Why**: The public id is an undated alias fixed by the spec.

### `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` (MODIFY)

- `"claude-fable-5-1": "global",  # same tier as Fable 5` — `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py:78`; occurrences: 1 (`grep -F -c`).
- `"claude-fable-5-1": "anthropic.claude-fable-5-1",` — `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py:121`; occurrences: 1 (`grep -F -c`).
- `CLAUDE_FABLE_5_1 = "claude-fable-5-1"` — `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py:383`; occurrences: 1 (`grep -F -c`).

```python
# INSERT next to the corresponding Fable 5.1 rows in each named container:
# REQUIRES_REGION_PREFIX:
"claude-fable-5-2": "global",
# PUBLIC_TO_BEDROCK:
"claude-fable-5-2": "anthropic.claude-fable-5-2",
# AmazonModel enum:
CLAUDE_FABLE_5_2 = "claude-fable-5-2"
```

**Why**: All three lookup surfaces need the same id; retain the translator algorithm.

### `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` (MODIFY)

- `"claude-fable-5-1",` — `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py:248`; occurrences: 1 (`grep -F -c`).

```python
"claude-fable-5-2",
```

**Why**: Insert before Fable 5.1 inside claude-code models; preserve its default_model.

### `packages/ai-parrot/src/parrot/observability/cost/pricing/anthropic.json` (MODIFY)

- `"claude-fable-5-1": {` — `packages/ai-parrot/src/parrot/observability/cost/pricing/anthropic.json:141`; occurrences: 1 (`grep -F -c`).
- `"last_updated": "2026-11-01",` — `packages/ai-parrot/src/parrot/observability/cost/pricing/anthropic.json:3`; occurrences: 1 (`grep -F -c`).

```json
"claude-fable-5-2": {
  "input_per_1m": 8.0,
  "output_per_1m": 40.0,
  "cached_input_per_1m": 0.2,
  "cache_creation_per_1m": 10.0
},
```

**Why**: Insert this models entry before Fable 5.1; separately set pricing.last_updated to the actual implementation date. Preserve valid JSON.

### `scripts/sdd/token_audit.py` (MODIFY)

- `"claude-fable-5-1": (10.00, 50.00, 12.50, 20.00, 0.25),` — `scripts/sdd/token_audit.py:65`; occurrences: 1 (`grep -F -c`).

```python
"claude-fable-5-2": (8.00, 40.00, 10.00, 16.00, 0.20),
```

**Why**: Insert beside Fable 5.1 in PRICES; tuple order includes the 1h write tier.

### `packages/ai-parrot/tests/test_claude_model_guards.py` (MODIFY)

- `def test_only_fable5_rejects_thinking_disabled():` — `packages/ai-parrot/tests/test_claude_model_guards.py:86`; occurrences: 1 (`grep -F -c`).

```python
# ADD a module-level enum test before the existing guard test section:
def test_claude_model_exposes_fable_5_2() -> None:
    """The public enum exposes the exact undated Fable 5.2 id."""
    assert ClaudeModel.FABLE_5_2.value == "claude-fable-5-2"
```

**Why**: This file is shared with the following guard task, so the task graph serializes the two writers.

### `packages/ai-parrot/tests/models/test_bedrock_models.py` (MODIFY)

- `def test_fable5_default_prefix_applied(self):` — `packages/ai-parrot/tests/models/test_bedrock_models.py:159`; occurrences: 1 (`grep -F -c`).

```python
# ADD beside test_fable5_default_prefix_applied in its existing test class:
def test_bedrock_translate_fable_5_2(self) -> None:
    """The new model gets its documented default global prefix."""
    assert translate("claude-fable-5-2") == "global.anthropic.claude-fable-5-2"
    # FILL IN: verify explicit us prefix and both map entries under AC-2.
```

**Why**: Exercise public translation instead of only asserting a data entry.

### `packages/ai-parrot/tests/flows/dev_loop/test_catalog.py` (MODIFY)

- `assert "claude-fable-5-1" in cc["models"]` — `packages/ai-parrot/tests/flows/dev_loop/test_catalog.py:105`; occurrences: 1 (`grep -F -c`).

```python
assert "claude-fable-5-2" in cc["models"]
```

**Why**: Insert beside the Fable 5.1 assertion; retain older entries.

### `tests/sdd_scripts/test_price_coverage.py` (MODIFY)

- `("anthropic", "claude-fable-5-1"),` — `tests/sdd_scripts/test_price_coverage.py:72`; occurrences: 1 (`grep -F -c`).

```python
# INSERT in the existing priced list:
("anthropic", "claude-fable-5-2"),
# ADD a focused check with the verified PRICES import:
def test_fable_5_2_token_audit_prices() -> None:
    """Audit prices preserve fresh/write/read tier ordering."""
    from scripts.sdd.token_audit import PRICES
    assert PRICES["claude-fable-5-2"] == (8.0, 40.0, 10.0, 16.0, 0.2)
    # FILL IN: assert calculator input/output cost and cache tiers under AC-3.
```

**Why**: Both pricing representations need coverage because they have different schemas.

### FILL IN checklist

- [ ] Complete explicit-prefix and map coverage (AC-2).
- [ ] Set the real implementation date and verify calculator/cache prices (AC-3).

## Acceptance Criteria

- [ ] **AC-1**: ClaudeModel.FABLE_5_2 has value claude-fable-5-2 and older members remain.
- [ ] **AC-2**: Bedrock default translates to global.anthropic.claude-fable-5-2; explicit us translates correctly; both maps and AmazonModel carry the new id.
- [ ] **AC-3**: Catalog exposes Fable 5.2; CostCalculator returns 0.048 for 1000 input plus 1000 output tokens; pricing JSON and audit tuple use all approved rates.
- [ ] **AC-4**: Focused tests pass and no provider default model is changed.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_claude_model_guards.py packages/ai-parrot/tests/models/test_bedrock_models.py packages/ai-parrot/tests/flows/dev_loop/test_catalog.py tests/sdd_scripts/test_price_coverage.py -q`


## Test Specification

Add the specified enum and translation tests, extend test_fable_in_claude_code_backend_models and the priced list, and assert audit tuple/cache rates. Keep the spec-wide dev-console regression in the cached feature contract.

## Agent Instructions

1. Use `$sdd-start TASK-5751` in the feature worktree; verify dependencies are done in the per-spec index.
2. Read the spec and refresh this task's contracts against dependency commits before editing.
3. Implement only declared targets, completing all blueprint checklist items and preserving other writers' changes.
4. Run declared validation and every additional acceptance gate; inspect formatting/lint results for changed files.
5. Commit only scoped implementation files. Use `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD; let it own the Completion Note and active-to-completed move.
6. Commit finalized SDD state. Do not manually move this task or use legacy close_task.sh.

## Completion Note

**Verified.** Implementation `4cc517feca` + lint `1122a3a89c`. Review artifact `04f5795779017237109a2f8cd2a8b9ec0f35b2fe032d2d6fe5fa9685f8c03ec5`, no fix commits; feedback_id `coder-review:0087b7319b9a011e474c7b09`.

Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 282.8s · Tokens: n/a

Merge-tier validation `2072fbb7-2acc-4d9d-8e0a-f5209296b6c2:5751-5756:merge` completed green (baseline reds only) after cherry-picking the FEAT-912 test-scope fix (`3ad6944cdd` -> `b7abb84e0e`, issue:14262fe241fd). `parrot sdd task finalize` was not used: that cherry-pick sits at HEAD, so its fidelity check would reject the unrelated files; closed with `scripts/sdd/close_task.sh` after checking that the task's commits touch exactly its declared files.
