# TASK-6724: Documentation — standalone-html-auth-sdk and admin-ui

**Feature**: FEAT-1069 — Standalone HTML authentication SDK and federated device login
**Spec**: `sdd/specs/standalone-html-auth-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6712, TASK-6713, TASK-6714, TASK-6715, TASK-6716, TASK-6717, TASK-6718, TASK-6719, TASK-6720, TASK-6721, TASK-6722, TASK-6723
**Assigned-to**: unassigned

---

## Context

Implements module M8 of the approved specification. Documentation — standalone-html-auth-sdk and admin-ui contributes to the single SDK and native login. Read the spec's full §2 protocol contracts and §3 M8 skeleton; ten upstream findings are in sdd/state/FEAT-1067.

## Scope

**Ladder**: R7 · reuses Existing guide wiki/server/admin-ui.md:43; upstream federated device guide. Does NOT Exist SDK guide (query: rg --files wiki/server -g standalone-html-auth-sdk.md) · est. ~120 LOC for M8 total (task owns the subset below).

- Use techwiki-page.md template and actual implemented API/config; document all settings, release/browser requirements and C1/C2 selection.
- Reference user's working local HTML baseline and real deployment verification without claiming new test results.
- Link native admin UI guide and include standalone/iframe examples.

**NOT in scope**: other modules, external provider server internals, AgentTalk widget implementation or any undeclared file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/standalone-html-auth-sdk.md` | CREATE | New SDK and deployment guide |
| `wiki/server/admin-ui.md` | MODIFY | Update native C1/MFA and C2/SSO sign-in, SDK link |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

- No new dependency import; reuse existing imports at declared edit sites. Verify any symbol required by the blueprint.

### Existing Signatures to Use

- `wiki/server/admin-ui.md:43` — Auth model heading. Verified line: `## Auth model`.
- `sdd/templates/techwiki-page.md:1` — authored wiki page template. Verified line: `---`.
- `wiki/server/admin-ui.md:43` — existing edit anchor `## Auth model`. Exact full-line occurrence count 1.

### Does NOT Exist

- The M8 remainder is absent on reviewed base: SDK guide (query: rg --files wiki/server -g standalone-html-auth-sdk.md)
- No independent AI-Parrot token relay, private upstream credential API or automatic elevated device session is declared. Do not invent them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/server/standalone-html-auth-sdk.md",
      "action": "CREATE"
    },
    {
      "path": "wiki/server/admin-ui.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

- Follow the verified upstream source and project conventions (Svelte 5, strict TypeScript, aiohttp, navconfig, black/ruff for Python). No new dependencies except the specified navigator-auth lower bound update.
- The source/typed recovery is the reference, generated bundles and local saved examples are inputs. Do not overwrite them.

## Implementation Blueprint

### Steps (in order)
1. Use techwiki-page.md template and actual implemented API/config; document all settings, release/browser requirements and C1/C2 selection. — this implements the bounded contract in §2 and M8.
2. Reference user's working local HTML baseline and real deployment verification without claiming new test results. — this implements the bounded contract in §2 and M8.
3. Link native admin UI guide and include standalone/iframe examples. — this implements the bounded contract in §2 and M8.

### `wiki/server/standalone-html-auth-sdk.md` (CREATE)
```markdown
# Standalone HTML authentication SDK

## Purpose
<!-- FILL IN: one AI-Parrot-owned classic script; both C1/C2 and enabled SSO options. -->

## Usage
<!-- FILL IN: actual script URL/data attributes, configure/ready/getAccessToken/http/agent/query/signOut, embedded example. -->

## Deployment and configuration
<!-- FILL IN: supported navigator-auth release, managed migrations, public client grant/scope, ADFS/Azure callback and Redis, CORS/browser matrix. -->

## Lifecycle and failure recovery
<!-- FILL IN: MFA, PKCE/poll/refresh/revoke, consent, native approval, origin restriction, troubleshooting. -->
```
**Why this shape**: New SDK and deployment guide. Preserve the exact contract in §2 and M8; implement only the marked logic and its tests.

### `wiki/server/admin-ui.md` (MODIFY)
Anchor: `## Auth model` — `wiki/server/admin-ui.md:43`; exact full-line occurrences: 1 (verified grep -cxF). Recheck before writing.
```markdown
<!-- FILL IN: extend existing Auth model section with native MFA, optional device client profile, verification continuation and provider choices; distinguish ordinary native session and device lifecycle, link to standalone guide. -->
```
**Why this shape**: Update native C1/MFA and C2/SSO sign-in, SDK link. Preserve the exact contract in §2 and M8; implement only the marked logic and its tests.

### FILL IN checklist

- [ ] `wiki/server/standalone-html-auth-sdk.md` — complete new sdk and deployment guide, bounded by the criteria below; verify fresh anchors.
- [ ] `wiki/server/admin-ui.md` — complete update native c1/mfa and c2/sso sign-in, sdk link, bounded by the criteria below; verify fresh anchors.

## Acceptance Criteria

- [ ] AC7 deployment and copyable usage documented.
- [ ] AC13 exact required wiki pages exist and spec-scoped techwiki check passes.
- [ ] All declared targeted validation passes; project lint/format appropriate to changed language; no unfinished implementation markers.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/standalone-html-auth-sdk.spec.md --root .`

## Test Specification

- AC7 deployment and copyable usage documented.
- AC13 exact required wiki pages exist and spec-scoped techwiki check passes.
- Use isolated fake responses and deterministic clocks; do not make real LLM or Microsoft calls in unit/fixture tests.

## Agent Instructions

- Use the feature worktree, reverify contracts, read approved spec, ensure dependencies are done, and write only the declared paths. Preserve other task edits and existing sibling SDK work.
- Run targeted validation; save logs under artifacts/logs as configured. Commit only task implementation files, then use parrot sdd task finalize with actual completion evidence.

## Completion Note


- Task: TASK-6724
- Feature: standalone-html-auth-sdk
- Implementation SHA: 4fd79907e875fe6e8075392acd716101a86589ca
- Closed at (UTC): 2026-12-22T01:03:57+00:00
- Fix commits: 8c98eb64dbe434e2db866a1334c1326cbcc64a9c

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:714058ec461b9ddcf840fbfe |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 298s · Tokens: n/a |
| validation_note | Task tier green. Merge tier ended failed only through engine bug issue:5cf64e39d52b; its e2e verdict is 2 passed and the docs check ok. |
