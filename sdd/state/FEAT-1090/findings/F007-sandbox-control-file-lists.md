---
id: F007
query_id: Q017
type: grep
intent: "Sandbox control-file and protected-path lists that hard-code SDD module paths."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
lane_ids: [FC-008]
---

# F007 — Sandbox control-file and protected-path lists naming SDD module paths

## Summary

33 matching lines. The OS-denied control-file list is built in `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` (lines 341-372): it hard-codes eight SDD script filenames and resolves them under four directories — the running file's own directory, the monorepo path `root/packages/ai-parrot/src/parrot/sdd/scripts`, `root/packages/ai-parrot/src/parrot/flows/dev_loop`, and `here.parent.parent / "flows" / "dev_loop"` — and then adds `knowledge/wiki/experience/fastpath.py`, `transitions.py`, `launcher.py`, `version.py` and package `__init__.py` files under both `here.parent.parent` and the monorepo `parrot_dir`. Both derivations assume SDD and core share one `parrot/` directory. The same file generates hook command lines `-m parrot.sdd.scripts.experience_hook` / `worktree_environment --hook`, and the `flows/dev_loop` shims load the SDD files by `parents[2] / "sdd" / "scripts"`.

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`
  lines: 341-358
  symbol: control-file name list and directories
  excerpt: |
    here = Path(__file__).resolve().parent
    parrot_dir = root / "packages" / "ai-parrot" / "src" / "parrot"
    names = (
        "native_claude_sandbox.py",
        "codex_review.py",
        "worktree_environment.py",
        "experience_hook.py",
        "procedure_advice.py",
        "procedure_sources.py",
        ...

- path: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`
  lines: 355-372
  symbol: directory derivation
  excerpt: |
    shim_dir = here.parent.parent / "flows" / "dev_loop"
    for directory in (here, parrot_dir / "sdd" / "scripts", parrot_dir / "flows" / "dev_loop", shim_dir):
        found.extend(directory / name for name in names)
    for package_root in (here.parent.parent, parrot_dir):
        experience_dir = package_root / "knowledge" / "wiki" / "experience"
        ...
                package_root / "launcher.py",
        found.extend(package_root.joinpath(*parts, "__init__.py") for parts in _HOOK_PACKAGE_PARTS)
        found.append(package_root / "version.py")

- path: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`
  lines: 28-31, 50
  symbol: package-or-script sibling import
  excerpt: |
        from . import worktree_environment as _we
        import worktree_environment as _we
    # only the isolated copy runs (mirrors ``experience_hook.ISOLATED_ENV``; kept literal: no import here).

- path: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`
  lines: 579-648
  symbol: `_experience_hook_entries` and generated hook command
  excerpt: |
    def _experience_hook_entries(python: Path) -> dict[str, list[dict[str, Any]]]:
                                    "parrot.sdd.scripts.experience_hook",
        hook_command = shlex.join([str(python), "-m", "parrot.sdd.scripts.worktree_environment", "--hook"]) + " || exit 2"
        settings["hooks"].update(_experience_hook_entries(python))

- path: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`
  lines: 1307
  symbol: `_PREFIX_RUNTIME_FILES`
  excerpt: |
    _PREFIX_RUNTIME_FILES = ("shell_prefix.py", "worktree_environment.py", "native_claude_sandbox.py")

- path: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py`
  lines: 754-760, 832
  symbol: script-mode module aliasing
  excerpt: |
    (``import worktree_environment`` in script mode), so the running module is pre-seeded under that name
            sys.modules.setdefault("worktree_environment", sys.modules[__name__])

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/worktree_environment.py`
  lines: 1-27
  symbol: shim loading the SDD file by relative path
  excerpt: |
    # parrot/flows/dev_loop/worktree_environment.py -> parents[2] is the `parrot` package dir.
            str(Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "worktree_environment.py"),
            from parrot.sdd.scripts import worktree_environment as _impl
            _path = Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "worktree_environment.py"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 29-32, 481
  symbol: package-or-sibling import of the shims
  excerpt: |
        from . import native_claude_sandbox, worktree_environment
        import worktree_environment
            _root, git_dir = worktree_environment.repository_paths(cwd)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/claude.py`
  lines: 66, 89, 102, 681
  symbol: dispatcher using the shims
  excerpt: |
    from parrot.flows.dev_loop import native_claude_sandbox, worktree_environment
    # ``worktree_environment.py --hook`` PreToolUse hook. Another hook that also
        cache_root = worktree_environment.claude_scratch_root() / "parrot-sdd-cache"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py`
  lines: 61
  symbol: module-level import through the shim
  excerpt: |
    from parrot.flows.dev_loop.worktree_environment import command_policy_error, protected_argv, validate_write_path

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py`
  lines: 62
  symbol: module-level import through the shim
  excerpt: |
    from parrot.flows.dev_loop.worktree_environment import protected_argv

## Notes

- Core modules `dispatchers/claude.py`, `dispatchers/llm.py` and `sdd_coder/background.py` import the shims at module level, and the shims import `parrot.sdd.scripts.*` at import time (FC-001: "module-try"); these three are therefore transitive module-level dependents of SDD that the `parrot\.sdd` pattern does not list.
- In a source checkout after the move, `here.parent.parent` (the SDD distribution's `parrot/` namespace portion) would no longer contain `flows/`, `knowledge/`, `launcher.py` or `version.py`; in a site-packages install the portions merge into one directory, so the two layouts diverge. The monorepo branch (`parrot_dir`) names `packages/ai-parrot` literally.
- `scripts/sdd/launch_worker.sh:34` executes the shim by file path under `packages/ai-parrot/src/parrot/flows/dev_loop/` (FC-011).
- `dangerous_actions` produced no hit in the searched paths; `_HOOK_PACKAGE_PARTS` (line 370) was not read.
- [cross-lane: type=wiki, intent=Documented list of OS-denied control files for worker sandboxes and how it is tested (worktree-management rule names experience_hook.py, fastpath.py, transitions.py, launcher.py, version.py)]
