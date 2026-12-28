# TASK-6702: Standalone AgentTalk transport and response parser

**Feature**: FEAT-1068 — Standalone AgentTalk JavaScript SDK
**Spec**: `sdd/specs/agenttalk-standalone-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement M1, spec §§2–4. The plain browser client must interoperate with AgentTalk without SPA state.

## Scope

**Ladder**: R7 · reuses HTTP SSE contract at packages/ai-parrot-server/src/parrot/handlers/agent.py:3904; baseline vcStream; browser Fetch and TextDecoder; consumeAgentTalkResponse absent · est. ~220 LOC

- Implement strict endpoint validation, encoded agent segment, explicit query/context, output_format=json, session_id, stream=true, stream_format=sse, message_id.
- Use same-origin credentials, redirect error, mutually exclusive host request or token callback. Map failures without secrets and avoid automatic replay.
- Parse byte-fragmented UTF-8/CRLF, multiline data, comments and heartbeats; require message and done; handle JSON and NUL chunks/trailers, auth_required and malformed/unfinished errors. Clean readers and signal paths.
- Capture the existing local reference behavior: one random session per conversation, context callback evaluated each turn, reset aborts previous controller; post SSE request and update text progressively. No report-specific data or HTML is needed.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts` | CREATE | Independent transport |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.test.ts` | CREATE | Synthetic response and request tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Browser Fetch, Response, RequestInit, AbortSignal, TextDecoder, URL, crypto; Vitest describe, it, expect, vi (declared vitest).

### Existing Signatures to Use

packages/ai-parrot-server/src/parrot/handlers/agent.py:2379 async def post(self); :3904–3908 SSE order chunk/tool_event → message → optional auth_required/suggestions → done; :3846 auth trailer; :4075,4104,4128 final and failure. Existing legacy stream at packages/ai-parrot-server/ui/src/lib/api/stream.ts:179 is SPA coupled.

### Does NOT Exist

consumeAgentTalkResponse and sendAgentTalkTurn are new SDK functions.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.test.ts",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post"
  ]
}
```

## Implementation Notes

- Follow spec §2–4 exact interfaces, §6 anchors, and §7 patterns.
- Independent browser transport and existing AgentTalk handler; no prerequisite file.
- Verify all imports before implementation and finish every blueprint gap.

## Implementation Blueprint

### Steps (in order)

1. Implement strict endpoint validation, encoded agent segment, explicit query/context, output_format=json, session_id, stream=true, stream_format=sse, message_id. — implement the corresponding spec contract and preserve existing consumers.
2. Use same-origin credentials, redirect error, mutually exclusive host request or token callback. Map failures without secrets and avoid automatic replay. — implement the corresponding spec contract and preserve existing consumers.
3. Parse byte-fragmented UTF-8/CRLF, multiline data, comments and heartbeats; require message and done; handle JSON and NUL chunks/trailers, auth_required and malformed/unfinished errors. Clean readers and signal paths. — implement the corresponding spec contract and preserve existing consumers.
4. Capture the existing local reference behavior: one random session per conversation, context callback evaluated each turn, reset aborts previous controller; post SSE request and update text progressively. No report-specific data or HTML is needed. — implement the corresponding spec contract and preserve existing consumers.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts` (CREATE)

```ts
/** Transport callback used for host-owned authenticated requests. */
type AgentTalkRequest = (url: string, init: RequestInit) => Promise<Response>;
type TransportOptions = {
  apiBase: string;
  agent: string;
  request?: AgentTalkRequest;
  getAccessToken?: () => Promise<string | null>;
};
type ChatTurn = { query: string; session_id: string; message_id: string };
// FILL IN: internal AgentTalkStreamEvent union and AgentTalkResult
// according to §2 transport contract and server envelopes.
/** Read authenticated response frames; validate terminal state and release reader. */
export async function consumeAgentTalkResponse(response: Response, signal: AbortSignal,
  onEvent: (event: AgentTalkStreamEvent) => void, onActivity: () => void): Promise<AgentTalkResult> {
  // FILL IN: status, byte reader, framing and terminal validation; AC4–5.
}
/** Send one validated turn; safe errors contain status/category only. */
export async function sendAgentTalkTurn(options: TransportOptions, turn: ChatTurn,
  signal: AbortSignal, onEvent: (event: AgentTalkStreamEvent) => void,
  onActivity: () => void): Promise<AgentTalkResult> {
  // FILL IN: validate URL/auth, construct JSON POST, delegate parser; AC4–5.
}
```

**Why** — Independent transport; implement the bounded scope and acceptance criteria above.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.test.ts` (CREATE)

```ts
import { describe, it, expect, vi } from "vitest";
import { consumeAgentTalkResponse, sendAgentTalkTurn } from "./agenttalk-transport";
describe("AgentTalk transport", () => {
  // FILL IN: synthetic bytewise streams, HTTP and abort-aware fetch doubles.
});
```

**Why** — Synthetic response and request tests; implement the bounded scope and acceptance criteria above.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts` — complete independent transport and relevant acceptance criteria.
- [ ] `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.test.ts` — complete synthetic response and request tests and relevant acceptance criteria.

## Acceptance Criteria

- [ ] AC4: incremental events, final envelope, session metadata, suggestions and partial result on failure are represented correctly.
- [ ] AC5: validated endpoint, request/auth modes, HTTP mapping, no leaked token or automatic replay.
- [ ] All M1 unit scenarios in spec §4 pass, including auth trailer after message, EOF without done, empty output, redirect and abort.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-transport.test.ts`

## Test Specification

Byte-by-byte UTF-8 and CRLF, multiple data lines, heartbeat activity, tool events, malformed known frames, ignored unknown frames, final-message/done order, JSON and legacy errors, safe error categories, endpoint encoding, credentials, status and cancellation.

## Agent Instructions

1. Work in the feature worktree and read the complete spec.
2. Check dependency status, refresh verified contracts and anchors, update task status per SDD workflow.
3. Implement declared files only, complete every blueprint gap, run validation and record evidence in artifacts/logs.
4. Commit scoped changes and close with `parrot sdd task close TASK-6702 agenttalk-standalone-sdk verified`.

## Completion Note


- Task: TASK-6702
- Feature: agenttalk-standalone-sdk
- Implementation SHA: 26c555ef971456d4bbebfb7a1e87a1757ba249a5
- Closed at (UTC): 2026-12-21T22:45:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | Content originates from attempt 1, carried by reviewed adopt handoffs; no code corrections. Earlier attempts failed on engine gate bugs (vitest cwd, issue:858c9dfd610c). a3 hold left unresolved (issue:ff530fb146a7). |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 5 · Duration: n/a · Tokens: n/a |
