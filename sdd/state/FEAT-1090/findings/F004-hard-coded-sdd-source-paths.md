---
id: F004
query_id: Q013
type: grep
intent: "Hard-coded source paths of the SDD package (scripts, CI, ruff, pyproject, .claude, docs)."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
lane_ids: [FC-004, FC-007, FC-118]
---

# F004 — Files that hard-code the SDD source path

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

59 lines match in `packages/ai-parrot/src/parrot` (excluding the `_assets` tree itself); most are unrelated `_assets_dir` bot attributes. SDD-asset consumers are: inside SDD, `installer._assets_root()` (`resources.files("parrot.sdd") / "_assets"`) and three techwiki template loads via `importlib.resources.files("parrot.sdd.techwiki")`; in core, three `files("parrot.sdd") / "_assets" / ...` reads in the two `_subagent_defs.py` modules. Two SDD modules bypass importlib.resources: `scripts/procedure.py` derives the commands dir from `__file__`, and `stale.py` hard-codes the monorepo path of `manifest.json`. Wheel inclusion is declared in core's `pyproject.toml` under `[tool.setuptools.package-data]` key `"parrot.sdd"` (18 patterns) plus `MANIFEST.in`.

`sdd/installer.py` (2,417 lines) resolves assets with `resources.files("parrot.sdd") / "_assets"` — import-name based, so it does not care which distribution ships the package. Two places do assume the `ai-parrot` distribution: the receipt `version` is `metadata.version("ai-parrot")`, and the missing-manifest error text says "broken ai-parrot install". The module imports core at module level (`parrot.launcher`, `parrot.mcp.portability`) and lazily (`parrot.knowledge.wiki.claude_code.installer` privates, `parrot.knowledge.wiki.claude_code.assets`, `parrot.knowledge.wiki.experience.sync`).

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

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 1, 211-224, 1104, 1751
  symbol: `_assets_root`
  excerpt: |
    """Deploy the packaged SDD flow (``parrot/sdd/_assets/``) into a repository (FEAT-633 M6, rev 0.2).
    def _assets_root() -> Traversable:
        return resources.files("parrot.sdd") / "_assets"
        path = _assets_root() / "manifest.json"
            raise RuntimeError("parrot/sdd/_assets/manifest.json is missing — broken ai-parrot install")
        payload = (_assets_root() / entry["source"]).read_bytes()
                seed = (_assets_root() / "sdd" / "CONVENTIONS.md").read_text(encoding="utf-8")

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/api.py`
  lines: 586, 677
  symbol: template loads
  excerpt: |
            template_path = importlib.resources.files("parrot.sdd.techwiki").joinpath("templates/package.md.j2")
        template_path = importlib.resources.files("parrot.sdd.techwiki").joinpath("templates/module.md.j2")

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/bundle.py`
  lines: 360
  symbol: template load
  excerpt: |
        path = importlib.resources.files("parrot.sdd.techwiki").joinpath(f"templates/{name}")

- path: `packages/ai-parrot/src/parrot/sdd/scripts/procedure.py`
  lines: 24
  symbol: `COMMANDS_DIR`
  excerpt: |
    COMMANDS_DIR = Path(__file__).resolve().parent.parent / "_assets" / "claude" / "commands"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py`
  lines: 25, 100, 115, 123
  symbol: core consumer of packaged agent definitions
  excerpt: |
    ``parrot/sdd/_assets/claude/agents/<name>.md`` (FEAT-633 C2) — the ONLY
            target = files("parrot.sdd") / "_assets" / "agents" / "agents" / name / "agent.md"
            target = files("parrot.sdd") / "_assets" / "claude" / "agents" / f"{name}.md"

- path: `packages/ai-parrot/src/parrot/flows/dev_flow/_subagent_defs.py`
  lines: 19, 85
  symbol: core consumer of packaged agent definitions
  excerpt: |
    ``parrot/sdd/_assets/claude/agents/<name>.md`` (FEAT-633 C2), generated
        target = files("parrot.sdd") / "_assets" / "claude" / "agents" / f"{name}.md"

- path: `packages/ai-parrot/pyproject.toml`
  lines: 1035-1058
  symbol: `[tool.setuptools.package-data]` → `"parrot.sdd"`
  excerpt: |
    # FEAT-633: packaged SDD flow assets deployed by `parrot sdd install`, read via importlib.resources.
    # Explicit per-subdir patterns (one per _assets/ subtree); test_check_asset_sync asserts they cover
    # every manifest entry, so a new subtree fails CI instead of silently missing from the wheel.
    "parrot.sdd" = [
        "_assets/manifest.json",
        "_assets/claude/commands/*.md",
        ...
        "techwiki/templates/*.j2",
        "techwiki/templates/*.md.j2",
    ]

- path: `packages/ai-parrot/MANIFEST.in`
  lines: 3
  symbol: sdist graft
  excerpt: |
    graft src/parrot/sdd/_assets

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 407, 609
  symbol: `_check_sdd_assets`
  excerpt: |
        checks.extend(_check_sdd_assets(root, status))
    def _check_sdd_assets(root: Path, status: dict[str, Any] | None) -> list[DoctorCheck]:

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 26-35
  symbol: `imports`
  excerpt: |
    from importlib import metadata, resources
    from importlib.resources.abc import Traversable
    from pathlib import Path
    from typing import TYPE_CHECKING, Any, Literal, Sequence
    
    from pydantic import BaseModel
    
    from parrot.launcher import managed_launcher_on_path, script_path
    from parrot.mcp.portability import project_venv_active
    from parrot.sdd.audit import EXTERNAL_TOOL_RE, missing_tools, scan_paths  # TASK-4070

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 42-48
  symbol: `constants`
  excerpt: |
    SUPPORTED_HOSTS: tuple[str, ...] = ("claude", "codex", "google")
    SDD_TOOLKITS: tuple[str, ...] = ("sdd-coder", "bounded-source")
    MANIFEST_SCHEMA_VERSION = 1
    SETTINGS_PATH = Path(".claude/settings.json")
    RECEIPT_PATH = Path("sdd/.sdd-installed.json")  # C4: committed with sdd/; .parrot/ is gitignored (.gitignore:411)
    RECEIPT_SCHEMA_VERSION = 1

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 67-87
  symbol: `worktree_root_scope`
  excerpt: |
        from parrot.sdd.config import worktree_root
    
        resolved, repo = worktree_root(root).resolve(), Path(root).resolve()

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 138
  symbol: `GUARD_HOOK_LINE`
  excerpt: |
    GUARD_HOOK_LINE = "parrot sdd worktree guard --hook || exit 2"

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 211-213
  symbol: `_assets_root`
  excerpt: |
    def _assets_root() -> Traversable:
        return resources.files("parrot.sdd") / "_assets"

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 222-224
  symbol: `manifest load`
  excerpt: |
        path = _assets_root() / "manifest.json"
            raise RuntimeError("parrot/sdd/_assets/manifest.json is missing — broken ai-parrot install")

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 289-292
  symbol: `load_receipt`
  excerpt: |
        Shape: ``{"schema_version": 1, "version": "<ai-parrot that wrote it>" | None, "files": {target: sha256},

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 331-332
  symbol: `_package_version`
  excerpt: |
            return metadata.version("ai-parrot")
        except metadata.PackageNotFoundError:  # pragma: no cover — running from a bare source tree

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 336-339
  symbol: `_save_receipt`
  excerpt: |
        """Write the receipt once (sorted keys, indent 2, trailing newline), stamped with the running ai-parrot version."""
        receipt["schema_version"] = RECEIPT_SCHEMA_VERSION
        receipt["version"] = _package_version()

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 429
  symbol: `claude_code installer privates`
  excerpt: |
        from parrot.knowledge.wiki.claude_code.installer import _load_settings, _write_settings  # lazy, as for ledger hooks

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 1562-1563
  symbol: `ledger hooks`
  excerpt: |
        from parrot.knowledge.wiki.claude_code import assets as claude_assets
        from parrot.knowledge.wiki.claude_code.installer import _git_hook_path, _install_ledger_hooks  # C23

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 1587
  symbol: `experience sync`
  excerpt: |
        from parrot.knowledge.wiki.experience.sync import register_namespace

## Notes

- `scripts/sdd/agy_hook.sh` is in the match list; the line I saw in it is `src="$top/packages/ai-parrot/src"` (line 19, FC-011) — the exact `src/parrot/sdd` line in that file was not read.
- Paths that hard-code the package source root without the `/parrot/sdd` suffix are not matched here: `scripts/sdd/heal_orphans.sh:10`, `scripts/sdd/close_task.sh:11`, `scripts/sdd/launch_worker.sh:34` (FC-011), and `native_claude_sandbox.py:342` building `root / "packages" / "ai-parrot" / "src" / "parrot"` (FC-008).
- The experience lessons and ledger JSONL files are append-only records; they carry old paths as historical text.

- `files("parrot.sdd")` resolves by import name, so those calls are indifferent to which distribution ships the package; `resources.files` on a PEP 420 namespace portion is not at issue because `parrot.sdd` itself would remain a regular package (whether `parrot/sdd/__init__.py` exists today was not checked in this lane).
- `installer.py:224`'s error text says "broken ai-parrot install"; `_subagent_defs.py` in core reading SDD assets is a core → SDD data dependency in addition to the code imports in FC-001.
- The package-data comment says `test_check_asset_sync` asserts the patterns cover every manifest entry (`tests/sdd_scripts/test_check_asset_sync.py`, also in FC-003/FC-004 lists), so it reads core's pyproject.
- `"parrot.flows.dev_loop" = ["_subagent_data/*.md"]` (pyproject line 1058) is a separate core asset set, unaffected.

- The receipt `version` field records the `ai-parrot` version, and `sdd status` prints it as "receipt version" (`parrot/sdd/cli.py` line 295). With independent versions (FC-123) the SDD assets would be versioned by a different distribution than the one this call names.
- SDD uses private core names: `_load_settings`, `_write_settings`, `_git_hook_path`, `_install_ledger_hooks` from `parrot.knowledge.wiki.claude_code.installer` (lines 429, 506, 585, 632, 669, 1317, 1325, 1563 as grep hits).
- Core uses private installer names in turn: `_agy_permissions_report` (FC-106), and the SDD tests patch `installer._agy_candidates` / `_AGY_SETTINGS` (FC-131).
- Lines 161-2417 were seen only through one grep; `sdd_status`, `install_sdd_integration` and the manifest loader body were not read.
