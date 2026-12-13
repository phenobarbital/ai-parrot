# TASK-6062: Live capability probe module (C1, C2, A) and live opt-in guards

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6060
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 0 (G5, AC-1, AC-2). Two things cannot be decided on paper: whether `antigravity-preview-09-2026`
calls client-side function tools (C1) and how the remote sandbox lists and hashes files (C2); plus what usage/cost
the `agy 1.5.24` stream reports (A). This task **writes** the opt-in probe module and the offline guards that prove
it stays inert without opt-in. It does **not** run the live probe: a sandboxed coder has no provider credentials.
The operator runs it in TASK-6063.

---

## Scope

**Ladder**: R7 · reuses `GeminiClient.run_managed_agent` (`gemini4_agents.py:177`), `_require_agy_hooks` (`feature_launcher.py:1125`) · est. 0 LOC (test module only)

- Create `test_antigravity_live.py` with `_verdict_path` and the three probe tests from the skeleton.
- Append `test_live_gate_skips_without_flag` and `test_live_collection_is_offline` to
  `test_antigravity_review_guards.py` (created by TASK-6060).

**NOT in scope**: running the live probe or committing a verdict/fixture (TASK-6063). The lifecycle tests of the
same live module (TASK-6070 appends them).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py` | CREATE | Opt-in probe tests C1, C2, A |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py` | MODIFY | Live opt-in guard tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Only os / pytest / stdlib at MODULE level. Everything below is imported INSIDE test bodies, after opt-in:
from parrot.clients.google import GeminiClient                                        # GC/gemini4.py:74
from parrot.clients.google.models import Gemini4Model, ManagedAgent                   # GC/models.py:116,124
from parrot.clients.google.gemini4_io import EnvironmentConfig, EnvironmentSource     # GC/gemini4_io.py:84,67
from parrot.flows.dev_loop.feature_launcher import _require_agy_hooks, agy_environment, resolve_agy, require_official_agy  # :1125, :1069, resolve_agy above :333, :368
```
(Record raw key names from the stream yourself; do not import `AgyUsageCodec` — it is built in parallel by TASK-6059.)
(`GC` = `packages/ai-parrot-client-google/src/parrot/clients/google`.)

### Existing Signatures to Use
```python
# GC/gemini4.py
class GeminiClient:  def __init__(self, model=None, *, thinking_level=None, thinking_summaries=None,
                                  automatic_continuation=True, store=True, **kwargs)   # :95 — invalid level -> ValueError
# GC/gemini4_agents.py (mixin of GeminiClient)
async def run_managed_agent(self, prompt: str, *, agent=ManagedAgent.ANTIGRAVITY, agent_config=None, model=None,
    environment="remote", environment_id=None, previous_interaction_id=None, system_instruction=None, files=None,
    media=None, tools=None, background=False, max_total_tokens=None, timeout=None, max_iterations=15,
    continuation_token=None, continuation_steps=None) -> AIMessage                     # :177 — foreground runs execute local function tools
async def create_environment(self, config: EnvironmentConfig) -> Dict[str, Any]      # :349
async def upload_environment_file(self, environment_id, remote_path, file, *, mime_type=None, overwrite=True) -> Dict[str, Any]  # :367
async def download_environment_file(self, environment_id: str, remote_path: str) -> bytes  # :397
async def list_environment_files(self, environment_id: str) -> List[Dict[str, Any]]  # :404
async def delete_environment(self, environment_id: str) -> None                     # :426
# GC/gemini4_io.py
class EnvironmentSource(BaseModel): type="inline"; target: str; content: str          # :67
class EnvironmentConfig(BaseModel): type="remote"; environment_id=None; mode=None; sources=[]; env=None; network=None; system_instruction=None  # :84

# live-gate pattern: tests/flows/dev_loop/test_shell_prefix_live.py:16-18 —
#   pytestmark = pytest.mark.skipif(os.environ.get("<FLAG>") != "1", reason=...)
# pytest marker `live` is registered in packages/ai-parrot/pyproject.toml:1136
```

### Does NOT Exist
- ~~`test_antigravity_live.py`~~ — created here
- ~~a hash field in `list_environment_files` items~~ — unknown; the C2 probe records what the listing returns
- ~~`GeminiClient(event_registry=...)`~~ — no such argument
- Do NOT copy `test_google_compat_live.py`: it reads `navconfig` at import time (spec §7 Patterns to Follow)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py#Gemini4AgentsMixin.run_managed_agent",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_require_agy_hooks"
  ]
}
```

