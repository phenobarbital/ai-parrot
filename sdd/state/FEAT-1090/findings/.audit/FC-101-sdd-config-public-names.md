---
id: FC-101
query_id: Q030
type: read
intent: "Settings model and resolvers that move to core."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-101 — Public names and imports of parrot/sdd/config.py

## Summary

`sdd/config.py` (394 lines) is a pydantic + stdlib module: three models (`ProcedureSettings`, `JiraSyncSettings`, `SddConfig`), two exceptions, four constants, and nine functions. Its only non-stdlib, non-pydantic imports are both inside `parrot.sdd`: a module-level `from parrot.sdd.techwiki.config import TechwikiConfig` (the type of the `SddConfig.techwiki` field) and a lazy `from parrot.sdd.scripts import remove_worktree` inside `legacy_migration_recipe`. `worktree_root_setting` and `worktree_root` read only `os.environ[WORKTREE_BASE_PATH]` and their arguments; `load_sdd_config` reads `<root>/sdd/config.json` and returns defaults when there is no repository or no file.

## Citations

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

## Notes

- No `__all__` was seen in the outline; "public" here means names without a leading underscore.
- Two ties keep this module from being SDD-free as written: line 16 (`TechwikiConfig`, see FC-116) and line 327 (`remove_worktree.live_processes_in`, used only by `legacy_migration_recipe`, whose only core caller seen is doctor — FC-105).
- Lines 41-170 (validators) and 241-320 were read as an outline only, not line by line.
- Core callers of these names: FC-104 (conf), FC-105 (doctor), FC-109 (engine), FC-110/111/112 (ledger), FC-115 (jira_auto).
