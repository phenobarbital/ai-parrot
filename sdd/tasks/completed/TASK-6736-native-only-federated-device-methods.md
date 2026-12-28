# TASK-6736: Offer Azure/ADFS device sign-in on native-only deployments

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6716, TASK-6722
**Assigned-to**: unassigned
**Discovered-from**: `issue:d9a609038be2`

---

## Context

With only `PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID` set, the public config never advertised `azure`/`adfs`, so native
login offered generic device sign-in only. The server is one of two causes: `resolveAuthConfig` also drops every C2
method when there is no standalone client, so `Login.svelte` would hide the choices, and refuse
`provider=azure|adfs` approval links, even with the server fixed.

## Scope

- Advertise enabled upstream providers when either device profile is available; `device` stays tied to the standalone one.
- Native login reads federated availability from the server's advertised methods, for initiation and approval links.

**NOT in scope**: the config document's keys, `resolveAuthConfig`, the standalone SDK, documentation (TASK-6724).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/server/ui/serving.py` | MODIFY | `_auth_sdk_methods` considers the native profile |
| `packages/ai-parrot-server/tests/test_auth_sdk_serving.py` | MODIFY | Native-only capability cases |
| `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.svelte` | MODIFY | `offered` prop drives the federated choices |
| `packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.test.ts` | MODIFY | Fixture for the new prop |
| `packages/ai-parrot-server/ui/src/pages/Login.svelte` | MODIFY | Keep the advertised methods and use them |
| `packages/ai-parrot-server/ui/src/pages/Login.test.ts` | MODIFY | Native-only initiation and approval regressions |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- `import type { AuthMethod, ResolvedAuthConfig } from "$lib/auth-sdk/types";` — `packages/ai-parrot-server/ui/src/pages/Login.svelte` module script.

### Existing Signatures to Use

- `_auth_sdk_methods(app, standalone) -> list[str]` — `packages/ai-parrot-server/src/parrot/server/ui/serving.py`; gains a `native` parameter.
- `parseDeviceApproval(search: string, methods: AuthMethod[]): DeviceApproval | null` — `packages/ai-parrot-server/ui/src/pages/Login.svelte`.

### Does NOT Exist

- No separate federated-availability key in `PublicAuthConfig`; do not add one.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/server/ui/serving.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_auth_sdk_serving.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.svelte",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/components/auth/DeviceSignIn.test.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/pages/Login.svelte",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/pages/Login.test.ts",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#_auth_sdk_methods"
  ]
}
```

## Acceptance Criteria

- [x] Native-only config advertises exactly the enabled and installed upstream providers, never `device`.
- [x] Native login offers those providers and accepts their approval links without a standalone client.
- [x] Neither profile configured: no federated method is advertised.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/test_auth_sdk_serving.py`
- `vitest run src/pages/Login.test.ts src/lib/components/auth/DeviceSignIn.test.ts`

## Completion Note

**Completed by**: /sdd-fix session (Claude Opus 5.6)
**Implementation**: 4d46cac64e35f9d20b884189d2e02e21bd763bdb

- The server now advertises enabled upstream providers when either device profile is available. The config document's
  keys and `resolveAuthConfig` are unchanged.
- Native login passes the advertised methods to `DeviceSignIn` and to `parseDeviceApproval`.
- Side effect: on a native-only server, a standalone page that sets its own `deviceClientId` can now offer Azure/ADFS,
  because the server really serves them.

**Validation**: full UI vitest suite 856 passed; `test_auth_sdk_serving.py` + `test_admin_ui_serving.py` 56 passed.
The login regressions failed before the `Login.svelte` edit. Lint residual `serving.py:626` (ASYNC240) predates this task.
Not run: the e2e scenarios, which TASK-6723 was still writing.
