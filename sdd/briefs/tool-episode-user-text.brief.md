---
kind: brief
slug: tool-episode-user-text
key: 80222ad2ca22
base_branch: dev
source:
  type: ledger
  ref: issue:80222ad2ca22
  url: null
jira_issue_key: null
ledger_issue: issue:80222ad2ca22
created: "2026-12-01T14:27:39+00:00"
---

# Brief: Tool episodes and legacy failure warnings must not carry one user's text to others

<!-- FEAT-698. One brief = one fix. Task files live in sdd/briefs/tool-episode-user-text/tasks/. -->

> **Lands on the FEAT-889 feature branch, not on `dev`.** Every symbol below exists only on the
> unmerged `feat-FEAT-889-agent-brain` branch (49 commits ahead of `origin/dev` when this brief was
> written). This worktree was provisioned from `origin/dev` and then re-pointed onto
> `origin/feat-FEAT-889-agent-brain` (tip `f9a030dced`). The PR targets
> `feat-FEAT-889-agent-brain`; the frontmatter still says `base_branch: dev`, because ledger-sourced
> briefs must.

## Problem

Source: `issue:80222ad2ca22` (vulnerability, major, `discovered_from: spec:FEAT-889`), raised by the
second codex review of the FEAT-889 R7/R8 work (finding 1):

