---
schema_version: 1
feature_id: FEAT-1069
spec_path: sdd/specs/standalone-html-auth-sdk.spec.md
policy: required
targets:
  browser:
    kind: browser
    profile: minimal
    startup_timeout_s: 30
    shutdown_timeout_s: 10
    options: {}
scenarios:
  - id: auth-sdk-local-and-embedded
    tier: deterministic
    target_ids: [browser]
    required: true
    node_ids:
      - packages/ai-parrot-server/tests/e2e/test_auth_sdk.py::test_auth_sdk_local_and_embedded
    timeout_s: 240
    prerequisites: []
    assertions:
      - Real built SDK renders both C1 and C2 for downloaded and embedded HTML with credential-free CORS against the isolated fixture.
      - BasicAuth and MFA, generic device, simulated ADFS and Azure verify and obtain the same original pairing token through polling.
      - Explicit consent, cancellation, generation fence, exact parent trust and origin scoping prevent unauthorized token delivery.
      - Real HTTP AgentTalk SSE fixture returns permitted data and denies unauthorized agents without leaking bearer credentials or replaying a chat POST.
  - id: auth-sdk-native-login
    tier: deterministic
    target_ids: [browser]
    required: true
    node_ids:
      - packages/ai-parrot-server/tests/e2e/test_auth_sdk.py::test_auth_sdk_native_login
    timeout_s: 240
    prerequisites: []
    assertions:
      - Actual native SPA login against owned HTTP protocol fixture supports BasicAuth/MFA and device initiation and approval continuation.
      - Azure and ADFS use allowed verification links and do not recursively pair on the approval tab.
      - Validated userinfo envelope, native session expiry, refresh and logout preserve existing scope and authorized navigation; denied admin scope stays denied.
      - Invalid or duplicate user code, redirect and disabled provider inputs fail closed.
run_timeout_s: 600
---

# FEAT-1069 — Authentication SDK deterministic E2E plan

Node IDs frozen in TASK-6723. The tests own the local HTTP fixture and use the existing isolated browser adapter. No external tenant, Microsoft provider, Redis production service or live LLM is required. Test actual built SDK and native SPA; a missing browser/build prerequisite yields BLOCKED. Live Microsoft Azure/ADFS deployment testing remains a separate opt-in check and is not deterministic evidence. User confirmed the earlier local dashboard's AgentTalk access; rerun the migrated SDK coverage.
