---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [memory, conversation-history, turn-bus, bots, auth, pbac]
e2e:
  policy: none
  reason: Part A is one keyword on two bot entry points plus one body key dropped by two HTTP handlers; Part B is one keyword-only argument of AbstractBot.session and one overridable AgentTalk method. Both are covered by deterministic tests that drive the real ask/ask_stream (real InMemoryConversation, recording TurnPublisher, stub AbstractClient at the network boundary) and the real AbstractBot.session against a real navigator-auth PDP/PolicyEvaluator loaded by setup_pbac from a temporary policy directory. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/memory/durable-conversation-memory.md, wiki/security/pbac-guardrails.md]
  api_modules: [parrot.bots.base, parrot.bots.abstract, parrot.auth.permission]
---

# Feature Specification: `persist_turn` flag and host-authorized session identity

**Feature ID**: FEAT-975
**Date**: 2026-12-04
**Author**: Juan (Claude)
**Status**: approved
**Target version**: 2.3.0

---

## 1. Motivation & Business Requirements

This feature has two independent parts, both requested by navigator-report-builder (RB) FEAT-36
(`parrot-agent-migration.spec.md`):

- **Part A — `persist_turn`** (M1–M4): run a bot turn without saving or publishing it (RB §8 Q5).
- **Part B — host-authorized session identity** (M5–M7, added in rev 0.4): let a host that has
  already authorized the caller hand `AbstractBot.session()` the identity its PDP check must
  evaluate (RB §8 Q6, blocker for RB AC33 and `test_session_pdp_uses_rb_identity`).

They share no code and no edit site; they can be implemented and reviewed independently
(Worktree Strategy).

### Problem Statement — Part A (`persist_turn`)

navigator-report-builder FEAT-36 runs a **repair pass** inside one user turn: its agent subclass
calls `super().ask_stream(repair_prompt, use_conversation_history=False, turn_id=<same turn id>)`
to fix an answer the first pass got wrong. The repair prompt is an internal instruction, not
something the user typed. Today ai-parrot stores and publishes it anyway:

- `use_conversation_history` only controls what is **read** for the LLM. Durable publication does
  not depend on it — `AbstractBot._publishes_turns` says so in its docstring
  (`abstract.py:3109`), and `_save_or_snapshot_turn` publishes on its non-history branch
  (`abstract.py:3166`–`:3170`, lock + `_snapshot_turn` + `_publish_turn_completed`).
- `ask_stream` persists through `_save_stream_turn` (`base.py:2834`), whose guard is
  `use_conversation_history and memory or self._publishes_turns(user_id, session_id)`
  (`base.py:2837`–`:2839`). With a `turn_publisher` attached and ids present, the repair turn is
  published as a `TurnCompletedEvent`, lands in the durable store and shows up in the user's
  chat thread as if the user had typed the repair prompt.
- Passing no ids does not avoid it: `ask_stream` defaults `session_id` to a random UUID and
  `user_id` to `"anonymous"` (`base.py:2577`–`:2578`) before the guard runs, so the turn is still
  published — to an orphan thread.
- Reusing the outer turn id makes it worse: a second turn with the same `turn_id` reaches the
  outbox, and the agent-memory response event id is a pure function of
  `(agent_id, user_id, session_id, turn_id)` (`memory/agent_memory/models.py:169`–`:175`), so the
  repair pass claims the event id the real turn should own.

There is no way to suppress persistence for one call today.

### Problem Statement — Part B (session identity)

RB authorizes each assistant request itself: its `Principal` takes the caller's groups from RB's
own database (`auth.*`, default `RB_TENANT_SOURCE=db`, RB `reportbuilder/auth/principal.py:72`–`:89`)
and evaluates the PDP on `EvalContext(request, principal.user, {**principal.userinfo, "groups":
…}, principal.session)` (RB `reportbuilder/auth/gate.py:45`–`:48`). It then calls the ai-parrot
agent, and `AbstractBot.session()` (`abstract.py:5665`) evaluates `agent:chat` a **second** time
on a context it rebuilds **only from the navigator HTTP session**
(`getattr(request, "session")` / `navigator_session.get_session(request)`,
`abstract.py:5725`–`:5745`; userinfo read at `:5737`). None of its arguments (`ctx`, `request`,
`user_id`, `session_id`, `**ctx_kwargs`) reaches that `EvalContext`. When the session's groups are
missing or stale against `auth.*`, an editor RB has authorized gets **401** from `bot.session()`
(and the reverse: a user RB would deny passes the session check). There is no way for a host to
say "evaluate this identity, which I have authorized".

### Goals

- **G1** — `BaseBot.ask` and `BaseBot.ask_stream` accept a keyword-only `persist_turn: bool = True`.
  With `persist_turn=False` the bot **does not append the current turn to conversation memory,
  does not publish it to the turn bus** (no `TurnCompletedEvent`, no outbox append) **and does
  not apply its compaction commit**, on every
  path the turn can end through: normal success; `ask_stream`'s absorbed client-error partial;
  caller cancel / `aclose()` partial; `BudgetExhausted` partial (both methods); the compaction
  commit; `ask_stream`'s public-error partial (FEAT-973, merged); and an OUTPUT_STREAM guardrail
  block after a prefix was already emitted. This holds
  regardless of `use_conversation_history`, of an attached `turn_publisher`, and of the ids.
  The guarantee is about the **current turn's write**, not "no memory I/O at all": the read side
  it keeps can still write working memory exactly as today (§2 "Preserved read-side writes").
- **G2** — Nothing else about the turn changes: the LLM receives exactly the same input
  (history hydration, rendered history, system prompt, tools); INPUT/OUTPUT/OUTPUT_STREAM
  guardrails run; tools run (and their own side effects happen); `BeforeInvokeEvent`,
  `AfterInvokeEvent` and `InvokeFailedEvent` fire as today; usage and cost are reported by the
  lifecycle events as today; the caller receives the same chunks and the same final `AIMessage`.
- **G3** — The turn's agent-memory response event is not recorded either (`_complete_agent_memory`
  is skipped), so an internal pass cannot claim the turn's response event id or leave an episode
  whose evidence points at a turn that was never stored (Q1).
- **G4** — Default `persist_turn=True` keeps today's behaviour byte for byte; the existing
  persistence suites pass unchanged.
- **G5** — The flag is programmatic only. AgentTalk and ChatHandler forward the raw request body
  to the bot as `**data`, so both drop a client-supplied `persist_turn` before calling the bot;
  a client cannot hide its own turns from history or the durable store.
- **G6** — `AbstractBot.session()` accepts a keyword-only `authorized_identity:
  Optional[PermissionContext] = None` (the existing `parrot.auth.permission.PermissionContext`,
  §2 Part B). When given and a PDP evaluator is installed, the `agent:chat` check evaluates **that
  identity** (user id, groups, roles) instead of the HTTP session's userinfo, **for the identity's
  tenant** (`org_id`/`client_id` passed to `check_access`, §2 Part B "Tenant"), and **never from a
  stale cached decision** (the evaluator cache entry for that user is invalidated right before the
  check, §2 Part B "Evaluator cache"). The real request is still passed to the `EvalContext` when
  there is one. No assurance (MFA) guarantee is made: this evaluator path does not enforce
  assurance conditions at all (pre-existing limitation, §7).
- **G7** — The PDP stays authoritative: an explicit identity with unauthorized groups or roles is
  denied (`web.HTTPUnauthorized`, as today); "no PDP configured" stays fail-open as today; an
  evaluator error or a malformed identity while evaluating an **explicit** identity fails
  **closed** (Q8). Malformed covers groups, programs **and roles** (a plain `str` is rejected,
  never exploded into characters; non-`str` elements are rejected) and a half or non-`int`
  tenant pair. `authorized_identity=None` (the default) is byte-for-byte today's behaviour,
  including today's fail-open on evaluator errors and its pre-existing cache/tenant limitations
  (§7, follow-ups).
- **G8** — The identity is programmatic only. A value that is not a `PermissionContext` raises
  `TypeError` on entry, so nothing decoded from JSON, a query string or a header can satisfy it;
  no handler forwards client data into `session()` keyword arguments, and both HTTP dynamic
  method dispatchers (AgentTalk `method_name`, ChatHandler `/{method_name}`) refuse `session` as a
  method and strip an `authorized_identity` key from the **final** dispatched kwargs (body and
  multipart attachments alike) (§2 Part B, security evidence). The legitimate outer
  `session()` call each handler makes before dispatching is unaffected.
- **G9** — AgentTalk hosts pass the identity through **one overridable method**,
  `AgentTalk._session_identity()` (default `None`), which `_post_with_agent` passes to its single
  request-scoped `agent.session(...)` call. RB's `DesignTalk` overrides it; RB's assistant handler
  calls `bot.session(..., authorized_identity=…)` directly.

### Non-Goals (explicitly out of scope)

- `conversation()` and `invoke()` — `conversation()` is deprecated (`base.py:481`–`:482`, warning
  at `:627`–`:629`) and its emission/persistence block was just rewritten by FEAT-971; `invoke()`
  has no caller that needs it. Passing `persist_turn` to either lands in `**kwargs` and is
  ignored (Q2).
- Subclasses that override `ask`/`ask_stream`:
  - `PandasAgent`/`DataBot` has its own persistence (`bots/data.py:1987`, `_persist_finalized_turn`
    from `_finalize_answered_turn`); `VoiceBot` saves directly (`bots/voice.py:709`, `:749`). Both
    receive `persist_turn` in `**kwargs` and keep persisting.
  - `DatabaseAgent.ask` (`bots/database/agent.py:588`) has two routes that must be described
    separately. **SQL route**: ends by returning the response without saving any turn
    (`database/agent.py:870`–`:875`) — nothing to gate, the flag is moot there. **Graph route**
    (`_ask_graph`): filters its kwargs to `_GRAPH_ASK_OPTIONS` (`database/agent.py:76`, filter at
    `:917`–`:920`, which logs and drops unknown options) and then calls `super().ask(...)`
    (`:937`) — so today `persist_turn` would be **dropped with a warning** and the parent would
    persist with the default. Supporting it there means adding `persist_turn` to
    `_GRAPH_ASK_OPTIONS`, not "one gate" (Q2).
  - `followup()` (`bots/agent.py:1519`) delegates to `self.ask(..., **kwargs)` and honours the
    flag without changes.
- The fire-and-forget memory/post-ask hooks in `ask` (`_post_response_memory_hook` probe and
  `_on_post_ask` call, `base.py:2303`–`:2336`). They are extension hooks, not turn persistence; in
  this repository `_post_response_memory_hook` has no definition and `_on_post_ask` is the base
  no-op (`base.py:1370`). `ask_stream` never calls them (Q3).
- The HITL ingress receipt (`hitl_message_scope`, `base.py:1602`; `_stream_in_hitl_scope`,
  `:2528`). It is the HITL audit record and is only written when no outer HITL scope is active
  (`current_hitl_message() is None`, `:1601`, `:2501`), i.e. never for a pass nested inside an
  outer turn.
- The task-memory journal of tool invocations (`_enter_task_turn`, `abstract.py:2960`) and any
  write a tool performs. Tools run as today (G2).
- A field on `AfterInvokeEvent` marking a non-persisted invocation (Q4).
- A `ContextVar`-based suppression. Rejected: it would propagate into nested agent calls that a
  tool makes during the turn (agent-as-tool, A2A) and silently suppress their turns too. The
  flag is a per-call parameter.
- Changing `_publishes_turns`, the persistence funnel in `abstract.py`, or what a persisted turn
  contains.
- **Part B**: a new identity model (the existing `PermissionContext` is reused, Q7); changing
  `to_eval_context`'s output, the navigator-auth PDP, the policy files, or which evaluator
  `session()` uses (`pdp._evaluator`, the shared one — unchanged); passing the identity to
  AgentTalk's **view-level** PBAC helpers (`_check_pbac_agent_access`, tool/dataset/MCP filtering
  via `_build_eval_context`, `handlers/agent.py:416`, `:690`) — those already have an overridable
  seam (`_build_eval_context`) and are RB's to override if it wants the same identity there
  (§7); the HITL resume `session()` calls (`handlers/agent.py:2162`, `:2181`), which pass neither
  `request` nor `app` and therefore never evaluate a PDP today (unchanged); storing the identity
  on `RequestContext`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:19930ee015cf0bc2a2e033052064c7b5e94c4f7c73bdd17eb4136abc61f5c1e3 evaluation_digest=sha256:4e261b8d88a0de589a83737dfb948b700711040388b1dd2c54e79d60e432c206 rules_version=1 status=pass -->

No eligible decisions govern subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools

## 2. Architectural Design

### Part A — Overview

All bot-side persistence of `ask`/`ask_stream` funnels through one chain in `AbstractBot`:
`_persist_finalized_turn` (`abstract.py:3172`) / `_persist_turn_unit` (`:3226`) →
`_save_or_snapshot_turn` (`:3141`) → either `save_conversation_turn` (`:3262`: session save lock,
sequence stamp, outbox append via `_publish_turn_completed`, `add_turn` with the compaction
commit, `MessageAddedEvent`, `Stage2CompactionNeededEvent`) or, with history off, the lock +
`_snapshot_turn` + `_publish_turn_completed` (`:3166`–`:3170`). The gate sits **above** the funnel,
at the two entry points, so none of those steps run for the current turn: no lock, no sequence
allocation, no outbox append, no `add_turn` of the current turn, no compaction commit, no
`MessageAddedEvent`/`Stage2…` event.

#### Preserved read-side writes (unchanged, outside the gate)

The read path that feeds the LLM is kept identical (G2), and it has its own working-memory
side effects, exactly as with `persist_turn=True`:

- `_load_or_hydrate_history` may **create an empty history** for a new session
  (`abstract.py:3446`, `get_history(...) or create_history(...)`);
- hydration may **install historical turns** from the hydration source into working memory
  (`abstract.py:3497`, `memory.install_history(...)`);
- budgeted rendering may **write omissions** to the omission store (`abstract.py:2598`,
  `memory.omission_store.put_many(...)`).

These materialize existing state; none of them adds the current turn. They only run when
`use_conversation_history=True` (the repair pass uses `False`, so it reaches none of them).

The gate is a parameter, not a change to the funnel, because the funnel is shared with
`invoke`, `conversation` and `PandasAgent`, and because a per-call parameter cannot leak into
nested agent calls (Non-Goals).

#### Persistence path inventory (origin/dev `1cb42cceda`, contains FEAT-971 `47d38514e8` and FEAT-973 `63c2fee0af`)

| # | Method | Path | Where it persists today | How `persist_turn=False` gates it |
|---|---|---|---|---|
| A1 | `ask` | normal success | `await self._persist_finalized_turn(` `base.py:2269` | wrapped in `if persist_turn:` |
| A2 | `ask` | `BudgetExhausted` partial (root scope) | `except BudgetExhausted` `base.py:2033`, `response = self._budget_partial_message(…)` `:2036`, then the same A1 call | A1 gate |
| A3 | `ask` | compaction commit | `_commit = self.build_compaction_commit(…)` `base.py:2264`–`:2267` (pure, `abstract.py:2633`), consumed only by A1 | A1 gate (commit built, never written) |
| A4 | `ask` | agent-memory response event | `await self._complete_agent_memory(` `base.py:2282` | same `if persist_turn:` block (G3) |
| A5 | `ask` | direct `/skills` reply | returns at `base.py:1689`, before any save | none needed |
| A6 | `ask` | INPUT-guardrail block | returns at `base.py:1732`, before any save | none needed |
| A7 | `ask` | `_post_response_memory_hook` / `_on_post_ask` | `base.py:2303`–`:2336` | unchanged (Q3) |
| S1 | `ask_stream` | normal success | `await _save_stream_turn(str(stream_error) if stream_error else None, commit)` `base.py:2971` | guard inside `_save_stream_turn` (`base.py:2837`) |
| S2 | `ask_stream` | absorbed client error → fallback, partial saved with `error` | `except Exception as exc:` `base.py:2942`, non-public branch `:2951`–`:2958`, then S1 call | same guard |
| S3 | `ask_stream` | caller cancel / `aclose()` partial | `await asyncio.shield(_save_stream_turn("stream cancelled by the caller"))` `base.py:2940` | same guard |
| S4 | `ask_stream` | `BudgetExhausted` partial | `except BudgetExhausted` `base.py:2915`–`:2928` sets `full_response`, then S1 call | same guard |
| S5 | `ask_stream` | compaction commit | built `base.py:2965`–`:2970`, passed to `_save_stream_turn` | same guard |
| S6 | `ask_stream` | FEAT-973 public-error partial | `await _save_stream_turn(str(exc))` `base.py:2949` (inside `if find_public_error(exc) is not None:`, `:2943`), then re-raise | same guard — covered with no extra edit |
| S7 | `ask_stream` | agent-memory response event | `if full_response and stream_error is None and not _stream_blocked and not _budget_exhausted_stream:` `base.py:2972` | `persist_turn and` prefixed to that condition (G3) |
| S8 | `ask_stream` | direct `/skills` reply / INPUT block | yield + return at `base.py:2581` / `:2629`, before any save | none needed |
| S9 | `ask_stream` | OUTPUT_STREAM block **after an emitted prefix** | `_feed_streaming_guardrails(chunk)` `base.py:2905`–`:2906` sets `_stream_blocked`; `break` at `:2910`–`:2911`; the already-yielded prefix is in `full_response` and reaches the common save `base.py:2962`–`:2971` (S1 call); agent-memory is already excluded by `not _stream_blocked` (`:2972`) | same guard — covered with no extra edit |

Gating **inside** `_save_stream_turn` (its first condition) rather than at each call site is
deliberate: S1–S6 and S9 all call that one closure (three call sites: `:2940`, `:2949`, `:2971`),
so a single one-line edit covers them. Note that the S6 and S1 call sites each repeat the outer
persistence predicate before calling the closure (`:2946`–`:2948`, `:2962`–`:2964`); they are left
unchanged — the closure's guard is what makes `persist_turn=False` hold.

History: rev 0.1–0.2 were verified against `6ccb279e5e`, before FEAT-971/973 merged; their line
numbers (e.g. A1 `:2170`, guard `:2716`, S7 `:2843`) are superseded by the table above.

#### Interactions

| With | Behaviour under `persist_turn=False` |
|---|---|
| `use_conversation_history` | Independent. Reading is unchanged: `_guard_session` (`base.py:1799`, `:2671`) and `_load_or_hydrate_history` + `render_context_history` (from `base.py:1801`, `:2673`) run exactly as with `True`, so the LLM input is identical. Both combinations are valid: `(history=True, persist=False)` = "see the thread, add nothing"; `(history=False, persist=False)` = the repair pass. |
| `turn_id` | Unchanged: the caller's `turn_id=` (or a fresh UUID) is still the turn's id for events, the client and the final envelope. Nothing is written under it, so a repair pass that reuses the outer turn's id leaves the stored turn untouched. |
| Session save lock (`_TURN_SAVE_LOCKS`, FEAT-895) | Taken only inside the funnel (`abstract.py:3166`, `:3322`); not taken. A nested pass cannot contend with the outer turn's save. |
| Memory compaction | Rendering for the LLM still happens; the commit is built and discarded, so `metadata["compaction"]` (boundary, calibration EWMA, `stage2_needed`) is not updated and no `Stage2CompactionNeededEvent` fires. The next persisted turn computes its own. |
| `TurnCompletedEvent` / turn bus / outbox | Nothing published. `MessageAddedEvent` does not fire (nothing was added). |
| Lifecycle invoke events | `BeforeInvokeEvent`, `AfterInvokeEvent`, `InvokeFailedEvent` fire exactly as today. With FEAT-971 merged, `AfterInvokeEvent` carries `question`, `response` and `turn_id` (`_invoke_content`, `base.py:191`): `response` is the text that **would** have been persisted (`_stored_text` in `ask`, `base.py:2268` → event `:2351`–`:2363`; `full_response` in `ask_stream`, event `:3077`–`:3087`) — both are computed outside the gate, so the event content is equal to the `persist_turn=True` run's (Q4; tested by `test_invoke_event_content_unchanged`). |
| Observability / autonomous ledger | Subscribes to lifecycle events; unchanged. |
| Usage / cost | Token usage on `AfterInvokeEvent` and the client-call events is unchanged. The usage block inside the turn's `TurnPresentation` is not published (no turn) — see §7 Risks. |
| Agent long-term memory | Read side (`_prepare_agent_memory`) unchanged; completion skipped (G3). Buffered tool attempts are then never flushed and the unfinished exposure is discarded by the existing `reset_tool_event_capture` in each method's `finally` (`memory/agent_memory/attribution.py:59`). |
| HITL re-entry | `ask` and `ask_stream` re-call `BaseBot.ask` / `BaseBot.ask_stream` with explicit keywords when a journal is bound (`base.py:1601`–`:1633`, `:2501`–`:2526`); both forward `persist_turn=persist_turn`. |

