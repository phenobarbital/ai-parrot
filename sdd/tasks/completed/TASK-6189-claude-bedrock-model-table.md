# TASK-6189: Claude rows of the Amazon model tables match Anthropic's Bedrock table; us. default, overridable

**Feature**: FEAT-964 — Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat
**Spec**: `sdd/specs/amazon-ergo-code-seat.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6047
**Assigned-to**: agent:sdd-fix:862d2031
**Discovered-from**: `issue:5c0fef9e18b8`

---

## Context

Filed by `/sdd-fix issue:5c0fef9e18b8`. The user chose to fold the fix into FEAT-964, because FEAT-964 edits the same
tables (TASK-6047 added the Ergo rows; a later commit switched Ergo's default to `us.`) and has not merged yet.

The Claude rows of `PUBLIC_TO_BEDROCK` / `REQUIRES_REGION_PREFIX` / `AmazonModel` disagree with Anthropic's Bedrock
"API model IDs" table (https://platform.claude.com/docs/en/build-with-claude/claude-on-amazon-bedrock-legacy, read
2026-12-07) and with live calls:

1. Opus 5, Sonnet 5 and Fable 5/5.1/5.2 default to `global.` with the comment "no regional profile". The docs list `us.`
   profiles for all of them. The project's Bedrock key (`AWS_NOVA_API_KEY`, us-east-2) gets 403 on every
   `global.anthropic.*` profile and 200 on `us.anthropic.claude-opus-5` / `-sonnet-5` / `-opus-5-5` / `-haiku-5-5`.
2. Opus 5.5, Opus 4.8, Opus 4.7, Sonnet 5.5 and Haiku 5.5 have no rows.
3. The two Claude 4.6 rows hold guessed ids (`...-4-6-20260115-v1:0`). The docs give `anthropic.claude-opus-4-6-v1` and
   `anthropic.claude-sonnet-4-6`.

User decision (2026-12-07): every Claude model whose docs row lists a `us.` profile defaults to `us.`, and a
process-wide setting (an env var) can switch the default, e.g. to `global` (no price premium; regional profiles cost
10% more on Claude 4.5+).

---

## Scope

- `PUBLIC_TO_BEDROCK`: add `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`, `claude-opus-4-8`,
  `claude-opus-4-7`. Replace the two 4.6 ids with the documented ones. Drop the "Bedrock IDs TBD" comment.
- `REQUIRES_REGION_PREFIX`: every documented Claude row (dated aliases included) defaults to `"us"`.
- New `REGION_PREFIX_PROFILES` (public id → the prefixes that model publishes, from the docs table; Ergo and Llama 4
  from their existing comments). Keys equal `REQUIRES_REGION_PREFIX`.
- New env var `BEDROCK_REGION_PREFIX` (`REGION_PREFIX_ENV`), read from `os.environ` (navconfig exports `env/.env`
  into it; `models.py` stays import-light because the coder-seat benchmark loads it standalone). Precedence:
  explicit `region_prefix` argument > `BEDROCK_REGION_PREFIX` when the model publishes that prefix > table default.
  An unknown value is ignored with one warning per distinct value.
- `_REGION_PREFIXES` gains `jp.` (in the docs table), so `jp.`-prefixed ids are treated as already resolved.
- `AmazonModel`: matching members.
- Tests: `TestClaudeBedrockTable` and `TestRegionPrefixOverride` in `tests/models/test_bedrock_models.py`; update the
  expectations that pinned the old `global.` / bare defaults (both translator suites and
  `test_bedrock_converse.py::test_model_id_translated`); add the new models to the live matrix list.
- Wiki: `nova-backend.md` Fable row and one paragraph on the default and the env var.

**NOT in scope**: Claude Mythos rows (limited availability, not in the issue); retiring the Sonnet 4 / 3.7 / 3.5 Haiku
rows (absent from the docs table, left untouched and outside the allowlist); any change to the clients' own
`region_prefix` parameters.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | MODIFY | tables, profiles, env override |
| `packages/ai-parrot/tests/models/test_bedrock_models.py` | MODIFY | new classes, updated defaults |
| `packages/ai-parrot/tests/test_bedrock_models.py` | MODIFY | expectations of the TASK-1514 suite |
| `packages/ai-parrot/tests/clients/test_bedrock_converse.py` | MODIFY | `test_model_id_translated` expects `us.` |
| `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py` | MODIFY | new models in `CONVERSE_MODELS` |
| `wiki/sdd-tooling/dev_loop/nova-backend.md` | MODIFY | Fable row, default-prefix paragraph |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.amazon.models import (  # test_bedrock_models.py
    AmazonModel, PUBLIC_TO_BEDROCK, REQUIRES_REGION_PREFIX, _is_bedrock_id, translate,
)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py @ d2dea23151
def translate(public_id: str, region_prefix: str | None = None) -> str:
def _repair_unprefixed_id(model_id: str, region_prefix: str | None) -> str | None:  # branch (b) reads the default
def _public_ids_for(bedrock_id: str) -> list[str]:
```
Callers that pass no `region_prefix` and therefore see the new default: `BedrockConverseClient._translate_model`
(`bedrock.py:432`) and the Anthropic `BedrockBackend` (`backends.py:180`). Nova Sonic/Canvas call
`translate(..., region_prefix=None)` with models outside the allowlist, so they are unaffected.

