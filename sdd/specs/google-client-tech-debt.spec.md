---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [ledger-fix, clients, google, openai, tool-efficiency, ontology, hitl]
docs:
  policy: required
  pages: [wiki/knowledge/ontology-governed-operations.md, wiki/bots/agents/ontology-agent.md]
---

# Feature Specification: google-client tech debt (red client/HITL tests, Google retry delay, tool-efficiency API, round-limit finalization, ontology result guards)

**Feature ID**: FEAT-1051
**Date**: 2026-12-19
**Author**: /sdd-fix (agent:sdd-fix:650a5e44)
**Status**: approved
**Target version**: next patch

**Discovered-from**: `issue:896097f250cf` (primary), `issue:d7f1206a0f5e`, `issue:3dd817d3ae2e`, `issue:d8f9498aaaec`, `issue:0854c3ad2148`, `issue:1e2c23da4d8a`, `issue:026de0833e85`

> Ledger-driven fix. Drains the `/sdd-fix` group `fixgroup:6ed760e8b3e8` (lane `sdd`: max severity `major`). The parents
> FEAT-1007, FEAT-1036, FEAT-951 and FEAT-968 are completed, so this is a new feature. The issue bodies are the
> requirement, re-checked against `origin/dev` @ `548a164d2d` (code identical at `48993ee08f`). Three issues of the group
> already shipped and were closed before this spec: `issue:c44a5502fdcc` (`f41a9ad03b`), `issue:288613fa2dd1` and
> `issue:f862b807c643` (`31111f3f2a`). `issue:896097f250cf` is partly fixed by `31111f3f2a`: the finance SQL gets the
> policy row cap as a `LIMIT` and a Jira JQL must hold a window of at most 31 days (pinned by
> `test_company_named_guards`). This spec covers the remainder. The slug is historical: the scope is cross-cutting.

---

## 1. Motivation & Business Requirements

### Problem Statement

Paths are under `packages/ai-parrot/src/parrot/` unless stated; `agents/` (the company example) and `tests/` are
repo-root trees. Three tests are red on `origin/dev` @ `548a164d2d`
(run in the main checkout; client-package tests from their package directory). Each root cause was traced before the
fix was chosen.

