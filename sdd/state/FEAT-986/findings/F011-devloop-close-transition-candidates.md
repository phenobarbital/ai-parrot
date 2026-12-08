---
id: F011
query_id: "Q009"
type: wiki_query
intent: "DevLoop close node transitions Jira — reuse precedent."
executed_at: 2026-12-07T20:35:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FW-011]
---

# F011 — Precedent for "mark the Jira item finished": DevLoopCloseNode comments + applies the first matching transition from a configurable synonym list

## Summary

`flows/dev_loop/nodes/close.py::DevLoopCloseNode.execute` posts a summary comment (`jira_add_comment`) and calls
`transition_issue_with_candidates(jira, key, candidates)` (`flows/dev_loop/nodes/base.py` L255-328), which tries each
label through `jira_transition_to`; a non-matching label (`ValueError`) means "try the next one", network/auth errors
propagate, and `None` is returned if nothing matched. Candidates come from navconfig lists in `parrot/conf.py`
(`DEV_LOOP_JIRA_TRANSITIONS_READY` L1061, `..._BLOCKED` L1065, `..._REVISION` L1069) because "the dev-loop drives many
Jira projects, each with its own workflow transition names". The node never raises (degrades to `close_failed`) and
honours a `skip_jira` bypass. This is the reusable pattern for closing a ledger issue's Jira task (e.g. a
`LEDGER_JIRA_TRANSITIONS_DONE` list), though the helper sits in `parrot.flows.dev_loop` — reuse would mean importing
across subsystems or lifting it next to JiraToolkit.
Wiki: `file:packages/ai-parrot/src/parrot/flows/dev_loop/nodes/close.py` (score 0.76), `sym:...dev_loop/nodes/base.py#transition_issue_with_candidates` (score 1.00).

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/nodes/close.py`
  symbol: `DevLoopCloseNode.execute`
  excerpt: |
    await self._jira.jira_add_comment(issue=issue_key, body=body)
    await transition_issue_with_candidates(self._jira, issue_key, candidates, logger=self.logger)
    except Exception as exc:  # noqa: BLE001 - terminal node, never raises

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/nodes/base.py`
  lines: 255-328
  symbol: `transition_issue_with_candidates`
  excerpt: |
    async def transition_issue_with_candidates(jira, issue, candidates, *, logger, **kwargs) -> Optional[Dict[str, Any]]:
        """Apply the first candidate Jira transition that the workflow exposes. ..."""

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 1061-1070
  symbol: `DEV_LOOP_JIRA_TRANSITIONS_READY`
  excerpt: |
    DEV_LOOP_JIRA_TRANSITIONS_READY: list[str] = config.getlist("DEV_LOOP_JIRA_TRANSITIONS_READY", ...
    DEV_LOOP_JIRA_TRANSITIONS_BLOCKED: list[str] = config.getlist(...
    DEV_LOOP_JIRA_TRANSITIONS_REVISION: list[str] = config.getlist(...

## Notes

- Service-account precedent: `examples/dev_loop/server.py::_build_jira_toolkit` builds a "flow-bot" basic_auth JiraToolkit (wiki score 0.78).
- [citation-check: stale] packages/ai-parrot/src/parrot/conf.py:1061 — anchor `DEV_LOOP_JIRA_TRANSITIONS_READY` matches 2 lines (1061 the assignment, 1062 its config-key string); the assignment is at 1061 as cited — benign ambiguity.
