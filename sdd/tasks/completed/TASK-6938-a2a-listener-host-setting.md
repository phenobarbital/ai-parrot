# TASK-6938: Add the dedicated-listener host setting to A2AAgentConfig

**Feature**: FEAT-1102 — A2A caller isolation and terminal task integrity
**Spec**: `sdd/specs/transport-lifecycle.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2 (Integration mounts), configuration half. A dedicated A2A port is bound to `0.0.0.0` today
(`packages/ai-parrot-integrations/src/parrot/integrations/manager.py`, `web.TCPSite(runner, "0.0.0.0", config.port)`).
The config needs an explicit bind address that defaults to loopback. TASK-6940 uses the field.

**Private work.** This feature is under coordinated disclosure (advisory GHSA-chw9-6998-pjgr). Commit only in
this repository; never push to, or open a pull request on, any other remote.

---

## Scope

**Ladder**: R7 · reuses `_wire_a2a_security` (`packages/ai-parrot-integrations/src/parrot/integrations/manager.py:579`) · est. 45 LOC (module total, shared with TASK-6940)

- Add `host: str = "127.0.0.1"` as the LAST field of `A2AAgentConfig`.
- `from_dict` reads an explicit `host` and raises `ValueError` for a blank or invalid bind value. Accepted:
  an IP literal (IPv4 or IPv6). Anything else, including host names and empty strings, is rejected.
- Tests.

**NOT in scope**: using the field when binding, mount validation (TASK-6940); `MSAgentIntegrationConfig`.

---

## Files to Create / Modify

| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py` | MODIFY | `host` field and its validation |
| `tests/integrations/test_a2a_config.py` | MODIFY | Tests for default, explicit and invalid hosts |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.integrations.a2a.models import A2AAgentConfig   # models.py:10
import ipaddress                                             # standard library; not yet imported in models.py
```

### Existing Signatures to Use

```python
# packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py:10  (a @dataclass)
class A2AAgentConfig:
    name: str
    chatbot_id: str
    kind: str = "a2a"
    url: Optional[str] = None
    base_path: str = "/a2a"
    port: Optional[int] = None
    ...
    enable_credential_broker: bool = False
    credentials: List[Dict[str, Any]] = field(default_factory=list)      # currently the last field

    def __post_init__(self) -> None: ...                                  # env fallback for secrets (:75)

    @classmethod
    def from_dict(cls, name: str, data: Dict[str, Any]) -> "A2AAgentConfig": ...   # :94, ends with
    #         credentials=data.get("credentials", []),
    #     )
```

### Does NOT Exist

- `A2AAgentConfig.host`, `A2AAgentConfig.bind`, `A2AAgentConfig.listen_address` — only `host` is added, here.
- A `validate()` method on `A2AAgentConfig` — none; validation lives in `from_dict`.
- `pydantic` validators on this class — it is a plain dataclass.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py", "action": "MODIFY"},
    {"path": "tests/integrations/test_a2a_config.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py#A2AAgentConfig"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Append the field after `credentials` — because a field inserted earlier would shift positional arguments
  (spec: "without shifting existing positional arguments").
- Never derive the bind address from `url`.
- Document the field in the class docstring's `Attributes:` list.

---

## Implementation Blueprint

### Steps (in order)

1. Add `import ipaddress` to the imports.
2. Append the `host` field and its docstring line.
3. Validate and pass `host` in `from_dict`.
4. Add the tests.

### `packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'class A2AAgentConfig:' packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py) — :10
# 1. Add after `from dataclasses import dataclass, field`:
import ipaddress

# 2. Add after the line `    credentials: List[Dict[str, Any]] = field(default_factory=list)`:

    # Dedicated listener
    host: str = "127.0.0.1"

# 3. In from_dict, BEFORE `return cls(`:
        host = data.get("host", "127.0.0.1")
        if not isinstance(host, str) or not host.strip():
            raise ValueError(f"A2A agent '{name}': 'host' must be a non-empty IP address")
        try:
            ipaddress.ip_address(host.strip())
        except ValueError as exc:
            raise ValueError(f"A2A agent '{name}': 'host' is not a valid IP address") from exc

# 4. Add as the last keyword of the cls(...) call, after `credentials=data.get("credentials", []),`:
            host=host.strip(),
```

**Why**: loopback by default, an explicit IP literal otherwise (spec §3 Module 2: "Accept an explicitly
configured IP literal for dedicated listeners"). The error message names the agent and never echoes secrets.

### `tests/integrations/test_a2a_config.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'class TestA2AAgentConfigFromDict:' tests/integrations/test_a2a_config.py) — :9
# Append at the end of the file (add `import pytest` if missing):
class TestA2AAgentConfigHost:
    """TASK-6938 — dedicated listener bind address."""

    def test_host_defaults_to_loopback(self) -> None:
        cfg = A2AAgentConfig.from_dict("agent", {"chatbot_id": "bot"})
        assert cfg.host == "127.0.0.1"

    def test_explicit_host_is_kept(self) -> None:
        cfg = A2AAgentConfig.from_dict("agent", {"chatbot_id": "bot", "host": "0.0.0.0"})
        assert cfg.host == "0.0.0.0"

    @pytest.mark.parametrize("value", ["", "   ", "not-an-ip", "example.com", None, 8080])
    def test_invalid_host_is_rejected(self, value) -> None:
        with pytest.raises(ValueError):
            A2AAgentConfig.from_dict("agent", {"chatbot_id": "bot", "host": value})

    def test_host_is_last_field(self) -> None:
        # FILL IN: assert dataclasses.fields(A2AAgentConfig)[-1].name == "host" — bounded by the
        # "no positional shift" constraint.
        ...
```

### FILL IN checklist

- [ ] `test_host_is_last_field` body.
- [ ] The `Attributes:` docstring line for `host`.

---

## Acceptance Criteria

Covers: AC4

- [ ] `A2AAgentConfig.host` defaults to `127.0.0.1` and is the last dataclass field.
- [ ] `from_dict` keeps an explicit IP literal and raises `ValueError` for blank, non-string or non-IP values.
- [ ] Existing tests in the file still pass.

## Validation Commands

- `pytest tests/integrations/test_a2a_config.py -q`

Run with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src:packages/ai-parrot-server/src`.

---

## Test Specification

See `TestA2AAgentConfigHost` in the blueprint.

---

## Agent Instructions

1. Read this file and spec §3 Module 2.
2. Verify the Codebase Contract against the source before editing.
3. Implement exactly the two files above.
4. Run the Validation Commands.
5. Commit only these files: `feat(transport-lifecycle): TASK-6938 — A2A dedicated listener host setting`.
6. Do not push to any remote other than this repository's `origin`.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-31
**Notes**: host field (last, loopback default) validated in from_dict; 19 tests pass.
Reuse Assessment | listener host | existing class | in-place change
Decision | R6 | the existing model | edit in place
Close | omitted: none | unverified: none | residual: none

**Deviations from spec**: none