---

## Implementation Notes

### Key Constraints (AC-1, AC-2 — non-negotiable)
- Module level: `import os`, `pytest`, stdlib only. `pytestmark` = `[pytest.mark.live, pytest.mark.skipif(
  os.environ.get("PARROT_TEST_LIVE_ANTIGRAVITY") != "1", reason=...)]`. No navconfig read, provider import,
  subprocess or network at import/collection. `-m live` alone must not enable it.
- After opt-in: a missing API key (`GEMINI_API_KEY` / `GOOGLE_API_KEY`) or a missing/snap official `agy` →
  `pytest.skip(...)` naming the prerequisite. An auth, network or protocol failure during an attempted probe is a
  **failure**, never a skip.
- Verdict file: `_verdict_path(tmp_path)` = `Path(os.environ["PARROT_LIVE_ANTIGRAVITY_REPORT"])` when set, else
  `tmp_path / "probe-verdict.json"`. Each test **merges** its keys into the existing JSON (read-modify-write) and
  refreshes `recorded_at`, so the three tests fill one file. Keys (spec §3 M0): `c1_local_tools`,
  `c2_remote_sync`, `c2_listing_complete`, `c2_listing_scope`, `c2_hash_source`, `agy_version`, `agy_usage_keys`,
  `agy_cost_keys`, `enabled_tools`, `thinking_level_honoured`, `recorded_at`.
- Default models: `PARROT_LIVE_ANTIGRAVITY_API_MODEL` → `gemini-4-neon`, `PARROT_LIVE_AGY_MODEL` → `gemini-4-neon-medium`.
- The A probe writes the redacted stream next to the verdict as `agy_1_5_24_usage.jsonl` (the operator moves it
  into `tests/flows/dev_loop/fixtures/` in TASK-6063). Redaction: drop prompt/assistant text values and absolute
  host paths; keep every key name and every numeric usage/cost value.
- `import parrot` changes the working directory (navconfig): pass explicit `cwd=` to every subprocess.
- Provisioning the hook in the temp repo: `parrot sdd install --host google --portable --path <repo>`, then
  `_require_agy_hooks(<repo>)` must pass before `agy` is started.
- Every remote environment is deleted in a `finally`.

---

## Implementation Blueprint

### Steps (in order)
1. Write the module skeleton with the gate and `_verdict_path` / a `_merge_verdict(path, **keys)` helper.
2. C1: run `run_managed_agent` with one trivial local function tool, `environment=None` and `environment="remote"`;
   record `supported` (the tool was called), `unsupported` (the API rejected local tools — record the message
   class), or `error`.
3. C2: environment round trip (create → upload stub + test + read-only contract file under `project/` → run the
   agent with `environment_id` → list → compare hashes → download → delete); record the four `c2_*` keys and
   `enabled_tools`. Also build one client with a `thinking_level` set and record `thinking_level_honoured`.
4. A: provision a temp git repo with the hook, run `agy --print … --output-format stream-json` under
   `agy_environment(..., unattended=True)`, ask it once for an out-of-checkout command, record version, usage/cost
   key names and whether the hook denied the command; write the redacted stream.
5. Append the two guard tests.

