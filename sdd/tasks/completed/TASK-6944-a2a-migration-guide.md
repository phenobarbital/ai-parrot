# TASK-6944: Documentation — wiki/architecture/02-a2a.md

**Feature**: FEAT-1102 — A2A caller isolation and terminal task integrity
**Spec**: `sdd/specs/transport-lifecycle.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6940, TASK-6943
**Assigned-to**: unassigned

---

## Context

Spec §10 (Documentation, policy `required`). After this feature, an A2A mount without usable authentication is
not registered, every operation needs a verified caller, tasks and conversations are private to that caller,
and cancellation is final. Operators need the hosting matrix, the configuration and a migration and rollback
checklist. The page documents behaviour only.

**Private work.** This feature is under coordinated disclosure (advisory GHSA-chw9-6998-pjgr). Commit only in
this repository; never push to, or open a pull request on, any other remote. The page must contain no incident
detail, no reproduction steps and no statement that earlier versions were exploitable: it describes the new
contract and how to move to it.

---

## Scope

**Ladder**: R7 · reuses `_wire_a2a_security` (`packages/ai-parrot-integrations/src/parrot/integrations/manager.py:579`) · est. 45 LOC of code in module M2; this task adds documentation only

Update `wiki/architecture/02-a2a.md`:

- **Hosting matrix**: standalone aiohttp app, integration-manager shared app, dedicated listener, MSAgent
  companion — for each: where authentication is installed, what happens without it, default bind address.
- **Authentication configuration** through YAML fields and the `{AGENT_NAME}_JWT_SECRET`, `_API_KEY`,
  `_HMAC_SECRET`, `_MTLS_CA_CERT` environment variables; the `host` setting.
- **Identity boundaries**: what identifies a caller per scheme; body claims are not identity; verified
  end-user binding is required for per-user tools.
- **Isolated histories**: same `contextId` from two callers gives two conversations; ownership is process-local.
- **Error mappings**: 401, 403, 404 / -32001, 400 / -32602, 400 / -32002.
- **Cancellation limits**: cooperative; delivered chunks, model cost and side effects are not undone.
- **Migration and rollback checklist**, with separate verification steps for a Python entry-point launcher and
  for a Gunicorn launcher (missing, invalid and valid credentials each).

**NOT in scope**: any code or test file; other wiki pages; the wiki index (the page already exists); the
example application's own repository; changelog or advisory text.

---

## Files to Create / Modify

| File | Action | Purpose |
|---|---|---|
| `wiki/architecture/02-a2a.md` | MODIFY | Hosting matrix, auth configuration, isolation, errors, migration checklist |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

None — documentation only. Symbols the page may name (verify each exists before writing its name):

```python
parrot.a2a.server.A2AServer                         # packages/ai-parrot-server/src/parrot/a2a/server.py
parrot.a2a.security.A2ASecurityMiddleware           # packages/ai-parrot-server/src/parrot/a2a/security.py:1409
parrot.a2a.security.CallerIdentity                  # :120  (principal_subject / principal_issuer from TASK-6936)
parrot.a2a.security.SecurityPolicy                  # :218
parrot.a2a.security.JWTAuthenticator                # :972
parrot.a2a.models.Task / TaskState                  # packages/ai-parrot/src/parrot/a2a/models.py:472 / :34
parrot.integrations.a2a.models.A2AAgentConfig       # packages/ai-parrot-integrations/src/parrot/integrations/a2a/models.py:10  (host from TASK-6938)
```

### Existing Signatures to Use

```text
wiki/architecture/02-a2a.md — current section headings (verified):
  # 2. A2A — exposing agents and orchestrators as services      (line 1)
  ## 2.1 Architecture          ## 2.2 Components        ## 2.3 Discovery — Agent Card
  ## 2.4 HTTP surface          ## 2.5 Streaming         ## 2.6 Orchestration over A2A
  ## 2.7 Authentication        ## 2.8 Reference scripts
```

### Does NOT Exist

- An anonymous or development mode for operations — do not document one.
- `A2AServer.add_security` — hosts install `A2ASecurityMiddleware(...).middleware` on the aiohttp app.
- A persistent or shared task store — ownership and tasks are per process.
- Private helper names (`_owned_task`, `_a2a_session_id`, `_require_a2a_identity`, …) — do not put them in the
  page; describe behaviour.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/architecture/02-a2a.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints

- Follow `sdd/templates/techwiki-page.md` for front matter and section conventions; keep the page's existing
  front matter and heading numbering.
- Every configuration name, default and status code written in the page is checked against the merged code of
  TASK-6936 to TASK-6943 first. If code and this task disagree, the code wins and the difference goes in the
  Completion Note.
- No secrets, no example tokens that look real: use `<generated-secret>` placeholders.

---

## Implementation Blueprint

### Steps (in order)

1. Read the merged `server.py`, `security.py`, `manager.py` and `a2a/models.py` — because the page states
   defaults and status codes that must match them exactly.
2. Rewrite `## 2.7 Authentication` and add the new subsections under it; adjust `## 2.4 HTTP surface` and
   `## 2.5 Streaming` only where a statement became false (anonymous access, cancellation).
