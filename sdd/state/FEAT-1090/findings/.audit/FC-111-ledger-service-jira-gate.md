---
id: FC-111
query_id: Q040
type: read
intent: "Ledger service lazy SDD use."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-111 — ledger/service.py: one lazy SDD site, tolerant of a missing module

## Summary

`_jira_auto_eligibility(origin)` lazily imports `load_sdd_config` and the jira_auto privates `_enabled` and `_primary_checkout` inside `try/except Exception`. Any failure, including a missing `parrot.sdd`, logs a warning and returns `None` (the Jira marker is omitted); the ledger issue is still recorded.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 127-154
  symbol: `_jira_auto_eligibility`
  excerpt: |
        try:
            # Imported here so a Jira-side import problem can never lose a source issue.
            from parrot.sdd.config import load_sdd_config
            from parrot.sdd.jira_auto import _enabled, _primary_checkout
    
            primary = _primary_checkout(origin)
            if not _enabled(primary):
                return None
            config = load_sdd_config(primary)
        except Exception as exc:  # noqa: BLE001 - recording the issue outranks the Jira marker

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 152-154
  symbol: `fallback`
  excerpt: |
            logger.warning("Jira auto-creation not granted to new ledger issue: %s", exc)
            return None
        return True if config.issue_tracker == "jira" and config.jira is not None else None

## Notes

- Fields read from the config: `issue_tracker`, `jira`.
- The docstring says the function applies "the primary-checkout switch and tracker/project gate of `parrot.sdd.jira_auto.prepare`" (line 131).
- Although this site tolerates absence, `ledger/integration.py` imports `LedgerService` from this module and itself hard-imports SDD (FC-110).
