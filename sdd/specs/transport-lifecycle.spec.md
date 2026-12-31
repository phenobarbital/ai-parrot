---
jira: NAV-11116
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server, ai-parrot-integrations]
tags: [a2a, authentication, authorization, task-lifecycle]
docs:
  policy: required
  pages: [wiki/architecture/02-a2a.md]
---

# Feature Specification: A2A caller isolation and terminal task integrity

**Feature ID**: FEAT-1102
**Date**: 2026-12-31
**Author**: AI-Parrot maintainers (draft by Codex)
**Status**: approved
**Target version**: Next coordinated security release

**Distribution**: Private pending coordinated disclosure. Keep this draft, implementation, tests and review evidence in restricted storage until release authorization.

## 1. Motivation & Business Requirements

### Problem Statement

An agent operator needs to control who can use the model and tools, who can see or change a task, and which conversation a turn may access. A task acknowledged as canceled must stay canceled even when the underlying operation returns. The design covers the behavior reviewed in 0.23.10 and the current three-package layout in 3.1.4 and dev. The version range between these snapshots still needs release triage. Host code execution and production compromise have not been established.

### Goals

- G1. Require a verified caller before dispatch across all supported transports and hosting modes.
- G2. Keep tasks, artifacts, notifications and conversations private to that caller within an agent.
- G3. Make task termination irreversible under concurrent completion, cancellation and streaming.
- G4. Provide a tested migration for existing clients and coordinate the separate example service release.

### Non-Goals (explicitly out of scope)

- Replacing the auth providers, redesigning bot memory, adding a shared task database, or guaranteeing reversal of already executed external side effects.
- Editing another repository from this checkout, publishing an advisory or contacting third parties.
- Deferred: Delegating end-user access through unverified connector metadata. A trusted identity binding is required before enabling per-user features.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:9619056e1a3a188663dbfd906965776cb96969a96c7ce0e57d321d57301cbd22 evaluation_digest=sha256:e5478b387f82bf20e25d472a7c0d267c961d45dba2d16154fb095541556e1e20 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Protect each A2A operation at route registration, across v0.3 and v1.0, including JSON-RPC aliases and SSE. Use the existing authentication middleware to validate credentials and apply policy. A final handler guard requires the resulting typed identity even if a host omits the middleware, skips a route or disables a policy. Reject missing or invalid credentials with HTTP 401 before parsing the protocol payload, allocating tasks, invoking tools or preparing a stream. Preserve policy denials as 403. No anonymous execution mode. Public discovery is limited to the configured basic cards and directory with public metadata only. Extended cards require authentication.

### Component Diagram

```text
aiohttp host → scoped authentication → A2A operation guard → request-local caller
                                                  ├→ owner-filtered task / push access
                                                  └→ scoped conversation → agent / tools
                                                              ↓
                                             guarded task transition → response / SSE
```

### Integration Points

| Component | Contract |
|---|---|
| Standalone aiohttp app | Install the existing middleware before setup. A bare mount denies operations. Hosts supplying verified identities own the trust boundary. |
| Integration manager | Validate configuration before route registration, Navigator exclusions, discovery publication or binding. Skip an unconfigured A2A mount with a clear error and preserve unrelated integrations. |
| Dedicated listener | Default to loopback. A non-loopback bind requires explicit configuration and functioning authentication. Never infer bind address from the advertised URL. |
| Task and push handlers | Resolve ownership before serialization, filtering, counting, subscribing, cancellation or touching the notification store. |
| Bot and broker | Use scoped session IDs everywhere. End-user capabilities require an independently verified user binding. Preserve existing tool permissions and catalog restrictions. |

### Data Models

- The private owner key is an unambiguous tuple of receiving agent namespace, authentication domain, verified issuer or provider, tenant where applicable, and stable subject. Preserve distinct JWT subjects even when their agent display names coincide. Use a mapped principal or verified certificate fingerprint for mTLS. A configured API key identifies one service principal. Shared credentials give one shared scope. Never use raw credentials, forwarded headers, IP addresses, display aliases or message claims as ownership evidence.
- Keep owner associations in the server alongside its in-memory task registry, outside all wire models. Record owner, task and any processing handle before first exposure. Fail closed on missing ownership. Clean associations with their corresponding records and release completed worker handles.
- Derive a stable internal session ID from a canonical, length-safe encoding of owner and external context. Generate the missing context once and return it for continuation. Keep the public context unchanged. Distinct owners may use the same external ID without sharing memory. Never fall back to legacy unscoped histories.
- Reuse the protocol task states. COMPLETED, FAILED, CANCELED and REJECTED are terminal. INPUT_REQUIRED and AUTH_REQUIRED can resume subject to ownership. Commit status and associated artifacts together without an intervening await.

