---
title: "PBAC Guardrails — Policy Driven Tool Call Denial (FEAT 406)"
---

# PBAC Guardrails — Policy-Driven Tool-Call Denial (FEAT-406)

This document explains the three PBAC enforcement layers ai-parrot ships,
how `PBACToolCallGuardrail` fits into the guard chain, the sample policy
YAML shipped with this feature, and known limitations of the currently
pinned `navigator-auth` version.

## The three enforcement layers

| Layer | Component | When it runs | What the user sees |
|---|---|---|---|
| **Layer 1 — Filtering** | `Guardian.filter_resources()` (FEAT-077) | Agent startup / tool-list resolution | Unauthorized tools are **invisible** — the LLM never sees them |
| **Layer 2 — Resolver** | `PBACPermissionResolver` (FEAT-101, `auth/resolver.py`) | Inside `AbstractTool.execute()`, just before dispatch | Silent deny + audit log warning; covers invocation paths that bypass `ToolManager` |
| **Layer 3 — Guardrail** | `PBACToolCallGuardrail` (FEAT-406, this feature) | `ToolManager.execute_tool()`, pre-execution, before `GrantGuard`/`ConfirmationGuard` | **Explainable** `ToolResult(status="forbidden", error=<operator message>)` — the tool remains visible and the LLM verbalizes *why* it was refused |

All three layers share the **same** `PolicyEvaluator` instance (wired by
`setup_pbac()`), so decisions are always consistent — Layer 3 does not
replace Layers 1/2, it adds a defense-in-depth, explainable denial point.
The 30s decision cache on the shared evaluator makes double/triple
evaluation across layers negligible.

## Guard-chain order

```
LLM emits tool_call
  └─ ToolManager.execute_tool(tool_name, params, permission_context)
       ├─ 1. TOOL_CALL GuardrailPipeline.run()          ← PBACToolCallGuardrail
       │     ├─ ALLOW → continue
       │     └─ DENY  → ToolResult(status="forbidden", error=<message>) → LLM
       ├─ 2. GrantGuard (FEAT-211, unchanged)
       ├─ 3. ConfirmationGuard (FEAT-235, unchanged)
       └─ 4. tool.execute()
             └─ PBACPermissionResolver (Layer 2, unchanged, defense-in-depth)
```

TOOL_CALL runs **first** — a policy-doomed call should never interrupt a
human for confirmation, or consume a bounded grant, on a call the policy
will deny anyway.

## Fail modes

`PBACToolCallGuardrail.on_error = "fail_closed"` (class default — a
security control): if the policy evaluator itself errors while evaluating
a tool call, the call is **blocked** with
`reason="policy_engine_unavailable"` — and the sanitized
`"Policy engine is temporarily unavailable."` message, never the raw
internal exception text.

A specific policy can opt into **fail-open** for its own resource via an
`enforcement: fail_open` extra key — when the evaluator errors while
evaluating a tool covered by that policy, the call passes through instead
of being blocked. Default is `fail_closed` when no covering policy sets
`enforcement`.

