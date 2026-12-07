# TASK-5951: Documentation — dataset context profiles

**Feature**: FEAT-949 — Dataset context profiles for AgentTalk
**Spec**: `sdd/specs/agenttalk-dataset-context-profiles.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5949, TASK-5950
**Assigned-to**: unassigned

---

## Context

Spec §10 (`docs.policy: required`). Frontend developers need the activation contract and operators need
to know how to declare contexts in an agent's `dataset_manager` configuration. This task writes the two
pages the spec lists and a small content test that keeps the page honest.

---

## Scope

- Create `wiki/tools/dataset-context-profiles.md` from `sdd/templates/techwiki-page.md`.
- Add an AgentTalk dataset-context section to `wiki/server/API_ENDPOINTS.md`, before `## Agents (NextStop)`.
- Append `test_dataset_context_profiles_docs_page` to `test_dataset_context_profiles.py` (a file already in the
  spec's Validation Contract).

**NOT in scope**: code changes; regenerating API reference pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/dataset-context-profiles.md` | CREATE | feature page |
| `wiki/server/API_ENDPOINTS.md` | MODIFY | AgentTalk dataset-context section |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | MODIFY | docs content test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pathlib import Path  # stdlib — the docs test reads the page from the repo root
import re                 # stdlib
```

### Existing Signatures to Use
```text
sdd/templates/techwiki-page.md          — frontmatter `title:` / `summary:`; sections Purpose, Public API,
                                          Configuration & Parameters, Usage Examples, Gotchas, Related
wiki/server/API_ENDPOINTS.md:78         — `## Agents (NextStop)` (occurrences: 1) ← insert the new section above it
wiki/tools/datasetmanager_design.md     — existing DatasetManager page to link under Related
Public API refs (techwiki `ref:` syntax, module.Class): parrot.tools.dataset_manager.config.DatasetManagerConfig,
  parrot.handlers.user_objects.UserObjectsHandler, parrot.handlers.user_objects.UnknownDatasetContextError,
  parrot.models.datasets.DatasetContextRequest, parrot.models.datasets.ExtraQuerySlug
```
Test file path → repo root: `Path(__file__).resolve().parents[4]`
(`packages/ai-parrot-server/tests/handlers/<file>` → handlers, tests, ai-parrot-server, packages, root).

### Does NOT Exist
- ~~an AgentTalk section in `wiki/server/API_ENDPOINTS.md`~~ — the page has none; add one
- ~~a `context` request key~~ — document `dataset_context` only
- ~~a listing endpoint for available contexts~~ — deferred in the spec; do not document one

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/tools/dataset-context-profiles.md", "action": "CREATE"},
    {"path": "wiki/server/API_ENDPOINTS.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- The page `title:` must contain no hyphen (a hyphenated title hides the page's refs from techwiki):
  use `title: Dataset Context Profiles`.
- Content must match the implementation, not the spec text: read the merged code of TASK-5946..5950 first.
- Cover: declaring `contexts` next to `datasources` (YAML/JSON example with two contexts of query-slug
  descriptors); context name rule (lowercase, starts with a letter); activation flow (`PATCH` body, response
  shape, `{"dataset_context": null}`); extra `query_slugs` (additive, max 20, never overwrite, scoped to the
  context); `POST` `dataset_context` override; `?dataset_context=` on the dataset endpoints; session keys;
  PBAC (`agent:chat` for dataset-only bodies); query slugs register lazily, `sql` descriptors fetch on
  activation; secrets in context descriptors are vaulted; frontend contract — one `session_id` per dashboard
  so conversation history does not mix contexts; stale profile after a config edit (next session).

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged code of the feature — *why*: the page documents behaviour, not intent.
2. Write the page from the template — *why*: techwiki expects its sections and frontmatter.
3. Add the API_ENDPOINTS section — *why*: spec §10 lists it as an update.
4. Append the docs test; run the Validation Commands and `parrot sdd techwiki check`.

### `wiki/tools/dataset-context-profiles.md` (CREATE)
```markdown
---
title: Dataset Context Profiles
summary: Switch a PandasAgent's dataset catalog per dashboard with server-declared dataset contexts (FEAT-949).
---

# Dataset Context Profiles

## Purpose
<!-- FILL IN: the dashboard problem (Verizon → Pokémon) and what a dataset context is — Key Constraints -->

## Public API
- [`DatasetManagerConfig`](ref:parrot.tools.dataset_manager.config.DatasetManagerConfig) — `contexts` field
- [`UserObjectsHandler`](ref:parrot.handlers.user_objects.UserObjectsHandler) — per-context session DatasetManagers
- [`UnknownDatasetContextError`](ref:parrot.handlers.user_objects.UnknownDatasetContextError) — 404 cause
- [`DatasetContextRequest`](ref:parrot.models.datasets.DatasetContextRequest) — PATCH payload
- [`ExtraQuerySlug`](ref:parrot.models.datasets.ExtraQuerySlug) — one extra slug

## Configuration & Parameters
<!-- FILL IN: `contexts` example, name rule, session keys, PBAC action -->

## Usage Examples
<!-- FILL IN: PATCH activate, PATCH with query_slugs, PATCH clear, POST with dataset_context,
     GET /api/v1/agents/datasets/{agent_id}?dataset_context=verizon — with response shapes -->

## Gotchas
<!-- FILL IN: lazy vs eager registration, one session_id per dashboard, stale profile, extra slugs not
     validated until fetched, PBAC filter sees loaded datasets only -->

## Related
- [DatasetManager walkthrough](datasetmanager_design.md) — the catalog this feature switches
- [API endpoints](../server/API_ENDPOINTS.md) — HTTP reference
```

### `wiki/server/API_ENDPOINTS.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '## Agents (NextStop)' wiki/server/API_ENDPOINTS.md) -->
<!-- BEFORE — insert above `## Agents (NextStop)` (verified: API_ENDPOINTS.md:78) -->
## AgentTalk — dataset contexts (FEAT-949)

