# TASK-6738: Authenticated infographic catalogs, generation and download

**Feature**: FEAT-1070 - Standalone AgentTalk Infographic Panel
**Spec**: `sdd/specs/agenttalk-standalone-infographic.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

`AgentTalk._format_infographic_response` (agent.py:4553–4562), `InfographicTalk._handle_templates_get` and `_handle_themes_get` (infographic.py:688,707), `ArtifactDetailView.get` (artifacts.py:291,357). `build_public_html_url` produces `/api/v1/artifacts/public/{signed_token}/{artifact_id}.html` and optional scope query parameters.

## Scope

**Ladder**: R7 · reuses AgentTalk JSON envelope at `packages/ai-parrot-server/src/parrot/handlers/agent.py:4480`, catalog at `packages/ai-parrot-server/src/parrot/handlers/infographic.py:688`, download at `packages/ai-parrot-server/src/parrot/handlers/artifacts.py:291`; parent SDK auth contract. Does NOT Exist `generateStandaloneInfographic` (query: `rg 'generateStandaloneInfographic' packages/ai-parrot-server/ui/src`) · G2–G4 · typed request/response functions and context validation · est. ~150 LOC (module total).

Independent. Uses the merged AgentTalk transport and existing server routes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts` | MODIFY | Shared authenticated fetch |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.ts` | CREATE | Catalog, generation and download contracts |
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.test.ts` | CREATE | Wire-level request and response tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use `AgentTalkError`, `TransportOptions` and `AgentTalkRequest` from `./agenttalk-transport`. Factor an SDK-internal authenticated request factory from `sendAgentTalkTurn` there. It must carry the validated API base for route construction and signed preview validation. Use browser URL, Headers, AbortSignal, Blob, Response and crypto.randomUUID. Tests use describe, it, expect and vi from vitest.

### Existing Signatures to Use

`AgentTalk._format_infographic_response` (agent.py:4553–4562), `InfographicTalk._handle_templates_get` and `_handle_themes_get` (infographic.py:688,707), `ArtifactDetailView.get` (artifacts.py:291,357). `build_public_html_url` produces `/api/v1/artifacts/public/{signed_token}/{artifact_id}.html` and optional scope query parameters.

### Does NOT Exist

No generic authenticated GET/JSON helper exists. `sendAgentTalkTurn` sends a streaming chat POST. There is no separate infographic-generation endpoint in this flow.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.ts",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.test.ts",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts#sendAgentTalkTurn",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts#resolveEndpoint",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts#AgentTalkRequest",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts#TransportOptions",
    "sym:packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts#AgentTalkError"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Extract authentication, cancellation, redirect rejection and status mapping while preserving chat request bytes and the existing SSE consumer. Validate the target before invoking host code or obtaining credentials.