**P1 — stale HITL test (`issue:3dd817d3ae2e`, part 1).**
`packages/ai-parrot/tests/test_human_node.py::TestHumanDecisionNodeExecution::test_ask_timeout_returns_none` asserts
`None`. Commit `239ae189f5` ("HITL code review", 2026-05-21) deliberately changed `HumanDecisionNode.ask()`
(`human/node.py:275`) to return the full `InteractionResult` on `TIMEOUT` and `CANCELLED` (documented in the class
docstring) so predicates can tell those states from an answer. `tests/test_human_manager.py` ("Terminal statuses:
TIMEOUT and CANCELLED return InteractionResult", ~line 883) already pins the new contract. Root cause: the test was not
updated. **The fix belongs in the test.**

**P2 — stale OpenAI Responses test (`issue:3dd817d3ae2e`, part 2).**
`packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py::TestOpenAIResponsesPathAccumulation::test_responses_path_accumulates_usage`
relies on `"o3"` being in `RESPONSES_ONLY_MODELS` (comment at test line 241). Commit `1ec87ef39a` (TASK-4589,
model-deprecation-followups) removed o3/o3-pro from that set (`tests/unit/openai/test_deprecations.py:249-250` pins the
removal), so `ask(model="o3")` now takes the chat-completions path, whose mock (`MagicMock().chat.completions.create`) is
not awaitable: `TypeError: object MagicMock can't be used in 'await' expression` at `openai_base.py:398`. With the
routing forced (`client._is_responses_model = lambda model: True`) the unchanged assertions pass (probe 2026-12-19:
prompt 150, completion 25, rounds 2, one `ClientRoundEvent` with `("get_weather",)` and 100 input tokens). Root cause:
the test depended on a model list that changed. **The fix belongs in the test** (pin the routing, not a model id).

**P3 — Google lifecycle contract (`issue:d8f9498aaaec`, `issue:3dd817d3ae2e` part 3).**
`packages/ai-parrot-client-google/tests/unit/test_client_lifecycle_contract.py::test_every_async_method_ensures_its_client_first`
fails: "client.py::_run_invoke_tool_loop — self.client at line 6979, no _ensure_client".
`GoogleGenAIClient._run_invoke_tool_loop` (google `client.py:6964`) was split out of `invoke()` by `f482ddcdc7`
(TASK-5843, 2026-12-01), after the contract test existed. Its only caller, `_invoke_with_request_tools`, awaits
`self._ensure_client(model=resolved_model)` (~line 7110) before both calls (~7142, ~7182), so production is safe today,
but the helper breaks the rule of `wiki/clients/per-loop-cache.md`. **The fix belongs in the code**: the helper ensures
its own client (one per-loop cache lookup; no rebuild for the same model class). An `ALLOWED` entry in the test is
rejected: the allowlist holds single-caller upload helpers, and this helper has two call sites a later edit could
reorder.

**P4 — Google policy retry delay (`issue:0854c3ad2148`).** `GoogleGenAIClient._retry_delay_from_error` (google
`client.py:1208`) returns `int(min(base_delay * backoff_factor ** (n - 1), max_delay))` under a policy: `base_delay=0.5`
becomes 0 s, and `policy.jitter` is ignored. That contradicts the `LLMRetryPolicy` contract (`clients/models.py:8-23`:
"randomized to 50-100% when jitter"), which `AbstractClient._wait_with_backoff` (`clients/base.py:3259`) implements. The
four callers (google `client.py` ~3060, ~4412, ~4437, ~6902) only sleep on the value or log it with `%s`.
`tests/clients/test_google_fallback.py::test_google_ask_attempts_from_policy` (root `tests/` tree) pins exact integers
while using the default `jitter=True`.

**P5 — round-limit synthesis denied by the budget (`issue:1e2c23da4d8a`).** In
`OpenAIBaseClient._run_tool_call_loop` the terminal request goes through `_round_limit_request` (`openai_base.py:177`),
which appends `{"role": "user", "content": ROUND_LIMIT_INSTRUCTION}` to `messages` in place. When that request raises
`BudgetExhausted`, the `except BudgetExhausted:` branch (~line 841) hands the same list to `_finalize_budgeted_chat`,
whose only adapter, `MantleBudgetAdapter.prepare_finalization` (`packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py:396`),
merges `FINALIZATION_INSTRUCTION` into a trailing user message. The final request then carries
`"<instruction>\n<instruction>"` (both constants are the same sentence). Verified by reading the code;
`test_mantle_synthesis_budget_denial_finalizes` (`tests/clients/test_openai_base_max_iterations.py:410`) mocks
`_finalize_budgeted_chat` and never inspects the messages. The issue also asks to document why `resume()` sets
`_BUDGET_CALL_CTX` before its first completion (~line 1241), which the FEAT-1015 skeleton did not show.

**P6 — tool-efficiency polish (`issue:026de0833e85`, low).** Each item was checked:
1. The efficiency state is a silent no-op when `ToolLoopGuardConfig.enabled` is false (`_memo_get` returns `None`,
   `should_synthesize` returns `False`; `clients/tool_loop_guard.py` ~291-405), while
   `AbstractBot._tool_efficiency_prompt_kwargs` (`bots/abstract.py:2296`) still sends `tool_efficiency_active=True`, so the
   prompt advertises a policy nothing enforces. Nothing logs it.
2. The coverage hook runs only in `ToolLoopGuard._judge_round`, which already logs at WARNING. There is no other call
   site (verified with grep): **nothing to change**.
3. Private members used outside `tool_loop_guard.py`: `guard._efficiency` (`clients/base.py:1937`, google
   `client.py:2862` and `5483`, `bots/data.py:2996`), `_close_efficiency_round` (google, twice), `_final_round_verdict`
   (`bots/data.py:3001`), `_attach_efficiency` (`bots/abstract.py:2332`), `_memo_get` / `_memo_put` / `_memo_invalidate` /
   `_record_round_result` / `_active_efficiency_guard` (`tools/manager.py:2449-2512`), `_bind_active_guard` /
   `_reset_active_guard` (`clients/base.py:1935-1949`).
4. `_tool_efficiency_prompt_kwargs` pops a caller-supplied `tool_efficiency_active` even when the policy is off. That pop
   is what stops a caller from forcing the layer on (pinned by `tests/bots/test_pandasagent_dataset_router_stream.py:514-529`).
   **Kept**, and documented as the one intended difference from the FEAT-1036 AC1 baseline.
5. `ToolManager._success_key` (`tools/manager.py:2015`) builds the memo key from the raw parameters, not from the
   schema-validated input: an equivalent call spelled differently only misses the memo, it never gets a wrong hit.
   **Document it.**
6. The round-close / log / disable block is duplicated at google `client.py` ~2862 (ask loop) and ~5483 (stream loop).
   The function-local imports of `_bind_active_guard` / `_reset_active_guard` in `clients/base.py:1935/1947` are needless
   (`base.py:70` already imports from `.tool_loop_guard`). The lazy imports in `tools/manager.py` (~2022, ~2449) break a
   real clients-tools import cycle (commented there) and **stay**.

**P7 — company ontology example (`issue:896097f250cf` remainder, `issue:d7f1206a0f5e`).** The removed
`CompanyPolicyExecutor` (FEAT-1007) checked results: row count within the policy `max_rows`, `tenant_id` of every
finance row equal to the tenant, workforce records inside the requested employee, synthetic provenance. Today
`PolicyGuardedTool._execute` (`knowledge/ontology/guarded_tools.py:82`) runs guards on arguments only, and every guard
of the example (`agents/ontology_agent_support/tools.py::company_guard_factories`) checks arguments only. The
`readonly_sql` guard adds `LIMIT max_rows` (`31111f3f2a`), but `SELECT json_agg(f) FROM finance_actuals f` returns every
row of the tenant packed into one row (d7f1206a0f5e). In connected mode the catalog confinement checks tables, not
functions: `query_to_xml('select …', …)`, `dblink(…)` or `pg_read_file(…)` run SQL or read files the table check never
parses, which is why the finance DSN must be a read-only role. sqlglot 30.30 (pin `sqlglot>=30.1,<31`,
`packages/ai-parrot/pyproject.toml:192`) parses `json_agg` as `exp.JSONArrayAgg`, `array_agg` as `exp.ArrayAgg`,
`string_agg` as `exp.GroupConcat`, `json_object_agg` as `exp.JSONObjectAgg`, `ARRAY(subquery)` as `exp.Array`, and
`jsonb_agg`, `xmlagg`, `query_to_xml`, `pg_read_file`, `dblink`, `row_to_json`, `to_json` as `exp.Anonymous` (probe
2026-12-19). The plain functions a finance summary needs parse as typed classes (`Sum`, `Count`, `Avg`, `Min`, `Max`,
`Round`, `TimestampTrunc`, `Coalesce`, `Extract`, `TimeToStr`, `Cast`, `Upper`, `Lower`, `Abs`, `Nullif`, `Case`, `If`);
a `FILTER (WHERE …)` clause adds no function node.

### Goals
- G1 The three red tests pass, each fixed where its root cause lies (the tests for P1 and P2, the code for P3).
- G2 Google policy backoff follows `LLMRetryPolicy`: fractional seconds and jitter. A server `retryDelay` hint still
  wins, and the no-policy path is unchanged.
- G3 `ToolLoopGuard` has a public efficiency surface that every caller outside `tool_loop_guard.py` uses; Google has one
  helper for the round-close block; a bot whose efficiency policy meets a disabled guard logs it once.
- G4 A round-limit request that the budget denies finalizes with exactly one final-answer instruction.
- G5 `PolicyGuardedTool` can run result guards that a named guard factory declares (a generic hook in core).
- G6 The company example restores the old executor's result checks (row cap, tenant on rows, employee boundary,
  provenance) and refuses row-packing aggregates and every SQL function outside a short allowlist.

### Non-Goals (explicitly out of scope)
- Function confinement inside the core catalog confinement (`knowledge/ontology` / data catalog stay table-only); the
  read-only DSN role stays a deployment requirement, documented in M6.
- The Jira result-completeness checks of the old executor (not part of the remainder; the 31-day window and the
  `max_results` cap already ship).
