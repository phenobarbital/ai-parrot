---
id: FC-104
query_id: Q033
type: read
intent: "Module-level worktree-root import in conf."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-104 — parrot.conf imports parrot.sdd.config at module level to compute WORKTREE_BASE_PATH

## Summary

`parrot/conf.py` has an unconditional module-level `from parrot.sdd.config import worktree_root` at line 1017 and calls it once to build the `WORKTREE_BASE_PATH` setting. There is no try/except: without `parrot.sdd.config`, `import parrot.conf` fails. Importing `parrot.sdd.config` also imports `parrot.sdd.techwiki.config` (FC-101, FC-116).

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

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 226-238
  symbol: `worktree_root`
  excerpt: |
    def worktree_root(repo_root: Path, override: str | None = None) -> Path:

## Notes

- Call: `worktree_root(BASE_DIR, override=config.get("WORKTREE_BASE_PATH", fallback=None))`; result stringified.
- This is the one site in this lane where plain `import parrot.conf` (not an SDD feature) hard-requires `parrot.sdd`.
- The inline comment asserts the imported module is "pydantic-only, no cycle".
- The setting sits in the "Dev-Loop Orchestration (FEAT-129)" block (line 1006).
