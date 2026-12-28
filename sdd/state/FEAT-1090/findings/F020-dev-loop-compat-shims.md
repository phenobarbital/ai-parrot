---
id: F020
query_id: Q043
type: read
intent: "Compatibility shims in dev_loop."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-114]
---

# F020 — dev_loop shims locate SDD scripts by filesystem path relative to the parrot package

## Summary

`flows/dev_loop/worktree_environment.py` (33 lines) and `flows/dev_loop/native_claude_sandbox.py` (33 lines) are compatibility shims over `parrot.sdd.scripts.<same name>`. Each has three modes: run as `__main__` it `runpy.run_path`s the SDD file; imported normally it re-exports `parrot.sdd.scripts.<name>` via `sys.modules`; and when `parrot` is not importable (a `python -S` sibling import) it loads the SDD file with `spec_from_file_location`. The first and third modes compute the path as `Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "<name>.py"`, i.e. they assume `sdd/` is a sibling directory of `flows/` inside the same on-disk `parrot/` tree.

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/worktree_environment.py`
  lines: 1-7
  symbol: `module docstring`
  excerpt: |
    """Compatibility shim — moved to ``parrot.sdd.scripts.worktree_environment`` (FEAT-633 C16/C19).
    
    Importers keep ``from parrot.flows.dev_loop.worktree_environment import …``. Run as a script (the live
    ``python3 <this path> --hook`` hooks), it executes the moved file with the stdlib only, so a bare
    interpreter keeps working.

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/worktree_environment.py`
  lines: 11-19
  symbol: `__main__ branch`
  excerpt: |
        # parrot/flows/dev_loop/worktree_environment.py -> parents[2] is the `parrot` package dir.
        runpy.run_path(
            str(Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "worktree_environment.py"),
            run_name="__main__",
        )

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/worktree_environment.py`
  lines: 20-33
  symbol: `import branch`
  excerpt: |
        try:
            from parrot.sdd.scripts import worktree_environment as _impl
        except ImportError:  # python -S sibling import: no site-packages, so no `parrot` — load by path
            _path = Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "worktree_environment.py"
            _spec = importlib.util.spec_from_file_location(__name__, _path)
        sys.modules[__name__] = _impl

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/native_claude_sandbox.py`
  lines: 1-6
  symbol: `module docstring`
  excerpt: |
    """Compatibility shim — moved to ``parrot.sdd.scripts.native_claude_sandbox`` (FEAT-633 TASK-5093).
    
    Importers keep ``from parrot.flows.dev_loop import native_claude_sandbox``. Run as a script (the
    ``launch-worker`` entry used by ``scripts/sdd/launch_worker.sh``) it executes the moved file with the stdlib
    only.

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/native_claude_sandbox.py`
  lines: 14-18
  symbol: `__main__ branch`
  excerpt: |
        runpy.run_path(
            str(Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "native_claude_sandbox.py"),
            run_name="__main__",
        )

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/native_claude_sandbox.py`
  lines: 20-33
  symbol: `import branch`
  excerpt: |
        try:
            from parrot.sdd.scripts import native_claude_sandbox as _impl
        except ImportError:  # python -S sibling import: no site-packages, so no `parrot` — load by path
            _path = Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "native_claude_sandbox.py"
            sys.modules[__name__] = _impl  # the moved file's own sibling imports may look it up
            _spec.loader.exec_module(_impl)

## Notes

- In a wheel install both distributions unpack into the same `site-packages/parrot/`, so `parents[2] / "sdd"` still exists. In this workspace (editable installs, one `src/` per distribution) a `packages/parrot-sdd/src/parrot/sdd/` tree would not be under `packages/ai-parrot/src/parrot/`, and the path branches would point at a file that is no longer there.
- The `except ImportError` branch treats every import failure as "the `python -S` case"; with SDD genuinely absent it falls through to the path load and fails on the missing file.
- Consumers: `feature_launcher.py` lines 28-32 (FC-106). The docstrings also name live hooks invoking `python3 <this path> --hook` and `scripts/sdd/launch_worker.sh`.
- `native_claude_sandbox.py` was a follow-up read (depth 1) triggered by the grep on `feature_launcher.py`; it was not in the plan's path list.
- [cross-lane: type=grep, intent=which installed hooks, agent frontmatter or scripts still invoke parrot/flows/dev_loop/worktree_environment.py or native_claude_sandbox.py by file path]
