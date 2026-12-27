---
id: FC-110
query_id: Q039
type: read
intent: "Ledger integration: module-level SDD imports, jira_auto privates, sandbox check."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-110 — ledger/integration.py imports SDD at module level, including five jira_auto privates

## Summary

`knowledge/wiki/ledger/integration.py` imports at module level `load_sdd_config`, `worktree_root` from `parrot.sdd.config` and `_enabled`, `_intent_path`, `_primary_checkout`, `_write_intent`, `dispatch`, `_git` (as `_jira_git`) from `parrot.sdd.jira_auto`. Five of those six jira_auto names are underscore-private. A sixth SDD use is a lazy `in_sandbox` import from `parrot.sdd.scripts.worktree_sync`. Because the imports are unguarded and at module level, importing this ledger module fails without `parrot.sdd`; and `parrot.sdd.jira_auto` itself imports `parrot.knowledge.wiki.ledger.jira_export` (FC-115), so the two packages import each other.

## Citations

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

## Notes

- Call shapes: `_intent_path(root, "group", feature_id)`; `_write_intent(path, {...})`; `_jira_git(root, "show", "HEAD:sdd/ledger/issues.jsonl", check=False)`; `await dispatch(primary_root, branch)`; `_primary_checkout(root)`; `_enabled(primary)`; `load_sdd_config(primary)`; `worktree_root(primary)`; `in_sandbox()`.
- Lines 288-291, 307, 448, 471-474, 526-528 and 627 were seen as grep hits, not read in context.
- `_GUARD_PUSHURL = "no_push"` duplicates an SDD constant by value with only a comment linking it to `worktree_push_protection.NO_PUSH`.
- The module also hard-codes SDD repository paths (`sdd/state/jira-auto-deferred`, `sdd/ledger/issues.jsonl`, and `sdd/tasks/index/*.json` in `_index_task_ids`, lines 266-272) without importing anything.
