# TASK-6082: Documentation — llm-resilience-policy page, abstract-client update

**Feature**: FEAT-968 — Unified LLM resilience policy on AbstractBot (timeout, retry, fallback)
**Spec**: `sdd/specs/abstractbot-resilience-policy.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6075, TASK-6076, TASK-6077, TASK-6078, TASK-6080, TASK-6081
**Assigned-to**: unassigned

---

## Context

Spec §10 (`docs.policy: required`) and Module 10 (AC11). Documents what the other tasks built.

---

## Scope

**Ladder**: M10 R7 · `wiki/bots/features/` exists; `wiki/clients/abstract-client.md` exists · prose only

- Create `wiki/bots/features/llm-resilience-policy.md` from `sdd/templates/techwiki-page.md`: how to declare
  `resilience` (class attr and kwarg), what each part does and where it is enforced, order of defence
  (client retries → client same-provider fallback → bot deadline bounds both → bot cross-provider fallback),
  streaming limits (first chunk only), the cancellation gotcha (deadline cancels a running tool; secondary may
  re-run it — size `timeout` for the whole tool loop), the shared-instance gotcha, worst case `2 × timeout`,
  and a migration note for `ModelSwitchingMixin` users.
- Update `wiki/clients/abstract-client.md`: `retry_policy`, `_retry_call`, and how each provider maps the
  policy (OpenAI tenacity + `with_options(max_retries=0)`; Anthropic `_retry_call` on a no-retry view;
  Google own loop fed by policy, no jitter; Bedrock `_retry_call` on the no-retry client; budgeted paths untouched).

**NOT in scope**: code changes.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/features/llm-resilience-policy.md` | CREATE | New page |
| `wiki/clients/abstract-client.md` | MODIFY | `retry_policy` section |
| `packages/ai-parrot/tests/bots/test_resilience_docs.py` | CREATE | Documentation contract test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.models import LLMRetryPolicy, ResiliencePolicy   # created by TASK-6074
```

### Existing Signatures to Use
```markdown
wiki/clients/abstract-client.md — sections (verified at 046725e3ac):
  :58 `## Public API` · :115 `### Concrete helpers on the base class` · :158 `## Configuration & Parameters`
  :257 `## Gotchas` · :283 `## Related`
sdd/templates/techwiki-page.md — frontmatter title/summary; sections Purpose, Public API, Configuration & Parameters,
  Usage Examples, Gotchas, Related; API links use `ref:parrot.module.Symbol`
```

### Does NOT Exist
- ~~`wiki/bots/features/llm-resilience-policy.md`~~ — this task creates it
- ~~`LLMTimeoutError`~~ — never document it; the deadline raises built-in `TimeoutError`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/bots/features/llm-resilience-policy.md", "action": "CREATE"},
    {"path": "wiki/clients/abstract-client.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_resilience_docs.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged code of TASK-6074..6081 — *why*: document what shipped, not the spec's intent (note any deviation recorded in their Completion Notes).
2. Write the new page from the template — *why*: `parrot sdd techwiki check` validates structure.
3. Add a `### Retry policy (FEAT-968)` subsection under `## Configuration & Parameters` of `abstract-client.md` and a line under `## Related` linking the new page.
4. Run the techwiki check.

### `wiki/bots/features/llm-resilience-policy.md` (CREATE)
```markdown
---
title: "LLM resilience policy (timeout, retry, fallback)"
summary: "Declare one ResiliencePolicy on a bot to bound, retry and fail over its LLM calls."
---

# LLM resilience policy (timeout, retry, fallback)

## Purpose
<!-- FILL IN -->

## Public API
- [`ResiliencePolicy`](ref:parrot.clients.models.ResiliencePolicy) — what a bot declares
- [`LLMRetryPolicy`](ref:parrot.clients.models.LLMRetryPolicy) — retry/backoff handed to clients
- [`AbstractBot.execute_llm_call`](ref:parrot.bots.abstract.AbstractBot.execute_llm_call) — deadline + cross-provider fallback
- [`AbstractBot.execute_llm_stream`](ref:parrot.bots.abstract.AbstractBot.execute_llm_stream) — first-chunk guard

## Configuration & Parameters
<!-- FILL IN: table of the four parts, where each is enforced, defaults -->

## Usage Examples
<!-- FILL IN: SupportAgent class-attr example and resilience={"timeout": 60} kwarg example from spec §2 -->

## Gotchas
<!-- FILL IN: cancellation of running tools, per-attempt (not per-HTTP) deadline, 2 × timeout, shared instance,
     Anthropic streaming 'Streaming failed' chunk does not trigger fallback, budgeted paths keep one attempt -->

## Related
- [AbstractClient](../../clients/abstract-client.md) — how each provider applies `retry_policy`
```

### `packages/ai-parrot/tests/bots/test_resilience_docs.py` (CREATE)
```python
"""FEAT-968 documentation contract: the §10 pages exist and name the shipped symbols."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]  # FILL IN: confirm depth reaches the repo root (wiki/ lives there)
PAGE = ROOT / "wiki/bots/features/llm-resilience-policy.md"
CLIENT_PAGE = ROOT / "wiki/clients/abstract-client.md"


def test_resilience_page_exists_with_sections():
    text = PAGE.read_text()
    for heading in ("## Purpose", "## Public API", "## Configuration & Parameters", "## Usage Examples", "## Gotchas"):
        assert heading in text
    for symbol in ("ResiliencePolicy", "LLMRetryPolicy", "execute_llm_stream", "TimeoutError", "ModelSwitchingMixin"):
        assert symbol in text


def test_abstract_client_page_documents_retry_policy():
    text = CLIENT_PAGE.read_text()
    for symbol in ("retry_policy", "_retry_call"):
        assert symbol in text
```

### FILL IN checklist
- [ ] every `<!-- FILL IN -->` section, consistent with shipped code
- [ ] repo-root depth in the test

---

## Acceptance Criteria

- [ ] AC11: both pages exist; `parrot sdd techwiki check` passes for the spec

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_resilience_docs.py -q`

The techwiki check is not a registered test runner; run it by hand as well:
`parrot sdd techwiki check --spec sdd/specs/abstractbot-resilience-policy.spec.md --root .`

---

## Test Specification

`test_resilience_docs.py` (above) plus the manual techwiki check.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug abstractbot-resilience-policy --feature-id FEAT-968`.
2. All dependencies must be `done`.
3. Write, run the check, commit only listed files.
4. `parrot sdd task close TASK-6082 abstractbot-resilience-policy verified`; fill the Completion Note.

---

## Completion Note

Docs written from the shipped code (not the spec). The Gotchas page records the secondary fallback_model caveat from TASK-6079 (ESCALATE there). Test root is found by walking parents to the dir containing wiki/ (fixed depth would be fragile in a worktree). pytest test_resilience_docs.py 2 passed; parrot sdd techwiki check: 'Docs: required — ok'. No new ESCALATE.