- Making the synchronous Google helpers (`SYNC_GAPS` in the lifecycle test) async.
- Changing what `_tool_efficiency_prompt_kwargs` discards (P6.4) or hoisting the lazy imports of `tools/manager.py` (P6.6).
- A byte bound on serialized tool results: the function allowlist plus the non-scalar cell check cover row packing.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:84fb6d50ee38ffdc524bc47feefd0c9c647a755f23434b4900cba9bb5c423c26 evaluation_digest=sha256:931e78129abbcd6dc305802083d11115f213c3bce43386ff55a01e9f460d687c rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1 — stale tests (P1, P2). Test-only.**
- `test_human_node.py`: rename `test_ask_timeout_returns_none` to `test_ask_timeout_returns_interaction_result` and
  assert that `ask()` returns the manager's `InteractionResult` object with `status == InteractionStatus.TIMEOUT` and
  `timed_out is True`. No change to `human/node.py`.
- `test_openai_multiround_usage.py`: `_make_responses_client` pins the routing with
  `client._is_responses_model = lambda model: True` (instance attribute, so only that client changes); the test comment
  says the routing is pinned because the Responses-only model list changes over time. The model argument and every
  assertion stay as they are.

**M2 — tool-efficiency public surface (P6).** In `clients/tool_loop_guard.py`, rename (definition and every caller,
whole word, no underscore alias left behind):

| Old (private) | New (public) |
|---|---|
| `ToolLoopGuard._attach_efficiency` | `attach_efficiency` |
| `ToolLoopGuard._close_efficiency_round` | `close_efficiency_round` |
| `ToolLoopGuard._final_round_verdict` | `final_round_verdict` |
| `ToolLoopGuard._memo_get` / `_memo_put` / `_memo_invalidate` | `memo_get` / `memo_put` / `memo_invalidate` |
| `ToolLoopGuard._record_round_result` | `record_round_result` |
| module `_bind_active_guard` / `_reset_active_guard` / `_active_efficiency_guard` | `bind_active_guard` / `reset_active_guard` / `active_efficiency_guard` |

New read-only property `ToolLoopGuard.has_efficiency -> bool`: `True` when efficiency state is attached (whatever
`enabled` says). It replaces every `._efficiency is not None` test outside the module. `_efficiency`, `_EfficiencyState`,
`_judge_round` and `_ACTIVE_EFFICIENCY_GUARD` stay private. Callers:
- `clients/base.py`: add `bind_active_guard, reset_active_guard` to the existing top-level
  `from .tool_loop_guard import …` (line 70), drop both function-local imports, use `guard.has_efficiency`.
- `bots/abstract.py::_build_efficiency_guard`: call `attach_efficiency`; when the built guard is not `enabled`, log one
  WARNING per bot instance (instance flag `_tool_efficiency_disabled_warned`, read with `getattr(..., False)`) saying the
  policy only shapes the prompt because the client's tool-loop guard is disabled. The guard is still returned (no
  behaviour change besides the log). `_tool_efficiency_prompt_kwargs`'s docstring records P6.4.
- `bots/data.py`: `_eff_guard.has_efficiency` and `_eff_guard.final_round_verdict()`.
- `tools/manager.py`: the lazy import becomes `active_efficiency_guard` (kept function-local, comment unchanged);
  `memo_get` / `memo_put` / `memo_invalidate` / `record_round_result`. `_success_key`'s docstring records P6.5.
- google `client.py`: one helper replaces both duplicated blocks:
  `def _close_efficiency_round_and_stop(self, guard: Optional[ToolLoopGuard], *, round_number: int, expected: int, config: Any) -> None`.
  When `guard is not None and guard.has_efficiency` it calls `guard.close_efficiency_round(expected=expected)`, asks
  `self._efficiency_stop(...)`, and on a stop logs the existing INFO line ("Tool efficiency: round %d %s; disabling tool
  calls for one synthesis.") and calls `self._disable_tool_calling_on_config(config)`. The ask loop passes
  `current_config`, the stream loop `chat._config`.
- Tests (`tests/clients/test_tool_loop_guard.py`, `tests/bots/test_pandasagent_dataset_router_stream.py`, google
  `tests/unit/test_google_tool_loop_guard.py`) follow the rename; `._efficiency is not None` assertions become
  `has_efficiency`. Assertions that read `_efficiency.<field>` state may stay.

**M3 — Google client (P3, P4).**
- `_run_invoke_tool_loop`: first statement `client = await self._ensure_client(model=model)`, then
  `chat = client.aio.chats.create(model=model)`. Nothing else changes; the lifecycle test turns green with no edit.
- `_retry_delay_from_error(...) -> float`:
  - no policy: `float(min(2 ** max(retry_count, 1), 60))` (values unchanged);
  - policy: `delay = min(base_delay * backoff_factor ** (max(retry_count, 1) - 1), max_delay)`, then
    `delay *= 0.5 + random.random() * 0.5` when `policy.jitter` (the formula of `_wait_with_backoff`);
  - a `retryDelay ... <N>s` hint keeps `max(delay, float(N + 1))`, never jittered.
  Callers are unchanged. `import random` is added if the module lacks it.
- `tests/clients/test_google_fallback.py`: `test_google_ask_attempts_from_policy` builds its policy with `jitter=False`
  for the exact values; new tests cover a fractional `base_delay`, the jitter bounds (with `random.random` patched to
  `0.0` and `1.0`), and the hint winning over a jittered delay.

**M4 — round-limit finalization (P5).** In the `except BudgetExhausted:` branch of `_run_tool_call_loop`, before
anything else: when `terminal_request` is true and `messages[-1] == {"role": "user", "content": ROUND_LIMIT_INSTRUCTION}`,
pop it (comment: finalization owns the final-answer instruction). `resume()` gets a comment at its
`_BUDGET_CALL_CTX.set({"call_id": …, "round_number": 1, "phase": "work"})` line saying it is set before the first
completion on purpose, so the resumed call's first wire request is round 1 of a budgeted call. New tests in
`tests/clients/test_openai_base_max_iterations.py` (parametrized `ask` / `resume`) capture the messages handed to
`_finalize_budgeted_chat` (deep copy at call time). The captured messages hold no `ROUND_LIMIT_INSTRUCTION`, and
`MantleBudgetAdapter.prepare_finalization` on a frame built from them yields exactly one occurrence of the sentence
across all message contents.

**M5 — result guards in `PolicyGuardedTool` (P7, core).** In `knowledge/ontology/guarded_tools.py`:
- `ResultGuard = Callable[[dict[str, Any], Any], None]`: it receives the call's kwargs (after the argument guards
  rewrote them) and the inner tool's raw result, and raises `PermissionError` to withhold the result.
