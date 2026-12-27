---
id: FC-001
query_id: Q010
type: grep
intent: "Exact list of core files (outside parrot/sdd) that name parrot.sdd, split into module-level, lazy and string references."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
---

# FC-001 — Core files outside parrot/sdd that name parrot.sdd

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

## Notes

- Classification is by AST (enclosing `FunctionDef` = lazy; enclosing `Try`/`If TYPE_CHECKING` at module level reported separately), cross-checked against the 63 rg lines; both totals agree (41 imports + 22 non-import lines).
- The two shims also reach the SDD source by filesystem path (`parents[2] / "sdd" / "scripts"`), which the `parrot\.sdd` pattern does not match; with SDD in another distribution's `src/` tree that relative path no longer points at the file in a source checkout. See FC-008.
- `self_/doctor.py` wraps its lazy imports with "unavailable in this build" fallbacks (lines 302, 464, 487, 521, 619 are those messages); the other lazy importers were not checked for an ImportError fallback.
- SDD and core import each other in both directions: e.g. `knowledge/wiki/ledger/sdd_meta.py` imports `parrot.sdd.config` at module level while `sdd/scripts/sdd_meta.py` imports `parrot.knowledge.wiki.ledger.sdd_meta` at module level (FC-002).
- [cross-lane: type=git_log, intent=When and why conf.py gained the module-level import of parrot.sdd.config.worktree_root (FEAT-802)]
