---
id: F032
query_id: Q058
type: read
intent: "Protected paths for sandboxed workers."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-129]
---

# F032 — protected_paths.py: stdlib-only, lists .claude/ paths, does not name parrot.sdd

## Summary

`flows/dev_loop/protected_paths.py` (45 lines) defines which repository-relative paths a delegated coder may not write: five `.claude/` directories and two settings files. It is standard-library only and has no reference to `parrot.sdd` or to any package source path, so it is unaffected by where SDD source lives.

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py`
  lines: 1-6
  symbol: `module docstring`
  excerpt: |
    """Host-applied agent configuration a delegated coder must never change (issue:5c75ea61aceb).

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py`
  lines: 12-19
  symbol: `PROTECTED_AGENT_CONFIG_DIRS / PROTECTED_AGENT_CONFIG_FILES`
  excerpt: |
    PROTECTED_AGENT_CONFIG_DIRS: tuple[str, ...] = (
        ".claude/agents/",
        ".claude/commands/",
        ".claude/hooks/",
        ".claude/skills/",
        ".claude/workflows/",
    )
    PROTECTED_AGENT_CONFIG_FILES: tuple[str, ...] = (".claude/settings.json", ".claude/settings.local.json")

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py`
  lines: 22-24
  symbol: `is_protected_agent_config`
  excerpt: |
    def is_protected_agent_config(path: str) -> bool:
        return path in PROTECTED_AGENT_CONFIG_FILES or path.startswith(PROTECTED_AGENT_CONFIG_DIRS)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py`
  lines: 27-45
  symbol: `refuse_protected_write`
  excerpt: |
    def refuse_protected_write(cwd: Path, path: Path) -> None:

## Notes

- The list covers installed agent configuration under `.claude/`, not the SDD package sources. The worktree rule (`.claude/rules/worktree-management.md`) separately describes OS-denied "control files" (`experience_hook.py`, `fastpath.py`, `transitions.py`, `launcher.py`, `version.py` and package `__init__.py` files); that deny list is not in this module and was not located in this lane.
- [cross-lane: type=grep, intent=where the sandbox control-file deny list (experience_hook.py, fastpath.py, transitions.py, launcher.py, version.py) is defined and whether it holds paths under packages/ai-parrot/src/parrot/sdd/]
