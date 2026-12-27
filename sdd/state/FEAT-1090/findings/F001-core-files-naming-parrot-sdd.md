---
id: F001
query_id: Q010
type: grep
intent: "Exact list of core files (outside parrot/sdd) that name parrot.sdd, split into module-level, lazy and string references."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
lane_ids: [FC-001, FC-009, FC-101, FC-104, FC-110, FC-111, FC-113, FC-116]
---

# F001 — Core files outside parrot/sdd that name parrot.sdd

## Summary

`rg 'parrot\.sdd'` over `packages/ai-parrot/src/parrot` excluding `sdd/` returns 63 lines in 19 files. An AST pass over the same tree classifies them as: 41 import statements (6 unconditional module-level, 2 module-level inside a `try` in compatibility shims, 1 under `TYPE_CHECKING`, 32 lazy inside functions), 6 string references (3 `files("parrot.sdd")`, 2 `-m parrot.sdd.scripts.*` argv, 1 CLI dispatch-table entry), 3 hits on the TOML key `[tool.parrot.sdd]` (not a module reference), and 13 comment/docstring/user-message lines. The unconditional module-level imports sit in `conf.py` and four `knowledge/wiki` modules; no relative import of `sdd` exists in core. The private names imported are `parrot.sdd.jira_auto._enabled/_intent_path/_primary_checkout/_write_intent/_git`, `ensure_worktree._clear_sandbox_config_lock` and `installer._agy_permissions_report`.

Per file (lines → kind):

| File (under `packages/ai-parrot/src/parrot/`) | module | try/TYPE_CHECKING | lazy | string | toml-key | comment/doc/msg | total |
|---|---|---|---|---|---|---|---|
| `self_/doctor.py` | 0 | 0 | 10 (299, 420, 436, 461, 466, 484, 517, 518, 598, 645) | 0 | 0 | 7 (5, 302, 315, 464, 487, 521, 619) | 17 |
| `conf.py` | 1 (1017) | 0 | 0 | 0 | 0 | 1 (1015) | 2 |
| `launcher.py` | 0 | 0 | 3 (410, 416, 425) | 0 | 0 | 0 | 3 |
| `cli/__init__.py` | 0 | 0 | 0 | 1 (194) | 0 | 0 | 1 |
| `flows/dev_flow/_subagent_defs.py` | 0 | 0 | 0 | 1 (85) | 0 | 0 | 1 |
| `flows/dev_loop/_subagent_defs.py` | 0 | 0 | 0 | 2 (115, 123) | 0 | 0 | 2 |
| `flows/dev_loop/feature_launcher.py` | 0 | 0 | 6 (718, 1018, 1048, 1069, 1205, 1362) | 2 (643, 664) | 0 | 1 (1059) | 9 |
| `flows/dev_loop/native_claude_sandbox.py` | 0 | 1 try (21) | 0 | 0 | 0 | 1 (1) | 2 |
| `flows/dev_loop/worktree_environment.py` | 0 | 1 try (22) | 0 | 0 | 0 | 1 (1) | 2 |
| `flows/dev_loop/sdd_coder/engine.py` | 0 | 0 | 3 (7126, 7127, 7128) | 0 | 0 | 0 | 3 |
| `knowledge/lint/packs/procedure.py` | 0 | 0 | 1 (31) | 0 | 0 | 0 | 1 |
| `knowledge/wiki/cli.py` | 0 | 0 | 2 (3904, 4001) | 0 | 0 | 0 | 2 |
| `knowledge/wiki/claude_code/welcome.py` | 0 | 0 | 2 (141, 211) | 0 | 3 (173, 177, 180) | 0 | 5 |
| `knowledge/wiki/ledger/integration.py` | 3 (33, 34, 35) | 0 | 1 (261) | 0 | 0 | 1 (254) | 5 |
| `knowledge/wiki/ledger/service.py` | 0 | 0 | 2 (144, 145) | 0 | 0 | 1 (131) | 3 |
| `knowledge/wiki/ledger/jira_export.py` | 0 | 1 TYPE_CHECKING (15) | 0 | 0 | 0 | 0 | 1 |
| `knowledge/wiki/ledger/sdd_meta.py` | 1 (23) | 0 | 0 | 0 | 0 | 0 | 1 |
| `knowledge/wiki/procedure/index.py` | 1 (15) | 0 | 0 | 0 | 0 | 0 | 1 |
| `knowledge/wiki/procedure/operations.py` | 0 | 0 | 2 (104, 105) | 0 | 0 | 0 | 2 |
| **Total (19 files)** | **6** | **3** | **32** | **6** | **3** | **13** | **63** |

