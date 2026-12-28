---
id: FC-009
query_id: Q018
type: grep
intent: "Private jira_auto names the wiki ledger imports from SDD."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
---

# FC-009 — jira_auto names the wiki ledger imports from SDD

## Summary

10 matching lines in 3 files under `packages/ai-parrot/src/parrot/knowledge`. `knowledge/wiki/ledger/integration.py` imports six names from `parrot.sdd.jira_auto` at module level, five of them private (`_enabled`, `_intent_path`, `_primary_checkout`, `_write_intent`, `_git`) plus the public `dispatch`; `knowledge/wiki/ledger/service.py` lazily imports `_enabled` and `_primary_checkout` inside `_jira_auto_eligibility`. The remaining hits are the `jira_auto_eligible` event field. In the other direction `sdd/jira_auto.py` imports `parrot.knowledge.wiki.ledger.jira_export` (module level) and `ledger.service` (lazy), so the two packages are mutually dependent through this module.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 33-35
  symbol: module-level imports
  excerpt: |
    from parrot.sdd.config import load_sdd_config, worktree_root
    from parrot.sdd.jira_auto import _enabled, _intent_path, _primary_checkout, _write_intent, dispatch
    from parrot.sdd.jira_auto import _git as _jira_git

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
  lines: 468, 521
  symbol: `jira_auto_eligible` payload checks
  excerpt: |
            if not deferred and not any(event.payload.get("jira_auto_eligible") is True for event in openings):
                if event.payload.get("jira_auto_eligible") is not True:

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 127-145, 321-329
  symbol: `_jira_auto_eligibility`
  excerpt: |
    def _jira_auto_eligibility(origin: Path) -> bool | None:
        :func:`parrot.sdd.jira_auto.prepare`.
            from parrot.sdd.config import load_sdd_config
            from parrot.sdd.jira_auto import _enabled, _primary_checkout
            jira_auto_eligible = await asyncio.to_thread(_jira_auto_eligibility, self.shared_root)
                jira_auto_eligible=jira_auto_eligible,

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  lines: 42
  symbol: `jira_auto_eligible` field
  excerpt: |
        jira_auto_eligible: bool | None = Field(default=None, exclude_if=lambda value: value is None)

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 20, 220
  symbol: reverse imports (SDD → ledger)
  excerpt: |
    from parrot.knowledge.wiki.ledger.jira_export import JiraSyncUnavailable, JiraWriter, build_writer
    from parrot.knowledge.wiki.ledger.service import LedgerService

## Notes

- `knowledge/wiki/ledger/jira_export.py:15` imports `parrot.sdd.config.JiraSyncSettings` under `TYPE_CHECKING` (FC-001), closing a three-module cycle: `jira_auto` → `ledger.jira_export` → (typing) `sdd.config`.
- Tests touching this seam (from FC-003): `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py`, `test_cli_ledger_jira.py`, `test_ledger_outbox_integration.py`.
- Whether the body of `_jira_auto_eligibility` tolerates an ImportError was not read.
