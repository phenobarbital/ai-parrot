---
id: F012
query_id: Q031
type: read
intent: "Hook fast path in the console script."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-102]
---

# F012 — parrot console script imports three SDD script mains by argv match

## Summary

`main_parrot` (the `parrot` console-script entry) compares `sys.argv` with three hard-coded argv lists and, on a match, imports an SDD script `main` directly, skipping `parrot.cli` and click. Only the experience-hook branch tolerates a missing module (any exception returns exit 0); the worktree-guard and dangerous-actions branches import without a guard, so a missing `parrot.sdd` raises ImportError out of the console script.

## Citations

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 400-402
  symbol: `SDD_HOOK_ARGV / DANGEROUS_HOOK_ARGV / EXPERIENCE_HOOK_ARGV`
  excerpt: |
    SDD_HOOK_ARGV = ["sdd", "worktree", "guard", "--hook"]
    DANGEROUS_HOOK_ARGV = ["sdd", "hooks", "dangerous-actions", "--hook"]  # FEAT-633 C32
    EXPERIENCE_HOOK_ARGV = ["sdd", "experience", "hook"]

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 408-414
  symbol: `main_parrot (experience branch)`
  excerpt: |
            if sys.argv[1:4] == EXPERIENCE_HOOK_ARGV:
                try:
                    from parrot.sdd.scripts.experience_hook import main
    
                    return lambda: main(sys.argv[4:])
                except Exception:
                    return lambda: 0

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 415-423
  symbol: `main_parrot (guard branch)`
  excerpt: |
            if sys.argv[1:] == SDD_HOOK_ARGV:
                from parrot.sdd.scripts.worktree_environment import main as hook_main
    
                def run_hook() -> int:
                    sys.argv[1:] = ["--hook"]
                    hook_main()
                    return 0

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 424-432
  symbol: `main_parrot (dangerous-actions branch)`
  excerpt: |
            if sys.argv[1:] == DANGEROUS_HOOK_ARGV:
                from parrot.sdd.scripts.dangerous_actions import main as dangerous_main
    
                def run_dangerous() -> int:
                    sys.argv[1:] = ["--hook"]
                    dangerous_main()
                    return 0

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 433-435
  symbol: `main_parrot (default)`
  excerpt: |
            from parrot.cli import cli
            return cli
        return _dispatch("parrot", load)

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 389-397
  symbol: `_dispatch`
  excerpt: |
    def _dispatch(script: str, load_entry: Callable[[], Callable[[], Any]]) -> int:

## Notes

- Call shapes: `experience_hook.main(sys.argv[4:])`; `worktree_environment.main()` and `dangerous_actions.main()` after rewriting `sys.argv[1:]` to `["--hook"]`.
- The fast path runs inside `_dispatch`, i.e. after the launcher's re-exec decision (`_resolved_target`), so it executes in the resolved venv.
- `parrot.sdd` itself imports back from this module (`install_root`, `require_primary_checkout`, `InstallTargetError`, `managed_launcher_on_path`, `script_path` — FC-117, FC-118), so the dependency is two-way today.
- The launcher docstring calls this "the C16 sdd-hook fast path".