10 matching lines in 3 files under `packages/ai-parrot/src/parrot/knowledge`. `knowledge/wiki/ledger/integration.py` imports six names from `parrot.sdd.jira_auto` at module level, five of them private (`_enabled`, `_intent_path`, `_primary_checkout`, `_write_intent`, `_git`) plus the public `dispatch`; `knowledge/wiki/ledger/service.py` lazily imports `_enabled` and `_primary_checkout` inside `_jira_auto_eligibility`. The remaining hits are the `jira_auto_eligible` event field. In the other direction `sdd/jira_auto.py` imports `parrot.knowledge.wiki.ledger.jira_export` (module level) and `ledger.service` (lazy), so the two packages are mutually dependent through this module.

`sdd/config.py` (394 lines) is a pydantic + stdlib module: three models (`ProcedureSettings`, `JiraSyncSettings`, `SddConfig`), two exceptions, four constants, and nine functions. Its only non-stdlib, non-pydantic imports are both inside `parrot.sdd`: a module-level `from parrot.sdd.techwiki.config import TechwikiConfig` (the type of the `SddConfig.techwiki` field) and a lazy `from parrot.sdd.scripts import remove_worktree` inside `legacy_migration_recipe`. `worktree_root_setting` and `worktree_root` read only `os.environ[WORKTREE_BASE_PATH]` and their arguments; `load_sdd_config` reads `<root>/sdd/config.json` and returns defaults when there is no repository or no file.

`parrot/conf.py` has an unconditional module-level `from parrot.sdd.config import worktree_root` at line 1017 and calls it once to build the `WORKTREE_BASE_PATH` setting. There is no try/except: without `parrot.sdd.config`, `import parrot.conf` fails. Importing `parrot.sdd.config` also imports `parrot.sdd.techwiki.config` (FC-101, FC-116).

`knowledge/wiki/ledger/integration.py` imports at module level `load_sdd_config`, `worktree_root` from `parrot.sdd.config` and `_enabled`, `_intent_path`, `_primary_checkout`, `_write_intent`, `dispatch`, `_git` (as `_jira_git`) from `parrot.sdd.jira_auto`. Five of those six jira_auto names are underscore-private. A sixth SDD use is a lazy `in_sandbox` import from `parrot.sdd.scripts.worktree_sync`. Because the imports are unguarded and at module level, importing this ledger module fails without `parrot.sdd`; and `parrot.sdd.jira_auto` itself imports `parrot.knowledge.wiki.ledger.jira_export` (FC-115), so the two packages import each other.

`_jira_auto_eligibility(origin)` lazily imports `load_sdd_config` and the jira_auto privates `_enabled` and `_primary_checkout` inside `try/except Exception`. Any failure, including a missing `parrot.sdd`, logs a warning and returns `None` (the Jira marker is omitted); the ledger issue is still recorded.

`op_procedure_next` in `knowledge/wiki/procedure/operations.py` lazily imports `checkout_root` (scripts.procedure_advice) and `SddProbeRunner`, `scope_for` (scripts.procedure_probes). The surrounding handlers turn any exception into `OperationResult(is_error=True)`; a missing `parrot.sdd` therefore yields the text "ModuleNotFoundError: ..." rather than a crash. The no-plane messages name the SDD command `parrot sdd procedure build`.

