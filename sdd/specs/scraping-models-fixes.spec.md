---
jira: NAV-11035
type: feature
base_branch: dev
projects: [ai-parrot-tools]
tags: [scraping, authenticate, pydantic, bugfix]
docs:
  policy: none
---

# Feature Specification: Typed `Authenticate.custom_steps` in the Scraping Models

**Feature ID**: FEAT-1088
**Date**: 2026-12-27
**Author**: Jesus Lara
**Status**: approved
**Target version**: next patch

Ledger issue: `issue:9e04199b55a8` (group `fixgroup:ac2b86c2031d`, discovered from `task:TASK-6815`).

---

## 1. Motivation & Business Requirements

### Problem Statement

`Authenticate.custom_steps` (`packages/ai-parrot-tools/src/parrot_tools/scraping/models.py:514`) is typed
`Optional[List[BrowserAction]]`. Pydantic therefore validates every dict step against the base class: the subclass
fields are dropped without an error, and any `action` value is accepted. Reproduced on `dev` (`70599d54cf`):

- A `loop` step parses to `BrowserAction(name='', action='loop', ...)`; `exec_loop` then reads
  `loop_action.start_index` and fails, so `exec_authenticate` returns `False` before any step runs.
- Every other dict step is affected too: a `click` step loses its `selector`.
- `{"action": "bogus"}` is accepted, so `ScrapingPlan.validate_steps()` does not report it.

All dict entry points share the defect: the `Authenticate(...)` constructor, `ScrapingStep.from_dict` and
`BrowserActionTypeAdapter`. Only already-built action instances work, which is what the existing tests use.
`Loop.actions` and `Conditional.actions_if_true/_false` are typed with the `ActionList` union and do not have it.

### Goals
- G1: A dict step in `Authenticate.custom_steps` resolves to its concrete `BrowserAction` subclass with all its
  fields, at every nesting level, from the constructor, `ScrapingStep.from_dict` and `BrowserActionTypeAdapter`.
- G2: An invalid dict step (unknown `action`, missing `action`, missing required field) raises
  `pydantic.ValidationError`, as it does in `Loop.actions`.
- G3: The browsing catalog's loop cap and literal-password lint apply to steps nested in `custom_steps`.

### Non-Goals (explicitly out of scope)
- Changing `Loop`, `Conditional`, `ScrapingStep.from_dict` or the executor.
- Making `lint_literal_credentials` look inside nested steps (`models.py:865`).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:fd3fbc46a2a1fd360f8c4e8032f0ca851261652098561c3c4457ab75536f4bc1 evaluation_digest=sha256:3f542fe2d4f17aa8fecfd4b91a61aaa08893319f7b4e0641a095530ef12245dd rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Change the annotation of `Authenticate.custom_steps` from `Optional[List[BrowserAction]]` to
`Optional[List["ActionList"]]`, the discriminated union that `Loop` and `Conditional` already use. The forward
reference needs no new wiring: the module already calls `Authenticate.model_rebuild()` after `ActionList` is defined
and builds `BrowserActionTypeAdapter` after that. Action instances stay valid input, as do `None` and `[]`.

### Component Diagram
```
dict step ──→ Authenticate.custom_steps: List[ActionList] ──→ Loop / Click / ... instance
                                                                    │
                     _authenticate_via_custom_steps ──→ _dispatch_step (unchanged)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `ActionList` | uses | Same union as `Loop.actions`; discriminated on `action`. |
| `_authenticate_via_custom_steps` | unchanged | Receives concrete actions instead of base-class instances. |
| `ScrapingPlan.validate_steps` | unchanged | Now reports invalid `custom_steps` entries through the adapter. |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Typed custom_steps | R6 | `ActionList` — verified: `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py:717`; `Authenticate.model_rebuild()` — verified: `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py:760` | G1, G2, AC 1-3 | one changed annotation | ~1 |

Totals: 1 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 0 · deferred 0 · est. new LOC 1

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Typed custom_steps | no | `Optional[List["ActionList"]]` | One line plus tests; a packet costs more than it saves |

### Module 1: Typed custom_steps
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py`
- **Responsibility**: Validate `Authenticate.custom_steps` entries against the `ActionList` union.
- **Depends on**: existing `ActionList`
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-tools/src/parrot_tools/scraping/models.py (modifies :514)
  class Authenticate(BrowserAction):  # verified: models.py:486
      custom_steps: Optional[List["ActionList"]] = Field(
          default=None, description="Custom action sequence for complex authentication"
      )
  ```

---

### Module 2: Catalog walkers cover custom_steps
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/browsing/templating.py`
- **Responsibility**: Add `"custom_steps"` to `_NESTED_KEYS`, so `validate_loop_bounds` and
  `find_literal_credentials` walk it. Added after code review (`issue:9af801477ea5`): once G1 is in place,
  a loop in `custom_steps` runs, and it was not capped.
