---
id: FC-004
query_id: Q013
type: grep
intent: "Hard-coded source paths of the SDD package (scripts, CI, ruff, pyproject, .claude, docs)."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
---

# FC-004 — Files that hard-code the SDD source path

## Summary

78 files contain `src/parrot/sdd` (which also covers `packages/ai-parrot/src/parrot/sdd`), searched from the repo root including hidden files, excluding `sdd/tasks`, `sdd/specs`, `sdd/proposals`, `sdd/state`, `sdd/briefs`, `wiki`, `artifacts`, `.git`, `.parrot`, `.venv` and anything gitignored. Functional hits are few: `.github/workflows/ci.yml`, `packages/ai-parrot/MANIFEST.in`, `scripts/sdd/check_asset_sync.py`, `scripts/sdd/agy_hook.sh`, `packages/ai-parrot/src/parrot/sdd/stale.py` and 28 test files (8 in `tests/sdd_scripts`, 12 in `packages/ai-parrot/tests/sdd`, 7 in `packages/ai-parrot/tests/flows`, 1 in `packages/ai-parrot/tests/memory`). The other 45 are recorded data (`sdd/experience/lessons/*.jsonl`, `sdd/ledger/*.jsonl`, one review). No hit in `.claude/`, `.agent/`, `.agents/`, `.codex/`, `docs/`, `ruff.toml`, `pytest.ini` or the root `pyproject.toml`.

| Location | Files |
|---|---|
| `.github/workflows` | 1 |
| `packages/ai-parrot` | 1 |
| `packages/ai-parrot/src` | 1 |
| `packages/ai-parrot/tests/flows` | 7 |
| `packages/ai-parrot/tests/memory` | 1 |
| `packages/ai-parrot/tests/sdd` | 12 |
| `scripts/sdd` | 2 |
| `sdd/experience/lessons` | 42 |
| `sdd/ledger` | 2 |
| `sdd/reviews` | 1 |
| `tests/sdd_scripts` | 8 |

## Citations

- path: `packages/ai-parrot/MANIFEST.in`
  lines: 3
  symbol: sdist asset graft
  excerpt: |
    graft src/parrot/sdd/_assets

- path: `.github/workflows/ci.yml`
  lines: 174-178
  symbol: asset audit step
  excerpt: |
      - name: Scan packaged SDD assets for publication-unsafe content (FEAT-633)
          uv run --no-sync python -m parrot.sdd.audit
          packages/ai-parrot/src/parrot/sdd/_assets
          --root packages/ai-parrot/src/parrot/sdd/_assets

- path: `scripts/sdd/check_asset_sync.py`
  lines: 27
  symbol: `ASSETS_DIR`
  excerpt: |
    ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")

- path: `packages/ai-parrot/src/parrot/sdd/stale.py`
  lines: 68
  symbol: `SOURCE_CHECKOUT_MARKER`
  excerpt: |
    SOURCE_CHECKOUT_MARKER = Path("packages/ai-parrot/src/parrot/sdd/_assets/manifest.json")

- path: `.github/workflows/ci.yml`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/MANIFEST.in`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/src/parrot/sdd/stale.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_done_optimization_contract.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_secondopinion_brief.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/memory/dynamics/test_prompt_contract.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_agy_agents.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_agy_permissions.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_agy_worker_prompt.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_installer.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_lint_scope_contract.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_optional_command_refs.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_worker_notification.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `packages/ai-parrot/tests/sdd/test_worker_notification_protocol.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `scripts/sdd/agy_hook.sh`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `scripts/sdd/check_asset_sync.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `sdd/ledger/events.jsonl`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `sdd/ledger/issues.jsonl`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `sdd/reviews/FEAT-633-foreign-repo-assets-review.md`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `tests/sdd_scripts/test_check_asset_sync.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `tests/sdd_scripts/test_command_contracts.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `tests/sdd_scripts/test_feat699_doc_contract.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `tests/sdd_scripts/test_feat709_doc_contract.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `tests/sdd_scripts/test_necessity_ladder_contract.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `tests/sdd_scripts/test_python_free_snippets.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `tests/sdd_scripts/test_sdd_done_brief_contract.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `tests/sdd_scripts/test_sdd_done_hooks_contract.py`
  lines: n/a (files-only query)
  symbol: names `src/parrot/sdd`

- path: `sdd/experience/lessons`
  lines: n/a
  symbol: 42 `*.jsonl` lesson records naming the path (recorded data, list omitted)

## Notes

- `scripts/sdd/agy_hook.sh` is in the match list; the line I saw in it is `src="$top/packages/ai-parrot/src"` (line 19, FC-011) — the exact `src/parrot/sdd` line in that file was not read.
- Paths that hard-code the package source root without the `/parrot/sdd` suffix are not matched here: `scripts/sdd/heal_orphans.sh:10`, `scripts/sdd/close_task.sh:11`, `scripts/sdd/launch_worker.sh:34` (FC-011), and `native_claude_sandbox.py:342` building `root / "packages" / "ai-parrot" / "src" / "parrot"` (FC-008).
- The experience lessons and ledger JSONL files are append-only records; they carry old paths as historical text.