`sdd/techwiki/config.py` (57 lines) defines `TechwikiPackage`, `TechwikiConfig` (both `extra="forbid"`) and `load_techwiki_config(root)`. Its imports are stdlib plus pydantic; it imports nothing from `parrot`. `SddConfig.techwiki: TechwikiConfig | None` makes `parrot.sdd.config` import this module at load time, so any place that hosts `SddConfig` needs `TechwikiConfig` (or the field's type) importable.

## Citations

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 1014-1019
  symbol: `WORKTREE_BASE_PATH`
  excerpt: |
    # Absolute path under which feature worktrees are created (FEAT-802: one resolver,
    # parrot.sdd.config.worktree_root). Default BASE_DIR/.parrot/worktrees; a relative
    # WORKTREE_BASE_PATH joins BASE_DIR, an absolute one is honored verbatim (FEAT-253 G1).
    from parrot.sdd.config import worktree_root as _worktree_root  # noqa: E402 -- pydantic-only module, no cycle

    WORKTREE_BASE_PATH: str = str(_worktree_root(BASE_DIR, override=config.get("WORKTREE_BASE_PATH", fallback=None)))

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 33-35
  symbol: module imports
  excerpt: |
    from parrot.sdd.config import load_sdd_config, worktree_root
    from parrot.sdd.jira_auto import _enabled, _intent_path, _primary_checkout, _write_intent, dispatch
    from parrot.sdd.jira_auto import _git as _jira_git

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 254-261
  symbol: lazy `in_sandbox` import
  excerpt: |
    # The FEAT-813 sandbox push guard value (``parrot.sdd.scripts.worktree_push_protection.NO_PUSH``).
    ...
        from parrot.sdd.scripts.worktree_sync import in_sandbox

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: 23
  symbol: module import
  excerpt: |
    from parrot.sdd.config import SddConfig, find_repo_root, load_sdd_config, worktree_root_setting

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/index.py`
  lines: 15
  symbol: module import
  excerpt: |
    from parrot.sdd.scripts.procedure_sources import skill_directories, source_paths

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py`
  lines: 15
  symbol: TYPE_CHECKING import
  excerpt: |
        from parrot.sdd.config import JiraSyncSettings

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 131-145
  symbol: `_jira_auto_eligibility`
  excerpt: |
        from parrot.sdd.config import load_sdd_config
        from parrot.sdd.jira_auto import _enabled, _primary_checkout

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 400-425
  symbol: `main_parrot`
  excerpt: |
    SDD_HOOK_ARGV = ["sdd", "worktree", "guard", "--hook"]
    DANGEROUS_HOOK_ARGV = ["sdd", "hooks", "dangerous-actions", "--hook"]  # FEAT-633 C32
    EXPERIENCE_HOOK_ARGV = ["sdd", "experience", "hook"]
    ...
                from parrot.sdd.scripts.experience_hook import main
            from parrot.sdd.scripts.worktree_environment import main as hook_main
            from parrot.sdd.scripts.dangerous_actions import main as dangerous_main

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 193-194
  symbol: lazy sub-command dispatch table
  excerpt: |
    # FEAT-633 — SDD flow installer (parrot sdd install|uninstall|status|run).
    "sdd": "parrot.sdd.cli",

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 5, 299-302, 420, 436, 461-466, 484-487, 517-521, 598, 619, 645
  symbol: `_check_sdd_assets` and sibling checks
  excerpt: |
    "sdd" (full with SDD readiness forced). Every parrot.sdd.* import is lazy and absence-tolerant.
        from parrot.sdd.config import load_sdd_config  # TASK-4299 — lazy on purpose
                                  detail="parrot.sdd.config unavailable in this build; assuming base branch 'dev'")
        from parrot.sdd.scripts.native_claude_sandbox import resolve_sandbox_mode  # lazy on purpose
        from parrot.sdd.deny_rules import scan_deny_rules  # lazy on purpose
        from parrot.sdd.installer import worktree_test_isolation  # TASK-5118 — lazy on purpose
        from parrot.sdd.installer import project_conventions_gaps  # FEAT-1042 — lazy, like _check_worktree_tests
        from parrot.sdd.config import legacy_migration_recipe, legacy_worktrees  # lazy on purpose
        from parrot.sdd.installer import sdd_status  # TASK-4091 — lazy on purpose
        from parrot.sdd.audit import missing_tools, scan_paths  # TASK-4070 — lazy on purpose

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 643, 660-664, 718, 1018, 1048, 1059, 1069, 1205, 1362
  symbol: `ensure_feature_worktree` and helpers
  excerpt: |
        _run([sys.executable, "-m", "parrot.sdd.scripts.worktree_root", "--root", str(primary)], cwd=primary)
            "parrot.sdd.scripts.ensure_worktree",
        from parrot.sdd.scripts.ensure_worktree import _clear_sandbox_config_lock
    from parrot.sdd.scripts import coder_preflight
    from parrot.sdd.scripts import worktree_push_protection
    from parrot.sdd.scripts import worktree_signing
        from parrot.sdd.scripts.worktree_sync import stale_base_summary
    from parrot.sdd.installer import _agy_permissions_report

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/native_claude_sandbox.py`
  lines: 1-33
  symbol: compatibility shim
  excerpt: |
    if __name__ == "__main__":
        ...
        runpy.run_path(
            str(Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "native_claude_sandbox.py"),
    else:
        try:
            from parrot.sdd.scripts import native_claude_sandbox as _impl
        except ImportError:  # python -S sibling import: no site-packages, so no `parrot` — load by path
            _path = Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "native_claude_sandbox.py"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/worktree_environment.py`
  lines: 1-27
  symbol: compatibility shim
  excerpt: |
    """Compatibility shim — moved to ``parrot.sdd.scripts.worktree_environment`` (FEAT-633 C16/C19).
            str(Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "worktree_environment.py"),
            from parrot.sdd.scripts import worktree_environment as _impl
            _path = Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "worktree_environment.py"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py`
  lines: 115-123
  symbol: packaged agent definition lookup
  excerpt: |
            target = files("parrot.sdd") / "_assets" / "agents" / "agents" / name / "agent.md"
            target = files("parrot.sdd") / "_assets" / "claude" / "agents" / f"{name}.md"

- path: `packages/ai-parrot/src/parrot/flows/dev_flow/_subagent_defs.py`
  lines: 85
  symbol: packaged agent definition lookup
  excerpt: |
        target = files("parrot.sdd") / "_assets" / "claude" / "agents" / f"{name}.md"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
  lines: 7126-7128
  symbol: lazy imports
  excerpt: |
                from parrot.sdd.config import ProcedureSettings, load_sdd_config
                from parrot.sdd.scripts.procedure import render_brief
                from parrot.sdd.scripts.procedure_probes import SddProbeRunner, scope_for

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  lines: 3904, 4001
  symbol: lazy imports
  excerpt: |
        from parrot.sdd.config import SddConfigError, load_sdd_config
        from parrot.sdd.config import SddConfigError, ledger_destination, load_sdd_config

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/operations.py`
  lines: 104-105
  symbol: lazy imports
  excerpt: |
            from parrot.sdd.scripts.procedure_advice import checkout_root
            from parrot.sdd.scripts.procedure_probes import SddProbeRunner, scope_for

- path: `packages/ai-parrot/src/parrot/knowledge/lint/packs/procedure.py`
  lines: 31
  symbol: lazy import
  excerpt: |
            from parrot.sdd.scripts.procedure_probes import PROBE_COSTS

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/welcome.py`
  lines: 141, 173-180, 211
  symbol: lazy `MODE_ENV` import; `[tool.parrot.sdd]` TOML key
  excerpt: |
            from parrot.sdd.scripts.native_claude_sandbox import MODE_ENV
        """Set [tool.parrot.sdd] sandbox = value with minimal text edits; validate with tomllib."""
        section_start = next((index for index, line in enumerate(lines) if line.strip() == "[tool.parrot.sdd]"), None)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 33-35
  symbol: module-level imports
  excerpt: |
    from parrot.sdd.config import load_sdd_config, worktree_root
    from parrot.sdd.jira_auto import _enabled, _intent_path, _primary_checkout, _write_intent, dispatch
    from parrot.sdd.jira_auto import _git as _jira_git

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 468, 521
  symbol: `jira_auto_eligible` payload checks
  excerpt: |
            if not deferred and not any(event.payload.get("jira_auto_eligible") is True for event in openings):
                if event.payload.get("jira_auto_eligible") is not True:

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 127-145, 321-329
  symbol: `_jira_auto_eligibility`
  excerpt: |
    def _jira_auto_eligibility(origin: Path) -> bool | None:
        :func:`parrot.sdd.jira_auto.prepare`.
            from parrot.sdd.config import load_sdd_config
            from parrot.sdd.jira_auto import _enabled, _primary_checkout
            jira_auto_eligible = await asyncio.to_thread(_jira_auto_eligibility, self.shared_root)
                jira_auto_eligible=jira_auto_eligible,

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  lines: 42
  symbol: `jira_auto_eligible` field
  excerpt: |
        jira_auto_eligible: bool | None = Field(default=None, exclude_if=lambda value: value is None)

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 20, 220
  symbol: reverse imports (SDD → ledger)
  excerpt: |
    from parrot.knowledge.wiki.ledger.jira_export import JiraSyncUnavailable, JiraWriter, build_writer
    from parrot.knowledge.wiki.ledger.service import LedgerService

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 3-16
  symbol: `module imports`
  excerpt: |
    from __future__ import annotations
    import json
    import os
    import re
    import shlex
    import subprocess
    from collections.abc import Sequence
    from pathlib import Path
    from typing import Literal
    from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 16
  symbol: `TechwikiConfig import`
  excerpt: |
    from parrot.sdd.techwiki.config import TechwikiConfig

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 18-19
  symbol: `CONFIG_PATH`
  excerpt: |
    CONFIG_PATH = Path("sdd/config.json")
    _BRANCH_FIELDS = ("base_branch", "staging_branch", "hotfix_base", "ledger_branch")

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 22
  symbol: `SddConfigError`
  excerpt: |
    class SddConfigError(ValueError):

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 26-36
  symbol: `ProcedureSettings`
  excerpt: |
    class ProcedureSettings(BaseModel):
        model_config = ConfigDict(extra="forbid")
        enabled: bool = True
        enforce: bool = True
        brief_max_lines: int = 8
        remote_probe_timeout_seconds: int = 5
        skill_directories: list[str] = Field(default_factory=lambda: ["skills"])

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 49-71
  symbol: `JiraSyncSettings`
  excerpt: |
    class JiraSyncSettings(BaseModel):

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 102-126
  symbol: `SddConfig`
  excerpt: |
        base_branch: str = "dev"
        staging_branch: str | None = None
        hotfix_base: str = "main"
        ledger_branch: str | None = None
        issue_tracker: Literal["jira", "none"] = "none"
        techwiki: TechwikiConfig | None = None
        procedure: ProcedureSettings | None = None
        fix_max_workers: int = Field(default=3, ge=1)
        jira: JiraSyncSettings | None = None

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 174-176
  symbol: `ledger_destination`
  excerpt: |
    def ledger_destination(config: SddConfig) -> str:

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 179-181
  symbol: `default_sdd_config`
  excerpt: |
    def default_sdd_config() -> SddConfig:

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 184-194
  symbol: `find_repo_root`
  excerpt: |
    def find_repo_root(start: Path | None = None) -> Path | None:

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 197-199
  symbol: `DEFAULT_WORKTREE_ROOT / LEGACY_WORKTREE_ROOT / WORKTREE_ROOT_ENV`
  excerpt: |
    DEFAULT_WORKTREE_ROOT: str = ".parrot/worktrees"
    LEGACY_WORKTREE_ROOT: str = ".claude/worktrees"
    WORKTREE_ROOT_ENV: str = "WORKTREE_BASE_PATH"

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 202
  symbol: `LegacyWorktreesError`
  excerpt: |
    class LegacyWorktreesError(RuntimeError):

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 206-223
  symbol: `worktree_root_setting`
  excerpt: |
    def worktree_root_setting(override: str | None = None) -> str:
        """Return the configured raw worktree root without consulting application configuration.

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 226-238
  symbol: `worktree_root`
  excerpt: |
    def worktree_root(repo_root: Path, override: str | None = None) -> Path:
        setting = worktree_root_setting(override)
        root = Path(setting) if os.path.isabs(setting) else Path(repo_root) / setting
        return Path(os.path.normpath(root.absolute()))

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 241
  symbol: `legacy_worktrees`
  excerpt: |
    def legacy_worktrees(repo_root: Path) -> list[Path]:

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 278-358
  symbol: `legacy_migration_recipe`
  excerpt: |
    def legacy_migration_recipe(repo_root: Path, paths: Sequence[Path]) -> list[str]:

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 327-330
  symbol: `lazy remove_worktree import`
  excerpt: |
        from parrot.sdd.scripts import remove_worktree  # lazy: remove_worktree imports this module
    
        for old_path, _ in topmost:
            live = remove_worktree.live_processes_in(old_path)

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 361-380
  symbol: `load_sdd_config`
  excerpt: |
        base = root or find_repo_root()
        if base is None:
            return default_sdd_config()
        path = base / CONFIG_PATH
        if not path.is_file():
            return default_sdd_config()

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 383-394
  symbol: `write_default_config`
  excerpt: |
    def write_default_config(root: Path) -> Path:

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 30-35
  symbol: `module imports`
  excerpt: |
    from parrot.knowledge.wiki.ledger.service import LedgerService
    from parrot.knowledge.wiki.ledger.shared_log import ARCHIVE_REL_DIR, SHARED_LOG_REL_PATH, shared_log_files
    from parrot.knowledge.wiki.store import WikiStoreBusy
    from parrot.sdd.config import load_sdd_config, worktree_root
    from parrot.sdd.jira_auto import _enabled, _intent_path, _primary_checkout, _write_intent, dispatch
    from parrot.sdd.jira_auto import _git as _jira_git

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 42-43
  symbol: `_DEFERRED_DIR / _SNAPSHOT_REL_PATH`
  excerpt: |
    _DEFERRED_DIR = "sdd/state/jira-auto-deferred"
    _SNAPSHOT_REL_PATH = "sdd/ledger/issues.jsonl"

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 254-263
  symbol: `_sandboxed`
  excerpt: |
    # The FEAT-813 sandbox push guard value (``parrot.sdd.scripts.worktree_push_protection.NO_PUSH``).
    _GUARD_PUSHURL = "no_push"
    
    
    def _sandboxed() -> bool:
        # Imported here: worktree_sync pulls in the worktree tooling, which every other ``wikitoolkit`` command skips.
        from parrot.sdd.scripts.worktree_sync import in_sandbox
    
        return in_sandbox()

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 288-291
  symbol: `intent write`
  excerpt: |
        path = _intent_path(root, "group", feature_id)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 307
  symbol: `snapshot read`
  excerpt: |
        for line in _jira_git(root, "show", f"HEAD:{_SNAPSHOT_REL_PATH}", check=False).split("\n"):

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 448
  symbol: `dispatch call`
  excerpt: |
                if await dispatch(await self._primary_root(), self.branch):

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 471-474
  symbol: `gate`
  excerpt: |
                primary = _primary_checkout(root)
                if not _enabled(primary):
                config = load_sdd_config(primary)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 526-528
  symbol: `deferred marker`
  excerpt: |
                    if _intent_path(root, "group", feature_id).exists() or marker.exists():
                    _write_intent(marker, {"event_id": event.event_id, "identity": feature_id, "issue_id": event.subject})

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 627
  symbol: `temp worktree`
  excerpt: |
            tmp = worktree_root(primary) / f"_ledger-outbox-{uuid.uuid4()}"

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 127-154
  symbol: `_jira_auto_eligibility`
  excerpt: |
        try:
            # Imported here so a Jira-side import problem can never lose a source issue.
            from parrot.sdd.config import load_sdd_config
            from parrot.sdd.jira_auto import _enabled, _primary_checkout
    
            primary = _primary_checkout(origin)
            if not _enabled(primary):
                return None
            config = load_sdd_config(primary)
        except Exception as exc:  # noqa: BLE001 - recording the issue outranks the Jira marker

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 152-154
  symbol: `fallback`
  excerpt: |
            logger.warning("Jira auto-creation not granted to new ledger issue: %s", exc)
            return None
        return True if config.issue_tracker == "jira" and config.jira is not None else None

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/operations.py`
  lines: 90-98
  symbol: `op_procedure_next (entry)`
  excerpt: |
        root = context.get("root")
        if not procedure_plane_available(root):
            return OperationResult(text="No procedure plane. Run: parrot sdd procedure build")

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/operations.py`
  lines: 100-105
  symbol: `lazy imports`
  excerpt: |
        try:
            from parrot.knowledge.wiki.procedure.index import is_stale, read_index
            from parrot.knowledge.wiki.procedure.plane import ProcedurePlane
            from parrot.knowledge.wiki.procedure.resolver import resolve
            from parrot.sdd.scripts.procedure_advice import checkout_root
            from parrot.sdd.scripts.procedure_probes import SddProbeRunner, scope_for

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/operations.py`
  lines: 113-118
  symbol: `resolve_local`
  excerpt: |
            checkout = checkout_root(Path(root)) or Path(root)
    
            def resolve_local() -> Any:
                scope = scope_for(checkout, feature=params.feature, task=params.task)
                return resolve(specs, scope, SddProbeRunner(checkout), allow_remote=False, stale=stale)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/operations.py`
  lines: 123-126
  symbol: `fallback`
  excerpt: |
        except (ValueError, OSError) as exc:
            return OperationResult(text=str(exc), is_error=True)
        except Exception as exc:  # noqa: BLE001 — a tool operation reports failures, it never raises
            return OperationResult(text=f"{type(exc).__name__}: {exc}", is_error=True)

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/config.py`
  lines: 3-11
  symbol: `imports`
  excerpt: |
    from __future__ import annotations
    
    import json
    import logging
    from pathlib import Path
    
    from pydantic import BaseModel, ConfigDict
    
    logger = logging.getLogger(__name__)

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/config.py`
  lines: 14-21
  symbol: `TechwikiPackage`
  excerpt: |
    class TechwikiPackage(BaseModel):
        model_config = ConfigDict(extra="forbid")
    
        dist: str
        src: str
        roots: list[str]

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/config.py`
  lines: 24-37
  symbol: `TechwikiConfig`
  excerpt: |
        source_dir: str = "wiki"
        index_file: str = "wiki/_index.yaml"
        packages: list[TechwikiPackage] = []
        include_adrs: list[str] = ["docs/decisions/**/*.md"]
        adr_section: str = "Decisions"
        reference_section: str = "API Reference"
        site_url: str | None = None
        source_url: str | None = None
        exclude: list[str] = []

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/config.py`
  lines: 40-57
  symbol: `load_techwiki_config`
  excerpt: |
        config_path = root / "sdd" / "config.json"
        if not config_path.exists():
            return TechwikiConfig()
        data = json.loads(config_path.read_text(encoding="utf-8"))
        raw = data.get("techwiki")

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 120
  symbol: `SddConfig.techwiki`
  excerpt: |
        techwiki: TechwikiConfig | None = None