### `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py` (CREATE)
```python
"""FEAT-966 Phase 0 live probe (C1, C2, A) — opt-in only.

Enable with PARROT_TEST_LIVE_ANTIGRAVITY=1. Run by the operator on the host (TASK-6063); a sandboxed coder seat
has no provider credentials. The live lifecycle tests of M9 are appended to this module by TASK-6070.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("PARROT_TEST_LIVE_ANTIGRAVITY") != "1",
        reason="Antigravity live probes require PARROT_TEST_LIVE_ANTIGRAVITY=1",
    ),
]

API_MODEL_DEFAULT = "gemini-4-neon"
AGY_MODEL_DEFAULT = "gemini-4-neon-medium"


def _verdict_path(tmp_path: Path) -> Path:
    """Path from PARROT_LIVE_ANTIGRAVITY_REPORT, else tmp_path / 'probe-verdict.json'."""
    configured = os.environ.get("PARROT_LIVE_ANTIGRAVITY_REPORT")
    return Path(configured) if configured else tmp_path / "probe-verdict.json"


def _merge_verdict(path: Path, **keys: Any) -> None:
    """Merge ``keys`` into the verdict JSON at ``path`` and refresh ``recorded_at``."""
    # FILL IN: read existing JSON object (or {}), update, set recorded_at (UTC ISO-8601), write with indent=2


def _require_api_key() -> None:
    """Skip (prerequisite) when neither GEMINI_API_KEY nor GOOGLE_API_KEY is configured."""
    # FILL IN: `from parrot import conf` INSIDE this function; conf.config.get(...) for both keys; pytest.skip when absent


async def test_probe_c1_local_function_tools(tmp_path: Path) -> None:
    """Records c1_local_tools = supported | unsupported | error for environment=None and 'remote'."""
    _require_api_key()
    # FILL IN: steps 2 — bounded by AC-2 (auth/network/protocol failure FAILS; an explicit API rejection of local
    #   tools is "unsupported", recorded, not failed)


async def test_probe_c2_remote_sandbox_roundtrip(tmp_path: Path) -> None:
    """Records listing completeness, listing scope, hash source (listing | download) and cleanup result."""
    _require_api_key()
    # FILL IN: step 3 — delete_environment in `finally`; record thinking_level_honoured


async def test_probe_a_agy_stream(tmp_path: Path) -> None:
    """Installs the managed hook in the temp repo, passes _require_agy_hooks, records usage/cost keys seen."""
    # FILL IN: step 4 — skip when `agy` is absent or the snap (resolve_agy / require_official_agy raise LaunchError);
    #   explicit cwd= on every subprocess
```
**Why this shape**: names and verdict keys are fixed by spec §3 M0; the gate reads `os.environ` only so collection
stays offline (AC-1).

### `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py` (MODIFY — append)
```python
LIVE_MODULE = Path(__file__).parent / "test_antigravity_live.py"


@pytest.mark.parametrize("flag", [None, "0"])
@pytest.mark.parametrize("extra", [[], ["-m", "live"]])
def test_live_gate_skips_without_flag(flag, extra, tmp_path: Path) -> None:
    """Flag unset or 0: plain pytest and `pytest -m live` skip the live module; nothing runs."""
    # FILL IN: subprocess.run([sys.executable, "-m", "pytest", str(LIVE_MODULE), "-q", "-p", "no:cacheprovider",
    #   *extra], env=<os.environ minus/with flag>, cwd=<repo root>, capture_output=True); assert rc == 0 and every
    #   collected test is reported skipped (no "passed"/"failed")


def test_live_collection_is_offline(monkeypatch) -> None:
    """Importing the live module with the flag set performs no network or subprocess activity."""
    # FILL IN: monkeypatch.setenv("PARROT_TEST_LIVE_ANTIGRAVITY", "1"); patch socket.socket.connect,
    #   subprocess.Popen and asyncio.create_subprocess_exec to raise AssertionError; import the module with
    #   importlib.util.spec_from_file_location (fresh module name) and exec it — must not raise
```
Add `import subprocess`, `import sys`, `import importlib.util`, `import socket` at the top of the guards file.

### FILL IN checklist
- [ ] `_merge_verdict`, `_require_api_key` — bounded by AC-1 (no import-time reads)
- [ ] C1 / C2 / A bodies — bounded by AC-2 and the verdict key list
- [ ] two guard tests — bounded by AC-1

---

## Acceptance Criteria

- [ ] AC-1: the module skips before any provider construction, credential read, subprocess or network call unless
      `PARROT_TEST_LIVE_ANTIGRAVITY == "1"`; `-m live` alone does not enable it
- [ ] AC-2 (code part): prerequisite skips vs. failures as specified; the verdict file receives every key
- [ ] Guard tests pass offline; `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py -q`

(The second command must report every test skipped — the flag is not set in the coder environment.)

---

## Test Specification

Probe tests per spec §3 M0; guard tests `test_live_gate_skips_without_flag`, `test_live_collection_is_offline`
(spec §4 Integration Tests).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Confirm TASK-6060 is `done` (it created the guards file).
3. Do NOT run the module with the flag set — the operator does that in TASK-6063.
4. Implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`;
   commit only the listed files.
6. Close with `parrot sdd task close TASK-6062 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6062
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: 2f42bfecdbf382873967a04a6ff9bb85a9e94864
- Closed at (UTC): 2026-12-04T21:11:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 566.0s · Tokens: 299574 |
