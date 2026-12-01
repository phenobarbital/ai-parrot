# TASK-5776: Read Message Batch results in the shape the API returns

**Feature**: FEAT-911 — Anthropic SDK upgrade and Claude Fable 5.2 in AnthropicClient
**Spec**: `sdd/specs/anthropic-upgrade.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-5753, TASK-5754
**Assigned-to**: unassigned
**Discovered-from**: `issue:840f39f93116`

## Context

Ledger follow-up `issue:840f39f93116` (major, found by the FEAT-911 worker after its review fixes).
`AnthropicClient.batch_ask` parses each results line as `batch_result["response"]["body"]`. The SDK type
for a results line, `MessageBatchIndividualResponse`, has `custom_id` and `result`, a discriminated union
on `type`: `succeeded` (holding `message: Message`), `errored`, `canceled` or `expired`. So every
successful line falls into the "unexpected format" branch. It comes back as a raw dict instead of an
`AIMessage`, and the refusal annotation added by TASK-5754 and `8a24cc8482` never runs on it.

The download in front of the parser has a second problem. With the default `use_session=False`,
`self.session` is `None`, so `results_url` is fetched by a bare `aiohttp.ClientSession()` with no
`x-api-key`/`anthropic-version` headers. The SDK's own `messages.batches.results(batch_id)` downloads
the file through the authenticated client and decodes each line into the typed model, so it fixes both.

## Scope

- Replace the hand-rolled `results_url` download and JSONL parse in `batch_ask` with
  `await self.client.messages.batches.results(batch_id)`, iterated with `async for`.
- `succeeded` → `AIMessageFactory.from_claude(response=result.message.model_dump(), ...)`, then
  `_annotate_response`, with `metadata["custom_id"]` set, because results may arrive out of request order.
- `errored` / `canceled` / `expired` → keep the existing fallback (return the dumped line as a dict),
  plus one warning per such line.
- Keep `RuntimeError("No results URL provided in batch status")` for an ended batch without `results_url`.
- Drop the `json_decoder` import; this parse was its only use.
- Document the result order and `custom_id` in `wiki/clients/anthropic-client.md` (Gotchas).

**NOT in scope**: polling/backoff changes, a typed error model for failed batch lines, `claude_agent.py`'s
`batch_ask` (unsupported there), Bedrock batches, live API tests.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `batch_ask` result retrieval and parsing |
| `packages/ai-parrot-client-anthropic/tests/unit/test_sdk_dispatch.py` | MODIFY | Batch result tests built from the SDK type |
| `wiki/clients/anthropic-client.md` | MODIFY | Gotcha on result order and `custom_id` |

## Codebase Contract (Anti-Hallucination)

Verified against `8a24cc8482` on `feat-FEAT-911-anthropic-upgrade`, 2026-12-01, installed SDK 2.6.0.

### Verified Imports

```python
from anthropic.types.messages import MessageBatchIndividualResponse  # anthropic 2.6.0
from parrot.clients.anthropic import AnthropicClient
from parrot.clients.base import BatchRequest
from parrot.models.responses import AIMessage  # responses.py
```

### Existing Signatures to Use

- `AnthropicClient.batch_ask(self, requests: List[BatchRequest], context_1m: bool = False) -> List[AIMessage]` — `client.py:1446`.
- `AnthropicClient._annotate_response(self, ai_message, response, *, requested_model=None) -> AIMessage` — `client.py:531`.
- `AsyncBatches.results(self, message_batch_id: str, *, ...) -> AsyncJSONLDecoder[MessageBatchIndividualResponse]` —
  `anthropic/resources/messages/batches.py:834`; it retrieves the batch, raises `AnthropicError` without a
  `results_url`, and GETs it through the authenticated client.
- `MessageBatchSucceededResult(message: Message, type: "succeeded")`, `MessageBatchErroredResult(error, type)`,
  `MessageBatchCanceledResult(type)`, `MessageBatchExpiredResult(type)`.
- `AIMessage.metadata: Dict[str, Any] = Field(default_factory=dict)` — `responses.py:195`.

### Does NOT Exist

- A `response.body` key on a batch results line.
- An `x-api-key` header on the temporary `aiohttp.ClientSession()` the old code created.

## Acceptance Criteria

- [x] **AC-1**: A `succeeded` line becomes an `AIMessage` with the message text, the served model and
  `metadata["custom_id"]`.
- [x] **AC-2**: A refused `succeeded` line carries `metadata["refusal"]`, the same as `ask()`.
- [x] **AC-3**: `errored` and `expired` lines are returned as the dumped line dict, each with one warning.
- [x] **AC-4**: An ended batch without `results_url` still raises `RuntimeError` and never calls `results()`.
- [x] **AC-5**: Results come from `messages.batches.results(batch_id)`; no unauthenticated aiohttp download remains.
- [x] **AC-6**: The tests build their fixtures with `MessageBatchIndividualResponse.model_validate` and use no network.

## Validation Commands

- `pytest packages/ai-parrot-client-anthropic/tests/unit/test_sdk_dispatch.py -q`

## Test Specification

`test_batch_ask_reads_sdk_batch_results` (AC-1, AC-3, AC-5), `test_batch_ask_annotates_refused_batch_results`
(AC-2), `test_batch_ask_without_results_url_raises` (AC-4). Mutation check: against the pre-fix `client.py`,
the first two must fail.

## Agent Instructions

Implemented by hand from `/sdd-fix issue:840f39f93116` in a baseline tree at `8a24cc8482`, then cherry-picked
onto the live feature branch. Close with `scripts/sdd/close_task.sh TASK-5776 anthropic-upgrade verified`.

## Completion Note

- Task: TASK-5776
- Feature: anthropic-upgrade
- Implementation SHA: cb0f852f3d
- Closed at (UTC): 2026-12-01T01:01:57+00:00
- Fix commits: none
- Resolves: `issue:840f39f93116` (claimed by `/sdd-fix`)

Implemented as specified. `batch_ask` now iterates `await self.client.messages.batches.results(batch_id)`.
Succeeded lines go through `from_claude` + `_annotate_response` and carry `metadata["custom_id"]`. Other
result types stay dumped dicts, each with a warning. The `json_decoder` import is gone.

Validation:
- `pytest packages/ai-parrot-client-anthropic/tests/unit/test_sdk_dispatch.py -q`: 14 passed.
- `pytest packages/ai-parrot-client-anthropic/tests/unit/ tests/clients/test_anthropic*.py
  tests/clients/test_client_fallback.py -q`: 138 passed, 1 skipped.
- Mutation check: with the pre-fix `client.py`, `test_batch_ask_reads_sdk_batch_results` and
  `test_batch_ask_annotates_refused_batch_results` fail (the old code tried an unauthenticated download).
- `ruff check` and `black --check -l 120` are clean on the changed Python files.

Not verified against the live Message Batches API.