2. Read detailed templates and themes independently from `/api/v1/agents/infographic/{templates,themes}?detailed=true`. Retain each result/error so Automatic stays available.
3. Validate the current descriptors and serialize an allowlist of semantic fields. Follow §2 Generation contract exactly. Resolve signed preview URLs against the configured API origin and match the artifact ID to the encoded route segment.
4. Download canonical nonempty text/html bytes from the owner route. Verify request/abort behavior with a fake adapter and rerun the existing transport regressions.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts` (MODIFY)

Anchor `export async function sendAgentTalkTurn(` at `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-transport.ts:571`, occurrences: 1 (exact-line match).

```ts
// Preserve sendAgentTalkTurn(options, turn, signal, onEvent, onActivity).
// Introduce the internal request contract here; do not re-export it in the IIFE.
export interface AuthenticatedRequest {
  readonly apiBase: URL;
  send(url: URL, init: RequestInit, signal: AbortSignal): Promise<Response>;
}
/** Bind the parent's validated origin, credentials and error policy. */
export function authenticatedRequest(options: TransportOptions): AuthenticatedRequest {
  // FILL IN: extract shared fetch from sendAgentTalkTurn, keeping chat SSE/body construction there.
}
```

**Why**: Shared authenticated fetch must use the existing entry point to preserve callers.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.ts` (CREATE)

```ts
import type { AuthenticatedRequest } from "./agenttalk-transport";

export interface InfographicWidget {
  id: string;
  title: string;
  dataset?: string;
  metrics?: readonly string[];
  dimensions?: readonly string[];
  context?: string;
  selectionControl?: HTMLInputElement;
}
export interface InfographicConfig {
  title: string;
  template: string | null;
  theme: string | null;
  language: string;
  instructions: string;
}
export interface InfographicArtifact {
  artifactId: string;
  sessionId: string;
  htmlUrl: URL;
  template?: string;
  theme?: string;
}
type CatalogChoice = { name: string; description?: string };
type CatalogResult = { choices: readonly CatalogChoice[]; failed: boolean };
export type InfographicCatalogs = { templates: CatalogResult; themes: CatalogResult };

/** Read both configured catalogs, preserving an independently usable result for each. */
export async function loadInfographicCatalogs(request: AuthenticatedRequest, signal: AbortSignal): Promise<InfographicCatalogs> {
  // FILL IN: GET both detailed lists, validate each entry and propagate cancellation.
}
/** Generate one persisted artifact for the selected semantic descriptors. */
export async function generateStandaloneInfographic(request: AuthenticatedRequest, agent: string, sessionId: string,
  widgets: readonly InfographicWidget[], context: string, config: InfographicConfig, signal: AbortSignal): Promise<InfographicArtifact> {
  // FILL IN: §2 JSON fields and URL checks. Do not copy selectionControl or html_inline.
}
/** Return validated canonical document bytes from the authenticated owner route. */
export async function downloadInfographicHtml(request: AuthenticatedRequest, agent: string, artifact: InfographicArtifact,
  signal: AbortSignal): Promise<Blob> {
  // FILL IN: encode route and query, validate MIME and nonempty body after abort-aware read.
}
```

**Why**: Catalog, generation and download contracts belongs in this declared deliverable.

### `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-infographic-api.test.ts` (CREATE)

```ts
import { describe, expect, it, vi } from "vitest";
import { downloadInfographicHtml, generateStandaloneInfographic, loadInfographicCatalogs } from "./agenttalk-infographic-api";
import { authenticatedRequest } from "./agenttalk-transport";

describe("standalone infographic requests", () => {
  it("preserves independent catalog outcomes", async () => { /* FILL IN: malformed themes with valid templates */ });
  it("posts only selected semantic data and verifies both envelope variants", async () => { /* FILL IN: inspect URL, body, identity and origin */ });
  it("aborts pending authenticated work and rejects redirects and invalid downloads", async () => { /* FILL IN: AC5–6 */ });
});
```

**Why**: Wire-level request and response tests belongs in this declared deliverable.

### FILL IN checklist

- [ ] AC2–3: current session, new message ID, selected descriptors and latest context only. Each manual submit generates exactly one nonstreaming JSON POST.
- [ ] AC4–5: both inline and URL-only envelopes require a matching signed route and server session. Malformed envelopes, wrong origin/route, identity mismatch, redirects, expired auth and non-HTML or empty downloads give sanitized errors.
- [ ] AC6: abort applies to token acquisition, fetch and body reading. Existing chat transport still passes its suite.

## Acceptance Criteria

- [ ] AC2–3: current session, new message ID, selected descriptors and latest context only. Each manual submit generates exactly one nonstreaming JSON POST.
- [ ] AC4–5: both inline and URL-only envelopes require a matching signed route and server session. Malformed envelopes, wrong origin/route, identity mismatch, redirects, expired auth and non-HTML or empty downloads give sanitized errors.
- [ ] AC6: abort applies to token acquisition, fetch and body reading. Existing chat transport still passes its suite.

## Validation Commands

- `vitest run src/lib/sdk/agenttalk-infographic-api.test.ts src/lib/sdk/agenttalk-transport.test.ts`

## Test Specification

Use an abort-aware fake transport, two selected widgets and a third excluded widget. Inspect outbound headers/body, signed route matching and exact download bytes. Exercise AC3–6 failure paths as well as both envelope variants.

## Completion Note

- Task: TASK-6738
- Feature: agenttalk-standalone-infographic
- Implementation SHA: 5c23a68b324cdf1690a1fafcaa4b69f580adea7a
- Closed at (UTC): 2026-12-22T03:17:30+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 259s · Tokens: 164036 |
