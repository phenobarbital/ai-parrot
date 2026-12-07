# TASK-6068: Register the google_antigravity backend; roster snap refusal; effort → thinking_level

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6066
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8, first part (G1, G3, AC-3, AC-5, AC-18). The new seat must be accepted everywhere a backend is
enumerated: `DevAgentBackend`, `build_dispatcher`, `RosterProbe`, the console catalog and the effort map. The roster
also refuses a snap `agy` for `google_coding` seats at probe time, without raising. `JudgeBackend` is **not**
touched: Antigravity stays barred from every reviewer role.

---

## Scope

**Ladder**: R6 · reuses `DevAgentBackend` (`models/base.py:429`), `build_dispatcher` (`agent_builder.py:173`), `_KEY_RULES` (`roster.py:20`), `BackendInfo` (`catalog.py:204`), `EFFORT_FIELD_BY_BACKEND` (`effort.py:13`) · est. 45 LOC

- `models/base.py`: add `"google_antigravity"` to `DevAgentBackend`.
- `models/__init__.py`: export `GoogleAntigravityDispatchProfile`. `dispatchers/__init__.py`: export `GoogleAntigravityDispatcher`.
- `agent_builder.py`: new `google_antigravity` branch.
- `catalog.py`: new `BackendInfo(id="google_antigravity", …)` entry (the `google_coding` model refresh is TASK-6069).
- `sdd_coder/roster.py`: key rule for `google_antigravity`; snap refusal for `google_coding`.
- `sdd_coder/effort.py`: `EFFORT_FIELD_BY_BACKEND["google_antigravity"] = "thinking_level"`.
- Tests in the four existing test files.

**NOT in scope**: examples, docs, `google_coding` catalog models (TASK-6069). `JudgeBackend` (never). The package
`parrot/flows/dev_loop/__init__.py` re-exports (not needed: import from the submodules).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py` | MODIFY | `DevAgentBackend` literal |
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/__init__.py` | MODIFY | export profile |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/__init__.py` | MODIFY | export dispatcher |
| `packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py` | MODIFY | builder branch |
| `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` | MODIFY | `BackendInfo` entry |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | key rule + snap refusal |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/effort.py` | MODIFY | effort field |
| `packages/ai-parrot/tests/flows/dev_loop/test_agent_builder.py` | MODIFY | builder tests |
| `packages/ai-parrot/tests/flows/dev_loop/test_catalog.py` | MODIFY | catalog test |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` | MODIFY | roster tests |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_effort.py` | MODIFY | effort test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.dispatchers.google_antigravity import GoogleAntigravityDispatcher        # TASK-6066
from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile        # TASK-6065
from parrot.flows.dev_loop.agent_builder import build_dispatcher                                    # agent_builder.py:173
from parrot.flows.dev_loop.sdd_coder.roster import RosterProbe                                      # roster.py:27
from parrot.flows.dev_loop.sdd_coder.effort import EFFORT_FIELD_BY_BACKEND, apply_effort_to_profile # effort.py:13, :118
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat                         # sdd_coder/models.py
# LAZY inside RosterProbe._probe_one only:
from parrot.flows.dev_loop.feature_launcher import OFFICIAL_AGY_INSTALL, agy_is_snap                # :313, :333
```

### Existing Signatures to Use
```python
# models/base.py:429-431
DevAgentBackend = Literal[
    "claude-code", "codex", "gemini", "nvidia", "grok", "zai", "moonshot", "google_coding", "nova", "google-compat"
]
JudgeBackend = Literal["claude-code", "codex", "mantle"]          # :985 — DO NOT TOUCH

# models/__init__.py:75-77 — `from parrot.flows.dev_loop.models.google_coding import (GoogleCodingDispatchProfile,)`;
#   __all__ lists "GoogleCodingDispatchProfile" at :114
# dispatchers/__init__.py:26 — `from parrot.flows.dev_loop.dispatchers.google_coding import GoogleCodingDispatcher`;
#   __all__ starts at :38

# agent_builder.py
def build_dispatcher(spec, *, redis_url, max_concurrent, stream_ttl_seconds, config_getter=...) -> Tuple[...]  # :173
    # common = {"redis_url", "max_concurrent", "stream_ttl_seconds"}; llm_max_turns = _get_int(...) (:213)
    # :268  if spec.agent == "google_coding": ... return dispatcher, profile
    # :291  raise ValueError(f"Unknown DevAgentBackend: {spec.agent!r}")

# catalog.py:204 — @dataclass BackendInfo(id, label, transport, model_env, default_model, models, requires, roles, notes)
#   google_coding entry starts `    BackendInfo(` with `        id="google_coding",` at :280

# sdd_coder/roster.py
_KEY_RULES = {"nova": (...), "google-compat": ("GEMINI_API_KEY", "GOOGLE_API_KEY")}   # :20-23
_CLI_RULES = {"codex": "codex", "google_coding": "agy"}                               # :24
# in RosterProbe._probe_one (:77):
#         elif backend in _CLI_RULES:
#             binary = _CLI_RULES[backend]
#             if self._which(binary) is None:                                           # :99
#                 static_available = False
#                 reason = f"'{binary}' CLI not found on PATH"

