# HOTFIX-google-embedding-model-ctor-1: Make GoogleEmbeddingModel constructible and usable

**Feature**: google-embedding-model-ctor — GoogleEmbeddingModel cannot be constructed or used
**Spec**: `sdd/briefs/google-embedding-model-ctor.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: owner request 2026-12-14

---

## Context

`GoogleEmbeddingModel` raises `TypeError` on construction, and would raise `AttributeError` on the first `encode()`
if it did not. This task fixes both, reports the output dimension, and adds the first tests that use the class.

## Scope

1. In `packages/ai-parrot-embeddings/src/parrot/embeddings/google.py`, class `GoogleEmbeddingModel`:
   - add a class attribute `_client: Any = None`;
   - `__init__`: call `super().__init__(model_name=model_name or type(self).model_name, **kwargs)`, and **after**
     it set `self._dimension = output_dimensionality` (the base constructor resets it to `None`);
   - `_create_embedding`: return `genai.Client(api_key=self.api_key)` without assigning `self.client`;
   - add a read-only property `client` that creates the client on first use through
     `self._create_embedding(model_name=self.model_name)`, stores it in `self._client` and returns it;
   - `encode()`: keep using `self.client`; when `self._dimension` is not set, record the length of the first
     returned vector, as `OpenAIEmbeddingModel.encode` does.
2. Create `packages/ai-parrot-embeddings/tests/test_google_embedding_model.py` (see Test Specification).

**NOT in scope**: `base.py`, `registry.py`, `openai.py`, request batching, `task_type`, the model catalog, other
embedding backends, any file outside this repository.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-embeddings/src/parrot/embeddings/google.py` | MODIFY | constructor, lazy client, dimension |
| `packages/ai-parrot-embeddings/tests/test_google_embedding_model.py` | CREATE | offline tests with a fake client |

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/main, 2026-12-14)

- `packages/ai-parrot-embeddings/src/parrot/embeddings/google.py:7` — `class GoogleEmbeddingModel(EmbeddingModel):`
- `packages/ai-parrot-embeddings/src/parrot/embeddings/google.py:12` —
  `def __init__(self, model_name: str = None, output_dimensionality: int = None, **kwargs):`
- `packages/ai-parrot-embeddings/src/parrot/embeddings/google.py:17` — `super().__init__(**kwargs)`
- `packages/ai-parrot-embeddings/src/parrot/embeddings/google.py:35` —
  `self.client = genai.Client(api_key=self.api_key)`
- `packages/ai-parrot-embeddings/src/parrot/embeddings/google.py:67` — `if hasattr(self.client, 'aio'):`
- `packages/ai-parrot/src/parrot/embeddings/base.py:20` — `def __init__(self, model_name: str, **kwargs):`
- `packages/ai-parrot/src/parrot/embeddings/base.py:25` — `self._dimension = None`
- `packages/ai-parrot/src/parrot/embeddings/base.py:133` — `def get_embedding_dimension(self) -> int:`
- `packages/ai-parrot-embeddings/src/parrot/embeddings/openai.py:19` —
  `super().__init__(model_name=self.model_name, **kwargs)`
- `packages/ai-parrot/src/parrot/embeddings/registry.py:355` — `def get_or_create_sync(`
- `from parrot.embeddings.registry import EmbeddingRegistry` — `EmbeddingRegistry.instance()` (line 104), `.clear()`
  (line 447).

### Does NOT Exist

- No `GoogleEmbeddingModel._client` and no `client` property today; this task adds them.
- `EmbeddingModel` has no `client` attribute.

## Implementation Notes

- Do **not** route `encode()` through `self.model`: the base property asks the registry for another wrapper, which
  does not receive an explicit `api_key`, so requests would silently use the configured key.
- `_client` needs the class-level default: existing subclasses call `EmbeddingModel.__init__` directly and never run
  this constructor.
- `from google import genai` stays inside `_create_embedding` (lazy import).
- Keep the diff minimal: no reformatting of unrelated lines.

## Acceptance Criteria

- [ ] **AC-1**: `GoogleEmbeddingModel()` and `GoogleEmbeddingModel(model_name="gemini-embedding-001")` build without
      error; `model_name` is `"gemini-embedding-001"` in both.
- [ ] **AC-2**: `EmbeddingRegistry.get_or_create_sync("gemini-embedding-001", "google")` returns a
      `GoogleEmbeddingModel`.
- [ ] **AC-3**: `encode()`, `embed_query()` and `embed_documents()` work on a fresh instance with no prior
      `_create_embedding()` or `initialize_model()` call, and also after `await initialize_model()`.
- [ ] **AC-4**: With `api_key="X"`, the client used by `encode()` was built with `"X"`. The client is built once per
      instance, and not before its first use.
- [ ] **AC-5**: `get_embedding_dimension()` returns `output_dimensionality` when given, and the length of the returned
      vectors after the first `encode()` otherwise.
- [ ] **AC-6**: With `output_dimensionality=768`, the request carries that value and the returned vectors have norm 1.
- [ ] **AC-7**: A subclass whose `__init__` sets `api_key` and `output_dimensionality`, calls
      `EmbeddingModel.__init__(self, name)` and then `self._create_embedding()` can still `encode()`.
- [ ] **AC-8**: `ruff check` passes on both files; the two existing test files below pass unchanged.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src pytest packages/ai-parrot-embeddings/tests/test_google_embedding_model.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src pytest packages/ai-parrot-embeddings/tests/test_namespace_imports.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src pytest packages/ai-parrot/tests/embeddings/test_base_registry.py -q`

## Test Specification

`packages/ai-parrot-embeddings/tests/test_google_embedding_model.py`, offline. Start with
`pytest.importorskip("google.genai")`. A fixture replaces `google.genai.Client` with a fake that records each
`api_key` and each `embed_content` call, and returns `[3.0, 4.0]` per text; it also clears the registry singleton
before and after the test.

- `test_constructs_with_and_without_model_name` — AC-1.
- `test_registry_builds_google_model` — AC-2.
- `test_encode_on_a_fresh_instance` / `test_encode_after_initialize_model` — AC-3.
- `test_explicit_api_key_reaches_the_client` / `test_client_is_lazy_and_built_once` — AC-4.
- `test_dimension_from_argument_and_from_response` — AC-5.
- `test_reduced_dimension_is_requested_and_normalised` — expects `[0.6, 0.8]` — AC-6.
- `test_subclass_that_bypasses_the_constructor` — AC-7.

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing.
2. `ruff check --fix` on the two files; run the validation commands.
3. Commit only the two listed files:
   `fix(google-embedding-model-ctor): HOTFIX-google-embedding-model-ctor-1 — make GoogleEmbeddingModel usable`.

## Completion Note

Implemented by seat kimi-k3 (nova, us.moonshotai.kimi-k3), 1 attempt, 0 retries, 137s, 536k in / 5k out tokens.
Commits: fb9e19c75a (fix), cdba2a5a27 (engine lint autofix), merge 1a833c5c1b.
Files: `packages/ai-parrot-embeddings/src/parrot/embeddings/google.py` (modified), `packages/ai-parrot-embeddings/tests/test_google_embedding_model.py` (created).
Validation: merge-tier green — test_google_embedding_model.py + test_namespace_imports.py (26 passed) and the base/registry group (9 passed).
Review: zero corrections, recorded with coder_record_review (feedback_id coder-review:51c22ff9ef554b9b0735201d).
Note: the lint autofix also stripped trailing whitespace on three blank lines in google.py (no behaviour change).