### New Public Interfaces

Add optional validated subject and issuer fields to the existing identity model and a dedicated listener host setting. Keep wire schemas and existing method signatures. Authentication is a deliberate behavioral change for previously anonymous clients.

### Coordinated release boundary

The separate [example application](https://github.com/phenobarbital/parrot-a2a-server/blob/25f9cc2/main.py) needs its own private change. Its maintainer must align both the Python entry point and [Gunicorn](https://github.com/phenobarbital/parrot-a2a-server/blob/25f9cc2/gunicorn.conf.py) on loopback defaults, install authenticated middleware, require environment credentials, select patched packages, update startup instructions and remove privileged tools from the default demo. Record private evidence for each launcher with missing, invalid and valid credentials against a fake agent. Track this as a release dependency outside the implementation graph. Ship the library fix independently if coordination would delay containment.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Verified ingress | R7 | `get_request_identity` verified: `packages/ai-parrot-server/src/parrot/a2a/security.py:2008`. Does NOT Exist `_require_a2a_identity` (query: `rg 'def _require_a2a_identity' packages`) | G1, AC1–AC3 | Route guard and validated identity propagation | ~85 |
| M2: Integration mounts | R7 | `_wire_a2a_security` verified: `packages/ai-parrot-integrations/src/parrot/integrations/manager.py:579`. Does NOT Exist `_validate_a2a_mount` (query: `rg 'def _validate_a2a_mount' packages`) | G1, AC4–AC5 | Mount validation and listener configuration | ~45 |
| M3: Task access | R7 | `A2AServer` verified: `packages/ai-parrot-server/src/parrot/a2a/server.py:87`. Does NOT Exist `_owned_task` (query: `rg 'def _owned_task' packages`) | G2, AC6–AC8 | Registration, owner checks and push validation | ~90 |
| M4: Session isolation | R7 | `_ask_agent` verified: `packages/ai-parrot-server/src/parrot/a2a/server.py:1086`. Does NOT Exist `_a2a_session_id` (query: `rg 'def _a2a_session_id' packages`) | G2, AC9–AC11 | Bind context and verified user across every dispatch | ~85 |
| M5: Terminal transitions | R7 | `Task.complete` verified: `packages/ai-parrot/src/parrot/a2a/models.py:494`. Does NOT Exist `_transition_terminal` (query: `rg 'def _transition_terminal' packages`) | G3, AC12–AC15 | State guard and cooperative interruption | ~110 |

Totals: 5 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 5 · deferred 1 · est. new LOC 415

Existing authentication, request storage, task objects and asyncio scheduling supply primitives. None implements the operation-specific policy or lifecycle invariants above. Each row estimates only that remaining work. M2 owns the migration guide. Each module owns its regression coverage.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | Typed request identity, 401/403 before dispatch | Review provider trust boundaries |
| M2 | yes | Config field, skip invalid mounts, scoped middleware and loopback in §6 sites | — |
| M3 | no | Owner check and indistinguishable absence on both bindings | Review all aliases and publication paths |
| M4 | no | Owner-scoped session and verified delegation | Review bot, broker and A2UI boundaries |
| M5 | no | First terminal transition wins | Review concurrency and cleanup |

### Module 1: Verified ingress

**Files** — security.py and server.py in §6. **Depends on** — existing authentication providers.

**Interface Skeleton**

```python
class CallerIdentity(BaseModel):  # verified: packages/ai-parrot-server/src/parrot/a2a/security.py:120
    """Carry subject and issuer from validated credentials only. Never copy request metadata."""
    principal_subject: str | None = None
    principal_issuer: str | None = None

async def validate_token(self, token: str) -> Optional[CallerIdentity]:  # verified: packages/ai-parrot-server/src/parrot/a2a/security.py:1128
    """Preserve verified JWT subject and issuer. Reject an unusable subject."""

def setup(self, app: web.Application, url: Optional[str] = None, *, register_well_known: bool = True) -> None:  # verified: packages/ai-parrot-server/src/parrot/a2a/server.py:234
    """Wrap every operation, including nested mounts and RPC, before any dispatch."""

def _require_a2a_identity(self, request: web.Request) -> CallerIdentity:
    """Return a validated identity or raise HTTPUnauthorized before execution."""
```

Bind an immutable snapshot in a server-scoped context variable, reset in a finally block and capture it for spawned work. Never retain the current caller on a shared agent. Reject incomplete or ambiguous provider mappings. Route identity checks must also cover a policy configured to skip authentication. Leave basic discovery and unrelated handlers outside the operation guard.

### Module 2: Integration mounts

**Files** — manager.py, integration a2a/models.py and the §10 guide. **Depends on** — M1 for the guarded setup contract.

**Interface Skeleton**

```python
class A2AAgentConfig:  # verified: packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py:10
    """Append the dedicated listener setting without shifting existing positional arguments."""
    host: str = "127.0.0.1"

    @classmethod
    def from_dict(cls, name: str, data: Dict[str, Any]) -> "A2AAgentConfig":  # verified: packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py:94
        """Read an explicit host and reject blank or invalid bind values."""

def _validate_a2a_mount(self, config: A2AAgentConfig | MSAgentIntegrationConfig) -> None:
    """Raise ValueError before registration for absent, disabled or unusable authentication."""

async def _start_a2a_bot(self, name: str, config: A2AAgentConfig) -> None:  # verified: packages/ai-parrot-integrations/src/parrot/integrations/manager.py:724
    """Mount only validated agents. Log safe configuration errors and skip invalid mounts."""

async def _start_msagent_bot(self, name: str, config: MSAgentIntegrationConfig) -> None:  # verified: packages/ai-parrot-integrations/src/parrot/integrations/manager.py:916
    """Apply the same checks to the A2A companion independently of the primary bot."""
```

Use effective configuration after environment fallback. Accept an explicitly configured IP literal for dedicated listeners. Reject empty credentials and unsupported provider settings. Verify the configured provider can actually resolve its principal. A configured string alone cannot establish identity. Keep scope precise for nested agent paths and retain the existing shared-app listener.

### Module 3: Task access

**File** — server.py. **Depends on** — M1 for owner identity.

**Interface Skeleton**

```python
def _owned_task(self, task_id: str) -> Task | None:
    """Return a task only for its owner. Missing, foreign and unowned entries look identical."""

def _register_owned_task(self, task: Task) -> None:
    """Associate the authenticated owner before publication. Reject duplicate registration by another caller."""

async def process_message(self, message: Message, task: Optional[Task] = None) -> Task:  # verified: packages/ai-parrot-server/src/parrot/a2a/server.py:899
    """Register or verify the task before dispatch. Keep internal-only work invisible to network callers."""
```

Use the same owner predicate for lists before filters, limits and totals. Check every supplied task reference, including continuation, both subscription bindings and push configuration CRUD. Bind nested and outer task IDs to the same resource. Reject conflicting IDs with 400 or -32602 before store access. A missing or foreign task yields TaskNotFoundError, including for subscriptions before SSE preparation. Direct in-process calls must never reassign or mutate a network task without its bound identity.

### Module 4: Session isolation

**File** — server.py. **Depends on** — M1 for the caller snapshot and M3 for the registered context.

**Interface Skeleton**

```python
def _a2a_session_id(self, context_id: str) -> str:
    """Encode the verified owner and public context deterministically. Fail closed without a network owner."""

async def _ask_agent(self, question: str, message: Message, *, user_id: Optional[str] = None) -> Any:  # verified: packages/ai-parrot-server/src/parrot/a2a/server.py:1086
    """Use only the bound identity and scoped session for transport calls, preserving catalog restrictions."""

async def resume_from_oauth_callback(self, interaction_id: str, user_input: str = "") -> None:  # verified: packages/ai-parrot-server/src/parrot/a2a/server.py:832
    """Resume the original scoped session once. Reject stale, canceled or mismatched bindings."""
```

Use the same session derivation for blocking, background, both streaming strategies, A2UI surfaces, renderer queues and suspended interactions. Preserve the trusted session and user on fallback resume. Bind the interaction to its originating task. Treat absent ownership evidence on network resume as denial. Retain the existing direct in-process contract for trusted calls. Network messages cannot select a user through body fields. Service credentials may use their own isolated conversation, but cannot select a person's credentials. Require a verified end-user mapping for per-user tools and A2UI commands. Leave unverified catalog access anonymous.

### Module 5: Terminal transitions

**Files** — core a2a/models.py and server.py. **Depends on** — M3 for authorized lookup and registration.

**Interface Skeleton**

```python
def _transition_terminal(self, status: TaskStatus, artifact: Artifact | None = None) -> bool:
    """Commit one terminal outcome and its artifact atomically. Return False if already terminal."""

def working(self, message: Optional[str] = None) -> "Task":  # verified: packages/ai-parrot/src/parrot/a2a/models.py:490
    """Leave a terminal task unchanged."""

def complete(self, response: Any) -> "Task":  # verified: packages/ai-parrot/src/parrot/a2a/models.py:494
    """Append a result only when completion wins. Preserve the fluent return value."""

def fail(self, error: str) -> "Task":  # verified: packages/ai-parrot/src/parrot/a2a/models.py:499
    """Record failure only on a live task, without exposing secrets."""

def _cancel_owned_task(self, task_id: str) -> Task:
    """Authorize first. Distinguish an unavailable task from an owned terminal task, then signal its worker."""
```

Guard every server write, including intermediate transitions, consent artifacts and A2UI. Check after awaits and before emitting chunks. Mark cancellation before signaling the owned child worker. Never cancel an aiohttp request handler or unrelated worker. Keep already emitted data immutable, drop unsent buffers and close a connected stream with the winning state exactly once. Discard late results or exceptions even if a provider ignores cancellation. Clean worker references in all exit paths. A buffered result must never overwrite a winning cancellation.

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_operation_requires_verified_identity` | M1 | Missing, invalid, expired, skipped and valid credentials, including identical agent names with distinct verified subjects. |
| `test_mount_requires_usable_auth` | M2 | Check env fallback, explicit host, absent policy, disabled auth, empty secrets, unsupported configuration and no partial registration. |
| `test_task_scope_precedes_pagination` | M3 | Owner-only results, counts and filters on mixed registries, including unowned entries. |
| `test_push_owner_before_store` | M3 | All four operations, conflicting nested IDs and absence semantics. Spy on store calls. |
| `test_session_scope_is_stable` | M4 | Equal contexts across principals, distinct issuers, separator characters, generated contexts, trusted resume and forged metadata. |
| `test_terminal_state_is_absorbing` | M5 | Cross each terminal state with every writer. Assert unchanged status, history and artifacts. |
| `test_cancel_wins_against_late_result` | M5 | Hold a fake worker on an event, cancel, release success or failure, and verify cleanup and no extra output. Also exercise completion first. |

### Integration Tests

| Scenario | Expected evidence |
|---|---|
| Transport matrix | Parameterize REST v0.3/v1.0, RPC method aliases, SSE and returnImmediately against the same fake agent. Assert rejected calls cause zero execution, including direct skills, tools and A2UI. |
| Two authenticated clients | Create tasks for both owners, exercise list/get/cancel/subscribe and push CRUD across bindings. Verify the owner's positive controls and compare foreign responses with absent ones. |
| Stateful agent | Capture internal user and session keys and observe fake memory contents across interleaved turns, stream fallback, native streams, A2UI surface queues and OAuth resume. |
| Lifecycle | Test both orderings with deterministic barriers, including before worker start, during streaming, after consent suspension and after completion. Check the observed final event and a subsequent read. |
| Deployment | Exercise bare setup, dedicated ports, shared sibling mounts and MSAgent companion. Confirm discovery policy and unrelated routes still work. |

### Validation Contract

tests:
- packages/ai-parrot/tests/test_a2a_v1_models.py
- packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py
- packages/ai-parrot-server/tests/unit/test_a2a_v1_jsonrpc.py
- packages/ai-parrot-server/tests/unit/test_a2a_push_notifications.py
- packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py
- packages/ai-parrot-server/tests/test_a2a_a2ui_dispatch.py
- packages/ai-parrot-server/tests/integration/test_a2a_v1_roundtrip.py
- tests/integrations/test_a2a_config.py
- tests/integrations/test_a2a_startup.py
- tests/integrations/test_msagent_startup.py
- tests/integrations/test_a2a_discovery.py
- packages/ai-parrot-server/tests/unit/test_a2a_resume_trigger.py
- packages/ai-parrot-server/tests/unit/test_a2a_identity.py
- packages/ai-parrot-server/tests/unit/test_a2a_credential_gate.py
- packages/ai-parrot-server/tests/handlers/test_a2a_unverified_caller.py
- packages/ai-parrot/tests/sdd/test_techwiki_check.py
markers: none

### Test Data / Fixtures

Use synthetic principals, runtime-generated credentials, a fake credential provider, an in-memory history spy and event barriers. Migrate authenticated happy paths in the §6 test files. Seed push tests with real owned tasks. Preserve negative tests without authentication. Avoid remote models, real tools, external callbacks and timing sleeps. Existing positive transport tests by themselves cannot prove isolation.

## 5. Acceptance Criteria

- [ ] **AC1** Each operation without valid authentication returns HTTP 401 before body dispatch, SSE headers, task creation or agent/tool execution, including a bare mount.
- [ ] **AC2** An authenticated caller denied by policy receives HTTP 403 with no execution.
- [ ] **AC3** Only designated basic discovery resources remain available anonymously and contain no credentials, private metadata or extended card.
- [ ] **AC4** A dedicated listener defaults to 127.0.0.1 and accepts a different bind address only when explicitly configured with usable authentication.
- [ ] **AC5** Invalid auth configuration prevents the affected integration or companion from registering routes, auth exclusions, discovery entries or listeners while unrelated services remain available.
- [ ] **AC6** Lists, filters, counts and pages contain only the caller's tasks across both bindings.
- [ ] **AC7** A foreign or unowned task is indistinguishable from an absent task on get, continuation, cancel, subscribe and push CRUD, returning HTTP 404 or RPC -32001 without side effects.
- [ ] **AC8** Conflicting push task identifiers return HTTP 400 or RPC -32602 without a notification store call.
- [ ] **AC9** Two verified principals using the same public context observe separate histories across blocking, deferred, streaming and A2UI execution.
- [ ] **AC10** Reusing an explicit or server-generated context as its owner preserves continuity without exposing internal owner keys or consulting unscoped legacy memory.
- [ ] **AC11** Supplied identity claims cannot select another user, credential, suspended interaction, catalog privilege or renderer queue.
- [ ] **AC12** Each terminal state resists all subsequent status, artifact and history writes including late success and failure.
- [ ] **AC13** Authorized cancellation signals only the associated worker, suppresses subsequent output and releases its processing handle when the worker exits.
- [ ] **AC14** Canceling an already terminal owned task returns HTTP 400 or RPC -32002 without changing the saved result.
- [ ] **AC15** A connected stream emits exactly one final status matching the stored terminal outcome and closes without sending buffered output after cancellation.
- [ ] **AC16** The §4 regression suite passes with authenticated success paths on both wire versions and no live provider dependency.
- [ ] **AC17** The §10 migration guide passes `parrot sdd techwiki check` and includes a verification checklist for each external launcher.
- [ ] **AC18** No public symbol, file or dependency is added beyond the §3 interfaces, §6 edit sites and §7 dependencies.

## 6. Codebase Contract

### Verified Imports

| Symbol or contract | Source |
|---|---|
| `parrot.a2a` lazy exports for A2AServer, CallerIdentity and A2ASecurityMiddleware | `packages/ai-parrot/src/parrot/a2a/__init__.py:141`, lines 144 and 151 |
| `parrot.a2a.security.CallerIdentity(BaseModel)`, agent_name, auth_scheme and certificate_fingerprint | `packages/ai-parrot-server/src/parrot/a2a/security.py:120` |
| `JWTAuthenticator.validate_token(self, token: str) -> Optional[CallerIdentity]` currently selects agent_name before sub | `packages/ai-parrot-server/src/parrot/a2a/security.py:1128`, line 1163 |
| `A2ASecurityMiddleware.authenticate(self, request: web.Request) -> Optional[CallerIdentity]` and request identity assignment | `packages/ai-parrot-server/src/parrot/a2a/security.py:1484`, lines 1597 and 1673 |
| `get_request_identity(request: web.Request) -> Optional[CallerIdentity]` reads a2a_identity | `packages/ai-parrot-server/src/parrot/a2a/security.py:2008` |
| `parrot.a2a.models.TaskState`, Message, TaskStatus, Artifact and Task | `packages/ai-parrot/src/parrot/a2a/models.py:34`, lines 238, 313, 362 and 472 |
| `Task.create(cls, context_id: Optional[str] = None) -> "Task"`, working, complete and fail | `packages/ai-parrot/src/parrot/a2a/models.py:483`, lines 490, 494 and 499 |
| TaskNotFoundError and TaskNotCancelableError transport mapping | `packages/ai-parrot/src/parrot/a2a/models.py:910`, line 911 |

### Integration Points

| Component | Existing contract and sites |
|---|---|
| A2AServer | `packages/ai-parrot-server/src/parrot/a2a/server.py:87`, per-instance task dictionary at 188, setup at 234, RPC dispatch at 1862. |
| Registration and execution | `packages/ai-parrot-server/src/parrot/a2a/server.py:899`, background paths at 1300 and 1952, streams at 1367 and 1422. Cover synchronous A2UI at 1286 as well. |
| Identity and memory | `packages/ai-parrot-server/src/parrot/a2a/server.py:636` reads message claims. Network dispatch must use the bound caller throughout lines 523, 728, 832, 965, 1086, 1470, 1582 and 1643. |
| Task and subscription operations | `packages/ai-parrot-server/src/parrot/a2a/server.py:1696` through 1771 and 1968 through 2006. Both cancellation handlers directly assign state. |
| Push operations | `packages/ai-parrot-server/src/parrot/a2a/server.py:1772` and 2013. Enforce ownership before calling create/get/list_for_task/delete in `packages/ai-parrot-server/src/parrot/a2a/push_notifications.py:33`, lines 51, 57, 63. |
| State and output writers | `packages/ai-parrot-server/src/parrot/a2a/server.py:589`, lines 603, 816, 817, 957, 1067, 1073, 1550, 1565, 1595, 1609, 1746 and 1998. Recheck all writers at implementation. |
| IntegrationBotManager | `packages/ai-parrot-integrations/src/parrot/integrations/manager.py:579`, startup at 724, exclusions at 783, auth configuration at 801, dedicated port at 819, shared mount at 842, companion at 1008. |
| A2AAgentConfig | `packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py:10`, security fields at 63, environment fallback at 75, dictionary factory at 94. |

### Does NOT Exist (Anti-Hallucination)

The searches below returned no source match at the base commit. The helpers in §3 are proposed private methods. The existing provider and protocol APIs supply only part of each operation.

- M1 — `_require_a2a_identity` and a callable `A2AServer.add_security`. Use the actual aiohttp middleware, verified at `packages/ai-parrot-server/src/parrot/a2a/security.py:1597`.
- M2 — `_validate_a2a_mount`. Configuration parsing alone does not ensure a usable authenticated mount.
- M3 — `_owned_task`. The current registry stores task objects by ID.
- M4 — `_a2a_session_id`. The current text path passes the external context directly.
- M5 — `_transition_terminal`. The existing fluent methods assign state unconditionally.

### Edit Sites (Blueprint Anchors)

Verified against `829d0dae114f736db190c73e98b3c890dd49f66d` using exact whole-line matches. Recheck before decomposition.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/a2a/models.py` | MODIFY | `class Task:` | `packages/ai-parrot/src/parrot/a2a/models.py:472` | 1 |
| `packages/ai-parrot-server/src/parrot/a2a/server.py` | MODIFY | `class A2AServer:` | `packages/ai-parrot-server/src/parrot/a2a/server.py:87` | 1 |
| `packages/ai-parrot-server/src/parrot/a2a/security.py` | MODIFY | `class CallerIdentity(BaseModel):` | `packages/ai-parrot-server/src/parrot/a2a/security.py:120` | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/manager.py` | MODIFY | `    def _wire_a2a_security(self, app: web.Application, config: Any, base_path: str) -> None:` | `packages/ai-parrot-integrations/src/parrot/integrations/manager.py:579` | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py` | MODIFY | `class A2AAgentConfig:` | `packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py:10` | 1 |
| `packages/ai-parrot/tests/test_a2a_v1_models.py` | MODIFY | `class TestTaskStateV1:` | `packages/ai-parrot/tests/test_a2a_v1_models.py:12` | 1 |
| `packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py` | MODIFY | `def a2a_app(mock_agent):` | `packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py:27` | 1 |
| `packages/ai-parrot-server/tests/unit/test_a2a_v1_jsonrpc.py` | MODIFY | `class TestJsonRpcV1Methods:` | `packages/ai-parrot-server/tests/unit/test_a2a_v1_jsonrpc.py:40` | 1 |
| `packages/ai-parrot-server/tests/unit/test_a2a_push_notifications.py` | MODIFY | `def push_app(mock_agent):` | `packages/ai-parrot-server/tests/unit/test_a2a_push_notifications.py:90` | 1 |
| `packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py` | MODIFY | `def a2a_app(mock_agent: MagicMock) -> web.Application:` | `packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py:28` | 1 |
| `packages/ai-parrot-server/tests/test_a2a_a2ui_dispatch.py` | MODIFY | `async def a2a_client(aiohttp_client, tmp_path):` | `packages/ai-parrot-server/tests/test_a2a_a2ui_dispatch.py:35` | 1 |
| `packages/ai-parrot-server/tests/integration/test_a2a_v1_roundtrip.py` | MODIFY | `class TestV1Roundtrip:` | `packages/ai-parrot-server/tests/integration/test_a2a_v1_roundtrip.py:45` | 1 |
| `tests/integrations/test_a2a_config.py` | MODIFY | `class TestA2AAgentConfigFromDict:` | `tests/integrations/test_a2a_config.py:9` | 1 |
| `tests/integrations/test_a2a_startup.py` | MODIFY | `class TestA2ABotSecurity:` | `tests/integrations/test_a2a_startup.py:127` | 1 |
| `tests/integrations/test_msagent_startup.py` | MODIFY | `class TestMSAgentBotA2ACompanion:` | `tests/integrations/test_msagent_startup.py:189` | 1 |
| `tests/integrations/test_a2a_discovery.py` | MODIFY | `class TestDiscoveryRegistryInitialization:` | `tests/integrations/test_a2a_discovery.py:32` | 1 |
| `packages/ai-parrot-server/tests/unit/test_a2a_resume_trigger.py` | MODIFY | `class TestResumeFromOauthCallback:` | `packages/ai-parrot-server/tests/unit/test_a2a_resume_trigger.py:69` | 1 |
| `wiki/architecture/02-a2a.md` | MODIFY | `# 2. A2A — exposing agents and orchestrators as services` | `wiki/architecture/02-a2a.md:1` | 1 |

## 7. Implementation Notes & Constraints

### Patterns to Follow

Follow the [A2A protocol authorization and task lifecycle requirements](https://a2a-protocol.org/latest/specification/). Preserve both supported spellings of canceled on their respective bindings. Apply authorization at the transport before invoking protocol code. Use the existing provider validation and permission gates. Keep event-loop operations asynchronous and log only sanitized error categories. Never log credentials, raw messages, consent links or scoped owner values.

### Known Risks / Gotchas

- Previously anonymous clients will receive 401. Provision distinct credentials and verify the authenticated path before enabling access. Keep network restrictions in place during rollback. Disable the affected mount if safe service cannot be restored.
- Existing unsigned metadata from connectors cannot authorize delegated use. Verify connector identity support before migration. Never automatically associate anonymous history with a newly authenticated principal.
- Ownership remains process-local with the existing task registry. A different worker or restart can return missing. Use worker affinity where continuity is required. Never infer ownership from supplied IDs on a miss.
- Cooperative cancellation cannot retract delivered chunks, model costs or side effects. Preserve prior evidence and keep cancel semantics scoped to the task.
- Restrict exposed listeners immediately, review usage and logs privately, disable privileged demo tools and rotate credentials where exposure is suspected. Coordinate affected releases, backports and disclosure separately from this document.

### External Dependencies

None added. Use existing aiohttp, Pydantic and standard library facilities. Keep the existing credential broker and notification store.

### Known Shortcuts

No additional shortcuts. The existing process-local task lifetime is unchanged.

## Worktree Strategy

- **Isolation**: per-spec. One restricted feature worktree with task sub-worktrees. Keep source and test artifacts private through coordinated release.
- **Dependencies**: M2 → M1 for guarded setup, M3 → M1 for owner identity, M4 → M1 for trusted caller and M4 → M3 for registered context, M5 → M3 for authorized cancellation.
- **Shared files**: M1, M3, M4 and M5 edit server.py and transport fixtures. Serialize overlapping edits. The core model and mount configuration have separate owners.
- **Exclusive resources**: none. Tests allocate ephemeral loopback ports. No database or lockfile change.
- **Cross-feature dependencies**: none. The separate example release is tracked in §2.

## Decisions

```yaml
schema_version: 1
document_id: transport-lifecycle
entries:
  - id: verified-caller-scope
    statement: Every A2A operation must use a verified caller to scope tasks and conversations.
    relation: requires
    about: [server, integrations]
    targets: [file:packages/ai-parrot-server/src/parrot/a2a/server.py, file:packages/ai-parrot-integrations/src/parrot/integrations/manager.py]
    contradicts: []
    supersedes: []
    rationale: Client-controlled resource identifiers cannot establish authority.
    rejected_alternatives: []
  - id: first-terminal-outcome
    statement: The first terminal task outcome must remain authoritative for stored and streamed results.
    relation: requires
    about: [server]
    targets: [file:packages/ai-parrot/src/parrot/a2a/models.py, file:packages/ai-parrot-server/src/parrot/a2a/server.py]
    contradicts: []
    supersedes: []
    rationale: Delayed worker results must preserve an acknowledged cancellation.
    rejected_alternatives: []
```

## Consequences

<!-- decision-audit: input_digest=sha256:9619056e1a3a188663dbfd906965776cb96969a96c7ce0e57d321d57301cbd22 evaluation_digest=sha256:e5478b387f82bf20e25d472a7c0d267c961d45dba2d16154fb095541556e1e20 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, integrations, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: a2a, authentication, authorization, task-lifecycle
- Targets resolved: 3/3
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
      "integrations",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "a2a",
      "authentication",
      "authorization",
      "task-lifecycle"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:e5478b387f82bf20e25d472a7c0d267c961d45dba2d16154fb095541556e1e20",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:9619056e1a3a188663dbfd906965776cb96969a96c7ce0e57d321d57301cbd22",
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
    "structural_revision": "sha256:9eddd66c9b7e87ac3d97793c44563b65e37fb1100ec7516851e65ed7ccfcc109",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Which callers may execute without authentication? None on network transports. The draft keeps basic discovery public.
- [x] How do we handle repeated context IDs? Namespace them by verified owner and agent.
- [ ] Which supported releases need backports, and what is the target release number? Release engineering owns version and packaging verification.
- [ ] Which deployments need a verified end-user mapping for connectors? Integration owners must identify them before rollout. Deny delegated access until verified.
- [ ] Who owns the separate example patch, coordinated disclosure date and advisory/CVE decision? Maintainers must confirm before closure.

## 9. Design Research Cross-Check

Status: skipped (direct incident analysis supplied the requirements. No accepted brainstorm, proposal or completed intake run was available for independent review.)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

## 10. Documentation

- **Policy**: required
- **Pages**
  - `wiki/architecture/02-a2a.md` — update the hosting matrix, auth configuration through environment variables, identity boundaries, isolated histories, error mappings and migration/rollback checklist. Include separate Python and Gunicorn launcher checks, and describe cancellation limits. Exclude incident details and reproduction data.
- **API modules** — `parrot.a2a.server`, `parrot.a2a.security`, `parrot.a2a.models` and `parrot.integrations.a2a.models`.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-31 | Codex | Private draft for maintainer review |
| 0.2 | 2026-12-31 | Claude | Approved by the maintainer; documentation gate test added to the Validation Contract |