## Notes

- Classification is by AST (enclosing `FunctionDef` = lazy; enclosing `Try`/`If TYPE_CHECKING` at module level reported separately), cross-checked against the 63 rg lines; both totals agree (41 imports + 22 non-import lines).
- The two shims also reach the SDD source by filesystem path (`parents[2] / "sdd" / "scripts"`), which the `parrot\.sdd` pattern does not match; with SDD in another distribution's `src/` tree that relative path no longer points at the file in a source checkout. See FC-008.
- `self_/doctor.py` wraps its lazy imports with "unavailable in this build" fallbacks (lines 302, 464, 487, 521, 619 are those messages); the other lazy importers were not checked for an ImportError fallback.
- SDD and core import each other in both directions: e.g. `knowledge/wiki/ledger/sdd_meta.py` imports `parrot.sdd.config` at module level while `sdd/scripts/sdd_meta.py` imports `parrot.knowledge.wiki.ledger.sdd_meta` at module level (FC-002).
- [cross-lane: type=git_log, intent=When and why conf.py gained the module-level import of parrot.sdd.config.worktree_root (FEAT-802)]

- `knowledge/wiki/ledger/jira_export.py:15` imports `parrot.sdd.config.JiraSyncSettings` under `TYPE_CHECKING` (FC-001), closing a three-module cycle: `jira_auto` → `ledger.jira_export` → (typing) `sdd.config`.
- Tests touching this seam (from FC-003): `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py`, `test_cli_ledger_jira.py`, `test_ledger_outbox_integration.py`.
- Whether the body of `_jira_auto_eligibility` tolerates an ImportError was not read.