> On the unified memory path (FEAT-889 R8, TASK-5824) every executed tool attempt becomes a
> tool_execution episode. The user's question is no longer stored (situation is 'Tool execution:
> <tool>'), but two free-text fields still are: record_tool_episode copies str(tool_result.result)[:200]
> into outcome_details (memory/episodic/store.py:935) and str(error)[:500] into error_message
> (store.py:924), and for a raised attempt _record_tool_episode builds that error from exception_class
> plus exception_message (memory/unified/manager.py:394). A tool that echoes its input (a lookup
> returning the user's record, a validation error quoting the argument) therefore puts what the user
> typed into an episode that is eligible for the brain (failures score 7, unverified results 5,
> threshold 5) and is distilled into pages shared by every user of the tenant. The only guard is the
> distill model's self-reported personal_data flag. Proposed fix: on the unified path, record only the
> tool name, the outcome and the classified error_type (plus the exception class), and drop
> outcome_details and the raw error_message. […] This revisits the owner decision of 2026-12-01 ('keep
> the tool, its outcome and its error'), so confirm with the owner before changing it.

The owner confirmed the change in this brief's Q&A (see Decisions).

## Root cause

`EpisodicMemoryStore.record_tool_episode` copies the tool's free text verbatim into the episode: the
result into `outcome_details` (`packages/ai-parrot/src/parrot/memory/episodic/store.py:935`) and the
error into `error_message` (`store.py:924`). `UnifiedMemoryManager._record_tool_episode` feeds it the raw
`exception_message` of a raised attempt (`packages/ai-parrot/src/parrot/memory/unified/manager.py:394`).
Its docstring records the gap (`manager.py:374-375`). Whatever a tool echoes is stored. From there,
`error_message` reaches readers that serve more than the user who typed it:

1. **Reflection → lesson → brain.** `record_episode` passes `error_message` to the reflection engine
   (`store.py:261`). An LLM reflection can quote it in `lesson_learned`, and the distill prompt renders
   `lesson_learned` (`packages/ai-parrot/src/parrot/memory/dream/runner.py:470`) into the tenant-shared
   brain. With `heuristic_distill=True`, the default (`dream/models.py:102`), a runner without an LLM
   client copies lessons into pages verbatim (`runner.py:524`) with no personal-data check at all.
2. **Legacy failure warnings.** When an episode has no lesson, `get_failure_warnings` renders
   `error_message[:100]` into injectable prompt text (`store.py:1200`).
   `UnifiedMemoryManager.get_context_for_query` asks for these warnings with the manager's own
   namespace (`manager.py:595`). That namespace is agent-level in the mixin wiring, and
   `MemoryNamespace.build_filter` leaves an unset `user_id` unconstrained. So the call matches every
   user's failure episodes, and renders their `situation` and error text. The cross-domain branch does
   the same for other agents of the tenant (`manager.py:624-629`).

`outcome_details` currently has no reader on either path: the distill renders only
situation/action/lesson, and scoped recall uses `searchable_text()`. It is still per-user free text that
no consumer needs, and any future reader would expose it.

## Research findings

- **Default wiring is narrower than the issue says.** `AgentMemoryMixin` builds its store without a
  reflection engine (`packages/ai-parrot/src/parrot/memory/agent_memory/factory.py:189`), so tool
  episodes get no lesson and path 1 is closed today. Path 1 opens for any host that supplies a store with
  a `ReflectionEngine` (`EpisodicMemoryStore(..., reflection_engine=...)`, `store.py:171`). Path 2 is
  live for any caller of the public `get_context_for_query`, which no agent ask path calls (they use
  `prepare_context`, which is scoped through `recall_scopes`).
- **Precedent for path 2.** `EpisodicMemoryToolkit._warnings_namespace`
  (`packages/ai-parrot/src/parrot/memory/episodic/tools.py:247-260`) already solves the same problem
  for the agent-facing tool: it uses the identified user's own namespace (session unset) and returns
  nothing for a request without a user, because "the cached failure lookup cannot require an unset
  user". HOTFIX-80222ad2ca22-2 mirrors that policy.
- **Blast radius.** `record_tool_episode` has one production caller, `_record_tool_episode`
  (`manager.py:399`). Its direct tests are in `packages/ai-parrot/tests/test_episodic_memory.py:994-1093`.
  The R8 integration test asserts the raw error text today
  (`packages/ai-parrot/tests/memory/dream/test_service.py:650`) and must change.
  `_get_episodic_warnings` has one caller (`get_context_for_query`, `manager.py:193`). Its mock tests in
  `tests/memory/unified/test_manager.py` and `test_manager_routing.py` all pass a non-empty `user_id`
  (`"user1"`), so their call counts hold.
- **Related ledger work on the same branch.** `issue:2504ff930098` and `issue:88963719257b` (forget path)
  are claimed by a parallel `/sdd-fix` session (`agent:sdd-fix:b416f3a2`) working in a baseline tree at
  the same tip. They touch the forget queue, not `_record_tool_episode` or `_get_episodic_warnings`, but
  `manager.py` is shared: rebase onto the feature tip before opening the PR.
- **Doc to correct.** `wiki/memory/agent-brain.md:182` says the result summary and error message are kept.

## Decisions

Answers from the Q&A round (owner, 2026-12-01):

1. **Sanitize, on the unified path only.** This reverses the earlier "keep the tool, its outcome and its
   error" decision. Tool episodes recorded by `_record_tool_episode` store `outcome_details=None`. Their
   `error_message` is rebuilt from the exception class plus the classified `error_type`, e.g.
   `"TimeoutError (timeout)"`. `error_type` is still classified from the raw text, which is then
   discarded. Redaction is an opt-in keyword on `record_tool_episode`, so other callers and the existing
   store tests keep their behaviour. Failure warnings keep a line with no user text, and reflection only
   ever sees the sanitized message.
2. **Land on FEAT-889.** The fix ships with the feature that introduced the code: PR with
   `--base feat-FEAT-889-agent-brain`.
3. **Fold the legacy warnings leak into this brief** as a second task. The fix scopes
   `get_context_for_query`'s warnings (local and cross-domain) to the requesting user. It does not open a
   separate issue.

## Fix plan

- **HOTFIX-80222ad2ca22-1**: Redact tool-episode free text on the unified path. Add
  `redact_text`/`error_class` keywords to `EpisodicMemoryStore.record_tool_episode`. Pass them from
  `UnifiedMemoryManager._record_tool_episode`. Fix both docstrings and the wiki gotcha. Add store-level
  tests and update the R8 integration assertion.
- **HOTFIX-80222ad2ca22-2**: Scope the legacy `get_context_for_query` failure warnings to the requesting
  user: the user's own failures across sessions, none for an anonymous call, and the same user filter on
  every cross-domain namespace. Add a real-store regression test with two users.

Task 2 depends on task 1: both modify `manager.py`.

## Validation commands

Run inside the worktree with `PYTHONPATH=packages/ai-parrot/src`:

- `pytest packages/ai-parrot/tests/test_episodic_memory.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_manager_real_store.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_manager.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_manager_routing.py -q`

Baseline before any change (feature tip `f9a030dced`, all five files together): **134 passed**.