- `@dataclass(frozen=True) class NamedGuard` with `arguments: Guard | None = None` and `result: ResultGuard | None = None`.
  A `GuardFactory` may return a plain `Guard` (unchanged) or a `NamedGuard`; the alias becomes
  `Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard | NamedGuard]`.
- `PolicyGuardedTool.__init__(inner, guards=(), *, result_guards: Sequence[ResultGuard] = (), policy_note=None)`.
  `_execute` runs the argument guards, awaits the inner tool, runs every result guard in order, then returns the
  result. A raising result guard discards the result; the error reaches the model the same way an argument guard's
  denial does.
- `OntologyToolBuilder._guards_for` returns `(guards, result_guards, note)` and splits a `NamedGuard` into its parts; the
  build site (~line 315) passes `result_guards=`. The note text stays `named guard '<name>' applies`.
- `NamedGuard` and `ResultGuard` join the module's public names (`__all__` when the module has one).

**M6 — company example guards (P7, example).** In `agents/ontology_agent_support/tools.py`:
- `_FINANCE_SQL_FUNCTIONS: tuple[type[exp.Func], ...]` = `exp.Sum, exp.Count, exp.Avg, exp.Min, exp.Max, exp.Round,
  exp.Abs, exp.Coalesce, exp.Nullif, exp.Cast, exp.Extract, exp.TimestampTrunc, exp.DateTrunc, exp.TimeToStr,
  exp.Upper, exp.Lower, exp.Case, exp.If, exp.CurrentDate`. The task checks each class exists in the installed sqlglot
  and drops any that does not.
- `_check_sql_functions(tree: exp.Expression) -> None`: every `tree.find_all(exp.Func)` node that is not an
  `exp.Connector` (sqlglot parses `AND` / `OR` as `Func` subclasses; probe 2026-12-19) must be an instance of
  `_FINANCE_SQL_FUNCTIONS`; otherwise `PermissionError("Access denied: SQL function <NAME> is not allowed …")`, where
  NAME is `node.name` for `exp.Anonymous`, otherwise the postgres rendering up to its first `(`
  (`node.sql(dialect="postgres").split("(", 1)[0]`: `JSON_AGG`, `STRING_AGG`; `sql_name()` mangles acronyms such as
  `J_S_O_N_ARRAY_AGG`, probe 2026-12-19). `exp.Anonymous` is never allowed, so a
  function sqlglot does not model is refused. `_cap_sql_rows` calls it right after parsing.
- `readonly_sql` returns `NamedGuard(arguments=_check, result=_check_finance_rows)`. `_check_finance_rows(kwargs, result)`:
  an error envelope (a dict with an `"error"` key) passes unchanged; a non-dict raises; `result["shape"]["rows"]` above
  `max_rows` raises; for every row of `data` (or `sample_rows` when `complete` is false), a row that is not a dict, a
  `tenant_id` value different from `principal.tenant_id` (a row without that column, such as an aggregate, passes), or any `list` / `dict` cell value (a row-packed payload) raises
  `PermissionError` with a short reason.
- New named guard `workforce_scope` (factory in `company_guard_factories`, `max_rows = max(policy.max_rows …, default=1)`)
  returns `NamedGuard(result=_check_workforce)`. The records are the result, or `[result]` for a dict. Each must be a dict
  with `synthetic is True` and `source == "demo_workforce"`, and there may be at most `max_rows` of them. When the call has
  an `employee_id` argument, every record's `employee_id` (when present) and every nested `records[*].employee_id` must
  equal it, and the nested records may number at most `max_rows`. Any violation raises `PermissionError`.
- `test_company_named_guards` follows: the factory set gains `workforce_scope`, and the `readonly_sql` checks call the
  returned `NamedGuard`'s `.arguments`.
- `agents/ontology_agent/company.ontology.yaml`: `guards: [workforce_scope]` on the `employee_profile`,
  `employees_by_department` and `labor_records` grants. `company_guard_factories()` returns the three named guards.
- `agents/ontology_agent/skills/finance-analysis/SKILL.md`: one line naming the allowed SQL functions and saying that
  row-packing aggregates are refused.
- Docs: `wiki/knowledge/ontology-governed-operations.md` documents `NamedGuard` / result guards;
  `wiki/bots/agents/ontology-agent.md` documents the finance function allowlist, the result checks and the read-only DSN
  role requirement.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `ToolLoopGuard` (`clients/tool_loop_guard.py`) | modifies | public rename + `has_efficiency` (M2) |
| `AbstractClient` tool dispatch (`clients/base.py:1928-1950`) | modifies | import + property only (M2); no behaviour change |
| `GoogleGenAIClient` | modifies | helper (M2), invoke loop + retry delay (M3) |
| `OpenAIBaseClient._run_tool_call_loop` / `resume` | modifies | M4 |
| `PolicyGuardedTool` / `OntologyToolBuilder` | extends | result-guard hook (M5) |
| company example (`agents/`) | modifies | M6 |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: stale tests | R6 | `InteractionResult` contract pinned in `test_human_manager.py:883-907`; probe on `_is_responses_model` | G1, AC1-2 | test edits only | ~0 |
| M2: tool-efficiency surface | R6 | `ToolLoopGuard` members (`tool_loop_guard.py:279-353`, `488-509`); `_efficiency_stop` (google `client.py:2390`) | G3, AC5-9 | renames, 1 property, 1 helper, 1 log | ~35 |
| M3: Google client | R6 | `_ensure_client` (google `client.py:1000`); `_wait_with_backoff` formula (`clients/base.py:3259`); `LLMRetryPolicy` (`clients/models.py:8`) | G1-2, AC3-4 | 2 lines + delay body | ~15 |
| M4: round-limit finalization | R6 | `_round_limit_request` (`openai_base.py:177`); `MantleBudgetAdapter.prepare_finalization` (amazon `budget.py:396`) | G4, AC10-11 | 1 guarded pop, 1 comment | ~6 |
| M5: result guards | R6 | `PolicyGuardedTool._execute` (`guarded_tools.py:82`), `_guards_for` (`guarded_tools.py:389`), `GuardFactory` (`guarded_tools.py:158`) | G5, AC12-14 | 1 alias, 1 dataclass, wiring | ~35 |
| M6: company guards | R6 | `_cap_sql_rows` (`agents/ontology_agent_support/tools.py:147`); sqlglot (`packages/ai-parrot/pyproject.toml:192`); `Principal.tenant_id` (`knowledge/ontology/principal.py:26`); `fetch_dataset` result keys (`tools/dataset_manager/tool.py` `_finish_fetch`: `data`, `sample_rows`, `complete`, `shape`); `DemoWorkforceToolkit._result_metadata` (`parrot_tools/demo_workforce.py:279`) | G6, AC15-21 | 1 tuple, 3 checks, YAML lines | ~90 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 6 · new 0 · deferred 0 · est. new LOC ~181

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | assertions and the routing pin fixed in §2 | |
| M2 | yes | rename table, property, helper signature and log fixed in §2 | |
| M3 | yes | both changes and the delay formula fixed in §2 | |
| M4 | yes | pop condition and test shape fixed in §2 | |
| M5 | yes | alias, dataclass, signatures and order fixed in §2 | |
| M6 | yes | allowlist, check order, error cases and YAML fixed in §2 | |

