# TASK-6376: Add Nova and Mantle live scenarios with offline evidence checks

**Feature**: FEAT-1015 — Amazon Bedrock fixes — bounded tool loops, botocore key auth, live Nova E2E
**Spec**: `sdd/specs/amazon-bedrock-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6374, TASK-6375
**Assigned-to**: unassigned

## Context

Implement spec §3 M4 and §4 L1–L5, including AC10–12,22–24. Passing evidence must demonstrate real execution, genuine bearer authentication and only explicitly allowlisted availability skips.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py:48` real_llm gate and credential preflight only (not its classifier); bearer isolation from `test_bedrock_credentials.py:117–136`; no existing live tool-loop test · est. 0 non-test LOC

Create the declared live module and offline contract module. Cover four Nova text models and Mantle openai.gpt-oss-120b. Keep AWS calls gated; offline contract tests must neither inherit real_llm markers nor make inference requests. The later host run supplies live acceptance evidence; skipped worker collection is not live success.

**Parallel**: true
**Parallelism notes**: Consumes max_iterations, synthesis marker and bounded ask/resume behavior from TASK-6374 (bedrock.py, including TASK-6373 token fix) and TASK-6375 (openai_base.py and nova/mantle.py). Owns only the two new live/offline test files; no shared conftest or environment mutation.

**NOT in scope**: files outside the declared table; dependency changes; stream behavior changes;
new provider defaults outside this spec; implementing another task's deliverable.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` | CREATE | Gated L1–L5 live scenarios and private evidence helpers |
| `packages/ai-parrot/tests/clients/test_bedrock_nova_live_contract.py` | CREATE | Offline classifier, bearer isolation and evidence tests |

## Codebase Contract (Anti-Hallucination)

Verified against dev during task authoring on 2026-12-11; production edit anchors
match the approved spec. Re-read all target anchors after dependencies land.

### Verified Imports
```python
from __future__ import annotations
import asyncio  # stdlib; wait_for gives each call a 120-second deadline
import os  # stdlib; explicit opt-in gate and configuration
from importlib.metadata import version  # stdlib; compare numeric botocore version
import pytest  # declared dependency; MonkeyPatch available
from parrot.clients.amazon.bedrock import BedrockConverseClient  # bedrock.py:2552
from parrot.clients.amazon.nova.mantle import BedrockMantleClient  # mantle.py:36
from parrot.models.basic import ToolCall  # models/basic.py:23
from parrot.tools.decorators import tool  # decorators.py:59
from types import SimpleNamespace  # stdlib; offline provider error doubles
```
The offline module may import only these new sibling helpers after creating the live
module, under pytest's existing sibling-module import convention:
```python
from test_bedrock_nova_live_e2e import (
    _assert_failing_tool_evidence, _is_model_unavailable, _make_key_auth_client,
)
```
### Existing Signatures to Use
- `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py:252–267`: explicit `aws_bearer_token`, `region`,
  optional static credentials/profile; :336–350 falls back to AWS_CREDENTIALS["bedrock"].
  Isolate that map even when no aws_id is supplied.
- At :376: `async get_client(self) -> Any`; :737: `async close(self) -> None`;
  :891: `_sdk_accepts_cache_point(self) -> bool`.
- Opened SDK client exposes `meta.config.signature_version` (credential test :117–136).
- `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py:225–230`: four Nova public names; Mantle's model at `nova/mantle.py:103`.
- `ToolCall` requires `id: str`, `name: str`, `arguments: Dict[str, Any]`;
  optional `result`, `error: Optional[str]`, `execution_time`.
- `tool(_func=None, *, name=None, description=None, schema=None, auto_register=False, ...)`
  at `packages/ai-parrot/src/parrot/tools/decorators.py:59`; async tool functions are supported.
- `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py:72–118`: credential preflight conventions;
  :164–185 uses client lifecycle plus explicit finally-close.
- `packages/ai-parrot/tests/conftest.py:41–46` skips real_llm when the environment
  variable is absent. Its current truthiness check alone is not an exact "=1" gate:
  add the exact module-local skipif below without editing conftest.
### Does NOT Exist
- Either new test module, or a real_llm gate in the Amazon satellite tests.
- A Nova model on the verified Mantle model list; use the declared GPT-OSS leg.
- A safe reusable classifier in the live matrix: its broad ValidationException
  handling must not be imported or copied.
- Live success evidence from collection-only, empty failing-tool lists or SigV4 requests.


## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/clients/test_bedrock_nova_live_contract.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseClient",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase._sdk_accepts_cache_point",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase.get_client",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py#BedrockMantleClient",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#ToolCall",
    "sym:packages/ai-parrot/src/parrot/tools/decorators.py#tool",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase.__init__",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#BedrockConverseBase.close"
  ]
}
```

## Implementation Notes

Use the approved spec's §2 and §7 as the behavior contract. Keep changes confined
to the declared files and preserve unrelated edits. Use the existing environment;
never modify the shared .venv, manifests or lockfile. New functions require types
and docstrings. Format modified Python with black (120 columns), then run ruff.
Log verification under artifacts/logs/. Blueprint FILL IN markers are planning
instructions only; no unfinished placeholders may remain in implementation files.

## Implementation Blueprint

### Steps (in order)

1. Create private evidence helpers with fail-closed classification — malformed requests and authentication failures must never become availability skips.
2. Build L1/L2 tools and parameterized Nova scenarios with 120-second per-call deadlines — a count of tool calls is not necessarily a count of tool rounds.
3. Implement isolated L3 bearer construction and L4 cache assertions, plus Mantle L5 — each scenario must demonstrate its own required path.
4. Create offline tests for every classifier branch, credential masking and failing-tool evidence — these tests must run without AWS access and without live markers.
5. Verify offline execution and live collection/skips in the worker — a host later runs the overlay/live command and records AC11 evidence before feature completion.

### `packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` (CREATE)
```python
"""Gated FEAT-1015 live proof for Nova Converse and Bedrock Mantle."""
from __future__ import annotations

import asyncio
import os
from importlib.metadata import version

import pytest

from parrot.clients.amazon.bedrock import BedrockConverseClient
from parrot.clients.amazon.nova.mantle import BedrockMantleClient
from parrot.models.basic import ToolCall
from parrot.tools.decorators import tool

pytestmark = [
    pytest.mark.real_llm,
    pytest.mark.asyncio,
    pytest.mark.skipif(os.environ.get("PARROT_TEST_REAL_LLM") != "1", reason="Requires PARROT_TEST_REAL_LLM=1"),
]
NOVA_MODELS = ("nova-pro", "nova-lite", "nova-micro", "nova-2-lite")
MANTLE_MODEL = "openai.gpt-oss-120b"

def _is_model_unavailable(exc: Exception) -> bool:
    """Accept only the structured code/status and model-message allowlist."""
    # FILL IN: §4 allowlist below; never inspect str(exc), URL or request body.
    raise NotImplementedError

def _make_key_auth_client(
    monkeypatch: pytest.MonkeyPatch, *, api_key: str, region: str
) -> BedrockConverseClient:
    """Isolate profile resolution and construct an explicit unopened bearer client."""
    monkeypatch.setattr("parrot.clients.amazon.bedrock.AWS_CREDENTIALS", {})
    return BedrockConverseClient(aws_bearer_token=api_key, region=region)


def _assert_failing_tool_evidence(tool_calls: list[ToolCall]) -> None:
    """Require executed read_segments calls with doc_id-not-found errors."""
    # FILL IN: reject empty, wrong-name, successful and unrelated-error calls.
    raise NotImplementedError


@tool
async def next_clue(step: int) -> str:
    """Return a clue and require the next step."""
    return f"Clue {step}; call next_clue again with step {step + 1}."


@tool
async def read_segments(doc_id: str) -> str:
    """Read segments for the requested document."""
    raise ValueError("doc_id not found")


@pytest.mark.parametrize("model", NOVA_MODELS)
async def test_answer_at_max_iterations(model: str) -> None:
    """L1: exactly three tool rounds, five requests, nonempty synthesis and marker."""
    # FILL IN: normal lifecycle, request-scoped tool, wait_for(..., timeout=120).
    raise NotImplementedError

@pytest.mark.parametrize("model", NOVA_MODELS)
async def test_failing_tool_is_bounded(model: str) -> None:
    """L2: require actual failing-tool evidence within three rounds/five requests."""
    # FILL IN: read_segments tool, evidence helper and AC24; close in finally.
    raise NotImplementedError

async def test_key_auth_current_botocore(monkeypatch: pytest.MonkeyPatch) -> None:
    """L3: prove the isolated key signs a request on current botocore."""
    # FILL IN: version/key gate, SDK bearer assertion before inference; AC23.
    raise NotImplementedError

@pytest.mark.parametrize("model", NOVA_MODELS)
async def test_prompt_cache_accepted(model: str) -> None:
    """L4: two identical cache-enabled requests yield positive cache tokens."""
    # FILL IN: SDK gate, above-minimum system prompt and cache counters.
    raise NotImplementedError

async def test_mantle_answer_at_max_iterations() -> None:
    """L5: Mantle returns nonempty marked synthesis after three tool rounds."""
    # FILL IN: next_clue, configured region, max_iterations=3 and cleanup.
    raise NotImplementedError
