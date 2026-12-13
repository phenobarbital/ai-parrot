# TASK-6071: MCP stdio verification script (Tier 2) — verify_antigravity_coder_live.py

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6058, TASK-6068
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 10 (G6, AC-15). The live pytest suite (TASK-6070) drives the toolkit in-process; this script proves
the **real MCP stdio boundary** the way `sdd-worker` sees it: it starts `parrot mcp-local sdd-coder` with a
temporary roster, calls the `coder_*` tools in worker order against a disposable repository, and writes JSON +
Markdown reports. The operator runs it in TASK-6072; this task writes it and its offline tests.

---

## Scope

**Ladder**: R7 · reuses `mcp.client.stdio.stdio_client` (`packages/ai-parrot/pyproject.toml:475`), `measurement_projection` (TASK-6058) · est. 250 LOC

- Create `scripts/sdd/verify_antigravity_coder_live.py` with `build_parser`, `provision_repo`, `run_backend`,
  `write_reports`, `main` exactly as the skeleton.
- Create `test_verify_antigravity_script.py` (offline: parser, report labelling, exit codes on missing prerequisites).

**NOT in scope**: running it live (TASK-6072). Any change to `parrot mcp-local`. A `parrot sdd` CLI verb for it.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `scripts/sdd/verify_antigravity_coder_live.py` | CREATE | Tier 2 verification script |
| `packages/ai-parrot/tests/flows/dev_loop/test_verify_antigravity_script.py` | CREATE | Offline tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from mcp import ClientSession, StdioServerParameters      # packages/ai-parrot/pyproject.toml:475 (mcp>=1.28.1,<2)
from mcp.client.stdio import stdio_client                 # imports in the shared venv (checked 2026-12-04)
from parrot.flows.dev_loop.sdd_coder.telemetry import AttemptUsageRow, measurement_projection   # :43 + TASK-6058
from parrot.flows.dev_loop.feature_launcher import _require_agy_hooks                          # feature_launcher.py:1125
```

### Existing Signatures to Use
```text
parrot mcp-local [OPTIONS] [NAME]      # verified via --help 2026-12-04
  --config PATH   Override .parrot/mcp-toolkits.yaml path
  project root = $PARROT_PROJECT when set, else cwd / nearest ancestor holding the config; the process chdirs there
