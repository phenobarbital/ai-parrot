# TASK-6107: PublicAgentError, typed_reply_errors() and find_public_error() (M1)

**Feature**: FEAT-973 — AgentTalk stream failure contract — typed errors and turns that outlive the client
**Spec**: `sdd/specs/agenttalk-stream-failure-contract.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 Overview, §3 Module 1. Every other task of FEAT-973 imports the three names this task adds to
the core package `parrot.exceptions`. The class carries the agent's client-safe error (`message`,
`code`, `details`, `status`). `find_public_error` is the one chain walk used everywhere: core
(`BaseBot.ask_stream`, model fallback) and server (AgentTalk). `typed_reply_errors()` holds the
precedence rule accepted in Q5: the five exception types AgentTalk answers with a dedicated reply
are never searched for a public error, even when they wrap one.

---

## Scope

**Ladder**: R7 · reuses `ParrotError` (`packages/ai-parrot/src/parrot/exceptions.py:12`), stub (`exceptions.pyi:5`) · est. ~55 LOC

- Add `class PublicAgentError(ParrotError)` with validation of `code` and `status`.
- Add `typed_reply_errors()` (cached, function-scoped imports).
- Add `find_public_error(exc)` (cause/context walk, 8 links, cycle-safe, never raises).
- Add the three names to `exceptions.pyi`.
- Write the M1 tests in `tests/test_exceptions.py`.

**NOT in scope**: any use of these names (TASK-6108 core stream, TASK-6109 fallback, TASK-6110..6112
server), any payload/JSON building (`_public_error` is TASK-6110).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/exceptions.py` | MODIFY | new class + 2 functions |
| `packages/ai-parrot/src/parrot/exceptions.pyi` | MODIFY | 3 stub entries |
| `packages/ai-parrot/tests/test_exceptions.py` | MODIFY | M1 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from typing import Any, Optional          # verified: packages/ai-parrot/src/parrot/exceptions.py:9 (only import today)
import functools                          # stdlib — add at top of exceptions.py
from collections.abc import Mapping       # stdlib — add at top of exceptions.py
# Inside typed_reply_errors() ONLY (function-scoped — see Gotcha 2):
from parrot.memory.hydration import HydrationUnavailableError, SessionDeletedError  # verified: memory/hydration.py:19, :34
from parrot.auth.exceptions import AuthorizationRequired                            # verified: auth/exceptions.py:15
from parrot.auth.credentials import CredentialRequired                              # verified: auth/credentials.py:129
from parrot.core.exceptions import HumanInteractionInterrupt                        # verified: core/exceptions.py:12
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/exceptions.py
class ParrotError(Exception):                               # line 12
    def __init__(self, message: Any, *args, **kwargs) -> None:   # line 25
        # super().__init__(message); self.message = str(getattr(message, 'message', message))
        # self.stacktrace = kwargs.get('stacktrace'); self.args = kwargs
    def __repr__(self) -> str: return self.message           # __str__ = __repr__
class ToolError(ParrotError):                               # line 57
class InvokeError(ParrotError):                             # line 61  (insert the new class BEFORE this line)

# packages/ai-parrot/src/parrot/exceptions.pyi
class ToolError(ParrotError): ...                           # line 18 (last line; append after it)