### Module 1: stale tests
- **Paths**: `packages/ai-parrot/tests/test_human_node.py`, `packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py`

### Module 2: tool-efficiency surface
- **Paths**: `clients/tool_loop_guard.py`, `clients/base.py`, `bots/abstract.py`, `bots/data.py`, `tools/manager.py`,
  `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` + the three test files of §2 M2

### Module 3: Google client
- **Paths**: google `client.py`, `tests/clients/test_google_fallback.py` (root tree)
- **Depends on**: Module 2 (same `client.py`)

### Module 4: round-limit finalization
- **Paths**: `clients/openai_base.py`, `packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py`

### Module 5: result guards
- **Paths**: `knowledge/ontology/guarded_tools.py`, `packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py`,
  `wiki/knowledge/ontology-governed-operations.md`
- **Interface Skeleton**:
  ```python
  # parrot/knowledge/ontology/guarded_tools.py  (modifies guarded_tools.py:30, :82, :158, :389)
  ResultGuard = Callable[[dict[str, Any], Any], None]
  """Check one call's guarded kwargs and the inner tool's raw result; raise PermissionError to withhold it."""

  @dataclass(frozen=True)
  class NamedGuard:
      """What a GuardFactory may return when its guard also (or only) checks results."""
      arguments: Guard | None = None
      result: ResultGuard | None = None

  class PolicyGuardedTool(AbstractTool):
      def __init__(self, inner: AbstractTool, guards: Sequence[Guard] = (), *,
                   result_guards: Sequence[ResultGuard] = (), policy_note: str | None = None) -> None:
          """Unchanged contract; ``result_guards`` run after the inner tool, in order."""
  ```

### Module 6: company guards
- **Paths**: `agents/ontology_agent_support/tools.py`, `agents/ontology_agent/company.ontology.yaml`,
  `agents/ontology_agent/skills/finance-analysis/SKILL.md`, `packages/ai-parrot/tests/bots/test_ontology_company_agent.py`,
  `wiki/bots/agents/ontology-agent.md`
