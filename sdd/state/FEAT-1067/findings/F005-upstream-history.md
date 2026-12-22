---
id: F005
query_id: Q005
type: git_log
intent: "Trace the origin of the two flows and recover source rather than editing minified bundles"
executed_at: 2026-12-21T16:06:49Z
parent_id: null
depth: 0
---

# F005 — Trace the origin of the two flows and recover source rather than editing minified bundles

## Summary

Navigator FEAT-1130 (PR #2645, merged 2026-12-17, cbff3f0a4) introduced C1. FEAT-1137 (PR #2660, merged 2026-12-20, 740f229ad) explicitly chose replacement, removing login-client.ts and swapping createPasswordProvider to createDeviceProvider in TASK-6471 (7b7552a24). Prior source is recoverable from da4afef6a and the parent of 7b7552a24; C2 source and tests exist at Navigator dev. AI-Parrot's request supersedes that replacement decision locally.

## Citations

- path: `/home/jesuslara/proyectos/navigator/navigator-svelte/sdd/proposals/html-dashboards-bearer-auth.proposal.md`
  lines: "184-198"
  symbol: `C1/C2`
  excerpt: |
    C1 basic auth now; C2 after navigator-auth patch.

- path: `/home/jesuslara/proyectos/navigator/navigator-svelte/sdd/specs/html-dashboards-standalone-login.spec.md`
  lines: "50-55,107-118"
  symbol: `FEAT-1130`
  excerpt: |
    BasicAuth and MFA contract.

- path: `/home/jesuslara/proyectos/navigator/navigator-svelte/sdd/specs/html-dashboards-navigator-login.spec.md`
  lines: "52-74,625-628"
  symbol: `FEAT-1137 G1/G6/U3`
  excerpt: |
    Device flow replaces password panel.

- path: `/home/jesuslara/proyectos/navigator/navigator-svelte/sdd/tasks/active/TASK-6471-registration-removal-bundle.md`
  lines: "15-37"
  symbol: `TASK-6471`
  excerpt: |
    Delete login client and register device provider.

- path: `/home/jesuslara/proyectos/navigator/navigator-svelte/src/lib/troc-auth/entry.ts`
  lines: "55-62"
  symbol: `installTrocAuth`
  excerpt: |
    registerStandaloneProvider(createDeviceProvider()).

- path: `/home/jesuslara/proyectos/navigator/navigator-svelte/src/lib/troc-auth/standalone/device-client.ts`
  lines: "156-277"
  symbol: `device client`
  excerpt: |
    Pairing, poll, renew, revoke.