- **Depends on**: Module 1

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_nested_loop_keeps_subclass_fields` | Module 1 | A loop step with a nested click keeps `start_index` and `selector` through the constructor, `from_dict` and the type adapter |
| `test_invalid_custom_step_is_rejected` | Module 1 | Unknown action, missing required field and missing `action` raise `ValidationError` |
| `test_strict_rejects_excess_loop_in_custom_steps` | Module 2 | An over-cap loop in `custom_steps` is rejected at save time |
| `test_non_strict_clamps_loop_in_custom_steps` | Module 2 | The same loop is clamped at run time |
| `test_flags_authenticate_nested_in_custom_steps` | Module 2 | A literal password in a nested `authenticate` is flagged, without echoing it |

### Integration Tests
| Test | Description |
|---|---|
| `test_nested_loop_runs_through_dispatcher` | `_dispatch_step` runs an `authenticate` step whose `custom_steps` hold a 2-iteration loop; the click runs twice |

### Validation Contract

tests:
- packages/ai-parrot-tools/tests/scraping/test_session_actions_auth.py
- packages/ai-parrot-tools/tests/scraping/test_credential_channel_wiring.py
- packages/ai-parrot-tools/tests/scraping/test_advanced_actions.py
- tests/tools/browsing/test_templating.py
markers: none

## 5. Acceptance Criteria

- [ ] AC 1: Dict steps in `Authenticate.custom_steps` become concrete action instances with all their fields, from all three entry points.
- [ ] AC 2: Invalid dict steps in `custom_steps` raise `pydantic.ValidationError`.
- [ ] AC 3: An `authenticate` step with a loop in `custom_steps` runs to completion through `_dispatch_step`.
- [ ] AC 6: A loop or literal password inside `custom_steps` is treated by the catalog walkers like one in `Loop.actions`.
- [ ] AC 4: The Validation Contract files pass and `ruff check` is clean on the modified files.
- [ ] AC 5: No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot_tools.scraping.executor import _dispatch_step  # verified: executor.py:268
from parrot_tools.scraping.models import (  # verified: models.py:48,393,403,486,689,769,805
    Authenticate, BrowserActionTypeAdapter, Click, GetCookies, Loop, ScrapingStep, SetCookies,
)
from pydantic import ValidationError
```

### Existing Class Signatures
```python
# packages/ai-parrot-tools/src/parrot_tools/scraping/models.py
class Authenticate(BrowserAction):  # line 486
    custom_steps: Optional[List[BrowserAction]]  # line 514
class Loop(BrowserAction):  # line 689
    actions: List["ActionList"]
    start_index: int
ActionList = Annotated[Union[...], Field(discriminator="action")]  # line 717
BrowserActionUnion = ActionList  # line 756
Authenticate.model_rebuild()  # line 760
BrowserActionTypeAdapter: TypeAdapter[Any] = TypeAdapter(BrowserActionUnion)  # line 769
class ScrapingStep:  # line 805
    action: BrowserAction
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScrapingStep": ...

# packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py
async def _dispatch_step(driver, step, base_url, timeout, step_extracted, *, credential_resolver=None, channel=None) -> bool: ...  # line 268
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `Authenticate.custom_steps` | `ActionList` | field annotation | `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py:717` |

### Does NOT Exist (Anti-Hallucination)
- ~~a `field_validator` on `Authenticate.custom_steps`~~ — none exists and none is needed
- ~~`ACTION_MAP` lookup for nested `custom_steps` in `ScrapingStep.from_dict`~~ — `from_dict` only recurses for `loop`

### Edit Sites (Blueprint Anchors)

Verified against: `07cb353eda`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/scraping/models.py` | MODIFY | `    custom_steps: Optional[List[BrowserAction]] = Field(` | `models.py:514` | 1 |
| `packages/ai-parrot-tools/tests/scraping/test_session_actions_auth.py` | MODIFY | `from parrot_tools.scraping.models import Authenticate, GetCookies, SetCookies` | `test_session_actions_auth.py:9` | 1 |
| `packages/ai-parrot-tools/tests/scraping/test_session_actions_auth.py` | MODIFY | `class TestCookies:` | `test_session_actions_auth.py:107` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/browsing/templating.py` | MODIFY | `_NESTED_KEYS = ("actions", "actions_if_true", "actions_if_false")` | `templating.py:23` | 1 |
| `tests/tools/browsing/test_templating.py` | MODIFY | `    def test_broker_based_auth_is_clean(self):` | `test_templating.py` | 1 |
| `tests/tools/browsing/test_templating.py` | MODIFY | `    def test_nested_loops_checked(self):` | `test_templating.py` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Annotate exactly as `Loop.actions` does (`List["ActionList"]`, quoted forward reference).

### Known Risks / Gotchas
- **Behaviour change**: `custom_steps` entries without an `action` key, or with an unknown one, used to be accepted and
  then failed at run time. They now fail at parse time. This matches `Loop` and `Conditional`.
- Run tests in the worktree with `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src`; without it the shared
  venv imports the main checkout.
- FEAT-1087 is being implemented in parallel and edits scraping code. At authoring time its branch had no commit touching
  `models.py`.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:fd3fbc46a2a1fd360f8c4e8032f0ca851261652098561c3c4457ab75536f4bc1 evaluation_digest=sha256:3f542fe2d4f17aa8fecfd4b91a61aaa08893319f7b4e0641a095530ef12245dd rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/525705008328/scratchpad/dev-clone/sdd/specs/scraping-models-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: tools
- Unmapped tags: authenticate, bugfix, pydantic, scraping
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "authenticate",
      "bugfix",
      "pydantic",
      "scraping"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/525705008328/scratchpad/dev-clone/sdd/specs/scraping-models-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:3f542fe2d4f17aa8fecfd4b91a61aaa08893319f7b4e0641a095530ef12245dd",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:fd3fbc46a2a1fd360f8c4e8032f0ca851261652098561c3c4457ab75536f4bc1",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; the spec comes from a ledger issue)

---

## 10. Documentation

- **Policy**: `none` — bug fix; no wiki page describes `custom_steps`.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-27 | Jesus Lara | Initial draft from `issue:9e04199b55a8` |
| 0.2 | 2026-12-27 | Jesus Lara | Add Module 2 (`templating.py`) from code review, `issue:9af801477ea5` |