- **Depends on**: Module 5

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_ask_timeout_returns_interaction_result` | M1 | timeout returns the `InteractionResult` (renamed, re-asserted) |
| `test_responses_path_accumulates_usage` | M1 | unchanged assertions; routing pinned |
| `test_has_efficiency_tracks_attached_state` | M2 | `False` before `attach_efficiency`, `True` after, also on a disabled guard |
| `test_disabled_guard_with_policy_warns_once` | M2 | two requests on a bot whose client guard is disabled: one WARNING |
| `test_google_round_close_helper_*` | M2 | no guard / no state: no-op; complete round: tools disabled once; both loops use the helper |
| `test_google_retry_delay_keeps_fractional_base` | M3 | `base_delay=0.5, jitter=False` gives 0.5 then 1.0 |
| `test_google_retry_delay_applies_policy_jitter` | M3 | `random.random` 0.0 gives 50 %, 1.0 gives 100 % |
| `test_google_retry_delay_hint_beats_jitter` | M3 | `retryDelay: '30s'` gives 31.0 whatever the jitter |
| `test_mantle_round_limit_denial_finalizes_with_one_instruction` | M4 | `ask` / `resume`: no round-limit message handed over; one instruction after `prepare_finalization` |
| `test_named_result_guard_withholds_result` | M5 | a raising result guard turns a success into an error result; inner ran once |
| `test_named_guard_runs_arguments_then_result` | M5 | order; the result guard sees the rewritten kwargs |
| `test_finance_sql_function_allowlist` | M6 | json_agg, jsonb_agg, array_agg, string_agg, xmlagg, json_object_agg, ARRAY(subquery), query_to_xml, pg_read_file, dblink, row_to_json refused; sum/count/avg/min/max/round/date_trunc/coalesce/extract/to_char/cast/case and FILTER accepted |
| `test_finance_result_guard` | M6 | foreign tenant row, shape above the cap, list/dict cell: refused; error envelope and a clean result pass |
| `test_workforce_result_guard` | M6 | missing provenance, crossed employee, nested crossing, over-cap list: refused; clean results pass |

### Validation Contract

tests:
- packages/ai-parrot/tests/test_human_node.py
- packages/ai-parrot/tests/test_human_manager.py
- packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py
- packages/ai-parrot/tests/clients/test_tool_loop_guard.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py
- packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py
- packages/ai-parrot-client-google/tests/unit/test_client_lifecycle_contract.py
- tests/clients/test_google_fallback.py
- packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py
- packages/ai-parrot-client-amazon/tests/unit/test_token_budget_mantle.py
- packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py
- packages/ai-parrot/tests/bots/test_ontology_turn_tools.py
- packages/ai-parrot/tests/bots/test_ontology_agent.py
- packages/ai-parrot/tests/bots/test_ontology_company_agent.py
markers: none

### Test Data / Fixtures
Reuse the existing helpers: `mock_manager` (test_human_node), `_make_responses_client` / `_mock_raw_responses_api`
(OpenAI), `_make_google_client` (test_google_fallback), `_OfflineClient` / `_LedgerDouble` (max_iterations),
`_RecordingToolkit` / `_tool` (test_guarded_tools), `_principal` / `_configured_agent` (company agent). No new fixture
files.

### Validation Notes
> Run from the feature worktree with `PYTHONPATH` naming every changed `packages/*/src` (the shared venv is
> editable-installed against the main checkout). The client-package tests (`ai-parrot-client-openai`,
> `ai-parrot-client-google`, `ai-parrot-client-amazon`) must be collected from their package directory
> (`cd packages/<dist>`): their conftests collide when collected with the core suite. Known reds on `origin/dev` @
> `548a164d2d` before this feature: the three P1-P3 tests. `tests/clients/test_google_fallback.py` lives in the root
> `tests/` tree (the feature tier may not select it on its own; run it by path).

---

## 5. Acceptance Criteria
- [ ] AC1 `test_ask_timeout_returns_interaction_result` passes; `human/node.py` is unchanged.
- [ ] AC2 `test_responses_path_accumulates_usage` passes with its assertions unchanged and the routing pinned on the client
      instance; no production file changes for it.
- [ ] AC3 `test_every_async_method_ensures_its_client_first` passes with the test file unchanged (no `ALLOWED` entry).
- [ ] AC4 `_retry_delay_from_error` returns a float: the policy path keeps fractional seconds, applies 50-100 % jitter when
      `policy.jitter`, keeps `retryDelay` hints as an unjittered floor; the no-policy values are unchanged.
- [ ] AC5 No module outside `clients/tool_loop_guard.py` references `_attach_efficiency`, `_close_efficiency_round`,
      `_final_round_verdict`, `_memo_get`, `_memo_put`, `_memo_invalidate`, `_record_round_result`,
      `_bind_active_guard`, `_reset_active_guard`, `_active_efficiency_guard` or `._efficiency is not None`
      (checked with `grep -rnE` over `packages/*/src` and `packages/*/tests`), and those names no longer exist in the module.
- [ ] AC6 `ToolLoopGuard.has_efficiency` exists and is `True` exactly when efficiency state is attached.
- [ ] AC7 A bot with an efficiency policy whose client guard is disabled logs one WARNING per bot instance; nothing else
      changes on that path.
- [ ] AC8 Google's ask and stream loops call one helper for the efficiency round close; the duplicated blocks are gone.
- [ ] AC9 `clients/base.py` imports `bind_active_guard` / `reset_active_guard` at module level; the docstrings of
      `_tool_efficiency_prompt_kwargs` and `_success_key` record P6.4 and P6.5.
- [ ] AC10 A round-limit request denied with `BudgetExhausted` hands `_finalize_budgeted_chat` messages without the
      round-limit instruction; after `MantleBudgetAdapter.prepare_finalization` the sentence occurs once (`ask` and `resume`).
- [ ] AC11 `resume()` documents why it sets `_BUDGET_CALL_CTX` before the first completion.
- [ ] AC12 A `GuardFactory` may return a `NamedGuard`; a plain `Guard` keeps working unchanged (existing tests green).
- [ ] AC13 Result guards run after the inner tool, in order, see the rewritten kwargs, and a raising one withholds the
      result (the caller gets an error result).
- [ ] AC14 `wiki/knowledge/ontology-governed-operations.md` documents result guards.
- [ ] AC15 The finance `readonly_sql` guard refuses every function outside `_FINANCE_SQL_FUNCTIONS`, including every
      `exp.Anonymous`, with an `Access denied` message naming the function.
- [ ] AC16 A finance result whose `shape.rows` exceeds the policy cap, with a foreign `tenant_id`, or with a list/dict
      cell is refused; an error envelope passes unchanged.
- [ ] AC17 `workforce_scope` refuses missing provenance, a crossed employee (top level or nested) and over-cap results.
- [ ] AC18 `company.ontology.yaml` applies `workforce_scope` to the three workforce grants and `company_guard_factories()`
      returns `readonly_sql`, `jql_projects` and `workforce_scope`.
- [ ] AC19 The existing company tests (demo and connected finance, labor, Jira guardrails) stay green.
- [ ] AC20 `finance-analysis/SKILL.md` names the allowed functions; `wiki/bots/agents/ontology-agent.md` documents the
      allowlist, the result checks and the read-only DSN role.
- [ ] AC21 Every test in the Validation Contract passes; `ruff check` is clean on every changed file.

---

## 6. Codebase Contract

### Verified Imports
- `from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig, tool_loop_guard_entry` (`clients/base.py:70`)
- `from parrot.clients.openai_base import ROUND_LIMIT_INSTRUCTION, OpenAIBaseClient` (`tests/clients/test_openai_base_max_iterations.py:14`)
- `from parrot.clients.amazon.nova.mantle import BedrockMantleClient` (same test, line 12)
- `from parrot.clients.models import LLMRetryPolicy` (`tests/clients/test_google_fallback.py`)
- `from parrot.knowledge.ontology.guarded_tools import GuardFactory, SourceUnavailable, ToolBuildRequest, ToolkitFactory` (`agents/ontology_agent_support/tools.py`)
- `import sqlglot` / `from sqlglot import exp` (`agents/ontology_agent_support/tools.py`)

### Existing Signatures
```python
# clients/tool_loop_guard.py
class ToolLoopGuard:
    @property
    def enabled(self) -> bool: ...                                     # :171
    def _attach_efficiency(self, policy, *, max_rounds, coverage) -> None: ...   # :279
    def _close_efficiency_round(self, expected: Optional[int] = None) -> Tuple[bool, bool]: ...
    def _final_round_verdict(self) -> Tuple[bool, bool]: ...          # :347
    def should_synthesize(self, *, round_number, complete, pending_required) -> bool: ...
def _bind_active_guard(guard: Optional[ToolLoopGuard]) -> Token: ...   # :493
def _reset_active_guard(token: Token) -> None: ...                     # :498
def _active_efficiency_guard() -> Optional[ToolLoopGuard]: ...         # :509

# google client.py
async def _ensure_client(self, model: str = None, **hints: Any) -> genai.Client: ...    # :1000
def _retry_delay_from_error(self, retry_count: int, error: Union[Exception, str]) -> int: ...   # :1208
def _efficiency_stop(self, *, round_number: int, complete: bool, pending_required: bool) -> bool: ...   # :2390
async def _run_invoke_tool_loop(self, *, model, prompt, gen_config, raise_on_exhaustion) -> Any: ...    # :6964

# clients/openai_base.py
@staticmethod
def _round_limit_request(messages: list[dict[str, Any]], args: dict[str, Any]) -> dict[str, Any]: ...  # :177
async def _finalize_budgeted_chat(self, messages, *, model_str, args, all_tool_calls, pending_tool_calls, partial_text, stream) -> Any: ...  # :400

# knowledge/ontology/guarded_tools.py
class PolicyGuardedTool(AbstractTool):
    def __init__(self, inner: AbstractTool, guards: Sequence[Guard] = (), *, policy_note: str | None = None) -> None: ...  # :33
    async def _execute(self, **kwargs: Any) -> Any: ...               # :82
GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard]   # :158
def _guards_for(self, grant, policies, principal) -> tuple[list[Guard], str]: ...   # :389

# agents/ontology_agent_support/tools.py
def _cap_sql_rows(sql: str, max_rows: int) -> str: ...                 # :147
def company_guard_factories() -> dict[str, GuardFactory]: ...

# bots/abstract.py
def _tool_efficiency_prompt_kwargs(self, use_tools: bool, kwargs: Dict[str, Any]) -> Dict[str, Any]: ...   # :2296
def _build_efficiency_guard(self, client, question, *, use_tools, caller_max_rounds=None) -> Optional[ToolLoopGuard]: ...  # :2315
```

### Does NOT Exist
- No `ToolLoopGuard.has_efficiency`, no public `attach_efficiency` / `close_efficiency_round` / `final_round_verdict` /
  `memo_*` / `record_round_result`, no public `bind_active_guard` / `reset_active_guard` / `active_efficiency_guard`.
- No `_close_efficiency_round_and_stop` in google `client.py`.
- No `NamedGuard`, `ResultGuard` or `result_guards` in `guarded_tools.py`.
- No `_FINANCE_SQL_FUNCTIONS`, `_check_sql_functions`, `_check_finance_rows`, `workforce_scope` in the example.
- No `test_mantle_round_limit_denial_finalizes_with_one_instruction`.

### Edit Sites (Blueprint Anchors)
| File | Anchor | Line | Action |
|---|---|---|---|
| `packages/ai-parrot/tests/test_human_node.py` | `    async def test_ask_timeout_returns_none(self, mock_manager):` | ~95 | MODIFY (rename + assertion) |
| `…/client-openai/tests/unit/test_openai_multiround_usage.py` | `async def _make_responses_client(raw_responses):` | ~218 | MODIFY (pin routing; comment at ~241) |
| `clients/base.py` | `            from .tool_loop_guard import _bind_active_guard  # module already imported by base (no cycle)` | ~1935 | DELETE line; MODIFY 1937, 1947-1949 |
| `bots/abstract.py` | `        guard._attach_efficiency(` | ~2332 | MODIFY + warning |
| `bots/data.py` | `                    and getattr(_eff_guard, "_efficiency", None) is not None` | ~2996 | MODIFY |
| `tools/manager.py` | `                from ..clients.tool_loop_guard import _active_efficiency_guard  # lazy: avoids clients<->tools cycle` | ~2449 | MODIFY (+ memo/record calls to ~2512) |
| google `client.py` | `            if guard is not None and guard._efficiency is not None:` (ask loop) | ~2862 | REPLACE with helper call |
| google `client.py` | `                        if guard is not None and guard._efficiency is not None:` (stream loop) | ~5483 | REPLACE with helper call |
| google `client.py` | `        chat = self.client.aio.chats.create(model=model)` (in `_run_invoke_tool_loop`) | ~6979 | MODIFY |
| google `client.py` | `    def _retry_delay_from_error(self, retry_count: int, error: Union[Exception, str]) -> int:` | ~1208 | MODIFY |
| `clients/openai_base.py` | `            except BudgetExhausted:` (first one inside `_run_tool_call_loop`) | ~841 | INSERT the guarded pop |
| `clients/openai_base.py` | `        _BUDGET_CALL_CTX.set({"call_id": str(uuid.uuid4()), "round_number": 1, "phase": "work"})` (in `resume`) | ~1241 | INSERT comment |
| `knowledge/ontology/guarded_tools.py` | `                    wrapped = PolicyGuardedTool(original, guards, policy_note=policy_note)` | ~316 | MODIFY |
| `agents/ontology_agent_support/tools.py` | `            kwargs["sql"] = _cap_sql_rows(sql, max_rows)` | ~260 | keep; `_readonly_sql` returns `NamedGuard` |
| `agents/ontology_agent/company.ontology.yaml` | `        method: labor_records` (and `employee_profile`, `employees_by_department`) | ~112-127 | INSERT `guards: [workforce_scope]` |

---

## 7. Implementation Notes & Constraints
- `clients/base.py` is the client foundation (CONTEXT: discuss before changing). The M2 edit is limited to the import line,
  the deleted local imports and the `has_efficiency` check; no behaviour changes. Recorded here as the approval.
- The M2 rename is mechanical: whole-word replacements, then `grep` proves AC5. Never leave an underscore alias.
- M6's result guards are defence in depth behind the argument-side guarantees (catalog confinement with the tenant
  filter, `principal_argument`, the LIMIT rewrite); they must not loosen any of those.
- `NamedGuard` is a frozen dataclass; never make the factories return tuples.
- Ledger linkage: M1 ← 3dd817d3ae2e; M2 ← 026de0833e85; M3 ← d8f9498aaaec, 3dd817d3ae2e, 0854c3ad2148; M4 ← 1e2c23da4d8a;
  M5 ← 896097f250cf; M6 ← 896097f250cf, d7f1206a0f5e. Each task carries one `**Discovered-from**` line per issue.

### Known Risks / Gotchas
- google `client.py` is 7 259 lines: edit by anchor, not by line number. M2 and M3 both edit it (sequential tasks).
- `test_tool_loop_guard.py` holds ~105 references to the renamed names; rename all of them in one pass.
- A disallowed function in the finance SQL now fails a call that used to succeed: the SKILL.md line tells the model what
  is allowed. All 19 allowlisted classes exist in sqlglot 30.30 (probe 2026-12-19; `DATE_TRUNC` parses as
  `TimestampTrunc` under the postgres dialect). `EXISTS (subquery)` parses as `exp.Exists`, a `Func`: it is refused.
  Comparison, `IN`, `BETWEEN`, `LIKE`, `IS`, `NOT`, arithmetic and `||` are not `Func` nodes.
- `employees_by_department` now fails when a department has more employees than the hr policy `max_rows` (parity with the
  old executor). The fixture's departments are small; the company tests must stay green.
- The amazon adapter's merge behaviour is not changed; only core stops sending its own instruction to finalization.

## Worktree Strategy
One feature worktree (`feat-FEAT-1051-google-client-tech-debt`), base `origin/dev`. Tasks touch disjoint files except the two chains M2 → M3 (google `client.py`) and
M5 → M6 (the `NamedGuard` API), so the other tasks may run in parallel. Suggested order: M1 → M2 → M3 → M4 → M5 → M6.
No dependency on another feature.

## Decisions

```yaml
schema_version: 1
document_id: google-client-tech-debt
entries:
  - id: ontology-result-guards
    statement: Ontology-guarded tools run named result guards after the inner tool and withhold a result a guard refuses.
    relation: constrains
    about: [tools]
    targets: [sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#PolicyGuardedTool]
    contradicts: []
    supersedes: []
    rationale: The removed CompanyPolicyExecutor checked results; argument-only guards cannot see row packing or a broken source.
    rejected_alternatives: [argue the result checks away and document only, a ToolGrant schema field for result guards]
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:84fb6d50ee38ffdc524bc47feefd0c9c647a755f23434b4900cba9bb5c423c26 evaluation_digest=sha256:931e78129abbcd6dc305802083d11115f213c3bce43386ff55a01e9f460d687c rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:google-client-tech-debt#ontology-result-guards@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#PolicyGuardedTool; message: sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#PolicyGuardedTool impacts 19 dependent(s): sym:packages/ai-parrot/src/parrot/bots/ontology.py#OntologyAgent.ontology_process, sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#OntologyToolBuilder.build, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_builder_cleans_partial_resources, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_builder_materialize_false_calls_no_factory, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_builder_only_builds_granted_toolkits, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_builder_releases_a_toolkit_that_never_got_an_owner, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_builder_source_unavailable_and_factory_error, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_bundle_cleanup_uses_original_toolkit_tools, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guard_allowed_from_denies_outside_scope, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guard_denial_happens_before_inner_tool, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guard_max_rows, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guard_principal_argument_self_only, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guarded_tool_keeps_name_and_schema, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guarded_tool_opens_lazy_inner_tool_and_keeps_hidden_args, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guarded_tool_preserves_execution_gates, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guarded_tool_rejects_write_and_remote_execution, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_named_guard_runs_after_declared_guards, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_shared_tool_unions_scope_and_takes_largest_cap, sym:packages/ai-parrot/tests/knowledge/ontology/test_peer_tools.py#test_factory_tools_pass_the_guarded_tool_gate

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: google, hitl, ledger-fix, ontology, openai, tool-efficiency
- Targets resolved: 1/1
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "google",
      "hitl",
      "ledger-fix",
      "ontology",
      "openai",
      "tool-efficiency"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:931e78129abbcd6dc305802083d11115f213c3bce43386ff55a01e9f460d687c",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:e5d1133ac7339d4d9106d5fa943b82ff233e5d3e859265d24b6eb83e3711ac65",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#PolicyGuardedTool impacts 19 dependent(s): sym:packages/ai-parrot/src/parrot/bots/ontology.py#OntologyAgent.ontology_process, sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#OntologyToolBuilder.build, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_builder_cleans_partial_resources, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_builder_materialize_false_calls_no_factory, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_builder_only_builds_granted_toolkits, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_builder_releases_a_toolkit_that_never_got_an_owner, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_builder_source_unavailable_and_factory_error, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_bundle_cleanup_uses_original_toolkit_tools, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guard_allowed_from_denies_outside_scope, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guard_denial_happens_before_inner_tool, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guard_max_rows, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guard_principal_argument_self_only, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guarded_tool_keeps_name_and_schema, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guarded_tool_opens_lazy_inner_tool_and_keeps_hidden_args, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guarded_tool_preserves_execution_gates, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_guarded_tool_rejects_write_and_remote_execution, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_named_guard_runs_after_declared_guards, sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_shared_tool_unions_scope_and_takes_largest_cap, sym:packages/ai-parrot/tests/knowledge/ontology/test_peer_tools.py#test_factory_tools_pass_the_guarded_tool_gate",
      "participants": [
        {
          "decision_id": "adr:spec:google-client-tech-debt#ontology-result-guards",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#PolicyGuardedTool"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:84fb6d50ee38ffdc524bc47feefd0c9c647a755f23434b4900cba9bb5c423c26",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:14acae2bd662f4afdabe21f822810d589475236eb65fd0c52d3d7862375bd91d",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions
- None blocking. Judgment calls made by this spec (changeable in review): P1/P2 are fixed in the tests and P3 in the code
  (root causes in §1); Google backoff takes the `LLMRetryPolicy` formula with jitter (float return); the round-limit
  instruction is removed in core, not de-duplicated in the amazon adapter; a result-guard hook IS needed (generic, in
  `guarded_tools.py`, declared through `NamedGuard` rather than a new YAML field); finance SQL uses an allowlist, not a
  denylist; P6.2, P6.4 and the manager lazy imports need no code change.

## 9. Design Research Cross-Check
Skipped: /sdd-fix delegated authoring. Research: read-only, against `origin/dev` @ `548a164d2d`, with red-test runs in the
main checkout and two probes (OpenAI Responses routing, sqlglot function classes) on 2026-12-19.

## 10. Documentation
`docs.policy: required` — `wiki/knowledge/ontology-governed-operations.md` (M5), `wiki/bots/agents/ontology-agent.md` (M6).
The tool-efficiency rename touches no wiki page (grep found none).

## Revision History
| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-19 | /sdd-fix (agent:sdd-fix:650a5e44) | Initial spec from `fixgroup:6ed760e8b3e8` |
| 0.2 | 2026-12-19 | /sdd-fix (agent:sdd-fix:650a5e44) | /sdd-task probes: the function check skips `exp.Connector` (AND/OR are `Func` nodes); all allowlisted classes exist; `test_company_named_guards` follows the `NamedGuard` return |
| 0.3 | 2026-12-19 | /sdd-fix (agent:sdd-fix:650a5e44) | `agents/` and `tests/` named as repo-root trees; a finance row without a `tenant_id` column passes the tenant check |
| 0.4 | 2026-12-19 | /sdd-fix (agent:sdd-fix:650a5e44) | /sdd-task probes: the refusal message uses the postgres function name (`sql_name()` mangles acronyms); `test_ontology_agent.py` (it monkeypatches `_guards_for`) joins the Validation Contract |
