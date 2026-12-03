# TASK-5922: `NotifyConfig` — importable, env-driven async-notify configuration

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4 (goal G6). Today every HITL agent hand-writes a `_notify_cfg()` dict from the `HITL_SMTP_*`
variables. `from parrot.human.actions.notify import NotifyConfig` must give a ready-to-use config whose defaults
come from the environment, and `NotifyAction` must accept it. The manager (TASK-5924) keeps one
`NotifyAction(notify_cfg=NotifyConfig)` per policy; the config may hold SMTP credentials, so `repr` hides them.

---

## Scope

**Ladder**: R7 · reuses the `NotifyBackend.__init__` keyword set (verified: `actions/backends/notify_provider.py:62`) and `navconfig.config` · est. 55 LOC

- Add `NotifyConfig(BaseModel)` with env-driven default factories (navconfig imported lazily inside them) and `backend_kwargs()`.
- Widen `NotifyAction.__init__(notify_cfg=...)` to `Optional[Union[Dict[str, Any], NotifyConfig]]`; convert a `NotifyConfig` with `backend_kwargs()`.
- Create `tests/human/actions/test_notify_config.py`.

**NOT in scope**: per-policy registration in the manager (TASK-5924); any change to `NotifyBackend` or `EmailBackend`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/actions/notify.py` | MODIFY | `NotifyConfig` + `NotifyAction` accepts it |
| `packages/ai-parrot/tests/human/actions/test_notify_config.py` | CREATE | M4 unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from typing import Any, Dict, Optional          # verified: actions/notify.py:11 (extend with Union)
from pydantic import BaseModel, Field           # add to actions/notify.py (pydantic v2 is the project model layer)
from navconfig import config                    # import INSIDE the default factories only (lazy) — usage verified in the local agent: config.get(key, fallback=...), config.getboolean(key, fallback=...)
from parrot.human.actions.notify import NotifyAction   # verified: actions/notify.py:22
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/actions/notify.py
class NotifyAction(EscalationAction):                     # line 22
    def __init__(self, *, email_cfg: Optional[Dict[str, Any]] = None,
                 webhook_cfg: Optional[Dict[str, Any]] = None,
                 notify_cfg: Optional[Dict[str, Any]] = None) -> None:   # line 47; notify_cfg at line 52
        self._notify_cfg: Dict[str, Any] = notify_cfg or {}             # line 56
    def _get_backend(self, kind: str):                    # line 60 — NotifyBackend(**self._notify_cfg) at line 75
# packages/ai-parrot/src/parrot/human/actions/backends/notify_provider.py
class NotifyBackend(ActionBackend):
    def __init__(self, *, default_provider: str = "email", default_from: Optional[str] = None,
                 provider_options: Optional[Dict[str, Any]] = None) -> None:   # line 62
```
Environment keys and fallbacks (spec §3 Module 4, same as the current agent's `_notify_cfg`):
`HITL_NOTIFY_PROVIDER`→`"email"`, `HITL_SMTP_FROM`→`"parrot-hitl@parrot.local"`, `HITL_SMTP_HOST`→`"localhost"`,
`HITL_SMTP_PORT`→`25` (int), `HITL_SMTP_USERNAME`→`None`, `HITL_SMTP_PASSWORD`→`None`,
`HITL_SMTP_STARTTLS`→`False` (bool, key `use_tls`), `HITL_SMTP_SSL`→`False` (bool, key `use_ssl`).

### Does NOT Exist
- ~~`parrot.human.actions.notify.NotifyConfig`~~ — created here
- ~~`EXPENSE_NOTIFY_PROVIDER`~~ — the agent-specific variable is replaced by `HITL_NOTIFY_PROVIDER`
- ~~a module-level `from navconfig import config` in `actions/notify.py`~~ — must stay lazy (spec §7)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/actions/notify.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/actions/test_notify_config.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/actions/notify.py#NotifyAction",
    "sym:packages/ai-parrot/src/parrot/human/actions/backends/notify_provider.py#NotifyBackend"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- navconfig is read when the instance is created (default factories), never at module import — `parrot/human/__init__.py`
  documents why HITL modules stay import-light.
- `config.get(..., fallback=25)` returns a **string** when the variable is set — coerce the port with `int(...)`.
- Explicit constructor arguments win over the environment (pydantic default factories only run for missing fields).
- `provider_options` is `Field(repr=False)` so credentials never appear in logs.

---

## Implementation Blueprint

### Steps (in order)
1. Add `Union` to the typing import and `from pydantic import BaseModel, Field` — *why*: model + widened parameter.
2. Insert the private env helpers and `NotifyConfig` above `class NotifyAction` — *why*: the action references the class.
3. Widen `notify_cfg` and normalise it in `__init__` — *why*: AC14, dict behaviour unchanged (AC28).
4. Write the tests — *why*: spec §4 M4 rows, AC13, AC14.

### `packages/ai-parrot/src/parrot/human/actions/notify.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^from typing import Any, Dict, Optional$' actions/notify.py)
# REPLACE line 11 with the two lines:
from typing import Any, Dict, Optional, Union

from pydantic import BaseModel, Field

# BEFORE — insert above `class NotifyAction(EscalationAction):` (verified: actions/notify.py:22, occurrences: 1)
def _env_provider() -> str:
    """``HITL_NOTIFY_PROVIDER`` (default ``"email"``), read lazily through navconfig."""
    from navconfig import config  # lazy: keep this module import-light

    return str(config.get("HITL_NOTIFY_PROVIDER", fallback="email"))


def _env_from() -> Optional[str]:
    """``HITL_SMTP_FROM`` (default ``"parrot-hitl@parrot.local"``)."""
    from navconfig import config

    return config.get("HITL_SMTP_FROM", fallback="parrot-hitl@parrot.local")


def _env_provider_options() -> Dict[str, Any]:
    """SMTP options for the async-notify email provider from the ``HITL_SMTP_*`` variables."""
    from navconfig import config

    return {
        # FILL IN: hostname/port/username/password/use_tls/use_ssl from HITL_SMTP_HOST/PORT/USERNAME/PASSWORD/
        #   STARTTLS/SSL with the fallbacks listed in the Codebase Contract; int() the port,
        #   config.getboolean for the two flags — bounded by spec §3 Module 4
    }


class NotifyConfig(BaseModel):
    """Ready-to-use configuration for the async-notify backend.

    Defaults are read from the environment through ``navconfig.config`` when the instance is
    created (navconfig is imported inside the default factories, never at module import):
    ``HITL_NOTIFY_PROVIDER`` (``"email"``), ``HITL_SMTP_FROM`` (``"parrot-hitl@parrot.local"``),
    and ``provider_options`` = ``hostname`` ``HITL_SMTP_HOST`` (``"localhost"``), ``port``
    ``HITL_SMTP_PORT`` (``25``), ``username`` ``HITL_SMTP_USERNAME``, ``password``
    ``HITL_SMTP_PASSWORD``, ``use_tls`` ``HITL_SMTP_STARTTLS`` (``False``), ``use_ssl``
    ``HITL_SMTP_SSL`` (``False``). ``repr`` hides ``provider_options``. Explicit arguments win.
    """

    default_provider: str = Field(default_factory=_env_provider)
    default_from: Optional[str] = Field(default_factory=_env_from)
    provider_options: Dict[str, Any] = Field(default_factory=_env_provider_options, repr=False)

    def backend_kwargs(self) -> Dict[str, Any]:
        """The three fields as the keyword dict ``NotifyBackend(**kwargs)`` takes."""
        return {
            "default_provider": self.default_provider,
            "default_from": self.default_from,
            "provider_options": dict(self.provider_options),
        }

# occurrences: 1 (verified: grep -c '        notify_cfg: Optional\[Dict\[str, Any\]\] = None,' actions/notify.py) — line 52
# REPLACE that parameter line with:
        notify_cfg: Optional[Union[Dict[str, Any], NotifyConfig]] = None,
# occurrences: 1 (verified: grep -c 'self._notify_cfg: Dict\[str, Any\] = notify_cfg or {}' actions/notify.py) — line 56
# REPLACE that line with:
        if isinstance(notify_cfg, NotifyConfig):
            notify_cfg = notify_cfg.backend_kwargs()
        self._notify_cfg: Dict[str, Any] = notify_cfg or {}
```
Also extend the class docstring's `notify_cfg` entry: "a dict or a :class:`NotifyConfig`".
**Why this shape**: spec §3 Module 4 skeleton. Converting in `__init__` keeps `_get_backend` untouched, so the
dict path is byte-for-byte the current behaviour (AC28).

### `packages/ai-parrot/tests/human/actions/test_notify_config.py` (CREATE)
```python
"""FEAT-940 Module 4: NotifyConfig env defaults and NotifyAction acceptance."""
from __future__ import annotations

import pytest

from parrot.human.actions.notify import NotifyAction, NotifyConfig


def test_notify_config_env_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Defaults come from the environment; explicit args win; repr hides provider_options."""
    monkeypatch.setenv("HITL_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("HITL_SMTP_PORT", "587")
    monkeypatch.setenv("HITL_SMTP_PASSWORD", "s3cret")
    monkeypatch.setenv("HITL_SMTP_STARTTLS", "true")
    monkeypatch.delenv("HITL_NOTIFY_PROVIDER", raising=False)
    cfg = NotifyConfig()
    # FILL IN: default_provider == "email"; provider_options hostname/port(int 587)/use_tls True;
    #   NotifyConfig(default_provider="ses").default_provider == "ses";
    #   "s3cret" not in repr(cfg) — set explicitly every key you assert (a developer's env file may define others)


def test_notify_action_accepts_config_and_dict() -> None:
    """AC14: a NotifyConfig and the equivalent dict build the same backend kwargs."""
    cfg = NotifyConfig(default_provider="email", default_from="a@x.com",
                       provider_options={"hostname": "h", "port": 25})
    # FILL IN: NotifyAction(notify_cfg=cfg)._notify_cfg == NotifyAction(notify_cfg=cfg.backend_kwargs())._notify_cfg;
    #   NotifyAction()._notify_cfg == {} (unchanged default)
```

### FILL IN checklist
- [ ] `_env_provider_options` — six keys, fallbacks and coercions; bounded by spec §3 Module 4
- [ ] both test bodies — bounded by spec §4 M4 rows, AC13–AC14

---

## Acceptance Criteria

- [ ] AC13: `from parrot.human.actions.notify import NotifyConfig` works and `NotifyConfig()` is usable with no arguments
- [ ] AC14: `NotifyAction(notify_cfg=...)` accepts a `NotifyConfig` or a dict
- [ ] AC28: existing `NotifyAction(notify_cfg={...})` calls behave as before — `test_notify_action.py` and `test_backend_notify.py` pass
- [ ] `repr(NotifyConfig())` does not show `provider_options`
- [ ] `ruff check` clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/actions/test_notify_config.py -q`
- `pytest packages/ai-parrot/tests/human/actions/test_notify_action.py -q`
- `pytest packages/ai-parrot/tests/human/actions/test_backend_notify.py -q`

---

## Test Specification

See the CREATE block above (two tests).

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§3 Module 4, §5 AC13–AC14) and check `Depends-on` in the per-spec index.
3. Verify the Codebase Contract before writing code; fix a stale entry in this file first.
4. Mark the task `in-progress`, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5922 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task with no corrections.
Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 220s · Tokens: n/a
Review: coder-review:8324e2595afef29a910ad27d

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 128 passed,
0 failed, 1 skipped; the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.
