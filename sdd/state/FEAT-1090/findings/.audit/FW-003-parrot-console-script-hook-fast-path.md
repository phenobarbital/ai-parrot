---
id: FW-003
query_id: Q003
type: wiki_query
intent: "Orient: the parrot console script and the hook fast path."
executed_at: 2026-12-27T13:52:35Z
duration_ms: 2356
parent_id: null
depth: 0
---

# FW-003 — `parrot` console script and the hook fast path

## Summary

The `parrot` console script is `parrot.launcher:main_parrot`, declared in the core `pyproject.toml` together with `wikitoolkit` and `bookstore`. `main_parrot` names `parrot.sdd.scripts` three times, in deferred imports chosen by `sys.argv`: `experience_hook` (swallows any exception and returns 0), `worktree_environment` (the "C16 sdd-hook fast path") and `dangerous_actions`; everything else goes to `parrot.cli:cli`. `launcher.py` carries a documented hard rule: stdlib-only at import time, enforced by a test. The sandbox and experience-memory wiki pages list `launcher.py`, `experience_hook.py` and `fastpath.py` as OS-denied control files and state that the hook runs under the absolute shared-venv Python with `-I -m`.

## Citations

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 405-435
  symbol: `main_parrot` (wiki id `sym:packages/ai-parrot/src/parrot/launcher.py#main_parrot`, score=0.86)
  excerpt: |
    if sys.argv[1:4] == EXPERIENCE_HOOK_ARGV:
        try:
            from parrot.sdd.scripts.experience_hook import main
            return lambda: main(sys.argv[4:])
        except Exception:
            return lambda: 0
    if sys.argv[1:] == SDD_HOOK_ARGV:
        from parrot.sdd.scripts.worktree_environment import main as hook_main
    if sys.argv[1:] == DANGEROUS_HOOK_ARGV:
        from parrot.sdd.scripts.dangerous_actions import main as dangerous_main

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 438-443
  symbol: `main_wikitoolkit` (wiki id `sym:packages/ai-parrot/src/parrot/launcher.py#main_wikitoolkit`, score=1.00)
  excerpt: |
    def main_wikitoolkit() -> int:
        """``wikitoolkit`` console script (``parrot.knowledge.wiki.entry:main``; keeps the claude-hook fast path)."""
        def load() -> Callable[[], Any]:
            from parrot.knowledge.wiki.entry import main
            return main
        return _dispatch("wikitoolkit", load)

- path: `packages/ai-parrot/src/parrot/launcher.py`
  lines: 1-5
  symbol: module docstring (wiki id `file:packages/ai-parrot/src/parrot/launcher.py`)
  excerpt: |
    """Stdlib-only launch-time venv resolution for parrot console scripts (FEAT-633 M1).

    HARD RULE: import nothing but the standard library here — this module fronts every
    ``wikitoolkit claude-hook`` call. Enforced by tests/launcher/test_launcher_stdlib_only.py (TASK-4072).
    """

- path: `packages/ai-parrot/pyproject.toml`
  lines: 213-221
  symbol: `[project.scripts]` (wiki id `file:packages/ai-parrot/pyproject.toml`)
  excerpt: |
    [project.scripts]
    parrot = "parrot.launcher:main_parrot"
    # GraphIndex CLI — build an interactive knowledge graph from a code repo.
    parrot-graphindex = "parrot.knowledge.graphindex.cli:main"
    wikitoolkit = "parrot.launcher:main_wikitoolkit"
    bookstore = "parrot.launcher:main_bookstore"
    # parrot-fs moved to ai-parrot-server in FEAT-203

- path: `wiki/sdd-tooling/sdd/experience-memory.md`
  lines: 177-179
  symbol: "Hook integrity"
  excerpt: |
    - **Hook integrity.** The isolated hook files `experience_hook.py`, `fastpath.py` and `launcher.py` are OS-denied
      control files for workers, and the hook runs under the absolute shared-venv Python with `-I -m`. A worker cannot
      edit them; if hooks stop firing, reinstall with `parrot sdd install`, not by editing the copies.

- path: `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md`
  lines: 45-45
  symbol: "Hook delivery"
  excerpt: |
    The injected hooks carry `--isolated` and the launch sets `PARROT_SDD_EXPERIENCE_ISOLATED=1`, so a portable
    `parrot sdd experience hook` registered in the project's `.claude/settings.json` ... stands down ...

- path: `wiki/sdd-tooling/sdd/procedure-graph.md`
  lines: 225-225
  symbol: packaged Python guard
  excerpt: |
    ... run the parity test that compares the deny/allow rule table in `.claude/hooks/dangerous-actions-blocker.sh`
    with the packaged Python guard in `parrot.sdd.scripts.dangerous_actions` ...

- path: `tests/launcher/test_launcher_stdlib_only.py`
  lines: n/a (named in the launcher.py docstring; path as written there, relative to the package)
  symbol: stdlib-only enforcement test (TASK-4072)
  excerpt: |
    Enforced by tests/launcher/test_launcher_stdlib_only.py (TASK-4072).

- path: `packages/ai-parrot/tests/sdd/test_launcher_experience_fast_path.py`
  lines: n/a (graph edge only, see FW-007)
  symbol: test module referencing `parrot/sdd` modules
  excerpt: |
    ← [file:packages/ai-parrot/tests/sdd/test_launcher_experience_fast_path.py] (references)

- path: `.claude/hooks/dangerous-actions-blocker.sh`
  lines: n/a (named in wiki/sdd-tooling/sdd/procedure-graph.md:225)
  symbol: shell guard compared with the packaged Python guard
  excerpt: |
    the deny/allow rule table in `.claude/hooks/dangerous-actions-blocker.sh`

## Notes

- The launcher outline also records `_existing_directory` and `repository_paths` as "Port of worktree_environment..." (launcher.py keeps its own copies of that logic so it stays stdlib-only), and `find_project_root` / `resolve_venv` (rules `PARROT_VENV`, `project`, `VIRTUAL_ENV`, `managed`) with a re-exec into the resolved venv's script.
- Recorded gotchas relevant to the stated goal: (1) core's own entry point is the place that names `parrot.sdd` (three module paths); (2) only the experience branch tolerates an import failure — the other two branches import unguarded; (3) the same file is under a stdlib-only test and is an OS-denied control file; (4) `-I -m` hook invocation resolves the module by dotted name from the shared venv.
- The wiki query surfaced a test file name `packages/ai-parrot/tests/sdd/test_launcher_experience_fast_path.py` only through graph edges (FW-007); no wiki/ page describes the fast path beyond the two lines cited.
- [cross-lane: type=read, intent=packages/ai-parrot/src/parrot/launcher.py constants EXPERIENCE_HOOK_ARGV / SDD_HOOK_ARGV / DANGEROUS_HOOK_ARGV and tests/launcher/test_launcher_stdlib_only.py — what exactly the stdlib-only test forbids]
- [cross-lane: type=grep, intent=where parrot.cli mounts the sdd group (lazy subcommand table) — the wiki returned only tests/cli/test_lazy_group_help.py and tests/sdd/test_installer.py#_experts_verbs for this]
