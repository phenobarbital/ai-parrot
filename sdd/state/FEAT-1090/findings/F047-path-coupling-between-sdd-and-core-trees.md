---
id: F047
query_id: Q043
type: read
intent: "Resolve the gaps the codebase lanes flagged: how SDD and core find each other by file path."
executed_at: 2026-12-27T14:02:40Z
duration_ms: 400
parent_id: F020
depth: 1
---

# F047 — SDD and core locate each other by relative file path in three places

## Summary

Three sites compute a path across the SDD/core line from `__file__`, assuming both live in one on-disk
`parrot/` directory. (1) `sdd/scripts/select_tests.py` sets `_KERNEL_PARENT = parents[2] / "flows" /
"dev_loop"` and puts it on `sys.path` to import the core `test_scope` kernel as a bare module.
(2) The two `flows/dev_loop` shims load `parents[2] / "sdd" / "scripts" / <name>.py` in `__main__` mode
and in the `python -S` fallback. (3) The sandbox control-file list resolves core files from
`here.parent.parent` and from the literal `root / "packages" / "ai-parrot" / "src" / "parrot"`. In a
wheel install both distributions unpack into one `site-packages/parrot/`, so the assumption holds; in
this workspace's editable install the two trees are different directories, so all three break after the
move unless they are changed. Also confirmed: `packages/ai-parrot/src/parrot/__init__.py` exists (core
is a regular package), `packages/ai-parrot-embeddings/src/parrot/__init__.py` does not, and
`scripts/sdd/sdd_meta.py` is a re-export shim over `parrot.knowledge.wiki.ledger.sdd_meta`.

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py`
  lines: 22-28
  symbol: `_KERNEL_PARENT`
  excerpt: |
    _KERNEL_PARENT = Path(__file__).resolve().parents[2] / "flows" / "dev_loop"
        if str(_KERNEL_PARENT) not in sys.path:
            sys.path.insert(0, str(_KERNEL_PARENT))

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/worktree_environment.py`
  lines: 14-33
  symbol: `compatibility shim`
  excerpt: |
    try:
        from parrot.sdd.scripts import worktree_environment as _impl
    except ImportError:  # python -S sibling import: no site-packages, so no `parrot` — load by path
        _path = Path(__file__).resolve().parents[2] / "sdd" / "scripts" / "worktree_environment.py"

- path: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`
  lines: 341-372
  symbol: `control-file list`
  excerpt: |
    here = Path(__file__).resolve().parent
    parrot_dir = root / "packages" / "ai-parrot" / "src" / "parrot"
    shim_dir = here.parent.parent / "flows" / "dev_loop"
    for package_root in (here.parent.parent, parrot_dir):

- path: `packages/ai-parrot/src/parrot/__init__.py`
  lines: 1-1
  symbol: `parrot package`
  excerpt: |
    (file exists; core is a regular package, satellites ship no parrot/__init__.py)

- path: `scripts/sdd/sdd_meta.py`
  lines: 1-12
  symbol: `re-export shim`
  excerpt: |
    """Compatibility shim — the SDD frontmatter parser now ships in ``ai-parrot``.
    from parrot.knowledge.wiki.ledger.sdd_meta import (  # noqa: F401

## Notes

Read by the parent session after the merge. Only `scripts/sdd/sdd_meta.py` was opened; the other root
scripts were not classified one by one.