# packages/ai-parrot/src/parrot/core/exceptions.py:9 — `from parrot.exceptions import ParrotError`
#   → importing parrot.core.exceptions at module level of parrot/exceptions.py would be an import cycle.
```

### Does NOT Exist
- ~~`PublicAgentError`~~, ~~`find_public_error`~~, ~~`typed_reply_errors`~~ — created here (`grep -rn` → 0 hits in `packages/*/src`).
- ~~`_find_public_error` / `_TYPED_REPLY_ERRORS`~~ — superseded names from earlier spec revisions; never create them.
- ~~a `code`/`details`/`status` attribute on `ParrotError`~~ — only `message`, `stacktrace`, `args`.
- ~~`HitlAuditUnavailable` in the typed tuple~~ — not one of the five; it stays handled by its own HITL branch.

### Gotchas (read before writing tests)
1. **`tests/test_exceptions.py` loads `exceptions.py` BY FILE PATH** under the module name
   `parrot.exceptions_py` (`_mod`, lines 19-28) to bypass any stale compiled `.so`. New tests MUST take
   `PublicAgentError`, `find_public_error`, `typed_reply_errors` from `_mod` (add
   `PublicAgentError = _mod.PublicAgentError` etc. next to line 29) — never `from parrot.exceptions import …`,
   or `isinstance` checks would compare classes from two different module objects.
   `typed_reply_errors()` itself imports the REAL `parrot.*` modules, which is fine: membership tests
   compare against those real types.
2. **`typed_reply_errors()` must import its five types inside the function body.**
   `parrot.core.exceptions` imports `parrot.exceptions` (`core/exceptions.py:9`), so a module-level
   import is a cycle. `@functools.cache` makes the imports run once.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/exceptions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/exceptions.pyi", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_exceptions.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/exceptions.py#ParrotError",
    "sym:packages/ai-parrot/src/parrot/exceptions.py#InvokeError"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `str(exc)` and `exc.message` must equal the message (ParrotError's `__str__`); keep `super().__init__(message)`.
- `details` is copied into a plain `dict` (`dict(details or {})`); a non-Mapping `details` is a `TypeError`/`ValueError` (FILL IN which; document it).
- Code pattern `^[a-z][a-z0-9_]{0,63}$`; status range 400–599 inclusive; both checked in `__init__`, `ValueError` otherwise.
- `find_public_error` never raises: guard every attribute access; walk `__cause__` first, then `__context__`.

---

## Implementation Blueprint

### Steps (in order)
1. Add `import functools`, `import re` and `from collections.abc import Mapping` at the top of `exceptions.py` — *why*: the cache decorator, the code pattern and the `details` type.
2. Insert `PublicAgentError`, `typed_reply_errors`, `find_public_error` immediately before `class InvokeError(ParrotError):` — *why*: keeps the base classes first and the new public API grouped.
3. Append the stub entries to `exceptions.pyi` — *why*: the stub is the type surface IDEs and mypy read.
4. Add the tests (Gotcha 1) — *why*: AC1, AC2, AC5, AC23.

### `packages/ai-parrot/src/parrot/exceptions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class InvokeError(ParrotError):' packages/ai-parrot/src/parrot/exceptions.py)
# BEFORE — insert above `class InvokeError(ParrotError):` (verified: packages/ai-parrot/src/parrot/exceptions.py:61)
_PUBLIC_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_CHAIN_LIMIT = 8


class PublicAgentError(ParrotError):
    """An error an agent reports to its client on purpose (FEAT-973).

    Everything on it is shown to the caller: never put internal text, paths or secrets in it.

    Args:
        message: Text for the client.
        code: Machine-readable code, ``^[a-z][a-z0-9_]{0,63}$``.
        details: Extra public fields (JSON object). Copied into a plain dict.
        status: HTTP status of the non-streaming response (400–599).

    Raises:
        ValueError: ``code`` does not match the pattern, or ``status`` is out of range.
    """

    def __init__(
        self, message: str, *, code: str, details: Optional[Mapping[str, Any]] = None, status: int = 422
    ) -> None:
        super().__init__(message)
        # FILL IN: validate code with _PUBLIC_CODE.fullmatch and 400 <= status <= 599 (ValueError) — bounded by AC2
        self.code: str = code
        self.details: dict[str, Any] = dict(details or {})
        self.status: int = status


@functools.cache
def typed_reply_errors() -> tuple[type[BaseException], ...]:
    """Exception types AgentTalk answers with a dedicated reply (FEAT-973 Q5).

    ``SessionDeletedError``, ``HydrationUnavailableError`` (``parrot.memory.hydration``),
    ``AuthorizationRequired`` (``parrot.auth.exceptions``), ``CredentialRequired``
    (``parrot.auth.credentials``), ``HumanInteractionInterrupt`` (``parrot.core.exceptions``).
    Imports are function-scoped: ``parrot.core.exceptions`` imports this module.
    """
    from parrot.auth.credentials import CredentialRequired
    from parrot.auth.exceptions import AuthorizationRequired
    from parrot.core.exceptions import HumanInteractionInterrupt
    from parrot.memory.hydration import HydrationUnavailableError, SessionDeletedError

    return (SessionDeletedError, HydrationUnavailableError, AuthorizationRequired, CredentialRequired,
            HumanInteractionInterrupt)


def find_public_error(exc: BaseException) -> Optional[PublicAgentError]:
    """Return the first ``PublicAgentError`` in ``exc`` or its ``__cause__``/``__context__`` chain.

    ``exc`` itself counts; at most 8 links; cycle-safe. None when there is none or when ``exc`` is an
    instance of ``typed_reply_errors()`` (Q5). Never raises.
    """
    # FILL IN: if isinstance(exc, typed_reply_errors()) → None (wrap the call in try/except → None: never raises)
    # FILL IN: iterative walk with a `seen` set of id()s, at most _CHAIN_LIMIT links, preferring
    #          __cause__ over __context__ at each step — bounded by AC5 and test_find_public_error_wrapped_and_cycle
    return None
```
**Why this shape**: signatures and docstrings come verbatim from the spec's M1 Interface Skeleton; the
precedence check sits inside the walk so every consumer applies Q5 identically. Do not move the five
imports to module level (Gotcha 2).

### `packages/ai-parrot/src/parrot/exceptions.pyi` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class ToolError(ParrotError): ...' packages/ai-parrot/src/parrot/exceptions.pyi)
# AFTER — append below `class ToolError(ParrotError): ...` (verified: packages/ai-parrot/src/parrot/exceptions.pyi:18)


class PublicAgentError(ParrotError):
    code: str
    details: dict[str, Any]
    status: int

    def __init__(
        self, message: str, *, code: str, details: Optional[Mapping[str, Any]] = None, status: int = ...
    ) -> None: ...


def typed_reply_errors() -> tuple[type[BaseException], ...]: ...
def find_public_error(exc: BaseException) -> Optional[PublicAgentError]: ...
```
**Why**: the stub must list the new public API; add `from collections.abc import Mapping` to its imports (line 2).

### `packages/ai-parrot/tests/test_exceptions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_parrot_error_stacktrace():' packages/ai-parrot/tests/test_exceptions.py)
# 1) next to the aliases at lines 25-29 add:
PublicAgentError = _mod.PublicAgentError
find_public_error = _mod.find_public_error
typed_reply_errors = _mod.typed_reply_errors
# 2) APPEND at the end of the file (after test_parrot_error_stacktrace and the tests below it):


def test_public_agent_error_attributes():
    details = {"field": "x"}
    err = PublicAgentError("Doc changed", code="doc_conflict", details=details)
    # FILL IN: message, code, details == {...} and is a copy (mutating `details` does not change err.details),
    #          status == 422, str(err) == "Doc changed" — bounded by AC1


@pytest.mark.parametrize("kwargs", [{"code": "Bad Code"}, {"code": ""}, {"code": "ok", "status": 200}, {"code": "ok", "status": 600}])
def test_public_agent_error_rejects_bad_code_and_status(kwargs):
    with pytest.raises(ValueError):
        PublicAgentError("m", **kwargs)


def test_find_public_error_wrapped_and_cycle():
    # FILL IN: (a) RuntimeError raised `from` a PublicAgentError → returns it;
    #          (b) public error only in __context__ (raised while handling) → found;
    #          (c) a two-exception cycle (a.__context__ = b; b.__context__ = a) → returns None, terminates;
    #          (d) a 9-deep chain with the public error at depth 9 → None — bounded by AC5, spec M1 (8 links)


def test_find_public_error_none_for_other():
    assert find_public_error(ValueError("secret")) is None


def test_typed_reply_errors_contents():
    # FILL IN: tuple is exactly the five types (compare names + modules); for each type T, an instance raised
    #          `from` a PublicAgentError → find_public_error(...) is None. Construct each T with its real
    #          constructor (read its __init__ first; AuthorizationRequired / CredentialRequired take arguments) — bounded by AC23 / Q5
```
**Why**: Gotcha 1 — use `_mod` names; everything appended so existing tests stay byte-identical.

### FILL IN checklist
- [ ] `PublicAgentError.__init__` validation — AC2
- [ ] `find_public_error` walk (8 links, cycle-safe, cause first, never raises, typed precedence) — AC5, AC23
- [ ] test bodies for the five tests above

---

## Acceptance Criteria

- [ ] AC1 — `PublicAgentError` exists in `parrot.exceptions` with `message`, `code`, `details` and `status`.
- [ ] AC2 — invalid code or status outside 400–599 raises `ValueError` at construction.
- [ ] `find_public_error` finds wrapped errors (cause and context), ends on cycles and after 8 links, and returns None for `typed_reply_errors()` instances.
- [ ] `ruff check packages/ai-parrot/src/parrot/exceptions.py packages/ai-parrot/tests/test_exceptions.py` is clean.
- [ ] `python -c "import parrot.exceptions, parrot.core.exceptions; parrot.exceptions.typed_reply_errors()"` works (no import cycle).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_exceptions.py -q`

---

## Test Specification

See the blueprint test block — the five tests listed in spec §4 for M1.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug agenttalk-stream-failure-contract --feature-id FEAT-973`), never on `dev`.
2. Read the spec; verify the Codebase Contract before writing code.
3. Set this task `in-progress` in `sdd/tasks/index/agenttalk-stream-failure-contract.json`.
4. Implement from the blueprint; complete every `FILL IN`; never change a fixed signature.
5. Run the Validation Commands; commit only the listed files.
6. Close with `parrot sdd task close TASK-6107 agenttalk-stream-failure-contract verified` and fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: Implemented PublicAgentError, typed_reply_errors, find_public_error + stub + tests; non-Mapping details raises TypeError. 28 tests pass, ruff clean.

**Deviations from spec**: none