# sdd_coder/effort.py:13-19 — EFFORT_FIELD_BY_BACKEND dict; "google_coding": "effort" at :17
# apply_effort_to_profile(profile, backend, effort, *, seat_label, logger) -> BaseModel   # :118
#   uses _accepted_values(annotation); an Optional[str] field accepts any value (no Literal)

# tests: test_agent_builder.py:26-39 parametrized `test_all_backends_build` over backend ids with fake_getter({});
#   test_roster.py uses RosterProbe(config_getter=lambda k, fallback=None: ..., which=lambda b: ...)
```

### Does NOT Exist
- ~~`EFFORT_FIELD_BY_BACKEND["google_antigravity"]`~~ — added here
- ~~`DEV_LOOP_GOOGLE_ANTIGRAVITY_MODEL` / `DEV_LOOP_GOOGLE_ANTIGRAVITY_BRIDGE` readers~~ — added here
- ~~`"google_antigravity"` in `JudgeBackend`~~ — must never exist (AC-3)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/models/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/effort.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_agent_builder.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_catalog.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_effort.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py#build_dispatcher",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#RosterProbe._probe_one",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/effort.py#apply_effort_to_profile",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py#BackendInfo",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#agy_is_snap"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `bridge_mode` is passed to the profile **only when `DEV_LOOP_GOOGLE_ANTIGRAVITY_BRIDGE` is set**, so the
  profile's own default governs (TASK-6067 may flip it).
- The roster probe never raises (AC-5): wrap the snap check; a snap → `available=False`, reason naming
  `OFFICIAL_AGY_INSTALL`.
- Importing `parrot.flows.dev_loop.dispatchers` must still not import `parrot.clients.google` (AC-8) — TASK-6066's
  `test_provider_import_is_lazy` must keep passing.

---

## Implementation Blueprint

### Steps (in order)
1. Literal, exports, effort map — mechanical.
2. Builder branch, inserted directly **above** `    if spec.agent == "google_coding":` (verified: agent_builder.py:268).
3. Catalog entry, inserted directly **above** the `BackendInfo(` whose next line is `        id="google_coding",`.
4. Roster key rule after the `"google-compat"` line (verified: roster.py:22); snap refusal at the `:99` site.
5. Tests.

### `packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    if spec.agent == "google_coding":' agent_builder.py)
# BEFORE — insert above `    if spec.agent == "google_coding":` (agent_builder.py:268)
    if spec.agent == "google_antigravity":
        from parrot.flows.dev_loop.dispatchers.google_antigravity import GoogleAntigravityDispatcher  # noqa: PLC0415
        from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile  # noqa: PLC0415

        model = spec.model or config_getter("DEV_LOOP_GOOGLE_ANTIGRAVITY_MODEL", "gemini-4-carbon")
        extra: dict = {}
        bridge = config_getter("DEV_LOOP_GOOGLE_ANTIGRAVITY_BRIDGE", None)
        if bridge:
            extra["bridge_mode"] = bridge
        profile = GoogleAntigravityDispatchProfile(llm=f"google_antigravity:{model}", max_turns=llm_max_turns, **extra)
        dispatcher = GoogleAntigravityDispatcher(**common)
        return dispatcher, profile
```
**Why**: the profile carries `llm`, not `model` (spec M8 skeleton); local imports keep the module import graph as is.

### `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` (MODIFY)
```python
# BEFORE — insert above the `    BackendInfo(` that precedes `        id="google_coding",` (catalog.py:279-280)
    BackendInfo(
        id="google_antigravity",
        label="Google Antigravity (API)",
        transport="api",
        model_env="DEV_LOOP_GOOGLE_ANTIGRAVITY_MODEL",
        default_model="gemini-4-carbon",
        models=("gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen"),
        requires="GEMINI_API_KEY or GOOGLE_API_KEY",
        roles=("development",),
        notes="antigravity-preview-09-2026 managed agent; remote sandbox sync. Development only — "
        "barred from every reviewer role (see JudgeBackend).",
    ),
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` (MODIFY)
```python
# AFTER `    "google-compat": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),` (roster.py:22)
    "google_antigravity": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),

# REPLACE (roster.py:99-101)
#             if self._which(binary) is None:
#                 static_available = False
#                 reason = f"'{binary}' CLI not found on PATH"
            found = self._which(binary)
            if found is None:
                static_available = False
                reason = f"'{binary}' CLI not found on PATH"
            elif backend == "google_coding":
                # FILL IN: lazy-import agy_is_snap / OFFICIAL_AGY_INSTALL from feature_launcher; if
                #   agy_is_snap(Path(found)): static_available = False; reason names the snap and OFFICIAL_AGY_INSTALL
                #   — bounded by AC-5 (never raises: _probe_one's caller already catches, but keep the check total)
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/effort.py`, `models/base.py`, `models/__init__.py`, `dispatchers/__init__.py`
```python
# effort.py — AFTER `    "google_coding": "effort",` (effort.py:17)
    "google_antigravity": "thinking_level",