- No `__all__` was seen in the outline; "public" here means names without a leading underscore.
- Two ties keep this module from being SDD-free as written: line 16 (`TechwikiConfig`, see FC-116) and line 327 (`remove_worktree.live_processes_in`, used only by `legacy_migration_recipe`, whose only core caller seen is doctor — FC-105).
- Lines 41-170 (validators) and 241-320 were read as an outline only, not line by line.
- Core callers of these names: FC-104 (conf), FC-105 (doctor), FC-109 (engine), FC-110/111/112 (ledger), FC-115 (jira_auto).

- Call: `worktree_root(BASE_DIR, override=config.get("WORKTREE_BASE_PATH", fallback=None))`; result stringified.
- This is the one site in this lane where plain `import parrot.conf` (not an SDD feature) hard-requires `parrot.sdd`.
- The inline comment asserts the imported module is "pydantic-only, no cycle".
- The setting sits in the "Dev-Loop Orchestration (FEAT-129)" block (line 1006).

- Call shapes: `_intent_path(root, "group", feature_id)`; `_write_intent(path, {...})`; `_jira_git(root, "show", "HEAD:sdd/ledger/issues.jsonl", check=False)`; `await dispatch(primary_root, branch)`; `_primary_checkout(root)`; `_enabled(primary)`; `load_sdd_config(primary)`; `worktree_root(primary)`; `in_sandbox()`.
- Lines 288-291, 307, 448, 471-474, 526-528 and 627 were seen as grep hits, not read in context.
- `_GUARD_PUSHURL = "no_push"` duplicates an SDD constant by value with only a comment linking it to `worktree_push_protection.NO_PUSH`.
- The module also hard-codes SDD repository paths (`sdd/state/jira-auto-deferred`, `sdd/ledger/issues.jsonl`, and `sdd/tasks/index/*.json` in `_index_task_ids`, lines 266-272) without importing anything.

- Fields read from the config: `issue_tracker`, `jira`.
- The docstring says the function applies "the primary-checkout switch and tracker/project gate of `parrot.sdd.jira_auto.prepare`" (line 131).
- Although this site tolerates absence, `ledger/integration.py` imports `LedgerService` from this module and itself hard-imports SDD (FC-110).

- Call shapes: `checkout_root(Path(root))` (may return None); `scope_for(checkout, feature=params.feature, task=params.task)`; `SddProbeRunner(checkout)` passed to core `resolve(...)`.
- Same pairing as the engine (FC-109): core owns plane/index/resolver; SDD owns the probe runner and scope.
- Lines 1-83 (payload/text helpers) were not read; the plan intent also mentions the procedure index, which this lane did not open.

- `load_techwiki_config` re-reads `sdd/config.json` on its own (hard-coded path), independently of `load_sdd_config`.
- Importing `parrot.sdd.techwiki.config` executes `parrot/sdd/techwiki/__init__.py` first; that file was not read, so what it pulls in is unverified.
- The core wheel ships `techwiki/templates/*.j2` as `parrot.sdd` package data (FC-119).
