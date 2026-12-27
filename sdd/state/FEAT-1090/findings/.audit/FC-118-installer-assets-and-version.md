---
id: FC-118
query_id: Q047
type: read
intent: "Installer asset-root resolution and receipts (what assumes parrot.sdd is in the ai-parrot dist)."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-118 — installer: assets via resources.files("parrot.sdd"), receipt version from metadata.version("ai-parrot")

## Summary

`sdd/installer.py` (2,417 lines) resolves assets with `resources.files("parrot.sdd") / "_assets"` — import-name based, so it does not care which distribution ships the package. Two places do assume the `ai-parrot` distribution: the receipt `version` is `metadata.version("ai-parrot")`, and the missing-manifest error text says "broken ai-parrot install". The module imports core at module level (`parrot.launcher`, `parrot.mcp.portability`) and lazily (`parrot.knowledge.wiki.claude_code.installer` privates, `parrot.knowledge.wiki.claude_code.assets`, `parrot.knowledge.wiki.experience.sync`).

## Citations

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

- The receipt `version` field records the `ai-parrot` version, and `sdd status` prints it as "receipt version" (`parrot/sdd/cli.py` line 295). With independent versions (FC-123) the SDD assets would be versioned by a different distribution than the one this call names.
- SDD uses private core names: `_load_settings`, `_write_settings`, `_git_hook_path`, `_install_ledger_hooks` from `parrot.knowledge.wiki.claude_code.installer` (lines 429, 506, 585, 632, 669, 1317, 1325, 1563 as grep hits).
- Core uses private installer names in turn: `_agy_permissions_report` (FC-106), and the SDD tests patch `installer._agy_candidates` / `_AGY_SETTINGS` (FC-131).
- Lines 161-2417 were seen only through one grep; `sdd_status`, `install_sdd_integration` and the manifest loader body were not read.