3. Run the validation command and fix every finding.

### `wiki/architecture/02-a2a.md` (MODIFY)

```markdown
<!-- occurrences: 1 (verified: grep -c '^## 2.7 Authentication' wiki/architecture/02-a2a.md) -->
<!-- REPLACE the body of `## 2.7 Authentication` up to `## 2.8 Reference scripts` with these subsections: -->

## 2.7 Authentication

Every A2A operation requires a verified caller. Only the basic Agent Card and the directory are public.

### 2.7.1 Hosting matrix

| Hosting mode | Where authentication is installed | Without usable authentication | Bind address |
|---|---|---|---|
| Standalone aiohttp app | <!-- FILL IN: host installs A2ASecurityMiddleware before A2AServer.setup --> | Operations answer 401 | Host's choice |
| Integration manager, shared app | <!-- FILL IN --> | Mount is skipped with a logged error | Shared app listener |
| Integration manager, dedicated port | <!-- FILL IN --> | Mount is skipped | `host`, default `127.0.0.1` |
| MSAgent A2A companion | <!-- FILL IN --> | Companion is skipped; primary bot starts | Shared app listener |

### 2.7.2 Configuration
<!-- FILL IN: YAML fields and environment fallbacks, read from A2AAgentConfig; the `host` setting; what makes
a configuration "unusable" (empty secret, require_auth false, scheme "none"). -->

### 2.7.3 Caller identity and isolation
<!-- FILL IN: per-scheme identity; body claims are not identity; tasks and push configuration are visible only
to their creator; same contextId from two callers → two conversations; process-local ownership and the need
for worker affinity. -->

### 2.7.4 Errors
<!-- FILL IN: table of condition → HTTP status → JSON-RPC code, from the merged handlers. -->

### 2.7.5 Cancellation
<!-- FILL IN: first terminal state wins; cooperative; what is not undone. -->

### 2.7.6 Migration and rollback checklist
<!-- FILL IN: ordered checklist. Must contain two separately titled verification lists —
"Python entry point" and "Gunicorn" — each with three checks: request without credentials (401),
with invalid credentials (401), with valid credentials (200). Then rollback: keep network restrictions,
disable the mount if safe service cannot be restored. Bounded by AC17. -->
```

**Why this shape**: spec §10 lists exactly these topics for this one page, and AC17 requires a verification
checklist per external launcher.

### FILL IN checklist

- [ ] Every `<!-- FILL IN -->` above replaced with text checked against the merged code.
- [ ] Statements in §2.4 and §2.5 that became false are corrected.
- [ ] No incident detail, no reproduction data, no private helper names.

---

## Acceptance Criteria

Covers: AC17

- [ ] `parrot sdd techwiki check --spec sdd/specs/transport-lifecycle.spec.md --root .` passes.
- [ ] The page has a hosting matrix, configuration, identity and isolation, error mapping, cancellation limits
      and a migration/rollback checklist with separate Python and Gunicorn launcher checks.
- [ ] The page contains no incident or reproduction detail.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_techwiki_check.py -q`

The documentation gate itself is `parrot sdd techwiki check --spec sdd/specs/transport-lifecycle.spec.md --root .`
(run it and paste its last line in the Completion Note).

---

## Test Specification

No new test. The documentation gate above is the check.

---

## Agent Instructions

1. Read this file and spec §10.
2. TASK-6940 and TASK-6943 must be merged; read the merged code before writing any default or status code.
3. Edit only `wiki/architecture/02-a2a.md`.
4. Run the documentation gate.
5. Commit only this file: `docs(transport-lifecycle): TASK-6944 — A2A authentication and migration guide`.
6. Do not push to any remote other than this repository's `origin`.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-31
**Notes**: Guide updated. Documentation gate: `Docs: required — ok`.
Reuse Assessment | documentation | existing page | §2.2, §2.4, §2.5, §2.7
Decision | R6 | existing page | edit in place
Close | omitted: none | unverified: the launcher checklists were not executed against a deployment | residual: older
`server.py:<line>` references elsewhere on the page are stale

**Deviations from spec**: none