#### HTTP exposure (G5)

Recommendation: **not exposed**; the two handlers that forward the raw body drop it.

- AgentTalk `_post_with_agent` forwards `**data` to `bot.ask` (`handlers/agent.py:2741`) and to
  `_handle_stream_response` (`:2701`), which forwards `**kwargs` (`:3599`) to `bot.ask_stream`
  (`:3655`–`:3668`).
- ChatHandler forwards `**data` to `bot.ask_stream` (`handlers/chat.py:539`) and `bot.ask`
  (`:571`), and to any bot method via `{**method_params, **data}` (`:505`).

Once `persist_turn` is a real parameter, a body `{"query": "…", "persist_turn": false}` would make
an off-the-record turn: no history, nothing in the durable store. Both handlers already drop a
client-supplied `tenant` for the same reason (`agent.py:2493`, `chat.py:456`); `persist_turn` is
dropped right next to it, with the same warning text but triggered by **key presence**
(`"persist_turn" in data`), so `null` also warns. Other server entry points build their
kwargs server-side and are unaffected: the A2A server (`a2a/server.py:1623` `_build_ask_kwargs`),
`services/agent_service.py:394`–`:396` (task metadata `max_iterations` only).

### Part B — Host-authorized session identity

#### What `session()` does today (`abstract.py:5665`–`:5790`)

1. Builds `RequestContext(request, app, llm, user_id, session_id, **ctx_kwargs)` unless `ctx` is
   given (`:5707`–`:5715`).
2. If navigator-auth is importable (`_PBAC_AVAILABLE`, `:163`, checked at `:5718`) and
   `(app or request.app).get("abac")._evaluator` exists (`:5719`–`:5721`), it reads the session
   (`getattr(request, "session")`, else `navigator_session.get_session(request)`, `:5725`–`:5735`),
   takes `userinfo = session.get(AUTH_SESSION_OBJECT, {})` (`:5737`), builds
   `_EvalContext(request=request, user=user, userinfo=userinfo, session=session)` (`:5741`) and calls
   `evaluator.check_access(eval_ctx, ResourceType.AGENT, self.name, "agent:chat")`. A deny raises
   `web.HTTPUnauthorized` (`:5763`); **any other exception fails open** with a warning (`:5767`–`:5775`).
3. No evaluator (no `app`, no `"abac"`, no `_evaluator`) → no check (fail-open, unchanged).

What navigator-auth 0.29.3 reads (verified in `/home/juanfran1512/.parrot/venv`, the interpreter
ai-parrot runs with — the repository has no `.venv` of its own): `EvalContext.__init__`
dereferences `request.remote/.method/.headers/.path_qs/.rel_url` (`abac/context.py:187`–`:194`, so
`request=None` raises `AttributeError` — which `session()` today swallows as fail-open) and
resolves a tenant pair into `ctx.org_id`/`ctx.client_id` (`_resolve_tenant`, `:30`–`:80`: explicit
kwargs > trusted headers > userinfo > `(1, 1)`; stored at `:228`–`:230`).
`PolicyEvaluator.check_access(ctx, resource_type, name, action, env=None, owner_reports_to=None,
org_id=1, client_id=1)` (`abac/policies/evaluator.py:462`) evaluates **for the `org_id`/`client_id`
it is given as arguments** (default `(1, 1)`), not for `ctx.org_id` (`:484`–`:485`, `:530`–`:531`);
it builds the subject from `ctx.userinfo` only — `_build_user_context` (`:350`–`:362`) passes
`username`, `groups`, `roles` to the Rust engine, and the serialized policy conditions keep only
environment and `is_manager` (`_serialize_policies_from_index`, `:304`, conditions at `:321`–`:324`). So the identity the PDP
evaluates is the **userinfo mapping** (username, groups, roles) plus the tenant **arguments** —
nothing else (no assurance, no programs).

**Evaluator cache.** `check_access` returns a cached decision (TTL, default 30 s from
`setup_pbac`) keyed by `(username, groups, resource, action, env, org_id, client_id, scopes,
client_uid)` (`_make_cache_key`, `:382`–`:421`; built and looked up at `:517`–`:524`) — **roles are not in the
key**, and the cached result is returned before the current roles are read. Reproduced on
0.29.3 with a real evaluator: `roles=["admin"]` → allow; same user/groups with `roles=[]` → allow
(`cached=True`); after `invalidate_cache("42")` → deny. There is **no per-call bypass** argument
(the only cache-skipping input is `owner_reports_to`, which changes the evaluation itself and is
not usable). The existing public API `PolicyEvaluator.invalidate_cache(user_id=None)` (`:448`–`:460`)
drops every entry whose key's first component equals `str(user_id)`. Part B uses it, scoped to
the identity: immediately before `check_access`, with no `await` in between (both calls are
synchronous, so no other task can repopulate the entry in between), the explicit branch calls
`evaluator.invalidate_cache(<the userinfo "username">)` — which equals the identity's `user_id`
in the userinfo Part B builds, i.e. exactly the key component `check_access` will use. Cost: the
explicit branch never benefits from the cache, and it also drops other cached entries of that same
key (they are simply recomputed). The default `None` branch keeps the pre-existing behaviour,
including this roles-cache gap — recorded in §7 as a navigator-auth follow-up, out of scope.

**Tenant.** The explicit branch passes the tenant pair to `check_access` (the `None` branch keeps
calling it without, unchanged — recorded in §7). Source, decided from code: the pair comes from
the **identity** — `UserSession.metadata["org_id"]` and `["client_id"]` (both or neither, ints) —
passed as explicit `org_id`/`client_id` kwargs to `EvalContext`, so navigator-auth's own
`_resolve_tenant` ranks them first; when the identity carries no pair, the pair navigator-auth
resolves for the real request applies (trusted `X-Org-Id`/`X-Client-Id` headers when
`ABAC_TENANT_TRUST_HEADERS`, else `(1, 1)`). `0` is a valid tenant id, as in navigator-auth
(`_resolve_tenant` keeps it, `context.py:55`–`:59`): every fallback tests `is None`, never
truthiness (`1 if org is None else org`), so a `(0, 0)` identity or a request resolved to
`(0, 0)` is evaluated as `(0, 0)`, not silently moved to `(1, 1)`. `session()` then calls `check_access(...,
org_id=eval_ctx_org, client_id=eval_ctx_client)`. Justification: the host has authorized the
caller **for a tenant**, so that tenant must be the one evaluated, exactly as the existing
host-side authorizer does — `NavigatorConnectionAuthorizer` takes the pair from its trusted user
record and passes it to both `EvalContext` and `check_access`
(`ai-parrot-server/src/parrot/services/connection_authorization.py:69`–`:82`). Reproduced on 0.29.3:
global allow for `rb_editors` + a `(2, 2)` deny for the same group; a context resolved to `(2, 2)`
is **allowed** when `check_access` gets no tenant arguments and **denied** when it gets
`org_id=2, client_id=2`; `(3, 3)` is allowed. `UserSession.tenant_id` (a string, e.g. RB's tenant
slug) is not the navigator-auth pair and is not used for this.

**Assurance (MFA).** No guarantee. `EvalContext` applies `effective_userinfo` (`context.py:125`) to
whatever userinfo it is given, but this evaluator never forwards `mfa`/`amr`/`auth_method` to the
engine (`_build_user_context`, `:350`–`:362`) and drops non-environment conditions when
serializing (`:304`), so a policy with `conditions.context.mfa: true` is not enforced on **either**
branch (the reviewer reproduced an allow without assurance). This is a pre-existing limitation of
the evaluator path `session()` uses; Part B neither fixes nor relies on it (§7, follow-up).

#### Identity type — reuse `PermissionContext` (no new model)

Searched first: navigator-auth ships only datamodel DB models (`navigator_auth/models.py`:
`User`, `UserIdentity`, `UserGroup`, …) and `identities.py` (`AuthBackend`, `Group`,
`Organization`), none of them an evaluable identity. ai-parrot already has the canonical
host-side identity for PBAC: `parrot.auth.permission.PermissionContext` wrapping a frozen
`UserSession(user_id, tenant_id, roles: frozenset, metadata)` (`auth/permission.py:20`–`:49`,
`:80`–`:129`), exported lazily by `parrot.auth` (`auth/__init__.py:33`–`:34`), built by hosts with
`build_principal_context` (`:169`), and **already bridged to an `EvalContext`** by
`to_eval_context` (`:212`), which the tool-layer PBAC (`auth/resolver.py:319`, `:367`;
`auth/dataset_guard.py:174`, `:246`, `:322`) uses. Its userinfo is `{username: user_id, user_id,
tenant_id, groups: metadata["groups"], roles, programs: metadata["programs"]}` (`:233`–`:240`).
Reusing it means one identity type and one userinfo shape across both PBAC layers (Rule:
library-first). Other candidates considered:

- `parrot.auth.userinfo.EmployeeProfile` (`auth/userinfo.py:44`, Pydantic, exported by
  `parrot.auth`) — it **does** carry `user_id`, `username`, `groups` and `programs`, so it is the
  closest typed model. Rejected: it is the curated HR/directory record (`job_code`, `title`,
  `department_code`, `worker_type`, `manager`) that `UserInfoService` (`:80`) loads to **enrich**
  PBAC attributes, not an authorization assertion; it has **no roles** and **no tenant pair**
  (both of which `check_access` needs, see above), and nothing builds an `EvalContext` from it —
  the PBAC guardrail only **merges** its groups/programs into an `EvalContext` already built from
  the session (`bots/guardrails/builtin/pbac.py:98`, `_enrich_eval_context`).
  Using it would make "the employee directory row" mean "the host authorized this caller".
- `parrot.auth.principal.Principal` (connection ownership, no groups/roles),
  `parrot.auth.context.UserContext` (channel/lease identity, no groups/roles),
  `parrot.semantic.context.SemanticRequestIdentity` (wraps a `PermissionContext`, semantic-only
  package).

`PermissionContext` is a dataclass, not Pydantic; groups/programs/tenant pair live in
`metadata` — the helper type-checks them (fail closed); Q7 records the trade-off.

#### Behaviour with `authorized_identity`

```text
session(..., authorized_identity=None)          → today's code path, unchanged (byte for byte)
session(..., authorized_identity=<not PermissionContext>) → TypeError on entry (before any PDP lookup)
session(..., authorized_identity=pc), no evaluator        → no check (fail-open, as today)
session(..., authorized_identity=pc), evaluator present:
    eval_ctx, org_id, client_id = identity_eval_context(pc, request)   # new helper, parrot/auth/permission.py
        validates: session.roles elements are str (a str container is already refused by UserSession);
                   metadata groups/programs = list|tuple|set|frozenset of str; org_id/client_id = both ints or both absent
        request is not None → EvalContext(request=request, user=ui, userinfo=ui, session=None,
                                          org_id=<pc org or None>, client_id=<pc client or None>)
                              ui = permission_userinfo(pc); pair = (eval_ctx.org_id, eval_ctx.client_id)
        request is None     → to_eval_context(pc); pair = (1 if org is None else org, 1 if client is None else client)
    evaluator.invalidate_cache(eval_ctx.userinfo["username"])          # no await between this and the check
    check_access(eval_ctx, AGENT, self.name, "agent:chat", org_id=org_id, client_id=client_id)
        allowed → enter;  denied → web.HTTPUnauthorized (same reason text as today)
        any other exception (incl. the helper's TypeError) → web.HTTPUnauthorized (fail CLOSED, Q8)
```

The HTTP session is **not read** on the explicit-identity branch (no `get_session` call, no
merge): the host has already resolved who the caller is. The `RequestContext` bound for the block
is unchanged (the identity is a named parameter, so it never lands in `ctx.kwargs`).

#### AgentTalk seam (G9)

AgentTalk has **no existing** method whose value reaches `agent.session(...)`: its single
request-scoped call passes named arguments only (`handlers/agent.py:2682`,
`agent.session(request=self.request, app=app, user_id=user_id, session_id=user_session)`). The
existing overridable methods do not fit: `_get_user_session` (`:1261`) returns `(user_id,
session_id)` only; `_lease_scoped_agent` (`:2456`) returns the scoped-bot lease, which `session()`
never sees; `_build_eval_context` (`:690`) is the right concept but feeds only the **view-level**
helpers (`:451`, `:527`, `:664`) and returns a mutable `EvalContext`, not an identity — passing it
by default would also change today's behaviour (its default reads the HTTP session and returns
`None` when there is none). So Part B adds one overridable coroutine, the smallest seam that
matches the existing override style (`DesignTalk` already overrides `_get_user_session`,
`_get_agent_name`, `_check_pbac_agent_access`, `_lease_scoped_agent`):

```python
async def _session_identity(self) -> Optional[PermissionContext]:
    """Host-authorized identity for agent.session()'s PDP check (FEAT-975); None = the HTTP session."""
    return None
```

and the one call becomes `agent.session(request=self.request, app=app, user_id=user_id,
session_id=user_session, authorized_identity=await self._session_identity())`. Both the sync and
the stream path run inside that block (`_handle_stream_response` `:2701`, `bot.ask` `:2741`). A
deny propagates out of `_post_with_agent` as `web.HTTPUnauthorized` (its generic `except Exception`
at `:2888`–`:2892` re-raises when `_public_error_response` returns `None`), exactly as today.

#### Security evidence — no client data reaches `session()` keyword arguments

Every `.session(` call on a bot in `packages/*/src` (grep `-F ".session("`, excluding DB/HTTP
client sessions), with the provenance of each argument:

| Call site | Arguments | Provenance |
|---|---|---|
| AgentTalk `_post_with_agent`, `handlers/agent.py:2682` | `request`, `app`, `user_id`, `session_id` | named only; ids from `_get_user_session` |
| AgentTalk HITL resume, `agent.py:2162`, `:2181` | `session_id`, `user_id` | suspended-state store; no `request`/`app` → no PDP |
| ChatHandler, `handlers/chat.py:463` | `request`, `app`, `llm`, `**await studio_scope_kwargs(...)` | the spread is `{}` or `{"studio_scope": build_tool_scope(<server-resolved scope>)}` (`studio/access.py:73`–`:84`) |
| StreamHandler `_bot_session`, `handlers/stream.py:355` | `request`, `app`, `user_id`, `session_id` | named only |
| PromptHandler, `handlers/prompt.py:538`; TestingHandler, `handlers/testing_handler.py:197` | `request`, `app` | named only |
| Studio meta-agent, `studio/meta_agent.py:252` | `request`, `app`, `user_id`, `**ctx` | `ctx = _session_context()` (`:230`–`:232`): `{}` or a server-built `studio_scope` |
| Studio testing ask, `studio/testing/_ask.py:37` | `request`, `app`, `**ctx` | `ctx` from `_ask_context` (`studio/testing/_db.py:34`–`:40`, server-built `studio_scope`) or none (`_legacy.py:44`) |
| A2A, MCP, `agent_service` (`parrot/a2a`, `parrot/mcp`, `parrot/services` in `ai-parrot` and `ai-parrot-server`) | — | **0** `.session(` / `RequestContext(` calls |
| **Dynamic dispatch** — AgentTalk `_execute_agent_method`, `agent.py:1118` | any bot method named by `method_name` (route, body `data.pop("method_name")` or query, `:2308`), called as `await method(**final_kwargs)` (`:1168`, `:1175`) with `final_kwargs = method_params \| remaining_kwargs` = the **whole body** | `_check_methods` (`:1058`) forbids only `_`-prefixed names and a fixed set (`:1060`–`:1078`) — **`session` is not forbidden today** |
| **Dynamic dispatch** — ChatHandler, `chat.py:469`–`:507` | any bot method named by the `/{method_name}` route (`:387`), called with `{**method_params, **data}` (`:505`) = the **whole body** | `_check_methods` (`:192`) — same gap |

The grep of `.session(` does **not** cover the dynamic dispatchers: they can call `bot.session`
with the request body as keyword arguments. Today this is not an escalation — `session` is an
`asynccontextmanager`, so `await method(...)` builds the context manager and fails with
`TypeError` without entering it (no PDP check is skipped, nothing runs inside), and a JSON value
cannot be a `PermissionContext` — but it is a path from client data to `session()`'s arguments.
Part B closes it explicitly (M8): both `_check_methods` add `"session"` to their forbidden sets,
and both dispatchers **strip** an `"authorized_identity"` key from the **final** kwargs, right
before the dynamic call (key presence, warning, same pattern as `persist_turn`). Stripping the
body alone is not enough: both dispatchers also fill parameters from multipart `attachments`,
whose field names are client-chosen (`agent.py:1155`–`:1157`, `chat.py:489`–`:495`;
`navigator/views/base.py:534`), so the strip sits on `final_kwargs` (`agent.py:1168`) and on the
merged `method_params` (`chat.py:505`). No dispatched method — present or future — receives it
from a client. Scope: the guard is on the **dynamic** call; each handler's legitimate outer
`session()` (`agent.py:2682`, `chat.py:463`) still runs first, with named arguments only, and its
PDP check may deny before the dispatcher is reached.

Defence in depth on `session()` itself: the argument is a `PermissionContext` instance or `None`;
anything else (a JSON object, string, list) raises `TypeError` before the PDP lookup. Outside the
dispatchers, a body key `"authorized_identity"` is **not stripped** (it reaches only
`ask(**data)` kwargs, never `session()`; Q9); the server tests prove it never reaches
`session()`.

### Component Diagram