### Does NOT Exist
- ~~`anthropic.claude-opus-4-6-20260115-v1:0`~~, ~~`anthropic.claude-sonnet-4-6-20260115-v1:0`~~: guessed ids.
- ~~an `apac.` Claude profile~~: the docs table has no `apac` column.

---

## Acceptance Criteria

- [x] AC1: every documented Claude row maps to the documented base id and translates to `us.<base id>` with the env var unset.
- [x] AC2: `BEDROCK_REGION_PREFIX=global` gives `global.` for models that publish it (Opus 5, Opus 5.5, Ergo) and keeps `us.` for Opus 4.1 and Llama 4 Maverick. An explicit `region_prefix` beats it, and an unknown value is ignored with a warning.
- [x] AC3: `REGION_PREFIX_PROFILES` covers exactly the allowlist, and each default is in its set.
- [x] AC4: the feature's test contract passes, `ruff check` is clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/models/test_bedrock_models.py packages/ai-parrot/tests/test_bedrock_models.py packages/ai-parrot/tests/clients/test_bedrock_converse.py tests/benchmarks/test_coder_seat_compare.py -q`

---

## Completion Note


- Task: TASK-6189
- Feature: amazon-ergo-code-seat
- Implementation SHA: 66e3240f0c
- Closed at (UTC): 2026-12-07T17:24:05+00:00
- Discovered-from: `issue:5c0fef9e18b8` (closed by `/sdd-fix` with `--resolved-by task:TASK-6189`)
- Built by `/sdd-fix` (actor `agent:sdd-fix:862d2031`) in a baseline tree at the FEAT-964 tip `d2dea23151`, then
  fast-forwarded into the feature worktree.

Validation (PYTHONPATH = every `packages/*/src` of the baseline tree):
- the Validation Commands: 158 passed; the same three translator/converse files with `BEDROCK_REGION_PREFIX=global`
  exported: 136 passed (the autouse fixtures pin the table defaults).
- the feature test contract (`test_nova_dispatcher.py`, `test_nova_clamping.py`, `sdd_coder/test_roster.py`,
  `test_price_coverage.py`, `test_coder_seat_compare.py`): all passed.
- every `tests/clients/*` file matching bedrock/anthropic/nova/amazon/mantle (live matrix excluded): the only failure the
  change introduced was `test_bedrock_converse.py::test_model_id_translated` (it pinned the bare
  `anthropic.claude-sonnet-4-5-...` id), updated to the new `us.` default. Five other failures fail identically without
  the change (environment: `us-east-2` region in env, a max_tokens floor, a pyproject extra, a Nova frame) and are out
  of scope.
- `packages/ai-parrot-client-anthropic/tests/unit` plus the dev_flow partner/model-plan and dev_loop mantle suites:
  207 passed.
- `ruff check` and `black --check -l 120` clean on the changed Python files.

Notes:
- Behavior change by design (user decision): a public Claude 4.x id, or its bare Bedrock base id
  (`anthropic.claude-sonnet-4-5-20250929-v1:0`), now resolves to the `us.` profile instead of the bare id, which the
  docs say fails with HTTP 400 in most regions. Rows the docs table no longer lists (Sonnet 4, 3.7 Sonnet, 3.5 Haiku)
  are unchanged and stay outside the allowlist.
- `BEDROCK_REGION_PREFIX` is read from `os.environ`, not `navconfig.config`, so `models.py` keeps no import side effects
  (the coder-seat benchmark loads it standalone); navconfig exports `env/.env` into the process environment.

**Follow-up 2026-12-07 — retired end-of-life models** (operator request; commit cf63ba6072):
- A sweep of every `PUBLIC_TO_BEDROCK` id through Converse (us-east-1 and us-east-2) found seven ids Bedrock answers with
  "This model version has reached the end of its life": Claude Sonnet 4 (20250514), Claude 3.7 Sonnet, Claude 3.5 Haiku,
  Nova Sonic v1, Nova Premier, Nova Canvas, Nova Reel. This supersedes the note above that kept the three Claude rows.
- They left `PUBLIC_TO_BEDROCK` and `AmazonModel` for a `RETIRED_MODELS` registry (AWS lifecycle-table EOL dates; none
  names a replacement). `translate()` raises `RetiredModelError` for any form of a retired id, and the three Amazon
  clients publish the registry as `deprecated_models`.
- Nova Canvas/Reel stay the generation defaults so `generate_image`/`video_generation` fail before any S3 or Bedrock call
  (operator choice over deleting the feature).
- Validation: the affected suites 205 passed / 36 skipped; the 104 Amazon, Nova, Bedrock, voice and price-coverage test
  files 1343 passed, 9 failed — the same 9 fail identically on a baseline of 3e14fd25dd (environment and voice tests,
  none touching the retired models). `ruff check` and `black --check -l 120` clean.