# models/base.py:430 — append "google_antigravity" to the DevAgentBackend Literal
# models/__init__.py — after the google_coding import block (:75-77):
from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile
#   and add "GoogleAntigravityDispatchProfile" to __all__
# dispatchers/__init__.py — after :26:
from parrot.flows.dev_loop.dispatchers.google_antigravity import GoogleAntigravityDispatcher
#   and add "GoogleAntigravityDispatcher" to __all__
```

### Tests (MODIFY — append to each file)
```python
# test_agent_builder.py — add "google_antigravity" to test_all_backends_build's parametrize list, and:
def test_build_dispatcher_google_antigravity() -> None: ...   # FILL IN: default model gemini-4-carbon, llm prefix,
                                                              #   bridge from DEV_LOOP_GOOGLE_ANTIGRAVITY_BRIDGE only when set
def test_judge_backend_unchanged() -> None: ...               # FILL IN: "google_antigravity" not in get_args(JudgeBackend)
# test_catalog.py
def test_google_antigravity_in_catalog() -> None: ...         # FILL IN: get_backend("google_antigravity") is development-only, transport "api"
# sdd_coder/test_roster.py
async def test_roster_key_rule_google_antigravity() -> None: ...  # FILL IN: no key -> unavailable, reason names both keys
async def test_roster_refuses_snap_agy(tmp_path) -> None: ...     # FILL IN: which -> a text wrapper containing "snap run";
                                                                  #   unavailable, reason contains the official install; never raises
# sdd_coder/test_effort.py
def test_effort_applies_thinking_level() -> None: ...         # FILL IN: seat effort and strong-model effort land in
                                                              #   GoogleAntigravityDispatchProfile.thinking_level
```

### FILL IN checklist
- [ ] roster snap branch — AC-5
- [ ] seven tests — AC-3, AC-5, AC-18

---

## Acceptance Criteria

- [x] AC-3: `google_antigravity` accepted by `DevAgentBackend`, `build_dispatcher`, `RosterProbe`, `catalog`; rejected by `JudgeBackend`
- [x] AC-5: a snap `agy` seat is unavailable with the official install command; the probe never raises
- [x] AC-18 (part): roster/strong-model `effort` reaches `profile.thinking_level`
- [x] AC-8 still holds (`test_provider_import_is_lazy`); `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_agent_builder.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_catalog.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_effort.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py -q`

---

## Test Specification

Seven tests (spec §4 M8 rows plus the catalog entry check).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Confirm TASK-6066 is `done`. FEAT-964 (`amazon-ergo-code-seat`) adds a backend at the same sites — re-read each
   anchor before editing; keep edits local.
3. Implement from the blueprint, complete every `# FILL IN:`.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`;
   commit only the listed files.
5. Close with `parrot sdd task close TASK-6068 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note

**Completed by**: gpt-5.6-sol coder seat; closed and later evaluated by the sdd-worker
**Date**: 2026-12-05
**Notes**: first closed as `forced` (history below), upgraded to `verified` after an evaluation at `ad6454823b`:

- AC-3: `google_antigravity` is in `DevAgentBackend`, `build_dispatcher`, the roster key rule and the catalog;
  `JudgeBackend` is unchanged (`claude-code`, `codex`, `mantle`).
- AC-5: a snap `agy` seat is marked unavailable with the official install command, and any error in the check is
  caught (offline tests).
- AC-18 (part): seat and strong-model effort reach `profile.thinking_level`. Since TASK-6121 the level is forwarded to
  the API, and the TASK-6122 live re-run shows the API rejects it with a 400, so a `google_antigravity` seat with an
  `effort` fails each dispatch.
- AC-8: importing `parrot.flows.dev_loop.dispatchers` does not import `parrot.clients.google`.
- Validation Commands: 222 passed; `ruff check` clean on the 11 files. The coder commit `a17b7b2fcc` touched exactly
  the declared files; `4e8976306d` and `924107b283` stayed within them.
- Live: the `google_antigravity` seat merged in the Tier 1 and Tier 2 runs (model `gemini-4-neon`); the declared default
  `gemini-4-carbon` has not run live.

**Deviations from spec**: none

**Closing history**: closed with `task close … forced`, not `task finalize`: its reviews were recorded after TASK-6067's fix commit, so no
commit satisfied both the review-ancestry and the file check. Evidence: coder merge fidelity passed (no unexpected
files), validation `43f0150a:wave-6067-6068:merge-fix` green (69 passed), review `coder-review:096213ef1d1e6ef2768ffcf9`.
Follow-up 924107b283 updates the default-mode assertion that TASK-6067 changed.
Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 396.3s · Tokens: n/a