```
caller ──ask/ask_stream(persist_turn=False)──▶ BaseBot
   read side (unchanged): _guard_session · _load_or_hydrate_history · render_context_history ─▶ LLM
   guardrails · tools · Before/After/InvokeFailed events (unchanged)
   write side:
     ask:        if persist_turn: _persist_finalized_turn ─╳─▶ funnel  ;  _complete_agent_memory ─╳
     ask_stream: _save_stream_turn: `if not persist_turn …: return` ─╳─▶ funnel ; S7 ─╳
                 funnel = _persist_turn_unit ▸ _save_or_snapshot_turn ▸ save_conversation_turn
                          (lock · sequence · outbox/TurnCompletedEvent · add_turn · compaction ·
                           MessageAddedEvent · Stage2CompactionNeededEvent)
HTTP body {"persist_turn": …} ──▶ AgentTalk / ChatHandler: popped + warning, never reaches the bot

Part B:
host (RB DesignTalk ⊂ AgentTalk)  ── overrides _session_identity() ─▶ PermissionContext (RB groups)
AgentTalk._post_with_agent ── agent.session(request, app, user_id, session_id,
                                            authorized_identity=await self._session_identity())
AbstractBot.session ── None ─▶ HTTP session userinfo ─┐
                    └─ pc ───▶ identity_eval_context(pc, request) ─┴▶ pdp._evaluator.check_access(agent:chat)
                                   allow → block · deny → 401 · error → 401 (pc) / fail-open (None)
RB assistant handler ── bot.session(..., authorized_identity=pc) (direct call, no AgentTalk)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `BaseBot.ask` | modified | keyword-only parameter; `if persist_turn:` around A1+A4; HITL re-entry forwards it |
| `BaseBot.ask_stream` | modified | keyword-only parameter; first condition of `_save_stream_turn`; S7 condition; HITL re-entry forwards it |
| `AbstractBot.ask` / `ask_stream` declarations | modified | same keyword-only parameter and docstring (contract only) |
| `AgentTalk._post_with_agent` | modified | pops `persist_turn` from the body |
| `ChatHandler.post` | modified | pops `persist_turn` from the body |
| persistence funnel (`abstract.py:3141`–`:3405`) | unchanged | |
| `AbstractBot.session` | modified | keyword-only `authorized_identity`; type check on entry; identity branch in the PBAC block; fail-closed on evaluator error for that branch only |
| `parrot.auth.permission` | extended | `permission_userinfo` extracted from `to_eval_context` (output byte-identical); new `identity_eval_context` |
| `AgentTalk` | extended | new overridable `_session_identity()`; its value passed at the one request-scoped `agent.session(...)` call |

### Data Models

None new. Part B reuses `parrot.auth.permission.PermissionContext` / `UserSession`, with **one
contract change** to `UserSession` (M5): `__post_init__` raises `TypeError` when `roles` is a
`str` or `bytes`, instead of converting it with `frozenset(...)` (which explodes `"reader"` into
`{'r','e','a','d'}` — reproduced: a policy for role `r` then allows). Every other input keeps
today's behaviour (a `frozenset` is stored as is; another iterable is converted). Why here and not
in the helper: after `__post_init__` the helper sees only a `frozenset` of one-character strings
and cannot tell that it came from a string; the element check (`str` only) stays in the helper,
scoped to the explicit branch, so no existing `UserSession` producer can start failing on it.
Existing producers are unaffected — every non-test `UserSession(...)` in the repo passes a
`frozenset` (`grep -rn "UserSession(" packages --include=*.py | grep -v /tests/`: 9 real
constructions — `msagentsdk/resume.py:299`, `msagentsdk/agent.py:370`, `telegram/wrapper.py:788`,
`:1482` (`frozenset()`), `semantic/bootstrap.py:101` (`frozenset(subject.roles)`),
`handlers/semantic.py:151` (`frozenset(roles)`), `connection_authorization.py:155`
(`frozenset(user.get("roles") or ())`), `auth/permission.py:203` (`roles or frozenset()`, typed
`Optional[frozenset[str]]`), `knowledge/ontology/tool_dispatcher.py:209` (`frozenset(roles_raw)`
or `frozenset()`); the rest are docstrings/examples with `frozenset({...})` and other classes
named `*UserSession`); the test helpers that pass `roles=roles` type it `frozenset[str]`
(`ai-parrot-semantic/tests/test_context.py:20`, `test_e2e_dataset_source.py:40`,
`test_pipeline.py:40`, `ai-parrot/tests/auth/test_pbac_resolver.py:52`). `/sdd-task` re-runs the
grep on its base.

### New Public Interfaces

```python
# parrot.bots.base.BaseBot (and the AbstractBot declarations)
async def ask(self, question: str, ..., tenant: Optional[str] = None, *,
              persist_turn: bool = True, **kwargs) -> AIMessage: ...
async def ask_stream(self, question: str, ..., tenant: Optional[str] = None, *,
                     persist_turn: bool = True, **kwargs) -> AsyncIterator[Union[str, AIMessage]]: ...
```

Keyword-only (after a bare `*`), so no existing positional call changes meaning, and never left
in `**kwargs` (which `ask_stream` forwards to `create_system_prompt`, `base.py:2746`; `ask` at
`:1924`).

```python
# parrot.bots.abstract.AbstractBot (Part B)
@asynccontextmanager
async def session(self, ctx: Optional[RequestContext] = None, *, request=None, app=None, llm=None,
                  user_id=None, session_id=None,
                  authorized_identity: Optional[PermissionContext] = None,
                  **ctx_kwargs) -> AsyncIterator["AbstractBot"]: ...

# parrot.auth.permission (Part B)
def permission_userinfo(context: PermissionContext) -> dict[str, Any]: ...      # extracted, unchanged dict
def identity_eval_context(context: PermissionContext, request: Optional[web.Request]
                          ) -> tuple[EvalContext, int, int]: ...       # (ctx, org_id, client_id)

# parrot.handlers.agent.AgentTalk (Part B)
async def _session_identity(self) -> Optional[PermissionContext]: ...           # default None
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Bot gate | R6 | the single persistence call of `ask` — verified `base.py:2269`; the single stream save closure — verified `_save_stream_turn` `base.py:2834`, guard `:2837`; agent-memory completions `base.py:2282`, `:2972`; HITL re-entries `base.py:1631`, `:2524` | G1–G4, AC1–AC9, AC12 | 2 keyword-only parameters + docstrings, one `if persist_turn:` block (re-indents 2 calls), one guard term, one condition term, 2 forwarded keywords | ~15 |
| M2: Abstract declarations | R6 | `AbstractBot.ask` `abstract.py:6065`, `ask_stream` `abstract.py:6120` | AC1 | 2 keyword-only parameters + docstring lines | ~8 |
| M3: Handler body strip | R6 | the existing tenant drop — verified `handlers/agent.py:2493`, `handlers/chat.py:456` | G5, AC10–AC11 | 2 `pop` + warning blocks | ~8 |
| M4: Documentation (Part A) | R6 | `wiki/memory/durable-conversation-memory.md` exists | §10 | one section | ~0 |
| M5: Session identity | R6 | `PermissionContext`/`UserSession` — verified `auth/permission.py:20`, `:80`; `to_eval_context` — verified `:212` (userinfo dict `:233`–`:240`); `AbstractBot.session` PBAC block — verified `abstract.py:5718`–`:5776` | G6–G8, AC15–AC19 | one keyword-only parameter + docstring, one `isinstance` check, one branch in the PBAC block, one fail-closed branch in its `except Exception`, one scoped `invalidate_cache` call, tenant arguments on the explicit-branch `check_access`; `permission_userinfo` extracted (`to_eval_context` keeps its `session` local) + `identity_eval_context` (~37 lines with validation, roles included); `UserSession.__post_init__` refuses `str`/`bytes` roles (2 lines) | ~59 |
| M6: AgentTalk seam | R6 | the one request-scoped call — verified `handlers/agent.py:2682`; override precedent `_get_user_session` `:1261`, `_lease_scoped_agent` `:2456` | G9, AC20–AC21 | one 3-line overridable coroutine + one keyword at the call | ~8 |
| M7: Documentation (Part B) | R6 | `wiki/security/pbac-guardrails.md` exists (172 lines) | §10 | one section | ~0 |
| M8: Dispatcher guard | R6 | the existing forbidden sets — verified `handlers/agent.py:1060`–`:1078`, `handlers/chat.py:194`–`:198`; the `persist_turn` strip pattern (M3) | G8, AC22 | `"session"` added to 2 sets; 2 key-presence strips + warnings | ~12 |

Totals: 8 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 8 · new 0 · deferred 0 · est. new LOC ~110 (Part A ~31, Part B ~79)

- This table is binding downstream. A task that needs a public symbol, a file or a dependency
  that is not here goes back to the spec.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | signature, gate sites and conditions fixed in §2 inventory and §6 Edit Sites | — |
| M2 | yes | same signature and docstring text as M1 | — |
| M3 | yes | pop + warning text fixed in M3 skeleton | — |
| M4 | yes | section content fixed in §10 | — |
| M5 | yes | signature, type check, branch, fail-closed rule and helper bodies fixed in the M5 skeleton | — |
| M6 | yes | method name, default and call keyword fixed in the M6 skeleton | — |
| M7 | yes | section content fixed in §10 | — |
| M8 | yes | set entries, strip blocks and warning text fixed in the M8 skeleton | — |

### Module 1: Bot gate
- **Path**: `packages/ai-parrot/src/parrot/bots/base.py`
- **Responsibility**: accept `persist_turn`; skip every write of §2 A1/A4 and S1–S7 when it is `False`.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/bots/base.py:1542 (ask) and :2468 (ask_stream)
  async def ask(self, question: str, ..., tenant: Optional[str] = None, *, persist_turn: bool = True,
                **kwargs) -> AIMessage:
      """...
      persist_turn: When False the turn is neither saved to conversation memory nor published to the
          turn bus, and its agent-memory response event is not recorded — whatever
          ``use_conversation_history`` says. Everything else (LLM input, guardrails, tools, lifecycle
          events, usage) is unchanged. For internal passes such as a repair prompt; never set it from
          a client request.
      """
  # ask, after `_stored_text = await self._stored_turn_text(response, _plain_answer)` (base.py:2268):
  #     if persist_turn:
  #         await self._persist_finalized_turn(...)      # unchanged arguments
  #         await self._complete_agent_memory(...)       # unchanged arguments
  # ask_stream, _save_stream_turn first condition (base.py:2837):
  #     if _stream_saved or not persist_turn or not (...unchanged...):
  #         return
  # ask_stream agent-memory condition (base.py:2972):
  #     if persist_turn and full_response and stream_error is None and not _stream_blocked and not _budget_exhausted_stream:
  # HITL re-entries (base.py:1631, :2524): add `persist_turn=persist_turn,` after `tenant=tenant,`
  ```
  `_stored_text` stays computed outside the gate (FEAT-971 reads it for `AfterInvokeEvent`).

### Module 2: Abstract declarations
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`
- **Responsibility**: declare the same keyword-only parameter on the abstract `ask` / `ask_stream`.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/bots/abstract.py:6083 and :6137
  trace_context: Optional[TraceContext] = None,
  *,
  persist_turn: bool = True,
  **kwargs,
  # ask docstring: `persist_turn:` line before `**kwargs: Additional arguments for LLM` (:6112)
  # ask_stream docstring: one sentence after `model information, etc.).` (:6145)
  ```
  (Lines before M5; M5 inserts ~20 lines into `session()` above them, so after M5 they move —
  edit by anchor.)

### Module 3: Handler body strip
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`, `packages/ai-parrot-server/src/parrot/handlers/chat.py`
- **Responsibility**: a client cannot set `persist_turn`.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # agent.py, after the tenant drop (:2493-:2494)
  if "persist_turn" in data:
      data.pop("persist_turn")
      self.logger.warning("Ignoring client-supplied 'persist_turn' for agent %s (FEAT-975)", agent_name)
  # chat.py, after the tenant drop (:456-:459)
  if 'persist_turn' in data:
      data.pop('persist_turn')
      self.logger.warning(
          "Ignoring client-supplied 'persist_turn' for chatbot %s (FEAT-975)", getattr(chatbot, 'name', chatbot)
      )
  ```
  The test is **key presence**, not value: a body carrying `"persist_turn": null` (or `false`,
  `true`, `0`) is dropped **and** logged. This deliberately differs from the neighbouring
  `tenant` drop, which tests `pop(...) is not None` and so stays silent for `null`.

### Module 4: Documentation
- **Path**: `wiki/memory/durable-conversation-memory.md`
- **Responsibility**: document the flag (§10).

### Module 5: Session identity
- **Path**: `packages/ai-parrot/src/parrot/bots/abstract.py`, `packages/ai-parrot/src/parrot/auth/permission.py`
- **Responsibility**: `session()` evaluates a host-authorized identity when one is given.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # parrot/auth/permission.py
  def permission_userinfo(context: "PermissionContext") -> dict[str, Any]:
      """The userinfo mapping the PDP evaluates for ``context`` (the dict literal of to_eval_context)."""
      # body = the existing dict literal of to_eval_context (:233-:240), unchanged
  def to_eval_context(context):
      # KEEP `session = context.session` (:230): `ctx.store["user"] = session.user_id` (:251) still
      # reads it. Only the dict literal is replaced:  userinfo = permission_userinfo(context)
      # Everything else (the __new__ store hack: request=None, user, userinfo, session=None,
      # _columns) is unchanged.
  def identity_eval_context(
      context: "PermissionContext", request: "Optional[web.Request]"
  ) -> "tuple[EvalContext, int, int]":
      """EvalContext and tenant pair for a host-authorized identity (FEAT-975).

      Raises TypeError when metadata["groups"] / ["programs"] (if present) is not a
      list/tuple/set/frozenset (container check; a str is refused), or when they or
      context.session.roles hold a non-str element (element check), or when exactly one of
      metadata["org_id"] / ["client_id"] is given, or either is not an int (bool rejected).
      """
      # 1. container check, 2. element check (groups, programs AND session.roles),
      # 3. tenant pair check  (each raises TypeError) — all on the raw values, before
      #    permission_userinfo/to_eval_context normalise them into lists
      # 4. org, client = metadata.get("org_id"), metadata.get("client_id")   # both or neither
      # request is None → ctx = to_eval_context(context)
      #                   return ctx, 1 if org is None else org, 1 if client is None else client
      #                   # never `org or 1`: 0 is a valid tenant id
      # else            → ui = permission_userinfo(context)
      #                   ctx = EvalContext(request=request, user=ui, userinfo=ui, session=None,
      #                                     org_id=org, client_id=client)
      #                   return ctx, ctx.org_id, ctx.client_id   # navigator-auth's _resolve_tenant
      #                   # (keeps 0; no truthiness fallback added on top)

  # parrot/auth/permission.py — UserSession.__post_init__ (the only UserSession change):
  def __post_init__(self) -> None:
      if isinstance(self.roles, (str, bytes)):
          raise TypeError("UserSession.roles must be a collection of role names, not a string (FEAT-975)")
      if not isinstance(self.roles, frozenset):
          object.__setattr__(self, 'roles', frozenset(self.roles))   # unchanged
      # (EvalContext imported lazily from navigator_auth.abac.context, as to_eval_context does;
      #  web / EvalContext annotations under TYPE_CHECKING — permission.py imports no aiohttp today)

  # parrot/bots/abstract.py — module level, next to the other ..auth imports
  from ..auth.permission import PermissionContext, identity_eval_context   # permission.py imports nothing from parrot
  # AbstractBot.session
      session_id: Optional[str] = None,
      authorized_identity: Optional[PermissionContext] = None,
      **ctx_kwargs,
  # docstring Args, after `session_id:`:
  #   authorized_identity: Identity the host has already authorized (FEAT-975). When given, the PDP
  #       check evaluates it (groups, roles, and its tenant pair) instead of the HTTP session's
  #       userinfo, bypassing any cached decision for that user; an evaluator error or a malformed
  #       identity denies (fail closed), and the HTTP session is not read. No MFA/assurance
  #       condition is enforced by this check. Programmatic only: never build it from request
  #       body, query or headers. None keeps the session-based check.
  # first statement of the body, before `if ctx is None:`:
      if authorized_identity is not None and not isinstance(authorized_identity, PermissionContext):
          raise TypeError("authorized_identity must be a PermissionContext (FEAT-975)")
  # inside `if evaluator is not None: try:` — the explicit branch first, the existing block as `else`:
          if authorized_identity is not None:
              eval_ctx, org_id, client_id = identity_eval_context(authorized_identity, request)
              userinfo = eval_ctx.userinfo
              evaluator.invalidate_cache(userinfo["username"])   # roles are not in the cache key
              result = evaluator.check_access(eval_ctx, _ResourceType.AGENT, self.name, "agent:chat",
                                              org_id=org_id, client_id=client_id)
          else:
              # Build EvalContext from session — the existing lines :5725-:5746 AND the existing
              # `result = evaluator.check_access(eval_ctx, _ResourceType.AGENT, self.name, "agent:chat")`
              # (:5748-:5753), unchanged (no tenant arguments, no invalidation)
              ...
          if not result.allowed: ...                     # unchanged from here
  # in `except Exception as exc:` (the fail-open handler, :5769), before the warning:
          if authorized_identity is not None:
              self.logger.warning("PBAC: evaluator error for agent=%s with an authorized identity, denying: %s",
                                  self.name, exc)
              raise web.HTTPUnauthorized(reason=f"Access denied to agent '{self.name}'") from exc
  ```
  `invalidate_cache` and `check_access` are both synchronous and adjacent (no `await` between),
  so no other task can repopulate the user's entry in between. `ctx` precedence is unchanged:
  `authorized_identity` is evaluated even when a pre-built `ctx` is passed (the PBAC block never
  read `ctx`). Complexity: `session()` gains two branches; the identity logic lives in
  `identity_eval_context` so the method grows by ~15 lines.

### Module 6: AgentTalk seam
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: let an AgentTalk subclass hand `session()` its authorized identity.
- **Depends on**: M5
- **Interface Skeleton**:
  ```python
  # new method, inserted before `    async def _build_eval_context(self) -> Any:` (:690)
  async def _session_identity(self) -> Optional["PermissionContext"]:
      """Identity ``agent.session()`` evaluates instead of the HTTP session (FEAT-975).

      Default ``None`` (the HTTP session decides, as before). A host subclass that has already
      authorized the caller (e.g. ReportBuilder's DesignTalk) overrides it. Never derive it from
      the request body, query string or headers.
      """
      return None
  # the call at :2682 becomes
  async with agent.session(
      request=self.request, app=app, user_id=user_id, session_id=user_session,
      authorized_identity=await self._session_identity(),
  ) as bot:
  ```
  `PermissionContext` imported from `parrot.auth.permission` (under `TYPE_CHECKING` is enough
  for the annotation).

### Module 7: Documentation (Part B)
- **Path**: `wiki/security/pbac-guardrails.md`
- **Responsibility**: document the agent-session check and the host identity (§10).