```
**Why**: module marks gate test collection while direct helper imports remain usable
offline. Explicit "=1" also rejects accidental values such as "0". The only new
runtime surface is test-local; production classes are unchanged.

### `packages/ai-parrot/tests/clients/test_bedrock_nova_live_contract.py` (CREATE)
```python
"""Offline checks for FEAT-1015 live-test evidence; never invoke AWS inference."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from parrot.models.basic import ToolCall
from test_bedrock_nova_live_e2e import (
    _assert_failing_tool_evidence,
    _is_model_unavailable,
    _make_key_auth_client,
)


def test_live_unavailability_classifier() -> None:
    """Only allowlisted structured provider errors may skip a model."""
    # FILL IN: both wires' positive cases and all negative cases below.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_live_key_auth_isolated_from_profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    """Explicit bearer remains selected over profiles and ambient SigV4 credentials."""
    # FILL IN: seed profile/static env; construct with dummy key; open SDK locally.
    # Assert static attributes None and meta.config.signature_version == "bearer".
    # Never call ask or any AWS operation; close in finally and restore monkeypatch.
    raise NotImplementedError


def test_live_failure_evidence_requires_execution() -> None:
    """Empty, unrelated or successful tool evidence cannot pass L2."""
    # FILL IN: exercise each rejection and valid recorded ToolCall list; AC24.
    raise NotImplementedError
```
**Why**: imported helper functions do not transfer the live module's pytestmark to
this module. SDK construction for the auth assertion must not dispatch inference.

### FILL IN checklist
- [ ] Structured code/status-plus-message classifier and exhaustive offline cases.
- [ ] L1–L5 bodies, credential/version preflight, exact gate, client cleanup and deadlines.
- [ ] L2 executed-round evidence, not raw tool-call count; nonempty expected errors.
- [ ] SDK bearer assertion before L3 inference; L4 two requests and token counters.
- [ ] Save worker collection/offline logs; record pending host run accurately.


## Acceptance Criteria

- [ ] Live cases are collected and skipped unless PARROT_TEST_REAL_LLM=1; each call has a 120-second timeout and closes its client (AC10).
- [ ] L1 covers all four Nova names at N=3: nonempty answer, marker true, exactly 3 executed rounds and usage.extra_usage.rounds=5; L5 verifies nonempty marked Mantle synthesis.
- [ ] L2 requires at least one actual read_segments call with doc_id-not-found error on every recorded call; <=3 executed rounds and <=5 requests; a direct answer without execution fails (AC24).
- [ ] Classifier returns true only for Converse AccessDeniedException or ResourceNotFoundException, or Mantle 403/404, paired with the §4 model-specific message evidence. Every ValidationException, generic status, unrelated resource, bad credentials, DNS, timeout, malformed/unknown error fails (AC22).
- [ ] L3 version/key preflight, isolated AWS_CREDENTIALS, explicit bearer key/region, all resolved static credentials None, then opened SDK signature bearer before inference. Offline test uses a dummy key with no inference (AC23).
- [ ] L4 uses prompt_cache=True, an above-minimum system prompt and two identical calls, requiring positive read/write cache tokens; skip only if SDK lacks cachePoint. Evidence-backed per-model xfail is allowed only as §7 describes.
- [ ] Host live evidence must use a scratch overlay with aioboto3==15.5.0, aiobotocore==2.25.1 and botocore>=1.40.61, never alter shared .venv; log artifacts/logs/feat-1015-live-e2e.txt and summarize results before feature closeout (AC11/12).

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_bedrock_nova_live_contract.py -q`

## Test Specification

**Allowlist, exactly as spec §4:** Converse reads `exc.response["Error"]["Code"]` and
`["Message"]`; Mantle reads structured `status_code` and provider message.
AccessDeniedException / 403 requires "model" plus one of "access denied",
"not authorized", "don't have access"; ResourceNotFoundException / 404 requires
"model" plus "not found" or "does not exist". Compare case-insensitively. Missing
structured fields return false. Skip reasons record model, region, code/status and
provider message only, with no credential data.

L2 measures rounds through existing response usage/events, not list length (multiple
calls can occur per round); preserve each recorded error before asserting evidence.
L3 numeric botocore comparison must not compare version strings lexicographically.
Use configured credential/region resolution; the spec verified its key in us-east-2.
Do not convert generic auth failures in another region into model skips.

**Worker verification:** with PARROT_TEST_REAL_LLM unset, run the live module to
verify collection and skips in addition to the registered offline validation command.
Do not put the live module into the cached Validation Contract.

**Host handoff:** use the spec §7 overlay recipe with both changed source roots on
PYTHONPATH, enable PARROT_TEST_REAL_LLM=1, and run only
`packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` with verbose skip reasons. Record
AC11 as pending until this actual run is attached; worker skip results do not meet it.

## Agent Instructions

1. Implement in the feature worktree provisioned by
   `parrot sdd worktree ensure --slug amazon-bedrock-fixes --feature-id FEAT-1015`.
2. Read the spec and confirm dependencies are done in
   `sdd/tasks/index/amazon-bedrock-fixes.json`.
3. Reverify the Codebase Contract and anchors before editing. Refresh any stale
   delegation packet first; do not invent signatures or broaden file ownership.
4. Update this task's index status to in-progress with its start timestamp.
5. Apply the blueprint and complete its checklist; preserve the non-goals.
6. Run the task validation commands and applicable lint/format checks, saving logs.
7. Commit only declared implementation files.
8. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD. Let it write the Completion Note and move the
   task; do not manually move the task or claim unrun checks passed.
9. Inspect and commit only this task's SDD completion state.

## Completion Note


- Task: TASK-6376
- Feature: amazon-bedrock-fixes
- Implementation SHA: 037d6cb1daa0ec29f2dad4e89c97c889b70c0f6f
- Closed at (UTC): 2026-12-12T01:22:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 (salvaged) · Duration: 314s · Tokens: 4097110/15867 |