parrot sdd install --host google --portable --path <DIR>   # verified via --help 2026-12-04
examples/sdd-coder-mcp.yaml            # shape of an sdd-coder toolkit config (toolkits: sdd-coder: class:, kwargs: roster: ...)
scripts/sdd/__init__.py exists         # scripts/sdd is a package; tests load scripts by path with importlib.util.spec_from_file_location
pricing table for estimates: packages/ai-parrot/src/parrot/observability/cost/pricing/google.json (gemini-4-* at :225,245,251)
```

### Does NOT Exist
- ~~any `stdio_client` caller under `packages/*/src` or `scripts/`~~ — this is the first
- ~~`scripts/sdd/verify_antigravity_coder_live.py`~~ — created here
- ~~a `parrot sdd verify-antigravity` CLI verb~~ — do not add one (no SCENARIOS entry needed)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "scripts/sdd/verify_antigravity_coder_live.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_verify_antigravity_script.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_require_agy_hooks"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Scripts may write to stdout; use `logging` for diagnostics, `print` only for the final one-line summary is NOT
  allowed (repo convention: never `print`) — write the summary with `sys.stdout.write`.
- `import parrot` changes the working directory (navconfig): resolve every path to absolute **before** importing
  `parrot`, pass `cwd=` / `PARROT_PROJECT` explicitly, and keep `parrot` imports inside functions.
- `provision_repo(root, with_agy_hook=True)` runs `parrot sdd install --host google --portable --path <root>` and
  then `_require_agy_hooks(root)`; a failure is a prerequisite error (exit 2).
- The temporary toolkit config lives in the disposable repo (`.parrot/mcp-toolkits.yaml`) with a roster of only
  the requested backends; the server is started with `StdioServerParameters(command="parrot",
  args=["mcp-local", "sdd-coder", "--config", <abs path>], env={…, "PARROT_PROJECT": <abs repo>})`.
- Reports: `<out>/antigravity-coder-<UTC ts>.json` and `.md`. Every estimate carries the label "estimate (model
  tokens only; excludes tool usage)" plus the sha256 of `google.json`; a `partial` coverage total is labelled
  "partial — not the billed total" (AC-10). `None` stays `null` / "unknown", never `0`.
- Exit codes: 0 every requested backend merged; 1 otherwise; 2 missing prerequisite (key, official agy, hook).
- `--keep` keeps the disposable repo; otherwise it is removed at the end (it lives under a temp dir, never under
  the repo).

---

## Implementation Blueprint

### Steps (in order)
1. Write the module skeleton below; then fill `provision_repo` (copy the mini-feature scaffolding approach of
   TASK-6070's `_mini_feature`), `run_backend` (worker tool order), `write_reports`.
2. Offline tests load the script by path.

### `scripts/sdd/verify_antigravity_coder_live.py` (CREATE)
```python
"""FEAT-966 Tier 2: drive a real `parrot mcp-local sdd-coder` server over stdio against Antigravity seats.

Usage: python scripts/sdd/verify_antigravity_coder_live.py --backend both [--native-agy] [--out artifacts/logs] [--keep]
Exit: 0 every requested backend merged; 1 otherwise; 2 missing prerequisite.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

logger = logging.getLogger("verify_antigravity_coder_live")


def build_parser() -> argparse.ArgumentParser:
    """--backend google_antigravity|google_coding|both (default both); --native-agy (optional parity probe);
    --out DIR (default artifacts/logs); --keep (keep the disposable repo)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend", choices=("google_antigravity", "google_coding", "both"), default="both")
    parser.add_argument("--native-agy", action="store_true", help="also run an agy-hosted worker parity probe")
    parser.add_argument("--out", type=Path, default=Path("artifacts/logs"))
    parser.add_argument("--keep", action="store_true", help="keep the disposable repository")
    return parser


def provision_repo(root: Path, *, with_agy_hook: bool) -> Path:
    """git init a mini feature (spec, 1–2 tasks, per-spec index). with_agy_hook runs
    `parrot sdd install --host google --portable --path <root>` and verifies the hook with _require_agy_hooks
    before returning."""
    # FILL IN — bounded by "Key Constraints" (absolute paths, explicit cwd)


async def run_backend(repo: Path, backend: str) -> Dict[str, Any]:
    """Start the server with stdio_client, call the coder_* tools in worker order, return one report row
    built with measurement_projection plus outcome and tests_passed."""
    from mcp import ClientSession, StdioServerParameters  # noqa: PLC0415
    from mcp.client.stdio import stdio_client  # noqa: PLC0415

    # FILL IN: coder_begin_execution -> coder_plan -> coder_run_chunk -> coder_wait -> coder_merge -> coder_cleanup ->
    #   coder_end_execution; read the job journal to build AttemptUsageRow(s) and project them — AC-15


def write_reports(rows: Sequence[Mapping[str, Any]], out: Path) -> tuple[Path, Path]:
    """Write <out>/antigravity-coder-<ts>.json and .md. Estimates and partial totals are labelled; the
    pricing-table sha256 and the excluded charge categories (tool usage) accompany every estimate."""
    # FILL IN — bounded by AC-10 labelling


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Exit 0 when every requested backend merged; 1 otherwise; 2 on a missing prerequisite."""
    args = build_parser().parse_args(argv)
    # FILL IN: absolute paths first; prerequisite checks -> 2; asyncio.run(run_backend(...)) per backend; write_reports


if __name__ == "__main__":
    sys.exit(main())
```

### `packages/ai-parrot/tests/flows/dev_loop/test_verify_antigravity_script.py` (CREATE)
```python
"""FEAT-966 M10: offline tests of the Tier 2 verification script."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[5] / "scripts" / "sdd" / "verify_antigravity_coder_live.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("verify_antigravity_coder_live", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_parser_defaults(script) -> None: ...                 # FILL IN: backend "both", out artifacts/logs, keep False
def test_write_reports_labels_estimates(script, tmp_path) -> None: ...  # FILL IN: pricing_table_estimate + partial rows ->
                                                              #   md says "estimate" and "partial — not the billed total"; nulls stay null
def test_missing_prerequisite_exits_2(script, monkeypatch) -> None: ...  # FILL IN: no API key / no agy -> main([...]) == 2, no server started
```
Check `parents[5]` resolves to the repo root from `packages/ai-parrot/tests/flows/dev_loop/` — adjust the index if not.

### FILL IN checklist
- [ ] `provision_repo`, `run_backend`, `write_reports`, `main` — AC-15, AC-10
- [ ] three tests

---

## Acceptance Criteria

- [ ] AC-15 (code part): `--backend both` drives a real `parrot mcp-local sdd-coder` over stdio and writes JSON +
      Markdown reports under `--out`
- [ ] AC-10: estimates and partial totals are labelled, never shown as the billed total
- [ ] No `print`, no `requests`/`httpx`; `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_verify_antigravity_script.py -q`

---

## Test Specification

`test_parser_defaults`, `test_write_reports_labels_estimates`, `test_missing_prerequisite_exits_2`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Confirm TASK-6058 and TASK-6068 are `done`.
3. Implement from the blueprint, complete every `# FILL IN:`; do not run the script live.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`; commit only the listed files.
5. Close with `parrot sdd task close TASK-6071 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6071
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: c65568ce97cb3e2970b1dada09d51059710bb85b
- Closed at (UTC): 2026-12-05T01:27:06+00:00
- Fix commits: c65568ce97cb3e2970b1dada09d51059710bb85b

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 444.2s · Tokens: n/a |