### Module 8: Dispatcher guard
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`, `packages/ai-parrot-server/src/parrot/handlers/chat.py`
- **Responsibility**: client-driven dynamic dispatch can neither call `session` nor pass
  `authorized_identity` to any bot method.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # agent.py _check_methods forbidden set (:1060-:1078): add  "session",  after  "default_tools",
  # chat.py  _check_methods forbidden set (:194-:198): add  'session'  after  'default_tools'
  # agent.py _execute_agent_method, right after `final_kwargs = method_params | remaining_kwargs` (:1168)
  # (final_kwargs already merges body keys AND attachments, :1155-:1157):
  if "authorized_identity" in final_kwargs:
      final_kwargs.pop("authorized_identity")
      self.logger.warning("Ignoring client-supplied 'authorized_identity' for method %s (FEAT-975)", method_name)
  # chat.py, right after `method_params = {**method_params, **data}` (:505), before the call
  # (method_params already holds attachments, :489-:495, and the body):
  if 'authorized_identity' in method_params:
      method_params.pop('authorized_identity')
      self.logger.warning(
          "Ignoring client-supplied 'authorized_identity' for method %s (FEAT-975)", method_name
      )
  ```
  If a bot method declares a **required** `authorized_identity` parameter, the client value
  still satisfies the required-parameter check (it runs before the strip) and the call then
  fails with a missing argument (`TypeError`, the dispatcher's existing error path) — the value
  never reaches the method.
  A forbidden `method_name=session` surfaces as today's "not available" path **when the request
  gets that far**: AgentTalk catches the `AttributeError` and answers 400 (`agent.py:1128`–`:1134`);
  ChatHandler's generic `except Exception` answers its error response. Both handlers first enter
  their legitimate outer `session()` (`agent.py:2682`, `chat.py:463`); if its PDP check denies,
  the response is that 401 and the dispatcher never runs — no specific status is promised, only
  that no **dynamic** call to `session` happens. The strip is limited to the dispatchers (the
  `ask` path is Q9's, unchanged).

---

## 4. Test Specification

### Unit Tests

All bot rows live in **one new file**, `packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py`,
built on the real `BaseBot`, a real `InMemoryConversation` and the `RecordingPublisher` /
`Client` / `_bot` helpers of `test_turn_publish_after_save.py` (import them as
`test_finalize_persist_turn.py:25` does). Every behaviour-preservation row compares a
`persist_turn=False` run against an **equivalent `persist_turn=True` run** (same bot setup, same
client, fresh memory/publisher) rather than against absolute values, so "unchanged" means
"equal to today", including fields that are `None` today.

**"Nothing persisted"** means **no increment attributable to the checked invocation**, measured
with a snapshot taken **after all setup** (including any seeded `persist_turn=True` round) and
compared after the checked invocation finishes:

- **turns / metadata** — `before = deepcopy(h.turns), deepcopy(h.metadata)` for
  `h = await bot.conversation_memory.get_history(uid, sid, chatbot_id=bot.memory_key_id)` (or
  `None` when no history exists yet); after the call the history is still `None` / has no turns,
  or its `turns` and `metadata` compare equal to the independent copies (never compare the live
  objects with themselves);
- **publisher** — only when a publisher is attached: `len(publisher.events)` is unchanged
  (`RecordingPublisher.publish` accumulates, `test_turn_publish_after_save.py:67`–`:72`, so a
  seeded round's event stays); with `turn_publisher=None` this item does not apply;
- **events** — no `MessageAddedEvent` / `Stage2CompactionNeededEvent` recorded after the snapshot.

The same three checks, with the opposite expectation (exactly one increment), are the positive
control in the equivalent `persist_turn=True` runs.

| Test | Module | Description |
|---|---|---|
| `test_ask_persist_false_persists_nothing[history=True/False]` | M1 | `ask(…, persist_turn=False)` with a publisher attached: nothing persisted; the returned `AIMessage` equals the one a `persist_turn=True` call returns (same `output`, `usage`) — A1 |
| `test_ask_stream_persist_false_persists_nothing[history=True/False]` | M1 | same through `ask_stream`: the chunk sequence and final envelope match a `True` call; nothing persisted — S1 |
| `test_ask_stream_absorbed_error_partial_not_persisted` | M1 | `Client(mode="explode")`: the stream ends with the fallback (`finish_reason="error"`); nothing persisted — S2 (mirror of `test_stream_disconnect_stores_partial_turn`, `test_turn_publish_after_save.py:162`) |
| `test_ask_stream_caller_cancel_not_persisted[cancel/aclose]` | M1 | `Client(mode="hang")`: (a) consuming task cancelled after the first chunk → `CancelledError` propagates; (b) `aclose()` after the first chunk; nothing persisted in either — S3 (mirror of `test_stream_caller_cancel_saves_partial_turn`, `:171`) |
| `test_budget_partial_not_persisted[ask/ask_stream]` | M1 | a client whose `ask`/`ask_stream` raises `BudgetExhausted("x", report={"partial_text": "half"})` (after one chunk for the stream): the partial message is returned/yielded (`metadata["budget_exhausted"] is True`) and nothing persisted — A2, S4 |
| `test_compaction_not_committed[ask/ask_stream]` | M1 | bot with `context_budget=ContextBudget(window=50_000)` (as `test_ask_stream_compaction_commit.py:58`–`:66`) and one seeded persisted turn: a `persist_turn=False` round leaves `history.metadata` and `history.turns` unchanged and emits no `Stage2CompactionNeededEvent` — A3, S5 |
| `test_public_error_partial_not_persisted` | M1 | a client that yields one chunk then raises `PublicAgentError("x", code="bad_input")` (`parrot.exceptions`, `exceptions.py:68`; FEAT-973 merged): the error propagates exactly as in the `True` run, nothing persisted (the `True` run stores the partial once) — S6 |
| `test_output_stream_block_after_prefix_not_persisted` | M1 | a chunk-level OUTPUT_STREAM guardrail that passes the first chunk and **blocks** the second (so `_stream_blocked` is set at `base.py:2905`–`:2906` and the loop breaks at `:2910`–`:2911` after a prefix was yielded): the streamed chunks, the final envelope (`output`, `metadata`, guardrail flags) and the lifecycle terminal event equal the `True` run's; nothing persisted (the `True` run saves the prefix through the common save, `:2962`–`:2971`); `complete_memory` is called in neither run (`not _stream_blocked`, `:2972`) — S9 |
| `test_invoke_event_content_unchanged[ask/ask_stream × plain/transformed/blocked]` | M1 | record lifecycle events with `_record`/`_terminals` from `test_invoke_event_content.py` (`:137`, `:149`); run once with `persist_turn=True` and once with `False` on fresh bots with the same fixed `turn_id`, `user_id`, `session_id`: exactly **one** terminal event in each run, of the same type; `AfterInvokeEvent.question`, `.response`, `.turn_id` (and `method`, `agent_name`, `user_id`, `session_id`, token fields) are equal between runs — timing fields (`duration_ms`, timestamps, event ids) excluded. Bots come from the `make_bot` fixture (`tests/unit/bots/conftest.py:318`, `bot._llm.reply = …`) as that suite does. `transformed` = `_StubOutputGuardrail("transform")` (`test_invoke_event_content.py:195`) on `_guardrail_pipelines[GuardrailStage.OUTPUT]` for `ask` and a chunk transform for `ask_stream`; `blocked` = `_StubOutputGuardrail("block")` for `ask` and the S9 stream block — G2, Q4 |
| `test_agent_memory_not_completed[ask/ask_stream]` | M1 | bot instance with a recording async `complete_memory` attribute (the seam `_complete_agent_memory_unit` reads, `base.py:352`–`:378`): `persist_turn=False` → never called; default → called once with `kind == "response"` — A4, S7, G3 |
| `test_llm_input_identical[ask/ask_stream]` | M1 | a client subclass recording `ask`/`ask_stream` kwargs; with a seeded history and `use_conversation_history=True`, the `prompt`, `history` and `system_prompt` received for `persist_turn=False` equal those for `True`; `"persist_turn"` is in no client kwargs — G2, AC6 |
| `test_flag_never_reaches_create_system_prompt[ask/ask_stream]` | M1 | wrap the bot's `create_system_prompt` (instance attribute delegating to the real bound method and recording its kwargs): for `persist_turn=False` and `True`, `"persist_turn"` is not among the recorded kwargs, and the two recorded kwarg sets are equal — AC6 |
| `test_lifecycle_events_still_fire[ask/ask_stream]` | M1 | subscriber on `LifecycleEvent`, run once with `persist_turn=True` and once with `False` (fresh bot each): the sequence of event **types** for `Before/AfterInvokeEvent` is the same, and `AfterInvokeEvent.input_tokens`/`output_tokens` are **equal between the two runs** — today that is `3`/`5` for `ask` and `None`/`None` for `ask_stream` (its `AfterInvokeEvent` carries no token fields, `base.py:3077`–`:3087`; this feature does not add them). `MessageAddedEvent` appears in the `True` run only — G2, AC7 |
| `test_guardrails_still_run[ask/ask_stream]` | M1 | active guardrails on all three stages: INPUT (a transforming guardrail on `_guardrail_pipelines[GuardrailStage.INPUT]` whose rewrite is observable in the client's `prompt`), OUTPUT (`SecretsGuardrail`, as `test_finalize_persist_turn.py:28`–`:33`), OUTPUT_STREAM (a chunk-transforming guardrail, pattern `tests/unit/test_guardrails_pipeline.py`): with `persist_turn=False` the client prompt, the returned/streamed text and the guardrail metadata equal the `True` run; nothing persisted — G2 |
| `test_tool_still_runs` | M1 | a tool registered on the bot's `ToolManager` (`tools/manager.py:956` `register_tool(name=…, function=…)`) whose function appends to a list; a stub client whose `ask` calls it through `self._execute_tool(name, params)` (`clients/base.py:1719`) before answering: with `persist_turn=False` the list grows exactly as in the `True` run; nothing persisted — G2. (`/sdd-task` verifies the client shares the bot's ToolManager after `configure()`; if not, register on `bot._llm.tool_manager`.) |
| `test_failure_still_emits_invoke_failed[ask/ask_stream]` | M1 | a failure that propagates to the caller (`ask`: client `ask` raises `RuntimeError`; `ask_stream`: a step after the client loop raises, e.g. `_run_output_pipeline` patched to raise, since client-loop errors are absorbed): with `persist_turn=False` the same exception propagates and exactly one `InvokeFailedEvent` is emitted, as in the `True` run; nothing persisted — G2 |
| `test_nested_agent_call_keeps_its_persistence` | M1 | outer bot A and inner bot B, each with its own `InMemoryConversation` and `RecordingPublisher`; A's tool (as in `test_tool_still_runs`) awaits `B.ask("inner", user_id="u", session_id="s-b")` with no flag. `A.ask(..., persist_turn=False)`: A persists nothing; B has exactly one stored turn and one publisher event — the flag is per call, not per task (no ContextVar) |
| `test_no_publisher_still_suppresses_local_write[ask/ask_stream]` | M1 | `turn_publisher = None`, `use_conversation_history=True`: `persist_turn=False` leaves the history without the current turn (the `True` run stores one) — the gate does not depend on the publisher |
| `test_repair_pass_same_turn_id_leaves_turn_intact` | M1 | the FEAT-36 scenario: `ask_stream("question", turn_id="T")` (persisted) then `ask_stream("repair", use_conversation_history=False, turn_id="T", persist_turn=False)`: exactly one publisher event and one stored turn, both `turn_id == "T"` with `user_message == "question"` |
| `test_no_ids_still_publishes_nothing` | M1 | `ask_stream("repair", persist_turn=False)` with no `user_id`/`session_id` and a publisher attached: no event (today it publishes to an `"anonymous"` / random-session thread) |
| `test_hitl_reentry_forwards_flag[ask/ask_stream]` | M1 | a journal that records appends (pattern `RecordingJournal`, `tests/human/test_hitl_audit_ingress.py:24`–`:47`) bound with `bot.bind_hitl_journal`: `persist_turn=False` still persists nothing (the re-entry forwards the flag) |
| `test_default_is_true[ask/ask_stream]` | M1 | omitting the flag and passing `persist_turn=True` both produce exactly one publisher event and one stored turn with the same `user_message`/`assistant_response` — G4 |
| `test_flag_is_keyword_only` | M1, M2 | `inspect.signature(BaseBot.ask).parameters["persist_turn"].kind is KEYWORD_ONLY` and default `True`; same for `ask_stream` and the two `AbstractBot` declarations |

Server rows live in **one new file**, `packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py`,
reusing the existing harnesses by import:

| Test | Module | Description |
|---|---|---|
| `test_chat_handler_drops_client_persist_turn[sync/stream/custom × false/null]` | M3 | `_chat_handler` (`test_request_tenant_binding.py:87`, a `make_mocked_request` request) with body `{"query": "hello", "persist_turn": <False|None>}`: `"persist_turn"` is absent from `bot.ask_calls[-1]` / `bot.stream_calls[-1]` / `bot.custom_calls[-1]`; the warning is logged for **both** values (key presence) |
| `test_agenttalk_drops_client_persist_turn[false/null]` | M3 | `_post_talk` + `_pandas_agent` (`test_dataset_context_profiles.py:179`, `:209`), `talk._post_with_agent(agent, data={"query": "q", "persist_turn": <False|None>}, …)` as `test_post_explicit_context_wins` (`:402`) does: `"persist_turn"` not in `agent.ask.await_args.kwargs`; warning logged for both values |
| `test_agenttalk_stream_drops_client_persist_turn[false/null]` | M3 | streaming variant through the real post/request/stream chain: `_post_handler(monkeypatch, {"query": "q", "stream": True, "persist_turn": <False|None>}, accept="text/event-stream")` from `test_agenttalk_sse_stream.py:185` (the harness FEAT-973's `test_agenttalk_stream_failures.py` imports, `:17`–`:26`); `bot.calls[-1]` (the kwargs `_Bot.ask_stream` recorded, `:110`–`:112`) lacks `"persist_turn"`; warning logged for both values (assert on `handler.logger.warning` — a `MagicMock` in that harness, `:200`) |

#### Part B — session identity tests

Core rows live in **one new file**, `packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py`.
Harness (no PDP double): a real navigator-auth PDP + `PolicyEvaluator` installed on a real
`web.Application` by `setup_pbac(app, policy_dir=str(tmp_path))` (`parrot/auth/pbac.py:69`) from a
YAML in `tmp_path` that allows `agent:chat` on `agent:<bot.name>` to group `rb_editors` only;
`monkeypatch.setattr(pdp_module, "AuditLog", MagicMock)` exactly as
`tests/integration/test_stream_ws_subprotocol_abac.py:102` (server package) does to avoid audit
I/O; the bot is a real `BaseBot` from `_bot(...)` (`test_turn_publish_after_save.py:75`); the
request is `make_mocked_request("POST", "/api/v1/agents/chat/<name>", app=app)` with the HTTP
session installed **the way `navigator_session.get_session` reads it** —
`request[SESSION_OBJECT] = {AUTH_SESSION_OBJECT: {"username": …, "user_id": …, "groups": [...]}}`
(`navigator_session/__init__.py:78`); identities are built with the real
`PermissionContext(session=UserSession(user_id=…, tenant_id=…, roles=frozenset(),
metadata={"groups": [...]}))`. A smoke run of this exact harness on `1cb42cceda` (scratch
script, not committed) gave: session groups `rb_editors` → enters, `viewers` →
`HTTPUnauthorized` — so the baseline rows below are meaningful before any change.

| Test | Module | Description |
|---|---|---|
| `test_baseline_http_session_decides[allowed/denied]` | M5 | `authorized_identity` omitted: session groups `rb_editors` → the block runs; `viewers` → `web.HTTPUnauthorized`. Positive control that the HTTP session is really read (regression guard for G7's "None = today") |
| `test_identity_allows_when_session_would_deny` | M5 | session groups `viewers`, identity groups `rb_editors` → the block runs (the RB case) |
| `test_identity_denies_when_session_would_allow` | M5 | session groups `rb_editors`, identity groups `viewers` → `web.HTTPUnauthorized` (the reverse; the PDP stays authoritative) |
| `test_identity_without_request_is_evaluated[allowed/denied]` | M5 | `request=None`, `app=app`: identity `rb_editors` → runs; `viewers` → `HTTPUnauthorized` (today that combination never evaluates: `EvalContext(None)` raises and fails open) |
| `test_identity_session_not_read` | M5 | identity given; `navigator_session.get_session` patched (`monkeypatch.setattr(navigator_session, "get_session", …)` — `session()` imports it inside the function at call time, `abstract.py:5731`) to record calls and delegate: never called; with the identity omitted it is called once |
| `test_no_pdp_stays_fail_open_with_identity` | M5 | `app` without `"abac"` (plain `web.Application()`): identity `viewers` → the block runs (G7, unchanged) |
| `test_evaluator_error_fails_closed_only_with_identity` | M5 | `monkeypatch.setattr(app["abac"]._evaluator, "check_access", <raises RuntimeError>)`: identity given → `web.HTTPUnauthorized`; identity omitted → the block runs (today's fail-open, unchanged) |
| `test_identity_type_checked[dict/str/UserSession/SimpleNamespace]` | M5 | `authorized_identity=<non-PermissionContext>` → `TypeError` on entry, also with no PDP installed and before any `get_session` call — nothing JSON-decoded can be an identity (G8) |
| `test_identity_eval_context_rejects[container-str/container-dict/element-int/element-none/roles-element-int/tenant-half/tenant-str/tenant-bool]` | M5 | **direct** call of `identity_eval_context(pc, request)` (both `request` and `None`): `metadata={"groups": "rb_editors"}`, `{"groups": {"rb_editors": 1}}` (container), `{"groups": ["rb_editors", 1]}`, `{"groups": [None]}` (element), `{"org_id": 2}` alone, `{"org_id": "2", "client_id": "2"}`, `{"org_id": True, "client_id": 2}` (tenant) → `pytest.raises(TypeError)`; the same checks for `programs`; `roles-element-int`: `UserSession(..., roles=frozenset({1}))` (accepted by `UserSession`, which checks no elements) → the helper raises `TypeError`. This is the type-validation evidence — no 401 is used as such |
| `test_user_session_rejects_str_roles[str/bytes]` + `test_user_session_roles_unchanged[frozenset/list/set/empty]` | M5 | `UserSession(user_id="42", tenant_id="t", roles="reader")` (and `b"reader"`) → `pytest.raises(TypeError)` at construction — never `{'r','e','a','d'}`; a `frozenset` is stored as the same object, a `list`/`set` is converted to the equal `frozenset`, `frozenset()` stays empty (today's behaviour pinned) |
| `test_str_roles_never_reach_the_pdp` | M5 | through `session()` with an **adversarial real policy** allowing role `r`: building the identity with `roles="reader"` raises `TypeError` before `session()` is called (so the host cannot obtain such an identity), and an identity whose roles are `frozenset({1})` → `web.HTTPUnauthorized` (helper `TypeError`, fail closed) |
| `test_malformed_groups_fail_closed_adversarial` | M5 | through `session()`, with an **adversarial real policy** that allows group `r` (a character of `"rb_editors"`): identity `metadata={"groups": "rb_editors"}` → `web.HTTPUnauthorized`. Without the container check the string would become `{'r','b',…}` and the policy would **allow** — so this test can only pass because validation rejected the value and the fail-closed branch denied |
| `test_explicit_identity_role_revocation_not_cached` | M5 | same app, same PDP, policy allowing `agent:chat` to `roles: [agent_admin]` only: identity (`user_id="42"`, groups `["staff"]`, roles `{"agent_admin"}`) → enters; then the **same** user and groups with roles `frozenset()` → `web.HTTPUnauthorized` (without the scoped invalidation the second call returns the cached allow — reproduced on 0.29.3) |
| `test_explicit_identity_tenant_isolation[2-2/3-3/no-pair-default]` | M5 | YAML global allow `agent:chat` for `rb_editors`, plus `app["abac"]._evaluator.load_policies([ResourcePolicy(name="t22_deny", effect=PolicyEffect.DENY, resources=["agent:<name>"], actions=["agent:chat"], subjects={"groups": ["rb_editors"]}, org_id=2, client_id=2)])` (the YAML loader does not parse tenant fields; `load_policies` adds, `evaluator.py:276`): identity `rb_editors` with `metadata org_id=2, client_id=2` → `HTTPUnauthorized`; with `3/3` → enters; with no pair and no trusted headers → enters (resolved `(1, 1)`). Also `request=None` with `2/2` → `HTTPUnauthorized` |
| `test_explicit_identity_tenant_zero[identity-pair-request/identity-pair-no-request/request-resolved]` | M5 | same global allow plus a `(0, 0)` DENY added with `load_policies(... org_id=0, client_id=0)`: identity with `metadata org_id=0, client_id=0` and a real request → `HTTPUnauthorized`; the same with `request=None` → `HTTPUnauthorized` (a truthiness fallback would move it to `(1, 1)` and allow — reproduced by the reviewer); identity **without** a pair and a request carrying `X-Org-Id: 0` / `X-Client-Id: 0` with header trust on (monkeypatch of navigator-auth's cached tenant settings `_ABAC_TENANT_TRUST_HEADERS`/`_ABAC_TENANT_HEADER_ORG`/`_ABAC_TENANT_HEADER_CLIENT` in `navigator_auth.abac.context`, restored after the test) → `HTTPUnauthorized`; a direct call of `identity_eval_context` returns the pair `(0, 0)` in all three cases |
| `test_identity_not_in_request_context` | M5 | inside the block `current_context().kwargs` has no `"authorized_identity"` key and `current_context().user_id` equals the `user_id=` argument (the identity is not swallowed by `**ctx_kwargs`) |
| `test_identity_is_keyword_only` | M5 | `inspect.signature(AbstractBot.session).parameters["authorized_identity"]` is `KEYWORD_ONLY` with default `None` |
| `test_to_eval_context_output_unchanged` | M5 | for a `PermissionContext` with groups/roles/programs: `ctx = to_eval_context(pc)` has exactly the store keys `["request", "user", "userinfo", "session"]` in that order (`ctx.keys()` / `_columns`), `ctx.request is None`, `ctx.user == pc.session.user_id`, `ctx.session is None`, and `ctx.userinfo` equals the literal dict of today's `to_eval_context` (`username == user_id`, `user_id`, `tenant_id`, `groups`, `roles`, `programs`) and `== permission_userinfo(pc)`; the real evaluator gives the same decision for it as before the change (one allow, one deny case) — the extraction is a pure move and `session` stays bound (`:251`) |

Server rows live in **one new file**, `packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py`,
built on `_post_handler` (`test_agenttalk_sse_stream.py:185`, real post/request/stream chain),
with `bot.session` replaced by a recording `asynccontextmanager` that stores its kwargs:

| Test | Module | Description |
|---|---|---|
| `test_default_hook_passes_none[sync/stream]` | M6 | plain `AgentTalk`: the recorded `session` kwargs contain `authorized_identity` and it is `None` |
| `test_subclass_hook_identity_reaches_session[sync/stream]` | M6 | a subclass overriding `_session_identity` to return a `PermissionContext` `pc`: the recorded kwarg `is pc` |
| `test_body_identity_ignored[sync/stream]` | M6 | plain `AgentTalk`, body `{"query": "q", "authorized_identity": {"session": {"user_id": "1", "metadata": {"groups": ["rb_editors"]}}}}` (and the stream variant): recorded `authorized_identity is None` |
| `test_agenttalk_identity_reaches_real_pdp[hook/no-hook]` | M5, M6 | the join, end to end: the `_post_handler` shape but with `make_mocked_request(..., app=pdp_app)` (the core harness's `setup_pbac` app), HTTP session groups `viewers`, and the bot's **real** `AbstractBot.session` (`bot.session = AbstractBot.session.__get__(bot, type(bot))`, with `name`, `logger`, `_semaphore` set — the attributes `session()` reads); with a subclass whose `_session_identity` returns an `rb_editors` identity the request reaches `bot.ask`/`ask_stream`; with plain `AgentTalk` `_post_with_agent` raises `web.HTTPUnauthorized` (re-raised by `:2888`–`:2892`) and the bot is never asked |
| `test_dispatch_refuses_session[agenttalk/chat]` | M8 | AgentTalk: `talk._execute_agent_method(bot, "session", data={"authorized_identity": {...}}, attachments={}, use_background=False)` on a bot whose `session` records its calls → HTTP 400 "not available" and `session` is never called (no outer call on this direct path). Through `_post_handler` with `method_name="session"` from the **body** and from the **query** (`agent.py:2308`), and through ChatHandler `_chat_handler(method_name="session")` (`test_request_tenant_binding.py:87`): the recorder shows **exactly one** `session` call — the outer one, whose kwargs are the handler's named arguments only — and **no** call carrying a client key (`authorized_identity`, `x`). The status is not asserted on these paths (the outer PDP may answer first). Both `_check_methods(bot, "session")` raise `AttributeError` |
| `test_dispatch_strips_authorized_identity[agenttalk/chat]` | M8 | a recording custom method (`custom_calls`, `test_request_tenant_binding.py:53`, `:76`, for ChatHandler; an equivalent recording method on the AgentTalk bot): body `{"x": 1, "authorized_identity": {...}}` → the method's kwargs lack `authorized_identity`, other keys intact; warning logged on key presence (also for `null`) |
| `test_dispatch_strips_authorized_identity_attachment[agenttalk/chat]` | M8 | multipart: the recording method declares an `authorized_identity` parameter with a default and accepts `**kwargs`; `data={}` and `attachments={"authorized_identity": [<file part>]}` (the shape the dispatchers receive from navigator's multipart reader) → the method is called **without** `authorized_identity` (it sees its default), warning logged. Reproduces the reviewer's 200-with-the-key case on today's code |

#### Mutation table

Each mutation below is **applied alone** to one declaration or one method, and MUST be detected
(go RED) by **every test in its "Required RED" column**. The "Extra regressions" column lists
tests that are also expected to fail under that mutation but are **not** part of the obligation
(they may be skipped when proving the mutation). Tests not named in any "Required RED" cell (the
behaviour-preservation rows, `test_invoke_event_content_unchanged`, the baselines) are regression
guards: they must pass on the unmutated code and are not required to fail.

| # | Mutation (applied alone) | Required RED | Extra regressions |
|---|---|---|---|
| X1 | remove `not persist_turn or` from `_save_stream_turn`'s first condition | `test_ask_stream_persist_false_persists_nothing[*]`, `test_ask_stream_absorbed_error_partial_not_persisted`, `test_ask_stream_caller_cancel_not_persisted[*]`, `test_budget_partial_not_persisted[ask_stream]`, `test_compaction_not_committed[ask_stream]`, `test_public_error_partial_not_persisted`, `test_output_stream_block_after_prefix_not_persisted`, `test_repair_pass_same_turn_id_leaves_turn_intact`, `test_no_ids_still_publishes_nothing`, `test_no_publisher_still_suppresses_local_write[ask_stream]` | `test_hitl_reentry_forwards_flag[ask_stream]` |
| X2 | remove the `if persist_turn:` in `ask` (dedent both calls) | `test_ask_persist_false_persists_nothing[*]`, `test_budget_partial_not_persisted[ask]`, `test_compaction_not_committed[ask]`, `test_agent_memory_not_completed[ask]`, `test_no_publisher_still_suppresses_local_write[ask]` | `test_hitl_reentry_forwards_flag[ask]`, `test_nested_agent_call_keeps_its_persistence` |
| X3 | remove `persist_turn and` from the S7 condition | `test_agent_memory_not_completed[ask_stream]` | — |
| X4a | drop `persist_turn=persist_turn,` from the `ask` HITL re-entry | `test_hitl_reentry_forwards_flag[ask]` | — |
| X4b | drop it from the `ask_stream` HITL re-entry | `test_hitl_reentry_forwards_flag[ask_stream]` | — |
| X5a | remove the bare `*` before `persist_turn` in **`AbstractBot.ask`** (declaration only) | `test_flag_is_keyword_only` | — |
| X5b | same in **`AbstractBot.ask_stream`** | `test_flag_is_keyword_only` | — |
| X5c | default `persist_turn` to `False` in **`AbstractBot.ask`** / **`AbstractBot.ask_stream`** (declaration only — `BaseBot` keeps its own default, so behaviour does not change) | `test_flag_is_keyword_only` | — |
| X5d | remove the bare `*` in **`BaseBot.ask`** | `test_flag_is_keyword_only` | — |
| X5e | remove the bare `*` in **`BaseBot.ask_stream`** | `test_flag_is_keyword_only` | — |
| X5f | default `persist_turn` to `False` in **`BaseBot.ask`** | `test_default_is_true[ask]`, `test_flag_is_keyword_only` | `test_nested_agent_call_keeps_its_persistence` (the inner `B.ask` omits the flag) |
| X5g | default `persist_turn` to `False` in **`BaseBot.ask_stream`** | `test_default_is_true[ask_stream]`, `test_flag_is_keyword_only` | `test_repair_pass_same_turn_id_leaves_turn_intact` |
| X6a | in **`BaseBot.ask`**: remove the named parameter and read `kwargs.get("persist_turn", True)` without popping | `test_flag_never_reaches_create_system_prompt[ask]`, `test_flag_is_keyword_only` | `test_llm_input_identical[ask]` |
| X6b | the same in **`BaseBot.ask_stream`** | `test_flag_never_reaches_create_system_prompt[ask_stream]`, `test_flag_is_keyword_only` | `test_llm_input_identical[ask_stream]` |
| X7a | remove the ChatHandler strip | `test_chat_handler_drops_client_persist_turn[*]` | — |
| X7b | remove the AgentTalk strip | `test_agenttalk_drops_client_persist_turn[*]`, `test_agenttalk_stream_drops_client_persist_turn[*]` | — |
| X8a | revert the ChatHandler strip to `if data.pop(..., None) is not None:` | `test_chat_handler_drops_client_persist_turn[*-null]` | — |
| X8b | the same in AgentTalk | `test_agenttalk_drops_client_persist_turn[null]`, `test_agenttalk_stream_drops_client_persist_turn[null]` | — |
| Y1 | in `session()`, ignore `authorized_identity` (always take the HTTP-session branch) | `test_identity_allows_when_session_would_deny`, `test_identity_denies_when_session_would_allow`, `test_identity_session_not_read`, `test_agenttalk_identity_reaches_real_pdp[hook]` | `test_identity_without_request_is_evaluated[denied]`, `test_evaluator_error_fails_closed_only_with_identity` |
| Y2 | merge instead of replace: build the identity userinfo as `{**session_userinfo, **identity_userinfo}` with groups **unioned** | `test_identity_denies_when_session_would_allow`, `test_identity_session_not_read` | — |
| Y3 | remove the `isinstance` check | `test_identity_type_checked[*]` | — |
| Y4 | remove the fail-closed branch (identity errors fail open as today) | `test_evaluator_error_fails_closed_only_with_identity`, `test_malformed_groups_fail_closed_adversarial` | — |
| Y5 | make the fail-closed branch unconditional (also for `None`) | `test_evaluator_error_fails_closed_only_with_identity` | — |
| Y6 | in `identity_eval_context`, `request is None` → build `EvalContext(None, …)` instead of `to_eval_context` | `test_identity_without_request_is_evaluated[allowed]` | — |
| Y7a | drop the **container** check (list/tuple/set/frozenset) in `identity_eval_context`, keep the element check | `test_identity_eval_context_rejects[container-str]`, `[container-dict]`, `test_malformed_groups_fail_closed_adversarial` (a str iterates into str characters, so the element check alone passes it, and the adversarial `r` policy then allows) | — |
| Y7b | drop the **element** check, keep the container check | `test_identity_eval_context_rejects[element-int]`, `[element-none]` | — |
| Y7c | drop the tenant-pair check | `test_identity_eval_context_rejects[tenant-half]`, `[tenant-str]`, `[tenant-bool]` | — |
| Y11 | remove the `evaluator.invalidate_cache(...)` call of the explicit branch | `test_explicit_identity_role_revocation_not_cached` | — |
| Y12 | drop `org_id=`/`client_id=` from the explicit branch's `check_access` | `test_explicit_identity_tenant_isolation[2-2]` | — |
| Y13 | in `identity_eval_context`, ignore the identity's pair (always resolve from the request) | `test_explicit_identity_tenant_isolation[2-2]` (no trusted headers → `(1, 1)`) | — |
| Y14a / Y14b | remove `"session"` from AgentTalk's / ChatHandler's forbidden set | `test_dispatch_refuses_session[agenttalk]` / `[chat]` | — |
| Y15a / Y15b | remove the `authorized_identity` strip from AgentTalk's / ChatHandler's dispatcher | `test_dispatch_strips_authorized_identity[agenttalk]`, `test_dispatch_strips_authorized_identity_attachment[agenttalk]` / the same `[chat]` | — |
| Y15c / Y15d | move AgentTalk's / ChatHandler's strip back to the **body** only (pop from `data` before the parameter loop) | `test_dispatch_strips_authorized_identity_attachment[agenttalk]` / `[chat]` | — |
| Y16 | in `to_eval_context`, replace `session = context.session` by the helper call too (the reviewer's `NameError` shape) | `test_to_eval_context_output_unchanged` | `tests/auth/test_pbac_resolver.py` |
| Y17 | `request is None` → return `org or 1, client or 1` (truthiness fallback) | `test_explicit_identity_tenant_zero[identity-pair-no-request]` | — |
| Y18 | remove the `str`/`bytes` rejection from `UserSession.__post_init__` | `test_user_session_rejects_str_roles[*]`, `test_str_roles_never_reach_the_pdp` | — |
| Y19 | drop `session.roles` from the helper's element check (groups/programs only) | `test_identity_eval_context_rejects[roles-element-int]`, `test_str_roles_never_reach_the_pdp` | — |
| Y8 | AgentTalk: do not pass `authorized_identity=` at the call | `test_default_hook_passes_none[*]`, `test_subclass_hook_identity_reaches_session[*]`, `test_agenttalk_identity_reaches_real_pdp[hook]` | — |
| Y9 | AgentTalk: pass `data.get("authorized_identity")` instead of the hook | `test_body_identity_ignored[*]` (the recording harness records the body dict, not `None`) | `test_subclass_hook_identity_reaches_session[*]` |
| Y10 | let the identity fall into `**ctx_kwargs` (drop the named parameter, read `ctx_kwargs.get(...)`) | `test_identity_not_in_request_context`, `test_identity_is_keyword_only` | — |

Restore by re-applying the edit, never with `git checkout` of a file holding uncommitted work.

### Integration Tests

None.

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py
- packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py
- packages/ai-parrot/tests/unit/bots/test_turn_publish_after_save.py
- packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py
- packages/ai-parrot/tests/unit/bots/test_ask_stream_compaction_commit.py
- packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py
- packages/ai-parrot/tests/human/test_hitl_audit_ingress.py
- packages/ai-parrot/tests/auth/test_pbac_resolver.py
- packages/ai-parrot/tests/auth/test_dataset_guard.py
- packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py
- packages/ai-parrot-server/tests/handlers/test_request_tenant_binding.py
- packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_stream_failures.py
markers: none

> The pre-existing files in this list are regression suites: `test_invoke_event_content.py`
> (FEAT-971 event content, incl. `:167`, `:229`, `:246`) and `test_agenttalk_stream_failures.py`
> (FEAT-973 integrated stream behaviour) protect the merged features the gate sits next to;
> `test_pbac_resolver.py` / `test_dataset_guard.py` exercise `to_eval_context`, whose output M5 must
> keep byte-identical. The M8 dispatcher tests (`test_dispatch_refuses_session[agenttalk/chat]`,
> `test_dispatch_strips_authorized_identity[agenttalk/chat]`) live in
> `test_agenttalk_session_identity.py`; the ChatHandler cases build the handler through the existing
> `_chat_handler` helper pattern (`test_request_tenant_binding.py:87`), so no new test file is added. `test_request_tenant_binding.py`
> guards the request tenant resolution the explicit branch falls back to.

### Test Data / Fixtures

- Bot rows: `_bot(lambda mem: RecordingPublisher(mem, "uuid-1"), mode=…)` from
  `test_turn_publish_after_save.py:75`; `Client` modes `ok` / `explode` / `hang` (`:21`–`:52`).
  Budget, public-error, stream-blocking and kwargs-recording clients/guardrails are small
  subclasses defined in the new file. Seeded history: one `persist_turn=True` round before the
  snapshot ("Nothing persisted" above).
- No `MagicMock`/`SimpleNamespace` stands in for the bot, the memory or the publisher: the
  publisher is a real object implementing `publish(event)`, the memory is the real
  `InMemoryConversation`, and the only double is the LLM client at the network boundary.
- Part B: the PDP, the `PolicyEvaluator`, the policy YAML loader, `EvalContext`, the
  `PermissionContext` and the request (`make_mocked_request`, session in `request[SESSION_OBJECT]`)
  are all real; only the PDP's `AuditLog` is replaced (external audit I/O), as the existing
  server ABAC test does. The navigator-auth Rust engine (`navigator_auth.rs_pep`) is part of the
  installed package (verified: the smoke run used it).
- Server rows import the existing harnesses; they assert on the kwargs the handler hands the bot
  (and, in the join test, on the real PDP decision).

---

## 5. Acceptance Criteria

- [ ] **AC1** — `BaseBot.ask`, `BaseBot.ask_stream`, `AbstractBot.ask` and `AbstractBot.ask_stream`
      declare a keyword-only `persist_turn: bool = True`, documented in their docstrings.
- [ ] **AC2** — `ask(…, persist_turn=False)` does not append the current turn to conversation
      memory, does not publish it (`TurnCompletedEvent` / outbox) and does not apply its compaction
      commit, with `use_conversation_history` `True` or `False` and with or without a
      `turn_publisher`. Read-side writes of history hydration/rendering (§2 "Preserved read-side
      writes") are unchanged and not covered by this criterion.
- [ ] **AC3** — The same holds for `ask_stream` on normal completion, absorbed client error, caller
      cancel, `aclose()`, `BudgetExhausted`, and an OUTPUT_STREAM block after an emitted prefix
      (the caller still receives the same chunks, envelope and terminal lifecycle event); and for
      `ask`'s `BudgetExhausted` partial. "Nothing persisted" is measured as no increment after the
      post-setup snapshot (§4).
- [ ] **AC4** — No compaction state is committed and no `MessageAddedEvent` /
      `Stage2CompactionNeededEvent` is emitted for a `persist_turn=False` round.
- [ ] **AC5** — The agent-memory response event is not recorded for a `persist_turn=False` round.
- [ ] **AC6** — The LLM receives the same prompt, history and system prompt for `persist_turn=False`
      as for `True`; `persist_turn` never reaches the client or `create_system_prompt` (observed on
      both).
- [ ] **AC7** — Lifecycle events, guardrails, tools and failure reporting behave as in an equivalent
      `persist_turn=True` run: the same `BeforeInvokeEvent`/`AfterInvokeEvent` with the same token
      fields (today `3/5` for `ask`, `None/None` for `ask_stream` — no token change for streaming);
      INPUT/OUTPUT/OUTPUT_STREAM guardrails apply the same transforms; a tool runs with the same
      effect; a propagated failure raises the same exception and emits one `InvokeFailedEvent`; the
      caller receives the same chunks and final message. Exactly one terminal event per run, and
      `AfterInvokeEvent.question`/`.response`/`.turn_id` equal the `True` run's (fixed identity,
      timing fields excluded), also with an OUTPUT transform/block and the stream block.
- [ ] **AC8** — A `persist_turn=False` pass that reuses a persisted turn's `turn_id` leaves that turn
      and the publisher's event list unchanged; with no ids it publishes nothing; a nested agent
      call made by a tool during the pass keeps its own persistence.
- [ ] **AC9** — With a HITL journal bound, `persist_turn=False` is honoured (re-entry forwards it).
- [ ] **AC10** — AgentTalk (sync and stream) and ChatHandler (sync, stream and custom-method paths)
      never pass a client-supplied `persist_turn` to the bot, and log a warning whenever the key is
      present in the body — including `"persist_turn": null`.
- [ ] **AC11** — Omitting the flag behaves exactly as today: the Validation Contract's pre-existing
      files pass unchanged.
- [ ] **AC12** — An `ask_stream` public-error partial (FEAT-973, merged) with `persist_turn=False`
      persists nothing and the `PublicAgentError` still propagates.
- [ ] **AC13** — Each mutation of the §4 Mutation table (all rows: X1–X8b and Y1–Y19, including every lettered sub-row such as Y7a–c, Y14a–b, Y15a–d), applied **alone** to the
      single declaration or method it names, turns RED every test in its "Required RED" cell, and
      all tests pass once it is reverted (tests in "Extra regressions" are not part of this
      obligation); `ruff check` is clean on the touched files; both wiki pages document their part
      (`parrot sdd techwiki check`).
- [ ] **AC14** — No public symbol, file or dependency beyond §3 and §6 Edit Sites.
- [ ] **AC15** — `AbstractBot.session` declares a keyword-only `authorized_identity:
      Optional[PermissionContext] = None`, documented in its docstring; it never reaches
      `RequestContext.kwargs`.
- [ ] **AC16** — With a real PDP and a group-keyed `agent:chat` policy: an identity with an
      authorized group enters the block while the HTTP session's groups would deny; an identity
      with an unauthorized group is denied with `web.HTTPUnauthorized` while the HTTP session would
      allow; the HTTP session is not read when an identity is given; with `request=None` the
      identity is still evaluated. On the **same** PDP, a role-keyed grant followed by the same
      identity without the role is denied (no stale cached ALLOW). With a global allow and a deny
      for tenant (2, 2), an identity carrying `org_id=2, client_id=2` is denied while one carrying
      (3, 3) is allowed; an identity without a pair keeps the request's resolution.
- [ ] **AC17** — `authorized_identity=None` behaves exactly as today (same allow/deny from the HTTP
      session, same fail-open on evaluator errors and on a missing PDP, same `check_access`
      arguments — no tenant pair, no cache invalidation); `to_eval_context`'s full output
      (`user`, `session`, `request` and every `ctx` key, not only `userinfo`) is unchanged.
- [ ] **AC18** — With an identity: no PDP → the block runs (fail-open, unchanged); an evaluator
      error → `web.HTTPUnauthorized` (fail closed). `UserSession(roles="reader")` (or `bytes`)
      raises `TypeError` at construction — a string is never exploded into characters — while
      every other `roles` input behaves as today. A malformed identity (non-list container or
      non-`str` element in groups/programs, a non-`str` element in `session.roles` such as
      `frozenset({1})`, or a half/non-`int` tenant pair) makes
      `identity_eval_context` raise `TypeError` — proven by calling the helper directly — and
      `session()` turns it into `web.HTTPUnauthorized`; a 401 alone is never accepted as evidence
      of type validation. A `(0, 0)` tenant — from the identity (with or without a request) or
      resolved from the request — is evaluated as `(0, 0)`, never replaced by `(1, 1)`. No
      MFA/assurance enforcement is claimed (§7 known risk).
- [ ] **AC19** — A non-`PermissionContext` `authorized_identity` raises `TypeError` before any PDP
      lookup or session read.
- [ ] **AC20** — `AgentTalk._session_identity()` exists, returns `None` by default, and its value is
      the `authorized_identity` of the request-scoped `agent.session(...)` call on both the sync
      and the stream path; a subclass override reaches the real PDP end to end.
- [ ] **AC21** — No handler passes request body, query or header data into `session()` keyword
      arguments through a **named** call: the only request-scoped call (`agent.py:2682`) takes
      named arguments only, and a client-supplied `authorized_identity` on the ask/stream body
      never reaches `session()` (§2 Part B security table, re-verified by `/sdd-task` with the
      same grep).
- [ ] **AC22** — **Dynamic dispatch** cannot reach `session()`: with `method_name=session` (AgentTalk,
      body or query) or `method=session` (ChatHandler) there is **no dynamic call to
      `session` with client keyword arguments** — the only `session()` call is each handler's
      legitimate outer one, with its named arguments (whatever status results: 400 from the
      dispatcher, or the outer check's 401 when the PDP denies first). Both dispatchers drop a
      client-supplied `authorized_identity` from the final keyword arguments — whether it came as
      a body key or as a multipart attachment field — and log a warning, so no dispatched method
      receives it.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Verified against `origin/dev` `1cb42cceda` (2026-12-04, after `git pull --ff-only origin dev`;
> contains the FEAT-971 merge `47d38514e8` and the FEAT-973 merge `63c2fee0af`). Rev 0.1–0.2 were
> verified against `6ccb279e5e`; those line numbers are history only. Installed dependency
> verified for Part B: navigator-auth 0.29.3 (`/home/juanfran1512/.parrot/venv`). Line numbers
> WILL shift; anchors are verbatim strings. `/sdd-task` MUST re-run every `grep -cF` against the
> base it branches from.

### Verified Imports

```python
from parrot.bots.base import BaseBot                              # verified: tests/unit/bots/test_turn_publish_after_save.py:13
from parrot.memory import InMemoryConversation                    # verified: test_turn_publish_after_save.py:15
from parrot.models import AIMessage                               # verified: test_turn_publish_after_save.py:17
from parrot.models.responses import CompletionUsage               # verified: test_turn_publish_after_save.py:18
from parrot.memory.compaction.models import ContextBudget         # verified: tests/unit/bots/test_ask_stream_compaction_commit.py:10
from parrot.core.exceptions import BudgetExhausted                # verified: src/parrot/bots/base.py:24 (relative form)
from parrot.core.events.lifecycle.events import (                 # verified: src/parrot/core/events/lifecycle/events/__init__.py:59-79 (__all__)
    BeforeInvokeEvent, AfterInvokeEvent, MessageAddedEvent, Stage2CompactionNeededEvent,
)
from parrot.core.events.lifecycle.events.memory import TurnCompletedEvent   # verified: src/parrot/bots/abstract.py:66
from navigator_eventbus.lifecycle.base import LifecycleEvent      # verified: src/parrot/core/events/lifecycle/events/invoke.py:10
from parrot.human.journal import HitlEventJournal                 # verified: tests/human/test_hitl_audit_ingress.py:19
from parrot.human.events import HitlLifecycleEvent                # verified: tests/human/test_hitl_audit_ingress.py:17
from .test_turn_publish_after_save import Client, RecordingPublisher, _bot   # precedent: tests/unit/bots/test_finalize_persist_turn.py:25
# server tests (tests/handlers is a package: __init__.py present)
from .test_request_tenant_binding import _chat_handler, _unwrap   # defined: test_request_tenant_binding.py:80, :87
from .test_dataset_context_profiles import _pandas_agent, _post_talk   # defined: test_dataset_context_profiles.py:179, :209
from parrot.handlers.chat import ChatHandler                       # verified: test_request_tenant_binding.py:14
from parrot.exceptions import PublicAgentError                    # verified: src/parrot/exceptions.py:68; tests/handlers/test_agenttalk_stream_failures.py:12
from .test_invoke_event_content import _record, _terminals, _StubOutputGuardrail   # defined: test_invoke_event_content.py:137, :149, :195
from .test_agenttalk_sse_stream import _Bot, _post_handler, agent_module            # precedent: test_agenttalk_stream_failures.py:17-26
# Part B
from parrot.auth.permission import PermissionContext, UserSession, to_eval_context  # verified: tests/conftest.py:959, :983; src/parrot/auth/resolver.py:19 (relative)
from parrot.auth.pbac import setup_pbac                           # verified: server tests/integration/test_stream_ws_subprotocol_abac.py:23
from navigator_auth.abac import pdp as pdp_module                 # verified: same file :20
from navigator_auth.conf import AUTH_SESSION_OBJECT               # verified: same file :22; src/parrot/bots/abstract.py:25
from navigator_session.conf import SESSION_OBJECT                 # verified: same file :21; server tests/handlers/test_agenttalk_sse_stream.py:20
from aiohttp.test_utils import make_mocked_request                # verified: test_agenttalk_sse_stream.py:19
from parrot.bots.abstract import AbstractBot                      # the class owning session()
from parrot.utils.helpers import current_context                  # defined: src/parrot/utils/helpers.py:62
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/bots/base.py
class BaseBot(AbstractBot):
    async def ask(self, question: str, session_id=None, user_id=None, search_type="similarity",
                  search_kwargs=None, metric_type=None, use_vector_context=True,
                  use_conversation_history=True, return_sources=True, memory=None, ensemble_config=None,
                  ctx=None, permission_context=None, a2ui_surface_state=None, structured_output=None,
                  system_prompt=None, output_mode=OutputMode.DEFAULT, format_kwargs=None, use_tools=True,
                  trace_context=None, tenant: Optional[str] = None, **kwargs) -> AIMessage   # line 1542; tenant 1564
    async def ask_stream(self, question: str, ..., use_tools: bool = True, trace_context=None,
                         tenant: Optional[str] = None, **kwargs) -> AsyncIterator[Union[str, AIMessage]]  # line 2468; tenant 2488
    async def _complete_agent_memory(self, *, scope, question: str, response_text: Optional[str]) -> None  # line 320
    async def _on_post_ask(self, question, response, user_id=None, session_id=None, **kwargs) -> None       # line 1370 (no-op)
    # inside ask_stream:
    async def _save_stream_turn(error_text: Optional[str], commit: Any = None) -> None   # closure, line 2834

# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot(...):
    def _publishes_turns(self, user_id, session_id) -> bool                         # line 3109
    async def _save_or_snapshot_turn(self, user_id, session_id, turn, *, use_history: bool,
                                     compaction=None, presentation=None, publish: bool = True)  # line 3141
    async def _persist_finalized_turn(self, response, *, question, user_id, session_id, turn_id,
                                      use_history: bool, context_used=None, compaction=None,
                                      output_mode=None, started=None, assistant_text=None)   # line 3172
    async def _persist_turn_unit(self, user_id, session_id, turn, *, use_history: bool,
                                 compaction=None, presentation=None)                # line 3226
    async def save_conversation_turn(self, user_id, session_id, turn, *, compaction=None,
                                     presentation=None, publish: bool = True)       # line 3262
    async def _publish_turn_completed(self, user_id, session_id, snapshot, presentation) -> None  # line 3614
    def build_compaction_commit(self, result, prompt_estimate) -> Optional[CompactionCommit]   # line 2633 (pure)
    @asynccontextmanager                                                            # line 5664
    async def session(self, ctx: Optional[RequestContext] = None, *, request: "web.Request" = None,
                      app: Optional[Any] = None, llm: Optional[Any] = None,
                      user_id: Union[str, int, None] = None, session_id: Optional[str] = None,
                      **ctx_kwargs) -> AsyncIterator["AbstractBot"]                  # line 5665
    async def ask(..., trace_context: Optional[TraceContext] = None, **kwargs) -> AIMessage        # line 6065 (abstract)
    async def ask_stream(..., trace_context: Optional[TraceContext] = None, **kwargs)             # line 6120 (abstract)

# packages/ai-parrot/src/parrot/auth/permission.py
@dataclass(frozen=True)
class UserSession:            # line 20-21: user_id: str; tenant_id: str; roles: frozenset[str]; metadata: dict = {}
@dataclass
class PermissionContext:      # line 80-81: session: UserSession; request_id=None; channel=None;
                              #   trace_context=None; extra: dict = {}; channel_user_id=None
def build_principal_context(principal: str, *, channel: str, tenant_id=None, roles=None) -> PermissionContext  # line 169
def to_eval_context(context: PermissionContext) -> EvalContext                    # line 212 (request-less; store hack)

# packages/ai-parrot/src/parrot/utils/helpers.py
class RequestContext:         # line 7; __init__(request=None, app=None, llm=None, user_id=None, session_id=None, **kwargs) → self.kwargs = kwargs

# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk(...):
    async def _build_eval_context(self) -> Any                                     # line 690 (view-level; unchanged)
    async def _get_user_session(self, data: dict) -> tuple[Union[str, None], Union[str, None]]  # line 1261
    async def _lease_scoped_agent(self, agent, *, user_id, user_session, is_user_bot)          # line 2456
    async def _post_with_agent(self, agent, *, data, attachments, qs, method_name, user_id,
                               user_session, request_session, is_user_bot) -> web.Response    # line 2475; session call 2682

# navigator-auth 0.29.3 (installed)
class EvalContext:            # abac/context.py:168 __init__(request, user, userinfo, session, *args, org_id=None, client_id=None, **kwargs)
class PolicyEvaluator:        # abac/policies/evaluator.py:254 __init__(cache_size=1024, cache_ttl_seconds=300); load_policies :276; check_access :462
def setup_pbac(app, policy_dir="policies", cache_ttl=30, default_effect=None) -> (PDP, PolicyEvaluator, Guardian)  # parrot/auth/pbac.py:69; sets app["abac"] (PDP with ._evaluator)
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `persist_turn` gate (ask) | `_persist_finalized_turn`, `_complete_agent_memory` | skipped call | `base.py:2269`, `:2282` |
| `persist_turn` gate (ask_stream) | `_save_stream_turn` | early return | `base.py:2837` |
| `persist_turn` gate (ask_stream) | `_complete_agent_memory` | condition | `base.py:2972` |
| HITL re-entry | `BaseBot.ask` / `BaseBot.ask_stream` | keyword forward | `base.py:1631`, `:2524` |
| Handler strip | request body `data` | `dict.pop` | `agent.py:2493`, `chat.py:456` |
| `authorized_identity` branch | `identity_eval_context` → `pdp._evaluator.check_access` | call | `abstract.py:5719`–`:5752` |
| `identity_eval_context` | `permission_userinfo`, `to_eval_context`, navigator-auth `EvalContext` (tenant kwargs) | call | `permission.py:212`–`:240`; `abac/context.py:168`, `:30` |
| explicit-branch cache invalidation | `PolicyEvaluator.invalidate_cache(user_id)` | call, right before `check_access` | `evaluator.py:448`–`:460` |
| explicit-branch tenant | `PolicyEvaluator.check_access(..., org_id=, client_id=)` | keyword arguments | `evaluator.py:462`–`:471` |
| Dispatcher guard | `_check_methods` forbidden sets; dispatched kwargs | set entry; `dict.pop` | `agent.py:1060`, `:1168`; `chat.py:194`, `:505` |
| `AgentTalk._session_identity` | `agent.session(...)` | keyword at the call | `agent.py:2682` |

### Does NOT Exist (Anti-Hallucination)

- ~~A `persist_turn` **parameter or keyword argument** anywhere in `packages/*/src`~~ — verified by
  AST, not by text search: walking every `FunctionDef`/`AsyncFunctionDef` (positional,
  positional-only and keyword-only args) and every call `keyword` named `persist_turn` over
  `packages/*/src/**/*.py` returns **0** hits (on `c605620595`, and re-confirmed on `1cb42cceda`
  by the second review). A plain
  `git grep "persist_turn"` is NOT valid evidence: it matches the existing private helper
  `AbstractBot._persist_turn_unit` (`abstract.py:3217`, `:3226`, `:3625`; called at
  `base.py:2863`), which is unrelated and unchanged by this feature.
- ~~A suppression `ContextVar` for turn persistence~~ — none; and none is to be added (Non-Goals).
- ~~`BaseBot._post_response_memory_hook`~~ — only probed with `hasattr` (`base.py:2303`); no
  definition in `packages/*/src`.
- ~~An override of `_on_post_ask` in `packages/*/src`~~ — only the base no-op (`base.py:1370`);
  `AgentMemoryMixin` defines `prepare_memory`/`complete_memory`, not `_on_post_ask`.
- ~~`persist_turn` on `conversation()` / `invoke()`~~ — out of scope (Q2).
- (History: rev 0.2 listed `PublicAgentError` here; FEAT-973 merged it — it now exists at
  `exceptions.py:68` and is a Verified Import.)
- ~~`authorized_identity` / `_session_identity` / `permission_userinfo` / `identity_eval_context`
  anywhere in `packages/*/src`~~ — `grep -rn` over `packages/*/src --include=*.py` on `1cb42cceda`:
  **0** hits for each name.
- ~~An argument or hook that feeds `session()`'s `EvalContext`~~ — `session()` builds it only from
  the HTTP session (`abstract.py:5725`–`:5746`); `ctx`/`ctx_kwargs` go to `RequestContext` only.
- ~~An AgentTalk method whose return value reaches `agent.session(...)`~~ — the call at
  `agent.py:2682` takes named arguments only (count of that exact line: 1).
- ~~A Pydantic identity model with groups **and roles and a tenant pair** in navigator-auth or
  ai-parrot core~~ — navigator-auth has datamodel DB models only (`models.py`, `identities.py`);
  ai-parrot core has `PermissionContext`/`UserSession` (dataclasses, reused), `Principal` (no
  groups) and `UserContext` (no groups). *Correction (rev 0.5):* a Pydantic model with groups
  **does** exist — `EmployeeProfile` (`parrot/auth/userinfo.py:44`, exported from
  `parrot.auth`); it is listed as a candidate in §2 Part B and rejected there (HR enrichment
  record: no roles, no tenant pair; it only enriches an existing `EvalContext`). The negative claim is now
  narrowed to "groups + roles + tenant pair".
- ~~`EvalContext.from_userinfo()`~~ — not in navigator-auth 0.29.3 (`to_eval_context` carries a
  `TODO` asking for it, `permission.py:242`–`:246`; `grep -rn from_userinfo` over the installed
  package: 0 hits); not to be added here.

### Edit Sites (Blueprint Anchors)

Verified against: `1cb42cceda`. Counts are `grep -cF` of the anchor text (substring matches
included). Part A and Part B anchors in `abstract.py` are far apart (`session()` 5665–5790 vs
the declarations 6065–6145); whichever lands second edits by anchor, not by line.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `        tenant: Optional[str] = None,` — add `        *,` and `        persist_turn: bool = True,` | `base.py:1564` (ask), `:2488` (ask_stream) | 2 — edit both |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `            tenant: Per-tenant skill scope (FEAT-707); consumed here, never forwarded.` + next line `                Ignored by bots without SkillRegistryMixin.` — `persist_turn:` docstring entry (ask) | `base.py:1584`–`:1585` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `                forwarded. Ignored by bots without SkillRegistryMixin.` — `persist_turn:` docstring entry (ask_stream) | `base.py:2498` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (insert after) | `                    tenant=tenant,` — add `                    persist_turn=persist_turn,` (HITL re-entries) | `base.py:1631` (ask), `:2524` (ask_stream) | 2 — edit both |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY (wrap) | `                await self._persist_finalized_turn(` … through the closing `)` of `                await self._complete_agent_memory(` — indent both under `                if persist_turn:` | `base.py:2269`–`:2286` | `await self._persist_finalized_turn(` 3 (`:910` conversation, `:1220` invoke, `:2269` ask — the third); `await self._complete_agent_memory(` 3 (`:1233`, `:2282`, `:2973` — the second) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                        if _stream_saved or not (` → `                        if _stream_saved or not persist_turn or not (` | `base.py:2837` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                    if full_response and stream_error is None and not _stream_blocked and not _budget_exhausted_stream:` → prefix `persist_turn and ` | `base.py:2972` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert after) | `        trace_context: Optional[TraceContext] = None,` — add `        *,` and `        persist_turn: bool = True,` | `abstract.py:6083` (ask), `:6137` (ask_stream) | 3 (`:5378` conversation — not edited) — edit the 2nd and 3rd |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert before) | `            **kwargs: Additional arguments for LLM` — `persist_turn:` docstring entry (ask) | `abstract.py:6112` | 3 (`:5396`, `:5823` — not edited) — the third |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert after) | `        model information, etc.).` — one `persist_turn` sentence (ask_stream) | `abstract.py:6145` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY (insert after) | `        if data.pop("tenant", None) is not None:` + next line (the FEAT-707 warning) | `agent.py:2493`–`:2494` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/chat.py` | MODIFY (insert after) | `        if data.pop('tenant', None) is not None:` + its 3-line warning | `chat.py:456`–`:459` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert after) | `from ..models.status import AgentStatus` — add `from ..auth.permission import PermissionContext, identity_eval_context` | `abstract.py:106` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert before) | `    ) -> AsyncIterator["AbstractBot"]:` (the line after `        **ctx_kwargs,` of `session`) — add `        authorized_identity: Optional[PermissionContext] = None,` before `        **ctx_kwargs,` | `abstract.py:5673`–`:5675` | 1 (`        **ctx_kwargs,` alone is 2: `:5674` signature, `:5714` RequestContext call — edit the signature only) |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert after) | `            session_id: Session identifier stored on the RequestContext.` — `authorized_identity:` docstring entry | `abstract.py:5697` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert before) | `        if ctx is None:` — the `isinstance` check (the **second** occurrence, inside `session`) | `abstract.py:5707` | 2 (`:3942` unrelated) — the second |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (wrap) | `                    # Build EvalContext from session` … through the closing `)` of `                    result = evaluator.check_access(` — becomes the `else:` arm of `if authorized_identity is not None:` (the explicit arm has its own `invalidate_cache` + tenant-scoped `check_access`) | `abstract.py:5725`–`:5753` | `# Build EvalContext from session` 1; `eval_ctx = _EvalContext(` 1; `result = evaluator.check_access(` 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY (insert after) | `                    # Fail-open on unexpected evaluator errors` is preceded by `                except Exception as exc:  # pylint: disable=broad-except` — insert the fail-closed `if authorized_identity is not None:` block right after the `except` line, before that comment | `abstract.py:5769`–`:5770` | comment 1 |
| `packages/ai-parrot/src/parrot/auth/permission.py` | MODIFY (extract) | `    userinfo: dict[str, Any] = {` … its closing `    }` (`:233`–`:240`) → `    userinfo = permission_userinfo(context)`. **`    session = context.session` (`:230`) stays** — `ctx.store["user"] = session.user_id` (`:251`) reads it; the `metadata` read moves into `permission_userinfo`; `from navigator_auth.abac.context import EvalContext as _EvalContext` (`:228`) stays | `permission.py:228`–`:251` | `    userinfo: dict[str, Any] = {` 1; `    session = context.session` 1; `    ctx.store["user"] = session.user_id` 1 |
| `packages/ai-parrot/src/parrot/auth/permission.py` | MODIFY (insert before) | `        if not isinstance(self.roles, frozenset):` (`UserSession.__post_init__`) — the `str`/`bytes` → `TypeError` guard; docstring line "Raises TypeError if roles is a str/bytes" | `permission.py:53` | 1 |
| `packages/ai-parrot/src/parrot/auth/permission.py` | MODIFY (append) | end of file, after `to_eval_context` — new `identity_eval_context` | `permission.py:212`–`:end` | `def to_eval_context(context: "PermissionContext") -> "EvalContext":` 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY (insert before) | `    async def _build_eval_context(self) -> Any:` — new `_session_identity` | `agent.py:690` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `            async with agent.session(request=self.request, app=app, user_id=user_id, session_id=user_session) as bot:` → the multi-line call with `authorized_identity=await self._session_identity(),` | `agent.py:2682` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY (insert after) | `            "default_tools",` — add `            "session",` (forbidden set of `_check_methods`) | `agent.py:1077` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY (insert after) | `        final_kwargs = method_params \| remaining_kwargs` — `authorized_identity` strip on the final kwargs (body + attachments) (M8) | `agent.py:1168` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/chat.py` | MODIFY | `            '_define_prompt', 'configure_llm', 'configure_store', 'default_tools'` → append `, 'session'` | `chat.py:198` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/chat.py` | MODIFY (insert after) | `                        method_params = {**method_params, **data}` — `authorized_identity` strip on the merged kwargs (body + attachments) (M8) | `chat.py:505` | 1 |
| `packages/ai-parrot/tests/unit/bots/test_persist_turn_flag.py` | CREATE | — (absent, verified `ls`) | — | — |
| `packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py` | CREATE | — (absent, verified `ls`) | — | — |
| `packages/ai-parrot-server/tests/handlers/test_persist_turn_body_stripped.py` | CREATE | — (absent, verified `ls`) | — | — |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_session_identity.py` | CREATE | — (absent, verified `ls`) | — | — |
| `wiki/memory/durable-conversation-memory.md` | MODIFY (insert before) | `## Typed storage errors` — new section `## Suppressing a turn (persist_turn=False)` | `durable-conversation-memory.md:84` | 1 |
| `wiki/security/pbac-guardrails.md` | MODIFY (insert before) | `## Sample policies` — new section `## Agent-session check and host-authorized identity (FEAT-975)` | `pbac-guardrails.md:103` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Keyword-only parameter with a `True` default; never read it from `kwargs`.
- Gate at the entry point, above the shared persistence funnel; do not touch the funnel.
- Client-supplied control keys are dropped in the handler next to the existing `tenant` drop,
  warning on key presence (not on a non-`None` value).
- Part B: reuse `PermissionContext` and the existing userinfo shape; keep the HTTP-session branch
  of `session()` textually unchanged (it becomes the `else:` arm); fail closed only where the new
  input is involved; one overridable coroutine on AgentTalk, in the style of the existing
  `_get_user_session` / `_lease_scoped_agent` overrides.

### Known Risks / Gotchas

- **Subclasses that override `ask`/`ask_stream`** (§1 Non-Goals): `PandasAgent` and `VoiceBot`
  receive `persist_turn` in `**kwargs` and keep persisting. `DatabaseAgent` differs per route:
  its SQL route persists no turn at all (flag moot); its graph route (`_ask_graph`, `:878`) drops
  unknown options with a warning (`_GRAPH_ASK_OPTIONS`, `database/agent.py:76`, `:917`–`:920`)
  before `super().ask` (`:937`), so the flag is dropped and the parent persists with the default.
  The docstring says the flag is honoured by `BaseBot.ask`/`ask_stream`; Q2 records the follow-up.
- **`conversation()` / `invoke()` silently ignore it** (it lands in `**kwargs` →
  `create_system_prompt(**kwargs)`). Acceptable while no caller needs it (Q2).
- **Cost accounting from the turn bus.** Usage that downstream reports read from
  `TurnCompletedEvent.presentation` does not include a suppressed pass. Usage on
  `AfterInvokeEvent` / the client-call events (and FEAT-36 M8 quotas fed from them) still counts
  it.
- **Audit from `AfterInvokeEvent` (FEAT-971).** A subscriber that writes a turn log from
  `AfterInvokeEvent` will log the repair invocation (its question is the repair prompt). That is
  an accurate record of an LLM invocation; telling it apart from a user turn is Q4.
- **Nested call inside an outer turn.** The repair pass runs while the outer `ask_stream` is still
  open; it takes no save lock, allocates no sequence number and appends nothing, so it cannot
  reorder or block the outer turn's save.
- **Read-side writes are kept.** With `use_conversation_history=True`, hydration may create an
  empty history or install historical turns, and budgeted rendering may write omissions
  (`abstract.py:3446`, `:3497`, `:2598`). These are unchanged and outside the gate; the guarantee
  is only that the current turn is not appended/published and its compaction commit is not
  applied.
- **Indentation edit in `ask`.** Wrapping A1+A4 re-indents ~18 lines (`base.py:2269`–`:2286`).
  FEAT-971/973 are merged, so there is no open-PR conflict left; `/sdd-task` re-checks the hunk
  boundaries on the base it branches from.
- **Part B — what the identity replaces.** The HTTP session is not read on the identity branch.
  `username` in the evaluated userinfo equals `user_id` (the shape `to_eval_context` already
  uses); user-keyed policies must name the user id.
- **Known risk (pre-existing, navigator-auth) — assurance is not enforced.** `PolicyEvaluator`
  never forwards `mfa`/`amr`/`auth_method` to the engine (`_build_user_context`, `evaluator.py:350`–
  `:362`) and drops every policy condition except `environment`/`is_manager` when serializing
  (`:321`–`:324`). A policy with `conditions.context.mfa: true` is therefore **not** enforced on
  either branch (default or explicit identity). This feature makes no MFA/assurance guarantee and
  adds no enforcement. Follow-up: navigator-auth (forward assurance attributes and serialize the
  condition), filed at `/sdd-done` as a ledger issue.
- **Known risk (pre-existing, navigator-auth) — decision cache omits roles.** `_make_cache_key`
  (`evaluator.py:382`–`:421`) keys on username, groups, resource, action, env, tenant, scopes and
  client — not roles. On the **default** branch a role revocation can be served a cached ALLOW
  until the TTL expires (reproduced: grant → revoke → still allowed until
  `invalidate_cache`). The explicit branch is protected by the per-call
  `invalidate_cache(username)` (G6, M5); the default branch is unchanged. Follow-up:
  navigator-auth (include roles in the key, or offer a per-call bypass). Out of scope here.
- **Known risk (pre-existing) — default branch evaluates the default tenant.** The existing
  `session()` call passes no `org_id`/`client_id`, so `check_access` uses its defaults (1, 1)
  regardless of the request's tenant (`evaluator.py:462`, `:484`–`:485`). The explicit branch
  passes the authorized pair (G6); changing the default branch would change every deployment's
  decisions and is a follow-up, not part of FEAT-975.
- **Part B — trust boundary.** `authorized_identity` asserts "the host has authorized this
  caller". Any in-process caller can pass one; that is the point (RB). The protections are: it is
  never built from client data by ai-parrot (security table), it cannot be a JSON value
  (`TypeError`), and the PDP still decides. Hosts must build it from their own authorization
  result, never from the request.
- **Part B — RB's view-level checks.** AgentTalk's tool/dataset/MCP filtering
  (`_build_eval_context`, `agent.py:690`, used at `:451`, `:527`, `:664`) keeps using the HTTP
  session. `DesignTalk` bypasses `_check_pbac_agent_access` already; if RB wants the same identity
  for tool filtering it overrides `_build_eval_context` (existing seam) and can return
  `identity_eval_context(identity, self.request)`. Not required by AC33.
- **Part B — `session()` length.** The method is already long; the identity logic lives in
  `identity_eval_context` so `session()` grows by ~12 lines and two branches.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: agent-persist-turn-flag
entries:
  - id: persist-turn-is-programmatic-only
    statement: persist_turn is a keyword-only parameter of BaseBot.ask and BaseBot.ask_stream for in-process callers; HTTP handlers that forward the request body to a bot drop a client-supplied persist_turn before the call.
    relation: requires
    about: [bots, server, memory]
    targets: ["file:packages/ai-parrot/src/parrot/bots/base.py", "file:packages/ai-parrot-server/src/parrot/handlers/agent.py", "file:packages/ai-parrot-server/src/parrot/handlers/chat.py"]
    contradicts: []
    supersedes: []
    rationale: A client that could set it would make off-the-record turns invisible to history and to the durable store.
    rejected_alternatives: ["expose persist_turn on AgentTalk", "a ContextVar that suppresses persistence for the task", "gate inside the shared persistence funnel"]
  - id: session-identity-is-host-authorized-and-programmatic
    statement: AbstractBot.session accepts a keyword-only authorized_identity (an existing parrot.auth.permission.PermissionContext); when given, its agent:chat PDP check evaluates that identity instead of the HTTP session, for the identity's tenant pair (passed to check_access), after invalidating that user's cached decisions, fails closed on evaluator errors and malformed identities (UserSession refuses a str/bytes roles value instead of exploding it; the helper checks role, group and program elements; 0 is a valid tenant id), and the value can never come from request body, query or headers; AgentTalk passes it through the overridable _session_identity() hook (default None), and the AgentTalk/ChatHandler dynamic dispatchers refuse the session method and drop an authorized_identity key from the final dispatched kwargs (body or multipart attachment).
    relation: requires
    about: [auth, bots, server]
    targets: ["file:packages/ai-parrot/src/parrot/bots/abstract.py", "file:packages/ai-parrot/src/parrot/auth/permission.py", "file:packages/ai-parrot-server/src/parrot/handlers/agent.py", "file:packages/ai-parrot-server/src/parrot/handlers/chat.py"]
    contradicts: []
    supersedes: []
    rationale: A host that authorizes callers from its own database (ReportBuilder) must have the session-level PDP check evaluate the same identity; the PDP stays authoritative and the default path is unchanged.
    rejected_alternatives: ["a new Pydantic identity model", "reusing parrot.auth.userinfo.EmployeeProfile (HR enrichment record, no roles, no tenant pair)", "a navigator-auth patch for a per-call cache bypass in this feature", "promising MFA/assurance enforcement on the explicit branch", "reading the identity from request headers or the request dict", "passing an EvalContext into session()", "reusing AgentTalk._build_eval_context for session()", "merging the identity into the HTTP session userinfo", "failing open on evaluator errors for an explicit identity"]
```

## Worktree Strategy

- **Isolation**: one feature worktree; **four tasks**:
  - T1 — M1 + M2 + `test_persist_turn_flag.py`.
  - T2 — M3 + `test_persist_turn_body_stripped.py` + M4 (docs). Depends on T1.
  - T3 — M5 + `test_session_authorized_identity.py`. Independent of T1/T2 (different hunks of
    `abstract.py`: `session()` vs the `ask`/`ask_stream` declarations; edit by anchor).
  - T4 — M6 + **M8 (both handlers)** + `test_agenttalk_session_identity.py` (seam, join and
    dispatcher tests) + M7 (docs). Depends on T3. Touches `handlers/agent.py` at `:690`, `:1077`,
    `:1168`, `:2682` and `handlers/chat.py` at `:198`, `:505` — all disjoint from T2's hunks
    (`agent.py:2493`, `chat.py:456`); edit by anchor. M8 and M6 share T4 because their tests
    share one new file (a separate task would contend for it).
- **Cross-feature dependencies**: FEAT-971 and FEAT-973 are **merged** on `dev`
  (`47d38514e8`, `63c2fee0af`; base verified `1cb42cceda`). S6, its test and AC12 are therefore
  unconditional. Downstream: RB FEAT-36 consumes Part A (Q5) and Part B (Q6 / AC33); it pins an
  ai-parrot version that contains this feature.
- **Historical textual conflict analysis** (rev 0.2, diffs read against `6ccb279e5e` while both
  PRs were open; kept for the record — the risk it assessed no longer exists):
  - FEAT-971 `base.py` hunks start at origin lines 169, 593, 752, 817, 842, 853 (conversation),
    1561, 1970, 2241, 2287 (ask), 2439, 2493, 2528, 2847, 2884, 2921, 2946 (ask_stream). None
    overlaps FEAT-975's sites (1471, 1491, 1538, 2169–2187, 2374, 2384, 2410, 2716, 2843). The
    closest pair is the S7 edit at 2843 vs FEAT-971's insertion after 2849 (hunk context from
    2847); unchanged lines 2844–2846 separate them, so a 3-way merge applies both. FEAT-971 does
    not edit `_save_stream_turn` or the `ask` persistence block (it moves the `AfterInvokeEvent`
    emission *below* them and reads `_stored_text`, which FEAT-975 leaves outside the gate).
  - FEAT-973 `base.py` hunks: the import block (line 22) and the inner `except Exception` of the
    stream loop (2819–2827, adds a `_save_stream_turn(str(exc))` call). Neither is a FEAT-975 site;
    the new call is gated by FEAT-975's closure guard. `abstract.py` hunks (24, 291, 1649) are far
    from 6060–6140. `handlers/agent.py` hunks (74, 179–278, 1062–1130, 2142, 2826, 3577–3710) do not
    reach 2434. `chat.py` is not touched by either PR.
  - Conflict risk then: **low** in either merge order; semantic coupling only via S6 (covered)
    and `_stored_text` (kept outside the gate). Both merged without touching FEAT-975's anchors
    (all re-verified on `1cb42cceda`, §6).
- **Exclusive resources**: none.

---

## Consequences

<!-- decision-audit: input_digest=sha256:19930ee015cf0bc2a2e033052064c7b5e94c4f7c73bdd17eb4136abc61f5c1e3 evaluation_digest=sha256:4e261b8d88a0de589a83737dfb948b700711040388b1dd2c54e79d60e432c206 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: conversation-history, pbac, turn-bus
- Targets resolved: 5/5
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
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 5,
    "targets_total": 5,
    "unmapped_tags": [
      "conversation-history",
      "pbac",
      "turn-bus"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:4e261b8d88a0de589a83737dfb948b700711040388b1dd2c54e79d60e432c206",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:19930ee015cf0bc2a2e033052064c7b5e94c4f7c73bdd17eb4136abc61f5c1e3",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:418be3ccf62f8b2a1e602357671017eeea8dca3ad04df274a61631f3cc4d88bb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

Q1–Q5 (Part A) were resolved by the product owner on 2026-12-04, and Q7–Q9 (Part B) on
2026-12-05; each recommendation was accepted.

- [x] **Q7** — *Resolved by the product owner (2026-12-05): reuse `PermissionContext`.*
  `EmployeeProfile` (`auth/userinfo.py:44`) was the closest existing Pydantic candidate and is
  rejected: it is the HR directory record used to enrich PBAC attributes, with no roles and no
  tenant pair, and nothing builds an `EvalContext` from it (§2 Part B). Original question —
  identity type: reuse `parrot.auth.permission.PermissionContext` (dataclass; groups, programs and
  the optional `org_id`/`client_id` pair in `UserSession.metadata`; `username` evaluated as
  `user_id`), or add a dedicated Pydantic model (`user_id`, `username`, `groups`, `roles`,
  `programs`, typed)? Recommended: **reuse `PermissionContext`**. It is the existing canonical
  PBAC identity, already bridged by `to_eval_context` to the same userinfo shape the tool layer
  evaluates, and hosts already build it (`build_principal_context`); a second identity type would
  duplicate it (library-first). The weak typing of `metadata["groups"]` is covered by the
  element-type check in `identity_eval_context` (fail closed). RB builds it as
  `PermissionContext(session=UserSession(user_id=principal.user_id, tenant_id=scope.tenant,
  roles=frozenset(), metadata={"groups": principal.groups}))`. — *Owner: Juan / Jesus Lara*
- [x] **Q8** — *Resolved by the product owner (2026-12-05): deny (fail closed) on evaluator
  error only when an explicit identity is given; the `None` path keeps today's fail-open.*
  Original question — on an evaluator **error** while evaluating an explicit identity: fail closed (401)
  or fail open like today's session path? Recommended: **fail closed**, only for the explicit
  identity. The host asserted an identity, so an error is a defect to surface, and RB's own gate
  already fails closed (RB `reportbuilder/auth/gate.py:53`–`:55`); the `None` path keeps today's fail-open so no
  existing deployment changes. "No PDP configured" stays fail-open in both (PO requirement).
  — *Owner: Juan / Jesus Lara*
- [x] **Q9** — *Resolved by the product owner (2026-12-05): do not strip a body field on the
  `ask` path.* Consistency with finding 6 (rev 0.5): this answer is about the **ask/stream body**
  (`ask(**data)` kwargs), where the key is an inert unknown option. The **dynamic dispatchers**
  (AgentTalk `method_name`, ChatHandler `method`) are a different path — they call an arbitrary
  agent method with `**data` — and there M8 refuses method `session` and strips an
  `authorized_identity` key (G8). Both hold: no strip on `ask`, guard on dynamic dispatch.
  Original question — strip a client-supplied `"authorized_identity"` body key in
  AgentTalk/ChatHandler like `persist_turn`? Recommended: **no**. No handler forwards body data into `session()`
  (§2 Part B security table) and a JSON value cannot pass the `isinstance` check, so a strip would
  guard a path that does not exist; the body key only reaches `ask(**data)` kwargs, where it is an
  unknown option like any other. The server tests pin that it never reaches `session()`.
  — *Owner: Juan / Jesus Lara*

- [x] **Q1** — Should `persist_turn=False` also skip the agent long-term-memory response event
  (`_complete_agent_memory`, `base.py:2183`, `:2844`)? The requirement names conversation memory
  and the turn bus only. Recommended: yes (G3), because the event id is a pure function of
  `(agent, user, session, turn_id)` (`models.py:169`) — a repair pass reusing the turn id would
  claim the real turn's response event — and its evidence ref points at a ChatStorage turn that
  will not exist. — *Owner: Juan / Jesus Lara*
  **Resolved by the product owner (2026-12-04): yes — the agent-memory response event is skipped.**
- [x] **Q2** — Add the flag to `conversation()` and `invoke()` (and to `PandasAgent.ask`,
  `DatabaseAgent`, `VoiceBot`) now? Recommended: no. `conversation()` is deprecated and its
  persistence block is being rewritten by FEAT-971 (conflict); no caller needs `invoke()`;
  `PandasAgent` and `VoiceBot` own separate persistence paths; `DatabaseAgent`'s SQL route
  persists nothing and its graph route would need `persist_turn` added to `_GRAPH_ASK_OPTIONS`
  (`database/agent.py:76`) — a follow-up when a caller appears. — *Owner: Juan / Jesus Lara*
  **Resolved by the product owner (2026-12-04): no — no other entry points in this feature.**
- [x] **Q3** — Should `persist_turn=False` also skip `ask`'s fire-and-forget hooks
  (`_post_response_memory_hook`, `_on_post_ask`, `base.py:2203`–`:2238`)? Recommended: no. They are
  host extension points, not turn persistence; nothing in this repository persists through them;
  `ask_stream` (the FEAT-36 path) never calls them. — *Owner: Juan / Jesus Lara*
  **Resolved by the product owner (2026-12-04): no — the hooks are not skipped.**
- [x] **Q4** — Should `AfterInvokeEvent` say the invocation was not persisted (e.g. a
  `persisted: bool` field), so a FEAT-971 turn-log subscriber can skip internal passes?
  Recommended: not in this feature. The event is an accurate record of a cost-bearing LLM
  invocation and FEAT-36 M8 quotas must count it; `invoke.py` is mid-change in FEAT-971.
  — *Owner: Juan / Jesus Lara*
  **Resolved by the product owner (2026-12-04): no `AfterInvokeEvent` marker in this feature.**
- [x] **Q5** — Should a client-supplied `persist_turn` be rejected (HTTP 400) instead of dropped
  with a warning? Recommended: drop + warn, matching the existing `tenant` handling in the same
  handlers, so an old or curious client never gets a hard failure. — *Owner: Juan / Jesus Lara*
  **Resolved by the product owner (2026-12-04): strip with a warning (on key presence), no 400.**

---

## 9. Design Research Cross-Check

> Model: independent static review of rev 0.1, 2026-12-04 (`c605620595`; FEAT-971 `27d7d91be3`,
> FEAT-973 `39c7db082a` read) · Status: done (verdict "NO APROBABLE", 8 findings: 3 major,
> 5 minor; all 14 edit anchors and counts confirmed correct) · Transcript:
> `/tmp/claude-1000/s/080054849622/scratchpad/specreview-feat975.txt` (session scratch)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | Lifecycle test demanded `3/5` tokens for both methods, but `ask_stream`'s `AfterInvokeEvent` carries no token fields (`base.py:2927`; FEAT-971 keeps that) (testing, major) | CONFIRM | Adding stream tokens would widen scope and contradict G2 | §4 preamble (compare against an equivalent `persist_turn=True` run); `test_lifecycle_events_still_fire` (`3/5` ask, `None/None` stream); AC7 |
| 2 | AC13 "every row goes RED" impossible: signature/default/equivalence rows are not hit by the persistence mutations (testing, major) | CONFIRM | Regression guards cannot fail under unrelated mutations | §4 Mutation table X1–X8 with assigned tests; X5/X6 cover signature, default and kwargs leakage; AC13 rewritten |
| 3 | Preserved behaviour unproven: no active guardrails, no real tool, no propagated failure, `create_system_prompt` kwargs unobserved; also nested-agent and no-publisher cases (testing, major) | CONFIRM | G2/AC6 claims had no test | §4 rows `test_guardrails_still_run`, `test_tool_still_runs`, `test_failure_still_emits_invoke_failed`, `test_flag_never_reaches_create_system_prompt`, `test_nested_agent_call_keeps_its_persistence`, `test_no_publisher_still_suppresses_local_write`; AC6–AC8; X6 |
| 4 | AgentTalk streaming path untested (AC10 includes it) (testing, minor) | CONFIRM | The common pop protects it but nothing proved it | §4 `test_agenttalk_stream_drops_client_persist_turn` (FEAT-973 harness when merged, else `test_agenttalk_tenant_metadata.py` shape); AC10 |
| 5 | "No working-memory write" too broad: hydration creates/installs history and rendering writes omissions (`abstract.py:3441`, `:3492`, `:2593`) (architecture, minor) | CONFIRM | Those read-side writes stay outside the gate by design (G2) | G1 wording; §2 "Preserved read-side writes"; Overview; AC2; §7 Risks |
| 6 | Does-NOT-Exist evidence wrong: `git grep persist_turn` matches `_persist_turn_unit` (correctness of evidence, minor) | CONFIRM | Conclusion right, evidence not | §6 Does NOT Exist: AST check (0 hits) and why text search is invalid |
| 7 | `DatabaseAgent` mischaracterised: SQL route persists nothing, graph route filters to `_GRAPH_ASK_OPTIONS` then `super().ask` (`database/agent.py:875`, `:917`, `:937`) (scope, minor) | CONFIRM | Verified in source | §1 Non-Goals; §7 Risks; Q2 |
| 8 | `pop(...) is not None` drops `null` silently, but AC10 requires the warning (correctness, minor) | CONFIRM | Key presence is the intended trigger | M3 skeleton (`"persist_turn" in data`); §2 HTTP; §7 Patterns; server rows `[false/null]`; X8; AC10 |

Summary: **8** confirmed · **0** rejected · **0** escalated.

#### Round 2

> Model: second independent static review of rev 0.2, 2026-12-04 (`HEAD = origin/dev =
> 1cb42cceda`, both FEAT-971/973 branches also read) · Status: done (verdict "NO APROBABLE":
> design OK, 5 validation findings — 2 major, 3 minor; all edit anchors and multiplicities
> confirmed; AST check re-confirmed 0 `persist_turn` parameters) · Transcript:
> `/tmp/claude-1000/s/080054849622/scratchpad/specreview2-feat975.txt` (session scratch)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | Mutation matrix/AC13 demand results a single isolated mutation cannot produce: an abstract-declaration default change does not alter `BaseBot` behaviour; X6 did not say which method is mutated (testing, major) | CONFIRM | Each mutation must name one declaration/method and only tests that can see it | §4 Mutation table split X4a–b, X5a–g, X6a–b, X7a–b, X8a–b; "Required RED" vs "Extra regressions" columns; AC13 rewritten |
| 2 | FEAT-971 event content (`question`/`response`/`turn_id`, terminal uniqueness) not compared between equivalent runs; `test_invoke_event_content.py` and `test_agenttalk_stream_failures.py` missing from the contract (testing, major) | CONFIRM | G2 promises the event is unchanged; nothing checked it | §4 `test_invoke_event_content_unchanged[ask/ask_stream × plain/transformed/blocked]`; Validation Contract (+ `test_agenttalk_sse_stream.py`); AC7; §2 Interactions row |
| 3 | Base stale: FEAT-971/973 merged (`47d38514e8`, `63c2fee0af`), `PublicAgentError` exists at `exceptions.py:68` (currency, minor) | CONFIRM | Verified after `git pull --ff-only` (already at `1cb42cceda`) | §2 inventory header and all line refs; S6 + `test_public_error_partial_not_persisted` + AC12 unconditional; §6 header, imports, Does NOT Exist (history note), Edit Sites; Worktree Strategy (old analysis kept as history) |
| 4 | Universal "nothing persisted" contradicts fixtures (no publisher; seeded events accumulate in `RecordingPublisher`) (testing, minor) | CONFIRM | The guarantee is per invocation | §4 "Nothing persisted" = no increment after a post-setup snapshot (independent copies of turns/metadata; publisher delta only when attached); AC3 |
| 5 | OUTPUT_STREAM block after an emitted prefix not in the inventory/tests (`base.py:2905`, `:2910`–`:2911` → common save `:2962`–`:2971`; agent-memory excluded `:2972`) (coverage, minor) | CONFIRM | Covered by the existing gate, but unproven | §2 inventory S9; §4 `test_output_stream_block_after_prefix_not_persisted`; X1 required list; G1; AC3 |

Summary round 2: **5** confirmed · **0** rejected · **0** escalated.

#### Round 3

> Model: third independent static review of rev 0.4, 2026-12-05 (`HEAD = 5ba509c49f`,
> navigator-auth 0.29.3 in `~/.parrot/venv`; the ai-parrot repo has no `.venv` of its own) ·
> Status: done (verdict "NO APROBABLE": 5 major + 2 minor, mostly Part B; Part A gates and edit
> anchors confirmed) · Every claim re-verified against the code; the cache and tenant claims were
> reproduced against a real `PolicyEvaluator` · Transcript:
> `/tmp/claude-1000/s/080054849622/scratchpad/specreview3-feat975.txt` (session scratch)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | Replacing `permission.py:230`–`:240` drops the local `session` still read at `:251` (`ctx.store["user"] = session.user_id`) → `NameError`; the compatibility test only compared `userinfo` (correctness, major) | CONFIRM | Verified at `:251` | §3 M5 skeleton keeps `session = context.session`; §6 Edit Sites; `test_to_eval_context_output_unchanged` compares `user`, `session`, `request` and every `ctx` key; AC17 |
| 2 | Decision cache key omits roles (`evaluator.py:382`–`:421`, hit returned at `:517`–`:524`): a revoked role can be served a cached ALLOW (security, major) | CONFIRM | Reproduced: grant → revoke → still True until `invalidate_cache`. No per-call bypass exists; the existing scoped API `invalidate_cache(user_id)` (`:448`–`:460`, drops keys whose first element equals the username) is used right before the explicit-branch `check_access`. Default branch: pre-existing navigator-auth follow-up | G6; §2 Part B cache paragraph + pseudo-code; M5; Integration Points; `test_explicit_identity_role_revocation_not_cached`; Y11; AC16; §7 known risk |
| 3 | The explicit branch evaluated the default tenant (1, 1): `check_access` reads its `org_id`/`client_id` arguments, not `ctx` (`:462`, `:484`–`:485`, `:530`–`:531`) (security, major) | CONFIRM | Reproduced: global allow + (2, 2) deny → allowed with no arguments, denied with (2, 2) | Tenant pair from the identity's `metadata` (both-or-neither `int`), else the request's resolution (`EvalContext._resolve_tenant`); precedent `connection_authorization.py:69`–`:82`; passed to `check_access`; `test_explicit_identity_tenant_isolation[2-2/3-3/no-pair-default]`; AC16; default branch unchanged (§7) |
| 4 | The MFA/assurance guarantee is false: the evaluator never forwards assurance and drops non-environment conditions (`:304`, `:321`–`:324`, `:350`–`:362`) (correctness, major) | CONFIRM | Verified; no enforcement added here | Guarantee removed (G6, §2 Part B, §10 docs); §7 known risk + navigator-auth follow-up; AC18 |
| 5 | Y7 mixed container and element mutations, and a 401 was accepted as proof of type validation (testing, major) | CONFIRM | A 401 has many causes | Y7a/Y7b/Y7c; `test_identity_eval_context_rejects[...]` asserts the helper's `TypeError` directly; adversarial real policy (`test_malformed_groups_fail_closed_adversarial`); AC18 |
| 6 | Dynamic dispatchers can target `session`: AgentTalk `method_name` (body/query, `agent.py:2308` → `await method(**final_kwargs)` `:1175`) and ChatHandler (`chat.py:505`) (security, minor) | CONFIRM | Verified; awaiting the async context manager raises `TypeError` today, but it is a path from client data to `session()` arguments | G8; M8 (forbidden sets + `authorized_identity` strip in both dispatchers); security table rows; `test_dispatch_refuses_session[...]`, `test_dispatch_strips_authorized_identity[...]`; AC21 narrowed to named calls, new AC22; Q9 consistency note |
| 7 | Does-NOT-Exist claimed no Pydantic identity model with groups, but `EmployeeProfile` (`auth/userinfo.py:44`) exists (accuracy, minor) | CONFIRM | Verified | Listed as a candidate in §2 Part B and rejected (HR enrichment record, no roles, no tenant pair, only enriches an existing `EvalContext`); Does-NOT-Exist bullet corrected; Q7; Decisions rejected alternatives |

Summary round 3: **7** confirmed · **0** rejected · **0** escalated.

#### Round 4

> Model: fourth independent static review of rev 0.5, 2026-12-05 (`HEAD = 3c847c2f72`,
> navigator-auth 0.29.3 in `~/.parrot/venv`) · Status: done (verdict "NO APROBABLE": 3 major +
> 2 minor, all Part B; Part A gates, §6 anchors, multiplicities and CREATE files confirmed) ·
> Every claim re-verified against the code · Transcript:
> `/tmp/claude-1000/s/080054849622/scratchpad/specreview4-feat975.txt` (session scratch)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | The `request=None` fallback `org or 1, client or 1` turns a valid `(0, 0)` tenant into `(1, 1)`; `_resolve_tenant` keeps `0` (`context.py:55`–`:59`) (security, major) | CONFIRM | Verified; reviewer reproduced allow-instead-of-deny | M5 skeleton and §2 pseudo-code use `1 if org is None else org`; §2 Tenant paragraph; `test_explicit_identity_tenant_zero[identity-pair-request/identity-pair-no-request/request-resolved]`; Y17; AC18 |
| 2 | Roles were not validated: `UserSession.__post_init__` turns `roles="reader"` into `{'r','e','a','d'}` and accepts `frozenset({1})`; after normalisation the helper cannot see the string (security, major) | CONFIRM | Verified (`permission.py:51`–`:55`); every non-test producer passes a `frozenset` (grep listed in §2 Data Models) | `UserSession.__post_init__` refuses `str`/`bytes` roles (explicit contract change, §2 Data Models, Edit Sites `permission.py:53`); helper element check covers `session.roles`; `test_user_session_rejects_str_roles`, `test_user_session_roles_unchanged`, `test_str_roles_never_reach_the_pdp`, `[roles-element-int]`; Y18, Y19; AC18; G7 |
| 3 | AC22 required "400 and never call `agent.session`", but both handlers enter the legitimate outer `session()` first (`agent.py:2682`, `chat.py:463`) and the PDP may deny before the dispatcher (testing, major) | CONFIRM | Verified | AC22 now requires no **dynamic** call to `session` with client kwargs, outer call allowed, no status promised; M8 note; `test_dispatch_refuses_session` asserts one outer call with named kwargs only; G8 |
| 4 | Multipart attachments re-introduce `authorized_identity` after a body-only strip (`agent.py:1155`–`:1157`, `chat.py:489`–`:495`; field names are client-chosen, `navigator/views/base.py:534`) (security, minor) | CONFIRM | Verified | Strip moved to the final kwargs (`agent.py:1168`, `chat.py:505`); M8 skeleton, Edit Sites, security paragraph; `test_dispatch_strips_authorized_identity_attachment[agenttalk/chat]`; Y15c/Y15d; AC22 |
| 5 | Worktree Strategy did not assign M8; AC13 still bounded mutations to Y1–Y10 (planning, minor) | CONFIRM | Verified | T4 = M6 + M8 (both handlers) + M7; AC13 covers X1–X8b and Y1–Y19 with every lettered sub-row |

Summary round 4: **5** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/memory/durable-conversation-memory.md` — update: new section "Suppressing a turn
    (`persist_turn=False`)": what it skips (appending the current turn to working memory, outbox /
    `TurnCompletedEvent`, its compaction commit, `MessageAddedEvent`/`Stage2…`, agent-memory
    response event) and what it does not (history read with its hydration/render side effects,
    guardrails, tools, invoke lifecycle events, usage); independent of
    `use_conversation_history`; honoured by `BaseBot.ask`/`ask_stream` only (not `conversation`,
    `invoke`, or subclasses with their own persistence); never settable from AgentTalk/ChatHandler
    bodies; a short repair-pass example calling `super().ask_stream(..., use_conversation_history=False,
    turn_id=turn_id, persist_turn=False)`.
  - `wiki/security/pbac-guardrails.md` — update: new section "Agent-session check and
    host-authorized identity (FEAT-975)" before `## Sample policies`: `AbstractBot.session()`
    evaluates `agent:chat` on the shared evaluator; default identity = the HTTP session's userinfo;
    `authorized_identity=PermissionContext(...)` replaces it (groups/roles/programs from the
    `UserSession`, `username == user_id`, tenant pair from `metadata["org_id"/"client_id"]` passed
    to `check_access`, per-call `invalidate_cache(username)` before the explicit check); known
    limitations: **no MFA/assurance enforcement on either branch**, default-branch roles cache and
    default-tenant evaluation (navigator-auth follow-ups); the dispatcher guard (AgentTalk
    `method_name` and ChatHandler `method` refuse `session` and drop `authorized_identity` from the
    final kwargs, attachments included); `UserSession` refuses a string `roles`; `0` is a valid
    tenant id; fail
    modes table (no PDP → open; deny → 401; evaluator error → open without identity,
    closed with identity; non-`PermissionContext` → `TypeError`); the AgentTalk hook
    `_session_identity()` with a short `DesignTalk`-style override example; the rule "never build
    it from request body, query or headers"; note that view-level filters still use
    `_build_eval_context`.
- **API modules**:
  - `parrot.bots.base`
  - `parrot.bots.abstract`
  - `parrot.auth.permission`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Juan (Claude) | Initial draft from the product-owner request (navigator-report-builder FEAT-36 repair pass) |
| 0.2 | 2026-12-04 | Juan (Claude) | Q1–Q5 resolved by the product owner (recommendations accepted); independent review applied (8/8 CONFIRM): guarantee narrowed to the current turn's append/publish/compaction commit with preserved read-side writes documented; lifecycle test compares against an equivalent `True` run (no stream token change); new tests for guardrails, tools, propagated failure, `create_system_prompt` kwargs, nested agent, no publisher, AgentTalk streaming, `null` body value; mutation table X1–X8 and AC13 rewritten; AST-based Does-NOT-Exist evidence; DatabaseAgent routes described separately; handler strip warns on key presence |
| 0.3 | 2026-12-04 | Juan (Claude) | Second independent review applied (5/5 CONFIRM, §9 round 2): baseline refreshed to `origin/dev` `1cb42cceda` (FEAT-971/973 merged; old refs kept as history); S6, its test and AC12 unconditional, `PublicAgentError` a verified import; mutation matrix split per declaration/method with "Required RED" vs "Extra regressions", AC13 rewritten; AfterInvokeEvent `question`/`response`/`turn_id` + single-terminal comparison between equivalent runs (plain/transformed/blocked); `test_invoke_event_content.py`, `test_agenttalk_stream_failures.py`, `test_agenttalk_sse_stream.py` in the Validation Contract; "nothing persisted" = no increment after a post-setup snapshot; inventory S9 (OUTPUT_STREAM block after an emitted prefix) with its test; AgentTalk stream strip test on the merged SSE harness |
| 0.4 | 2026-12-05 | Juan (Claude) | Product owner adds Part B (RB FEAT-36 §8 Q6): `AbstractBot.session(..., authorized_identity: Optional[PermissionContext] = None)` — explicit, host-authorized identity evaluated by the PDP instead of the HTTP session (real request kept; fail closed on evaluator error for that branch; `TypeError` for non-`PermissionContext`; `None` unchanged); `permission_userinfo` extracted + `identity_eval_context` in `parrot.auth.permission`; new overridable `AgentTalk._session_identity()` passed at the single request-scoped `agent.session(...)` call (no existing seam reaches `session()`); security evidence table over every `session()` call site; real-PDP tests (`setup_pbac`), join test through AgentTalk, mutations Y1–Y10, AC15–AC21, docs in `wiki/security/pbac-guardrails.md`; Q7–Q9 opened with recommendations; title/goals/LOC (~84) updated |
| 0.5 | 2026-12-05 | Juan (Claude) | Third independent review applied (7/7 CONFIRM, §9 round 3); Q7–Q9 resolved by the product owner (recommendations accepted): `to_eval_context` keeps its `session` local and its full output is pinned; explicit branch calls the existing `PolicyEvaluator.invalidate_cache(username)` before `check_access` (roles are not in the cache key; no per-call bypass exists) and passes the identity's tenant pair (`metadata` `org_id`/`client_id`, else request resolution); MFA/assurance guarantee removed (not enforced on either branch, navigator-auth follow-up) with roles-cache and default-tenant gaps of the default branch recorded as known risks; Y7 split into Y7a–c with direct `TypeError` tests; new M8 dispatcher guard (AgentTalk `method_name`/ChatHandler `method` refuse `session`, drop `authorized_identity`), AC21 narrowed, AC22 added; `EmployeeProfile` listed and rejected; LOC ~106 |
| 0.6 | 2026-12-05 | Juan (Claude) | Fourth independent review applied (5/5 CONFIRM, §9 round 4): tenant fallback `1 if org is None else org` (0 is a valid tenant) with `(0, 0)` tests on the identity-pair and request-resolved paths; `UserSession.__post_init__` refuses `str`/`bytes` roles (explicit, grep-backed contract change) and the helper checks role elements, tests for `roles="reader"` and `frozenset({1})`; AC22 rewritten to "no dynamic call to `session` with client kwargs" (outer call allowed, no status promised); dispatcher strip moved to the final kwargs so multipart attachments are covered, with a multipart test; mutations Y15c–d, Y17–Y19; AC13 covers every mutation row; T4 owns M8 (both handlers); LOC ~110 |