<!-- FILL IN: PATCH /api/v1/agents/chat/{agent_id} keys `dataset_context` / `query_slugs` and response;
     POST key `dataset_context`; `?dataset_context=` on /api/v1/agents/datasets/{agent_id}; status codes
     400 / 403 / 404; link to ../tools/dataset-context-profiles.md -->
```

### `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` (MODIFY)
```python
# APPEND. Add imports: re, from pathlib import Path
_DOCS_PAGE = Path(__file__).resolve().parents[4] / "wiki" / "tools" / "dataset-context-profiles.md"


def test_dataset_context_profiles_docs_page() -> None:
    """The FEAT-949 wiki page exists, has a hyphen-free title and names the public contract."""
    assert _DOCS_PAGE.is_file()
    text = _DOCS_PAGE.read_text(encoding="utf-8")
    title = re.search(r'^title:\s*"?([^"\n]+)"?', text, re.M)
    assert title is not None
    assert "-" not in title.group(1)
    for symbol in (
        "DatasetManagerConfig",
        "UserObjectsHandler",
        "UnknownDatasetContextError",
        "DatasetContextRequest",
        "ExtraQuerySlug",
        "dataset_context",
        "query_slugs",
        "session_id",
    ):
        assert symbol in text
```

### FILL IN checklist
- [ ] page sections — every item in Key Constraints
- [ ] API_ENDPOINTS section

---

## Acceptance Criteria

- [ ] Both pages exist / are updated; `parrot sdd techwiki check --spec sdd/specs/agenttalk-dataset-context-profiles.spec.md --root .`
      reports no missing page for this spec.
- [ ] The docs test passes.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py::test_dataset_context_profiles_docs_page -q`

---

## Test Specification

`test_dataset_context_profiles_docs_page` (body in the blueprint above).

---

## Agent Instructions

1. Work in the feature worktree; TASK-5949 and TASK-5950 must be `done`.
2. Read the merged implementation; write the pages; run the Validation Commands and the techwiki check.
3. Commit only the listed files; close with `scripts/sdd/close_task.sh` from the worktree; fill in the Completion Note.

---

## Completion Note


- Task: TASK-5951
- Feature: agenttalk-dataset-context-profiles
- Implementation SHA: 2f7fdf6c2f070c714997d63b395d52e15afca418
- Closed at (UTC): 2026-12-04T01:43:33+00:00
- Fix commits: 2f7fdf6c2f070c714997d63b395d52e15afca418

| Metric | Value |
|---|---|
| validation_refs | 2 |
| fix_commits | 1 |
| coder_feedback_ids | coder-feedback:0e2d7d236c5548d3e7dfe4e5, coder-feedback:222d90c4129812f21be4b435 |
| delivery_note | Native coder reported auto mode refused its Bash calls, so it did not commit or test; the engine committed the declared files at coder_merge and validation ran through coder_run_validation. Docs page test was rerun directly after the review fix (1 passed). |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: n/a · Tokens: n/a |