> **Two failure shapes, one contract** (code-review finding): navigator-auth's
> `PolicyEvaluator.check_access()` catches its own Rust-engine exceptions
> **internally** and returns a normal DENY `EvaluationResult` (`allowed=False,
> matched_policy=None, reason="Evaluation engine error: <detail>"`) instead of
> raising — it does not propagate the exception to the guardrail. `check()`
> detects this specific shape (`matched_policy is None` + a
> `"Evaluation engine error"`-prefixed reason) and routes it through the exact
> same `_policy_enforcement()`/fail-mode logic as a genuinely raised exception
> (e.g. a bug in our own `to_eval_context()`/`Environment()`/enrichment code),
> rather than surfacing `result.reason` verbatim as a normal DENY — which would
> both leak internal engine detail to the LLM (violating the "never leak rule
> internals" denial-hygiene constraint, spec §7) and make the
> `enforcement: fail_open` escape hatch permanently unreachable for the
> scenario it exists to cover.
>
> **Known limitation**: `_policy_enforcement()`'s fail-open lookup matches by
> `covers_resource()` only — it does not check the covering policy's
> `subjects`/`conditions` against the calling user's `EvalContext`. Two
> overlapping policies for the same resource with different subjects (one
> fail-closed, one fail-open) will downgrade fail-open for every caller
> matching the resource, not only the subject the fail-open policy targets.
> Acceptable for a best-effort fail-mode escape hatch; be aware of it if you
> layer multiple `enforcement`-tagged policies for the same resource with
> different subjects.

> **Known limitation (navigator-auth version gap)**: the currently pinned
> `navigator_auth.abac.policies.evaluator.PolicyLoader.load_from_dict()`
> only forwards a fixed, explicit set of keys from a policy YAML entry
> into `ResourcePolicy` (`name`, `description`, `effect`, `resources`,
> `actions`, `subjects`, `conditions`, `environment`, `priority`,
> `enforcing`) — it does **not** forward arbitrary extra top-level keys
> (like `enforcement:`) into `ResourcePolicy.attributes`. This means an
> `enforcement: fail_open` key written in a YAML file loaded via the
> standard `load_from_file`/`load_from_directory` path is currently
> **silently ignored** (the policy still loads and evaluates fine — the
> fail-mode override just doesn't take effect from YAML yet). The two
> sample YAML files below still document the intended syntax
> (forward-compatible once/if a future `navigator-auth` release adds
> passthrough for extra policy keys), but to actually exercise
> `enforcement: fail_open` today you must construct a `ResourcePolicy`
> directly in Python with `enforcement="fail_open"` as an extra keyword
> argument (`AbstractPolicy.__init__`'s `**kwargs` → `self.attributes`) —
> exactly what `PBACToolCallGuardrail`'s own end-to-end test does.

## Agent-session check and host-authorized identity (FEAT-975)

`AbstractBot.session()` evaluates `agent:chat` on `agent:<bot.name>` against the shared PDP
evaluator (`app["abac"]._evaluator`). By default the identity it evaluates is the **HTTP
session's userinfo**.

Whichever identity is evaluated, the check is **fresh** (FEAT-1005): `check_access_fresh` drops the
user's cached decisions right before and right after `check_access`, because navigator-auth's cache
key has no roles; a user component of `""` clears the whole cache. An allow is then subject to the
[assurance conditions](#assurance-conditions) of the winning policy.

A host that has already authorized the caller itself (for example ReportBuilder, which decides
per request who may edit) passes that decision instead:

```python
async with bot.session(request=request, app=app, user_id=uid, session_id=sid,
                       authorized_identity=PermissionContext(session=UserSession(
                           user_id="42", tenant_id="rb", roles=frozenset({"editor"}),
                           metadata={"groups": ["rb_editors"], "org_id": 7, "client_id": 7}))):
    ...
```

`authorized_identity` is keyword-only and must be a `PermissionContext` (or `None`); anything
else raises `TypeError` before any PDP lookup. When given and an evaluator is installed:

- the HTTP session is **not read**; the identity *replaces* it, nothing is merged;
- the evaluated userinfo is `permission_userinfo(identity)`: `username == user_id`, `user_id`,
  `tenant_id`, `groups`/`programs` from `metadata`, `roles` from the `UserSession`;
- the tenant pair comes from `metadata["org_id"]` / `["client_id"]` (both or neither, `int`) and is
  passed to `check_access`; with no pair, the pair navigator-auth resolves for the request applies
  (trusted tenant headers, else `(1, 1)`). `0` is a valid tenant id and is kept. **Caller risk:**
  when `ABAC_TENANT_TRUST_HEADERS` is on, an identity without its own pair lets the client pick
  the evaluated tenant through `X-Org-Id` / `X-Client-Id`; hosts that authorize on the server
  side should always put `org_id` / `client_id` in the identity's `metadata`;
- groups/programs/roles are validated first (`identity_eval_context`): a `str` where a collection is
  expected, a non-`str` element or a half/non-`int` tenant pair raises `TypeError`, which the explicit
  branch turns into a 401. `UserSession` itself refuses a `str`/`bytes` `roles`.

### Assurance conditions

navigator-auth's engine ignores `conditions.context`. `session()` therefore checks the **winning**
allow policy itself (`unmet_assurance_conditions`): an unmet `mfa`, `amr` or `auth_method`
condition turns the allow into `web.HTTPUnauthorized` (reason `Access denied to agent '<name>'`; the
policy and keys are logged at INFO).

| Key | Condition value | Satisfied when (context value: see below the table) |
|---|---|---|
| `mfa` | truthy | context value `is True` |
| `mfa` | falsy (`false`, `0`, `null`, `""`) | always: no requirement |
| `auth_method` | `str` | context value `==` condition |
| `auth_method` | non-empty `list`/`tuple`/`set`/`frozenset` | context value `in` condition |
| `auth_method` | `None` or empty collection | always |
| `auth_method` | any other type | never (malformed fails closed) |
| `amr` | `str` | context value is a `list`/`tuple`/`set`/`frozenset` containing it |
| `amr` | non-empty `list`/`tuple`/`set`/`frozenset` | context value is such a collection and shares at least one element |
| `amr` | `None` or empty collection | always |
| `amr` | any other type | never |

A missing context value (`None`) never satisfies a requirement.
Context values are read as attributes (`eval_ctx.mfa`); `eval_ctx["mfa"]` is always `False` on
navigator-auth's `EvalContext`. Two keys are corrected against the session userinfo:

- `amr`: navigator-auth's `EvalContext` has no `amr` attribute, so the value is the session
  userinfo's `amr` entry. It must be a collection of method names; a bare string does not count.
- `mfa`: navigator-auth stores `bool(userinfo["mfa"])`, so `"false"` or `1` would read as `True`.
  When the userinfo has an `mfa` entry, that raw value is compared: only the boolean `True`
  satisfies `mfa: true`.

Explicit identities carry no assurance (no `mfa`, `amr` or `auth_method`) and never satisfy one.

### Fail modes

| Situation | Result |
|---|---|
| No PDP installed (no `app`, no `"abac"`) | no check (fail-open), as before |
| Policy denies | `web.HTTPUnauthorized` |
| Evaluator error, **no** identity | warning, request continues (today's fail-open) |
| Evaluator error, **with** identity | `web.HTTPUnauthorized` (fail closed) |
| Malformed identity metadata/roles | `web.HTTPUnauthorized` (fail closed) |
| Identity is not a `PermissionContext` | `TypeError` on entry |
| Winning allow policy has an unmet assurance condition | `web.HTTPUnauthorized` |
| Assurance inspection error | same as an evaluator error for that branch |

### Known limitations

- An unmet assurance condition on the winning policy denies; it does not fall through to a
  lower-priority policy (only navigator-auth's engine could re-evaluate without it).
- A session whose `mfa` is stored as anything but the boolean `True` (for example `1` or `"true"`)
  does not satisfy `mfa: true`.
- Context conditions other than `mfa`/`amr`/`auth_method` are still not enforced.
- The other `check_access` callers (agent guard, resolver, data-plane/dataset guards, server
  handlers) keep navigator-auth's roles-cache and assurance gaps; the root fix belongs in
  navigator-auth.

### AgentTalk hook

AgentTalk has one overridable coroutine feeding the request-scoped `session()` call:

```python
class DesignTalk(AgentTalk):
    async def _session_identity(self) -> Optional[PermissionContext]:
        record = await self.rb_authorizer.resolve(self.request)  # the host's own decision
        return PermissionContext(session=UserSession(
            user_id=record.user_id, tenant_id=record.tenant, roles=frozenset(record.roles),
            metadata={"groups": record.groups},
        ))
```

The default returns `None`. **Never build the identity from the request body, query string or
headers.** View-level filters (`_build_eval_context`) still use the HTTP session.

### Dispatcher guard

AgentTalk's `method_name` dispatcher and ChatHandler's `/{method_name}` dispatcher refuse `session`
as a method, and drop an `authorized_identity` key from the **final** call kwargs (request body and
multipart attachments alike), logging a warning. No client data therefore reaches `session()`'s
keyword arguments.

## Sample policies

`policies/tool-business-hours.yaml` and `policies/tool-business-hours-soft.yaml`
demonstrate a business-hours DENY rule at the TOOL_CALL guardrail layer.
Both are scoped to a **demo-only** resource pattern
(`tool:demo_business_hours_only` / `tool:demo_business_hours_only_soft`)
rather than a wildcard (`tool:*`) — every `*.yaml` file in `policies/` is
loaded automatically at startup (see `policies/README.md`), so a wildcard
DENY here would become a live production policy gating **every** real
tool for **every** user outside business hours. Broaden the `resources:`
pattern deliberately, with review, if you want this enforced repo-wide.

```yaml
# policies/tool-business-hours.yaml
policies:
  - name: demo_business_hours_tool_deny
    effect: deny
    resources:
      - "tool:demo_business_hours_only"
    actions:
      - "tool:execute"
    subjects:
      groups:
        - "*"
    conditions:
      environment:
        is_business_hours: false
    enforcement: fail_closed   # see the limitation note above
    priority: 5
```

## Server-clock limitation

`Environment.is_business_hours` (and the related `hour`/`dow`/`day_segment`
fields) are computed from the **server's local clock**, using
navigator-auth's global `BUSINESS_HOURS_START`/`BUSINESS_HOURS_END`/
`BUSINESS_DAYS` config — there is no per-policy timezone support in v1.
Deployments spanning multiple timezones will evaluate business-hours
conditions against the server's own local time, not the requesting user's
timezone. `Environment` does accept an explicit `timestamp`/`hour`/`minute`
at construction, so a future version could inject a tz-adjusted time
without any navigator-auth change — out of scope for this feature.

## PBAC attribute enrichment

`PBACToolCallGuardrail` accepts an optional `userinfo_service` (a
`parrot.auth.userinfo.UserInfoService`) at construction. When provided,
`check()` fetches the session user's curated `EmployeeProfile` and merges
`job_code`, `department_code`, `groups`, and `programs` onto the
`EvalContext.userinfo` dict before evaluation.

> **Known limitation**: `PolicyEvaluator._build_user_context()` (the
> function that projects `EvalContext.userinfo` into the Rust evaluation
> engine) only forwards `username`, `groups`, and `roles` — it does not
> currently read `job_code`, `department_code`, or `programs`. Enrichment
> of `groups` therefore has a real effect on policy evaluation (subject
> group matching); the other enriched fields are available on the
> `EvalContext` for forward-compatibility with future policies/navigator-
> auth versions, but do not currently change any ALLOW/DENY outcome.

A profile-fetch failure during enrichment is logged as a warning and never
blocks the tool call — evaluation proceeds with session-only attributes.

## Session profile single source

`UserInfoService` now supplies the structured `EmployeeProfile` used by both
PBAC enrichment and `SessionProfileResolver`. The resolver renders the optional
`<userdata>` prompt layer and backs `UserToolkit`/`EmployeeToolkit`, so policy
evaluation and the LLM no longer read separate profile representations. The
legacy `UserInfo` and `UserProfileKB` prose knowledge bases were removed in the
FEAT-999 hard cut.

PBAC gates toolkit calls by final tool name, such as `employee_get_info` or the
`tool:employee_*` resource pattern. It does not authorize individual employee
arguments. After a named `EmployeeToolkit` call is allowed, the toolkit applies
its own fail-closed per-target `ALL`, `DEPARTMENT`, `SUBORDINATES`, or `SELF`
check. Unknown and unauthorized targets deliberately return the same response.
See [session userdata](session-userdata.md) for trusted identity and snapshot
rules and [user and employee toolkits](../tools/user-employee-toolkits.md) for
the target authorization contract.
