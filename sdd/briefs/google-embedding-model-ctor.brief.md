---
kind: brief
slug: google-embedding-model-ctor
key: google-embedding-model-ctor
base_branch: main
source:
  type: text
  ref: "Owner request 2026-12-14: GoogleEmbeddingModel cannot be constructed"
  url: null
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: '2026-12-14'
---

# Brief: GoogleEmbeddingModel cannot be constructed or used

## Problem

Owner request, 2026-12-14: `GoogleEmbeddingModel` is unusable. Building it raises

> TypeError: EmbeddingModel.__init__() missing 1 required positional argument: 'model_name'

both directly (`GoogleEmbeddingModel(model_name="gemini-embedding-001")`) and through
`EmbeddingRegistry.get_or_create_sync("gemini-embedding-001", "google")`. No ai-parrot consumer can use the
`google` embedding provider. One downstream application works around it with a private subclass that calls
`EmbeddingModel.__init__` itself.

## Root cause

`GoogleEmbeddingModel.__init__` (`packages/ai-parrot-embeddings/src/parrot/embeddings/google.py:17`) calls
`super().__init__(**kwargs)` without `model_name`, which is a required positional argument of
`EmbeddingModel.__init__` (`packages/ai-parrot/src/parrot/embeddings/base.py:20`). The OpenAI sibling passes it
(`packages/ai-parrot-embeddings/src/parrot/embeddings/openai.py:19`).

The constructor error hides a second defect: `encode()` reads `self.client` (`google.py:67-70`), but only
`_create_embedding()` assigns it (`google.py:35`), and nothing calls `_create_embedding()` before `encode()`.

## Research findings

Verified on `origin/main` (the embeddings sources are identical on `origin/dev`), with a fake `genai.Client`, no
network:

| # | Check | Result |
|---|---|---|
| 1 | Direct construction | `TypeError` (above) |
| 2 | Construction through `EmbeddingRegistry` | same `TypeError` |
| 3 | `encode()` with only the constructor fixed | `AttributeError: ... has no attribute 'client'` |
| 4 | `get_embedding_dimension()` after `output_dimensionality=768` | `None` (`base.py:25` sets `_dimension = None`) |
| 5 | OpenAI-style fix (`encode()` through `self.model`) with an explicit `api_key` | the client is built with the **configured** key, not the caller's |

Finding 5: `EmbeddingModel.model` (`base.py:51-90`) asks the registry for a *second* wrapper, built from
`self._kwargs`. `api_key` was popped from `kwargs` in the constructor, so it never reaches that wrapper.
`initialize_model()` (`base.py:136-159`) also stores a wrapper, not a raw client, in `_model`. The Google client
must therefore be owned by the instance and must not go through `self.model`.

Coverage: the only tests that name the class check that it can be imported
(`packages/ai-parrot-embeddings/tests/test_namespace_imports.py:14`) and map its name to a registry key
(`packages/ai-parrot/tests/embeddings/test_base_registry.py:81`). None constructs it.

Callers: `supported_embeddings` (`packages/ai-parrot/src/parrot/embeddings/__init__.py:19`) and the registry's
`_build_model` (`packages/ai-parrot/src/parrot/embeddings/registry.py:178`). There is no direct in-repo caller.

## Assumptions

No question was needed; research settled these:

- **Base is `main`**: the defect ships in the released 3.0.0.
- **The instance owns its client**, created lazily, for finding 5.
- **Subclasses that bypass the constructor keep working**: the downstream workaround calls
  `EmbeddingModel.__init__` and `_create_embedding()` directly, so `_client` needs a class-level default.
- **`embed_documents` batching and `task_type` are not part of this fix.**

Out of scope, recorded in the work ledger: the `EmbeddingRegistry` cache key ignores the requested output
dimension, so the second caller for the same model gets the first caller's dimension.

## Fix plan

- HOTFIX-google-embedding-model-ctor-1 — pass `model_name` to the base constructor, record the dimension, own a
  lazy client, and add the first tests that construct and use the class.

## Validation commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src pytest packages/ai-parrot-embeddings/tests/test_google_embedding_model.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src pytest packages/ai-parrot-embeddings/tests/test_namespace_imports.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src pytest packages/ai-parrot/tests/embeddings/test_base_registry.py -q`
