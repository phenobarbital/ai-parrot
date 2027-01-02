---
jira: NAV-11127
type: feature
base_branch: dev
projects: [ai-parrot-server]
tags: [e2e, testing, fuzzing, admin-ui, bombadil]
docs:
  policy: required
  pages: [wiki/bots/testing/property-tester-ui.md]
---

# Feature Specification: Advisory property testing for the Admin UI

**Feature ID**: FEAT-1114
**Date**: 2027-01-02
**Author**: Jesus Lara
**Status**: draft
**Target version**: unassigned (development and CI tooling)
**Source**: Bombadil UI fuzzing brainstorm, 2026-12-31, Option A with the operator's Option D fallback.

---

## 1. Motivation & Business Requirements

### Problem Statement

FEAT-581 checks one hand-written browser path between `/admin/` and `/login` for console errors and
5xx responses. The exploratory agent spends model tokens and depends on a human to promote findings.
Neither routinely tries unexpected sequences of otherwise valid clicks, typing, back and reload.
Admin UI contributors need inexpensive feedback when those sequences leave a blank view, expose a
protected page, strand a spinner or cause an exception.

### Goals

1. Measure Chromium provisioning and real authenticated UI access first. Record all six experiments
   before adopting Bombadil. If S1 or S3 fails, stop Option A and move the design to Option D.
2. Offer one explicitly selected pytest node against disposable, supervised fixtures with zero
   provider calls. Bound the lifetime of every child, including the browser Bombadil launches.
3. Check a small set of UI properties and safe actions in English, with explicit controls for noise.
4. Give maintainers a private replay trace and a sanitized nightly report. Keep random exploration
   advisory and completely outside deterministic plans, verdicts and `/sdd-done`.

### Non-Goals (explicitly out of scope)

- No production targets, provider keys, application auth changes, automatic issue filing, runtime
  dependency, new target kind, runner, plan schema change or gate evidence.
- Option D (Python Playwright + Hypothesis over one Obscura connection) is the alternative design
  if S1 or S3 fails. Do not build both or switch engines automatically during a run.
- Deferred: `e2e-fuzz-tier` (Option B) — justified once nightly data shows a
  low false-positive rate and faithful `--reproduce` against the fixture backend.
- Deferred: `e2e-ui-tester-properties` (Option C) — justified once the baseline
  spec is stable enough to serve as the pattern the agent imitates.
- Deferred: `terminal-ui-fuzz` (`bombadil terminal test`) — marked
  EXPERIMENTAL upstream; justified only if a `parrot` TUI exists to test.
- Deferred: `antithesis-hosted-runs` — deterministic hypervisor reproduction
  lives in Antithesis' separate commercial platform; justified only by a
  violation class that cannot be reproduced locally.

The terminal maturity label above is historical brainstorm wording. The
[v0.9.0 release notes](https://github.com/antithesishq/bombadil/releases/tag/v0.9.0)
remove that label. Terminal testing remains out of scope.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:12c7c7af73b88baa826fb4ce3fe82266f4f4c62c493a6a7b4c005d77cda6d106 evaluation_digest=sha256:cf0219b1c7d1be9e0feb0757b8f708bc28af8b592e186a2d2f47fcffd44afcb0 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Option A.** One pytest node starts the minimal backend and preview through the existing supervisor.
Bombadil launches its own headless Chromium. Its browser command has no documented seed, and replay
can diverge. A finding is a lead for human triage. Only a separately reviewed, repeatable regression
test can become deterministic evidence.

**Feasibility comes first.** Before committing to the integration, record S1–S6 on a fixed revision
using an explicitly provisioned development environment and an isolated CI trial. Record tool versions,
platform, observed outcomes and sanitized timings in the §10 page. No browser or binary was run during
specification. Require permission before downloading the new tools.

1. Prove S1 and S3 before building the lane. S1 requires local and Ubuntu headless startup and
   cleanup without implicit downloads. S3 requires both an authorized browser request to the owned
   fixture and a rendered protected view in that browser. A successful Python cookie round trip
   alone fails this test. Logged-out exploration is useful as a control only.
2. If either is infeasible, stop A, record the result and revise this spec for D before proceeding.
   D uses a Python Playwright driver and Hypothesis state machine on one Obscura CDP connection,
   restricted to public pages if necessary. No silent downgrade to anonymous coverage.
3. S2 is comparative only. S4 must validate the proposed actions, property API, actual export schema
   and safe evidence policy. S5 and S6 inform triage and time budgets. The suggested replay rate and
   duration are measurements, never merge thresholds.

The [upstream browser manual](https://antithesishq.github.io/bombadil/browser/bombadil-manual.txt)
describes `bombadil browser test` for the brainstorm's `bombadil test`. It writes one binary trace.
Use `bombadil trace --json` to derive JSON lines. Verify this command set and actual fields against
the selected release during S1/S4. Avoid assuming a short alias or replaying a JSON export.

### Component Diagram

```text
explicit local invocation                 scheduled CI after deterministic
                   \                         /
                    pytest -m fuzz (one node)
                         |-- supervisor -> minimal botmanager -> private Redis
                         |              -> Vite preview built for this backend
                         |-- bounded process group -> Bombadil -> Chromium
                         |                             |
                         |                       private trace
                         +-- checked export -> sanitized summary and safe attachments
```

### Integration Points

| Existing component | Integration | Boundary |
|---|---|---|
| pytest suite hook and marker registries | Extend | Require both opt-ins before constructing fixtures. |
| FEAT-581 supervisor and adapters | Reuse unchanged | Select only `botmanager` and `ui`. Use each run's own endpoints. |
| UI package | Extend development tooling | Store specs under `ui/bombadil/` outside the app entry graph. Exclude from Vitest. |
| Makefile | Add explicit install target and help | Follow the Obscura install directory convention. |
| Nightly workflow | Add independent advisory job and update structural tests | No reverse dependency, PR trigger, live secret or plan edits. |
| Human triage | Read sanitized report | Classify as regression, property refinement or documented exclusion. |

### Data Models

No persistent schema or new public model. Keep a private run directory (0700) outside the upload
tree. Treat native traces, exported records, screenshots, child output and session material as
sensitive. Derive a separate report under `artifacts/logs/ui-fuzz/<run-id>/public/`. A sanitized
`trace.jsonl` record contains only an integer step index, normalized fixture URL without user info,
query or fragment, known property identifiers, and an optional relative screenshot name.
Reject malformed, oversized or escaping entries. The summary distinguishes `passed`, `failed`,
`blocked` and `error` independently of pytest's process exit code. Record evidence failures separately.

### New Public Interfaces

- `make install-bombadil` with `BOMBADIL_VERSION` and `BOMBADIL_INSTALL_DIR` overrides.
- `PARROT_TEST_E2E=1 PARROT_TEST_FUZZ=1 pytest -m fuzz packages/ai-parrot-server/tests/e2e/test_ui_fuzz.py`.
- From the UI package, against a currently owned fixture only, the manual equivalent is
  `bombadil browser test <preview>/admin/home bombadil/admin.spec.ts --headless --exit-on-violation --time-limit 60s --output-path <private>/trace.bin`.
  Use the S3-proven setup for authenticated runs. The wrapper accepts no URL override.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Provisioning and spike record | R7 | Installer pattern at `Makefile:361`. No declared browser property engine or platform equivalent. Does NOT Exist `install-bombadil` (query: `rg -i bombadil Makefile`). | Goal 1, AC1–AC4 | Pinned bombadil install recipe, help and operating guide | ~32 |
| M2: Opt-in node and evidence | R7 | `packages/ai-parrot-server/tests/e2e/conftest.py:43` supplies targets. asyncio handles processes only. Does NOT Exist `test_ui_fuzz` (query: `rg -i bombadil packages/ai-parrot-server/tests`). | Goal 2, AC4–AC12 | Test-only orchestration, bounded export and harness tests | ~8 |
| M3: Admin UI properties | R7 | Vitest and DOM alone lack the engine's temporal semantics and action contracts. Does NOT Exist `@antithesishq/bombadil` (query: `rg -i bombadil packages/ai-parrot-server/ui/package.json`). | Goal 3, AC4, AC13–AC15 | Test-only TypeScript exports and dev configuration | ~4 |
| M4: Nightly job | R7 | Existing setup at `.github/workflows/e2e.yml:33` lacks an isolated scheduled invocation and sanitized upload. Does NOT Exist `fuzz` (query: `rg -i fuzz .github/workflows/e2e.yml`). | Goal 4, AC4, AC16–AC19 | Job and structural test updates | ~55 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 4 · deferred 4 · est. new LOC 99

Estimates exclude tests, documentation and generated lockfile changes. Most work in M2 and M3
is test code. No new runtime library or public Python API is needed.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | Explicit install only, path, platform and pin checks below | S1 and S3 require observed feasibility. |
| M2 | no | One marked async test, four outcomes, private export | Authentication and trace safety depend on S3/S4. |
| M3 | no | One test module, protected and logged-out controls | S4 must verify exports and selectors. |
| M4 | yes after spike review | Fixed job key, trigger, command, upload path and assertions below | Provisioning details must first be recorded in M1. |

### Module 1: Explicit provisioning and feasibility record

- **Path**: `Makefile`, `wiki/bots/testing/property-tester-ui.md`
- **Depends on**: an authorized spike environment. No changes to the existing installer.
- **Responsibility**: Record the experiment outcomes first. On adoption expose a phony target with
  help text. Default to the reviewed exact tag (candidate `v0.9.0`) and `$(HOME)/.local/bin`.
  Validate the requested tag and platform before network I/O. Use the official matching release
  asset, verify integrity against reviewed release metadata and check the staged executable's
  version before replacing an installation. Fail without changing a working installation.
- **Interface Skeleton**:
  ```make
  # Install only on explicit request. Reject unsupported hosts, bad pins and failed verification.
  # verified: Makefile:42, Makefile:43, Makefile:361, Makefile:1142
  install-bombadil:
  ```
  The guide's contract is §10. Record the exact compatible binary and npm versions together.

### Module 2: Opt-in execution, authentication and evidence

- **Path**: `pytest.ini`, `packages/ai-parrot-server/pyproject.toml`, `packages/ai-parrot-server/tests/e2e/conftest.py`, `packages/ai-parrot-server/tests/e2e/test_ui_fuzz.py`, `packages/ai-parrot-server/tests/unit/e2e/test_fixture_opt_in.py`, `packages/ai-parrot-server/tests/unit/test_ui_fuzz_harness.py`
- **Depends on**: M1's verified binary contract. Use M3's agreed path at execution time.
- **Interface Skeleton**:
  ```python
  # verified: packages/ai-parrot-server/tests/e2e/conftest.py:19
  def pytest_runtest_setup(item: pytest.Item) -> None:
      """Skip fuzz before fixtures unless both flags equal '1'. Preserve all other selection."""

  # New node marked e2e and fuzz. Factory verified: packages/ai-parrot-server/tests/e2e/conftest.py:43
  # AdapterResolver and E2ESupervisor verified: packages/ai-parrot-server/src/parrot/e2e/supervisor.py:99,286
  async def test_ui_fuzz(
      e2e_supervisor_factory: Callable[[AdapterResolver | None], E2ESupervisor],
      e2e_worktree: Path,
  ) -> None:
      """Block missing prerequisites. Require owned endpoints and authenticated browser proof.
      Run bounded exploration, reap the group even on cancellation and export only checked evidence.
      Distinguish a property failure from a harness error without logging credentials.
      """
  ```
- **Execution contract**:
  1. Register `fuzz` for both root and distribution pytest configurations. Before starting targets
     bound the version probe and compare to the selected pin. Raise `E2EPrerequisiteError` with
     `bombadil_binary_missing` or `bombadil_version_mismatch` and emit BLOCKED explicitly. Plain
     pytest does not inherit the E2E runner's exit mapping. Never install during collection or testing.
  2. Resolve adapters once. Start the minimal backend, then UI with `options.backend_url` taken
     from the backend run. Verify loopback host, port and run identity before use. Reject URL overrides,
     redirects off the fixture and mismatched builds. Run only where browser traffic is confined to
     these two endpoints. Strip provider credentials and proxies, use a fresh profile and disable
     external integrations. An origin check on the address bar cannot constrain XHR or WebSockets.
  3. For S3, capture the generated one-run bootstrap value in memory at the test-local adapter
     `prepare` boundary from the returned launch environment. Preserve the adapter contract and
     random generation. Send the bearer only to the backend bootstrap POST with redirects disabled.
     Compare anonymous denial with authorized cookie access. Test the browser's scoped `--cookie`
     support in isolation. The brainstorm's blanket `--header` applies to all requests and must
     never carry the bootstrap bearer. Require a real UI session and a successful protected browser
     request. If that requires an additional proxy or a change to application auth, stop for the
     S3 decision. Never plant a fake client token or infer success from a redirect.
  4. Launch with `asyncio.create_subprocess_exec`, argument tokens, a minimal environment,
     `start_new_session=True` and bounded output capture. Default to 60 s exploration plus 15 s
     grace. Bound probes and trace conversion separately. On every exit, including cancellation
     and partial startup, clean up the owned group, TERM then KILL after bounded grace if necessary,
     reap the child and check for descendants even when the leader exited. Leave supervised targets
     to fixture teardown. Report incomplete cleanup as an error. Never signal unrelated processes.
  5. Map 0 including time limit to passed, 2 to failed, and 1, unexpected exits, signals or outer
     timeout to error (`bombadil_error`). Use a sanitized diagnostic tail. Preserve a reported
     violation even when export fails, annotate missing details and never declare success on
     unreadable evidence. Keep separate harness status in Markdown without changing pytest globally.
  6. Run `bombadil trace --json --screenshots <private>/images <private>/trace.bin` privately.
     Validate S4's observed records, allow-list fields, redact session values and escape Markdown.
     Write `summary.md` with outcome, revision, versions, elapsed time and per-violation property,
     sanitized URL, step, screenshot reference or withholding reason, and the replay command
     `bombadil browser test <preview>/admin/home bombadil/admin.spec.ts --headless --reproduce <private>/trace.bin`
     expanded for the run, with a fresh-session instruction and no secrets. Omit the incompatible
     exploration flags. Recreate the fixture for replay. A public JSON export cannot replay the run.
     Publish safe JSON and screenshots only after S4 proves safety. Otherwise publish a minimal
     summary with the reason. Never upload the original trace or arbitrary child output.

### Module 3: Curated TypeScript properties and actions

- **Path**: `packages/ai-parrot-server/ui/bombadil/admin.spec.ts`, `packages/ai-parrot-server/ui/package.json`, `packages/ai-parrot-server/ui/pnpm-lock.yaml`, `packages/ai-parrot-server/ui/vitest.config.ts`
- **Depends on**: M1's verified version pair and S4 observations.
- **Responsibility**: Add only the pinned development package, regenerate the pnpm lock and extend
  Vitest's default exclusions. No application import. Type-check the standalone file explicitly.
- **Interface Skeleton** (declaration names for our exports, inferred types checked against the pin):
  ```ts
  /** Surface exceptions, promise rejections and console errors using verified browser defaults. */
  export declare const exceptions: ReturnType<typeof always>
  export declare const rejections: ReturnType<typeof always>
  export declare const consoleErrors: ReturnType<typeof always>
  /** Flag unexpected 5xx responses. Exempt only observed keyless route/status pairs. */
  export declare const serverErrors: ReturnType<typeof always>
  /** Require title and populated #app after startup. Verified: packages/ai-parrot-server/ui/index.html:9 */
  export declare const pageContent: ReturnType<typeof always>
  /** Require visible busy indicators to clear within ten seconds. */
  export declare const loadingEnds: ReturnType<typeof always>
  /** Logged-out protected navigation must reach login without exposing protected content. */
  export declare const loginGuard: ReturnType<typeof always>
  /** Reject visible undefined, [object Object] and NaN tokens. */
  export declare const renderedText: ReturnType<typeof always>
  /** Stay on the fixture preview under /admin/ or /login. */
  export declare const routeScope: ReturnType<typeof always>
  /** Only safe clicks, typing, back and lower-weight reload. Never offer logout or streaming. */
  export declare const adminActions: ReturnType<typeof weighted>
  ```
  Verify the actual types and named imports before writing implementations. Use `extract`, `now`,
  `eventually`, `.implies` and `.within` where appropriate. Begin on `/admin/home` because bare
  `/admin/` redirects an authenticated user to `/agents`. Use the logged-out control to exercise
  the login property. Filter allowed actions before selection, including links, keyboard submits
  and back history. Avoid chat, LiveKit, external destinations and logout. Never re-export all
  defaults alongside the filtered set.

### Module 4: Scheduled job and structural checks

- **Path**: `.github/workflows/e2e.yml`, `tests/sdd_scripts/test_e2e_ci_plans.py`
- **Depends on**: M1's explicit provisioning instructions. The node path and report format are fixed
  by M2. Full integration needs M2 and M3.
- **Interface Skeleton**:
  ```yaml
  # Sibling of live, verified: .github/workflows/e2e.yml:111
  # Provision in a fresh job, run only the marked node, always publish sanitized output.
  fuzz:
    needs: deterministic
    if: github.event_name == 'schedule'
    runs-on: ubuntu-latest
    continue-on-error: true
    timeout-minutes: 15
  ```
  ```python
  # verified: tests/sdd_scripts/test_e2e_ci_plans.py:288
  def test_workflow_declares_deterministic_and_live_jobs() -> None:
      """Require the exact three jobs and preserve the original dependency direction."""

  # verified: tests/sdd_scripts/test_e2e_ci_plans.py:350
  def test_every_job_uploads_evidence_only_on_failure() -> None:
      """Limit failure-only evidence checks to deterministic and live."""

  def test_nightly_fuzz_is_advisory() -> None:
      """Check schedule, opt-ins, isolated command, no secrets and sanitized always-run upload."""
  ```
  Use the existing Python, uv, NavConfig and Redis setup in the fresh runner. Provision Node 24,
  pnpm 9.15.9 with frozen lock, the reviewed binary and S1's Chromium prerequisites before pytest.
  Set both opt-ins on the single invocation. Preserve its outcome in the job summary. Use `always()`
  for the summary and upload steps, even on failure. Select only this run's public files, retain
  14 days and report setup failures without exposing child logs. No other job depends on fuzz.

---


## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| Installer contract | M1 | Exercise make dry-run and stubbed platform, download, checksum and version commands in a temporary directory. Reject unsupported hosts, tag injection, mismatches and partial downloads. Preserve an existing install. |
| Opt-in matrix | M2 | Parametrize absent, false, partial and exact opt-ins with marker doubles. Verify no setup effects on skip and unchanged non-fuzz behavior. |
| Prerequisites and scope | M2 | Fake version, factory, endpoint and authentication responses. Reject absent/mismatched tools, non-owned URLs, failed login, forbidden redirects and cookie-only false positives before exploration. |
| Exit and ownership matrix | M2 | Simulate 0, 1, 2, signals, exception, timeout, cancellation, leader exit with a surviving child and TERM refusal. Verify bounded escalation, reap and supervisor teardown. |
| Export boundary | M2 | Synthetic valid, truncated, oversized and malicious records, symlinks, cookie/bearer canaries and untrusted screenshot paths. Check redaction, withholding and replay arguments. |
| Property and action controls | M3 | Exercise the exported checks with positive and negative fixture states in the isolated S4 trial. Include a stuck spinner, allowed 5xx versus unexpected 5xx, an ordinary 404, logout and chat controls. Keep the browser trial outside pytest validation. |
| Workflow structure | M4 | Parse YAML and verify the exact three-job set, scheduling, secrets, time limits, explicit node selection, safe upload, retention and unchanged deterministic/live checks. |

Put deterministic installer and process doubles in `test_ui_fuzz_harness.py`, opt-in cases in
`test_fixture_opt_in.py` and workflow checks in the existing CI plan suite. The M3 trial records
the tested controls in §10. Use synthetic data only.

### Integration Tests

| Test | Description |
|---|---|
| Harness regression | Run the existing suite-local hook and workflow contract tests with the new cases. Validate the frozen deterministic plan still excludes the new node. |
| Build isolation | After explicit provisioning, run the frozen pnpm install, standalone strict type-check, build and Vitest discovery. Verify no Bombadil module in application assets or Vitest's list. |
| Authorized fixture trial | On a disposable checkout, demonstrate anonymous redirect and authenticated protected navigation, injected failure, private replay, timeout and process cleanup. Inspect only sanitized results. |
| Nightly observation | Compare the deterministic verdict before and after a simulated failing fuzz job. Confirm no dependency on its result and that only approved files reach the job summary/artifacts. |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/unit/e2e/test_fixture_opt_in.py
- tests/sdd_scripts/test_e2e_ci_plans.py
markers: none

Only existing deterministic operands are listed. Add the new offline harness test to the owning
task's checks when created. No Bombadil invocation, fuzz operand, E2E scenario or live provider
belongs in the validation contract. Keep `parrot e2e run`, `verify` and `/sdd-done` unchanged.

### Test Data / Fixtures

Use the real supervisor factory only in the expressly opted-in node. Harness tests use temporary
paths and doubles and need neither a browser nor a network. Keep raw trial files private. Store
test logs under `artifacts/logs/` with secrets removed.

---

## 5. Acceptance Criteria

- [ ] **AC1** The feasibility record documents S1–S6 with platform, revision, versions, outcomes and timings before adoption.
- [ ] **AC2** Option A proceeds only after headless startup on both hosts and a protected browser view with an authenticated fixture request succeed. Failure of either critical spike redirects the design to Option D.
- [ ] **AC3** Explicit installation verifies the pinned release on supported hosts and preserves an existing executable on any validation failure.
- [ ] **AC4** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] **AC5** With either opt-in missing or unequal to `1`, pytest skips the fuzz node before fixtures and leaves other E2E selection unchanged.
- [ ] **AC6** Missing or mismatched binaries produce typed BLOCKED reasons before starting targets, with no automatic installation.
- [ ] **AC7** The opted-in node starts only minimal botmanager with private Redis and its matching UI under the supervisor. Bombadil owns Chromium.
- [ ] **AC8** An external endpoint, unconfined browser traffic, provider credentials or failed session proof prevents exploration.
- [ ] **AC9** Normal completion, a stalled process, cancellation and early leader exit all leave no owned browser, explorer or supervised target running in the cleanup trial.
- [ ] **AC10** Simulated exits 0, 2 and 1 map respectively to pass, violation and harness error. An outer timeout yields `bombadil_error`.
- [ ] **AC11** Each violation summary includes the property, safe URL, step, screenshot reference or withholding reason and a credential-free binary-trace replay command.
- [ ] **AC12** Canary tests find no session value, bearer, unsafe path, raw binary trace or unapproved image in logs, summaries or uploads.
- [ ] **AC13** Controls exercise exception, rejection, console, 5xx, title, root content, ten-second loading, login, route and visible-text properties without failing on routine 4xx responses.
- [ ] **AC14** Observed actions exclude logout, chat, streaming and external navigation, and give reload lower weight than ordinary interactions.
- [ ] **AC15** The pinned TypeScript specification type-checks separately and is absent from both Vitest discovery and the shipped UI build.
- [ ] **AC16** Only the scheduled advisory job runs the single opted-in node after deterministic with no provider secrets and a hard job timeout.
- [ ] **AC17** Failure of fuzz cannot alter deterministic or live verdicts, a feature plan, the public E2E API or `/sdd-done`.
- [ ] **AC18** The job publishes an English summary on success and failure and retains only approved artifacts for 14 days.
- [ ] **AC19** The §4 deterministic checks and new offline harness tests pass without Bombadil installed.
- [ ] **AC20** The §10 page documents operation, triage, reproducibility limits, evidence handling and the S1/S3 decision, and passes `parrot sdd techwiki check`.

---

## 6. Codebase Contract

Verified on `dev` at `b9622e0356da82156af3d5eb9416656ba95e3479`. In the compact references below,
`E/` means `packages/ai-parrot-server/src/parrot/e2e/`, `T/` means `packages/ai-parrot-server/tests/`
and `U/` means `packages/ai-parrot-server/ui/`. All anchors refer to that revision.

### Verified Imports

```python
from parrot.e2e.errors import E2EPrerequisiteError  # verified: packages/ai-parrot-server/src/parrot/e2e/errors.py:86
from parrot.e2e.models import TargetConfig  # verified: packages/ai-parrot-server/src/parrot/e2e/models.py:160
from parrot.e2e.supervisor import AdapterResolver, E2ESupervisor  # verified: packages/ai-parrot-server/tests/e2e/conftest.py:13
from parrot.e2e.targets.botmanager import build_botmanager_adapter  # verified: packages/ai-parrot-server/tests/e2e/test_ui.py:41
from parrot.e2e.targets.ui import build_ui_adapter  # verified: packages/ai-parrot-server/tests/e2e/test_ui.py:43
```

Direct module imports follow `T/e2e/test_ui.py:37–43`. The package keeps imports light
(`E/__init__.py:3–8`). `E/targets/__init__.py:31–46` defines a fixed registry. Use the existing
`aiohttp` client pattern in `T/e2e/test_botmanager.py:5,32–36`. No user-supplied implementation.
The brainstorm's TypeScript excerpt illustrates intent only. The [upstream repository](https://github.com/antithesishq/bombadil)
and [manual](https://antithesishq.github.io/bombadil/browser/bombadil-manual.txt) are external references.

### Existing Class Signatures

| Verified site | Contract |
|---|---|
| `E/models.py:54–56,160–176` | `TargetConfig(_E2EBaseModel)` has required `kind`, minimal profile, positive startup/shutdown seconds (60/10) and `options: dict[str, JsonValue]`. Kinds are mcp-toolkit, mcp-stdio, mcp-agent, botmanager, ui and browser. |
| `E/models.py:179,194–201,227–239` | `ScenarioSpec(_E2EBaseModel)` has id, tier, target_ids, required, node_ids, timeout_s, prerequisites and assertions. `_check_tier_coverage(self) -> ScenarioSpec` requires nodes for deterministic/live and forbids required or node-bearing exploratory scenarios. |
| `E/models.py:351,378,392` | `RunState.run_id: str` keys adapter endpoints. `cleanup_complete: bool` defaults false. |
| `E/supervisor.py:99,286,356,629` | `AdapterResolver = Callable[[str], TargetAdapter]`. `E2ESupervisor.start(self, target_id: str, config: TargetConfig) -> RunState` and `stop(self, run_id: str) -> RunState` are async. |
| `E/targets/base.py:41,70–73,97–120,125,133,157` | `LaunchSpec(BaseModel)` has argv, env, cwd, stdio and redacts env on serialization and repr. `TargetAdapter(Protocol)` has async `prepare(self, config: TargetConfig, *, run_id: str, worktree: Path) -> LaunchSpec` and `ready(self, state: RunState) -> bool`. |
| `E/targets/botmanager.py:246,248,295,310,318,372` | `build_botmanager_adapter() -> _BotManagerAdapter`. Generated secret is in the launch environment. `_endpoints[run_id]` provides loopback host and port. |
| `E/targets/ui.py:86,93,301,303,334–357,416,457–462` | `build_ui_adapter() -> _UIAdapter`. Validates `backend_url`, sets `PUBLIC_API_URL` before build, records the endpoint and serves preview on a strict loopback port. Readiness uses `/admin/`. |
| `E/targets/browser.py:28–31,338,417` and `E/screencast.py:3–5` | `build_browser_adapter() -> _BrowserAdapter`. Minimal owns Obscura with private storage and rejects adoption. Pages are connection-scoped. S2 only. |
| `packages/ai-parrot-server/src/parrot/mcp/chrome.py:9,78,113,120` | `ChromeManager.start(self, headless: bool = True, timeout: float = 10.0) -> bool` is async and sets a debugging port. S2 only. |
| `E/errors.py:43–47,64,86` | `E2EPrerequisiteError(message: str, *, reason_code: Optional[str] = None)` inherits E2EError. Success/failure/config/blocked/evidence codes are 0/1/2/3/4. Bombadil exit 2 has different semantics. |

### Integration Points

| Component | Connection | Verified at |
|---|---|---|
| Selection | Suite checks `PARROT_TEST_E2E`. The session worktree and owner-scoped factory stop tracked runs and assert cleanup. The factory fixes FEAT-581 internally. Keep fuzz artifacts separate. | `T/e2e/conftest.py:15–29,32–45,54–73` |
| Existing navigation | Reuse the two adapter instances and endpoint lookups, omit browser and Playwright. | `T/e2e/test_ui.py:51–79,83–100` |
| Authentication | `E2E_BOOTSTRAP_SECRET` guards POST `/e2e/bootstrap-login`. GET `/healthz` checks identity. GET `/e2e/protected/bot` denies anonymous or invalid cookies. The session middleware sets `csrf_secure`. | `E/targets/botmanager.py:113,121,347–367,405–437,460–486,524–528`, `T/e2e/test_botmanager.py:23–57` |
| SPA session | Token in storage drives authentication. Login expects a token. The API client adds bearer auth and uses a credential setting that defaults false. | `U/src/lib/stores/auth.svelte.ts:171,196–199,236–248`, `U/src/lib/api/http.ts:131,182`, `U/src/lib/config.ts:38–40,56–65` |
| UI scope | Login, Agents, Home, Dashboard, agent and account routes exist. Bare admin resolves by session. App shell contains a title and `#app`. | `U/src/App.svelte:20–79,85–110`, `U/index.html:6,9` |
| Build | Node ≥24 and pnpm 9.15.9. Generate types, build three Vite bundles, preview, test with Vitest. TypeScript includes only src. | `U/package.json:6–17`, `U/tsconfig.json:15,26`, `U/vite.config.ts:49–62,75–85`, `U/vitest.config.ts:37–41` |
| Process ownership | Adapt TERM/KILL and new-session patterns. The supervisor filters child credentials for its own targets only. | `E/supervisor.py:665–671,798–808,815–836` |
| Existing installation | Obscura v0.2.2, release URL and user-local install pattern. Bombadil is a different executable. | `Makefile:42–45,361–375` |
| CI | Schedule and dispatch only. The deterministic job includes the harness directory and one fixed plan. Live is dispatch-only. | `.github/workflows/e2e.yml:8–19,29–33,79–96,111–120`, `T/e2e/plans/deterministic.md:56,65` |
| Job inventory | Exactly two jobs and failure-only uploads are asserted today. Preserve the existing jobs' conditions. | `tests/sdd_scripts/test_e2e_ci_plans.py:288–292,338–358` |
| Exploration candidates | Existing agent proposals under `sdd/state/FEAT-<NNN>/e2e/exploration/<run-id>/candidates/` require human promotion. Fuzz writes nothing there. | `.claude/agents/e2e-ui-tester.md:201–216` |

### Does NOT Exist (Anti-Hallucination)

- No `install-bombadil`, `test_ui_fuzz`, `@antithesishq/bombadil` or workflow `fuzz` job.
  The four empty searches in §3 cover the Makefile, package tests, UI manifest and workflow.
  Searches across the server source, UI and manifests also found no Bombadil, Quickstrom or
  Schemathesis integration to reuse. Pytest and asyncio do not provide browser property semantics.
- No `PARROT_TEST_FUZZ` or `fuzz` marker in `T/e2e/conftest.py:16–29`, `pytest.ini:9–17` or
  `packages/ai-parrot-server/pyproject.toml:153–164`. No `U/bombadil/` tree or UI Playwright suite
  in `U/package.json:10–17,73–87`. Playwright is a conditional Python prerequisite, absent from
  the server manifest. Hypothesis is already pinned in `pyproject.toml:78` for the separate D path.
- No fuzz tier, Chrome or Bombadil target kind (`E/models.py:54–56`), or `parrot e2e fuzz`
  (`E/cli.py:392,429,574,696,732,766,858`). The hidden daemon is internal.
- No verified automatic SPA login from the bootstrap cookie. No evidence that Obscura is Chromium
  or supports Bombadil attach. The fixture exposes no bootstrap secret in its public endpoint.
- No verified browser seed, safe exclusion switch, flat JSON trace schema or trustworthy replay
  guarantee. Do not rely on an npx runner, container image or vendor Action. Verify the pinned
  binary's help and TypeScript exports in S1/S4 before coding against them.

### Edit Sites (Blueprint Anchors)

Verified against: `b9622e0356da82156af3d5eb9416656ba95e3479`. Counts use `grep -Fxc` on the full line.
Recheck at decomposition. The Makefile row also covers the phony list, pin and help at lines 10,
42 and 1142. The workflow test's second attachment is the upload assertion at line 350.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `Makefile` | MODIFY | `install-obscura:` | `Makefile:361` | 1 |
| `pytest.ini` | MODIFY | `    e2e: End-to-end tests (auto-marked for tests under an e2e/ directory; excluded from SDD agent runs)` | `pytest.ini:14` | 1 |
| `packages/ai-parrot-server/pyproject.toml` | MODIFY | `    "e2e: test lives under an e2e/ directory (FEAT-563 auto-mark)",` | `packages/ai-parrot-server/pyproject.toml:162` | 1 |
| `packages/ai-parrot-server/tests/e2e/conftest.py` | MODIFY | `    if item.get_closest_marker("e2e") and os.environ.get(_OPT_IN_ENV) != "1":` | `packages/ai-parrot-server/tests/e2e/conftest.py:28` | 1 |
| `packages/ai-parrot-server/tests/unit/e2e/test_fixture_opt_in.py` | MODIFY | `def test_e2e_opt_in_allows_fixture_setup(monkeypatch: pytest.MonkeyPatch) -> None:` | `packages/ai-parrot-server/tests/unit/e2e/test_fixture_opt_in.py:50` | 1 |
| `packages/ai-parrot-server/ui/package.json` | MODIFY | `  "devDependencies": {` | `packages/ai-parrot-server/ui/package.json:73` | 1 |
| `packages/ai-parrot-server/ui/pnpm-lock.yaml` | MODIFY | `    devDependencies:` | `packages/ai-parrot-server/ui/pnpm-lock.yaml:135` | 1 |
| `packages/ai-parrot-server/ui/vitest.config.ts` | MODIFY | `    setupFiles: ['./vitest-setup.ts'],` | `packages/ai-parrot-server/ui/vitest.config.ts:40` | 1 |
| `.github/workflows/e2e.yml` | MODIFY | `  live:` | `.github/workflows/e2e.yml:111` | 1 |
| `tests/sdd_scripts/test_e2e_ci_plans.py` | MODIFY | `    assert set(jobs) == {"deterministic", "live"}` | `tests/sdd_scripts/test_e2e_ci_plans.py:292` | 1 |
| `packages/ai-parrot-server/tests/e2e/test_ui_fuzz.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/unit/test_ui_fuzz_harness.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/ui/bombadil/admin.spec.ts` | CREATE | — | — | — |
| `wiki/bots/testing/property-tester-ui.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Keep the implementation test-local and async. Use argument lists, deadlines, bounded diagnostics
  and context-managed HTTP sessions. Preserve launch environment redaction. Avoid passing credentials
  in command strings, raw process logs, exception text or replay instructions. Restrict any cookie
  trial to an isolated runner with no other users or external traffic.
- Select only reviewed browser defaults and explicitly filtered action generators. Verify actual
  DOM selectors and exported types on the fixed revision. Preserve normal accessibility semantics.
- Separate a product violation from unavailable infrastructure. Raise the existing prerequisite
  exception on preflight failure. Keep the nightly result advisory even when setup fails.
- Keep the guide, identifiers, trace summaries and diagnostic reasons in English.

### Known Risks / Gotchas

- **Session mismatch** is the principal risk. Bootstrap returns a session ID and cookie. The client
  checks a token and cross-origin requests may be denied. Do not mask this with fabricated login
  state, a production backend or relaxed origin rules.
- **Chromium startup** can fail on missing libraries or sandbox restrictions. Default to sandboxed
  operation. Allow `--no-sandbox` only if explicitly enabled on a verified isolated container
  during S1. Never silently retry with weaker settings.
- **Noise and scope** can invalidate results. Measure loading and initial mount before choosing
  selectors. Exempt only reviewed status/route pairs. Avoid long-lived streams. Destructive UI edits
  are acceptable only on disposable data in the isolated fixture.
- **Replay and evidence** are separate. A native trace may contain secrets even when the displayed
  command is redacted. Hold back uncertain evidence. Two unsuccessful replay attempts label a
  finding `unreproduced`. Record counts and divergence, including the zero-finding case as no
  replay sample. Never auto-file an issue.
- **Orphans and collisions** require checking group membership and supervisor cleanup. Stale-target
  cleanup covers supervised processes only. Builds share `U/vite.config.ts:75–78` output in each
  checkout, so never run competing builds in the same checkout.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `bombadil` | Exact release candidate `v0.9.0` pending S1 | Development/CI executable for exploration, browser ownership, temporal properties and replay. Verify Linux x86_64 and macOS arm64 assets before adoption. |
| `@antithesishq/bombadil` | Exact compatible npm version verified in S4 | Dev-only specification types and browser API. No local implementation of vendor contracts. |

Neither proposed dependency is currently declared. Approval and verification precede installation.
The [manual](https://antithesishq.github.io/bombadil/browser/bombadil-manual.txt) documents
`browser test`, `browser test-external`, trace inspection/export, headless mode, header and cookie
options, viewport and instrumentation controls, time limits and replay. Confirm each used option
on the selected version. The browser API documents selective re-exports under
`@antithesishq/bombadil/browser/defaults`. The installed version must prove safe action coverage.
No additional Python package is proposed.

---

## Decisions

```yaml
schema_version: 1
document_id: property-tester-ui
entries:
  - id: advisory-ui-exploration
    statement: Randomized Admin UI exploration must run separately from deterministic validation and must never affect SDD closeout.
    relation: constrains
    about: [server]
    targets: ["file:.github/workflows/e2e.yml", "file:packages/ai-parrot-server/tests/e2e/plans/deterministic.md"]
    contradicts: []
    supersedes: []
    rationale: Browser exploration has no documented seed and replay can diverge even on the same revision.
    rejected_alternatives: ["Using a random exploration run as evidence for a required scenario"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:12c7c7af73b88baa826fb4ce3fe82266f4f4c62c493a6a7b4c005d77cda6d106 evaluation_digest=sha256:cf0219b1c7d1be9e0feb0757b8f708bc28af8b592e186a2d2f47fcffd44afcb0 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, server
- Unmapped tags: admin-ui, bombadil, e2e, fuzzing, testing
- Targets resolved: 2/2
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
      "server"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "admin-ui",
      "bombadil",
      "e2e",
      "fuzzing",
      "testing"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:cf0219b1c7d1be9e0feb0757b8f708bc28af8b592e186a2d2f47fcffd44afcb0",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:12c7c7af73b88baa826fb4ce3fe82266f4f4c62c493a6a7b4c005d77cda6d106",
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
    "structural_revision": "sha256:cc092c6850edc8c5a5accc291420796db99a3729a229f2924d8fbadea0530646",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

All six experiments remain open. The following defaults guide the draft while measurements are pending.

- [ ] **S1 — Chromium provisioning.** Can headless runs start and clean up on a development host and `ubuntu-latest`? Record executable discovery, explicit provisioning, libraries, sandbox flags and any attempted download. — *Owner: Jesus*
- [ ] **S2 — Attach compatibility.** Does `bombadil browser test-external` work with Obscura v0.2.2 despite per-connection page isolation, and with Chrome started by ChromeManager? Record both outcomes independently. — *Owner: Jesus*
- [ ] **S3 — Authentication.** Can isolated cookie delivery authenticate browser XHR and satisfy the SPA guard? Compare the proposed header with a scoped cookie. Would same-origin handling or UI login be necessary? Record protected access and a negative control. — *Owner: Jesus*
- [ ] **S4 — Noise and controls.** Which defaults fire on the unchanged keyless fixture? Can selective exports fully constrain generated actions? Verify concrete types, selectors, trace fields and redaction controls. — *Owner: Jesus*
- [ ] **S5 — Replay.** Across ten 60-second runs on one commit, how many distinct violations replay? Record attempts and the fraction reproducing against the proposed 90% target. — *Owner: Jesus*
- [ ] **S6 — Time budget.** Does the runner complete the three builds, preview and exploration within the proposed ten minutes? Record each phase and total. — *Owner: Jesus*
- [ ] Do native or JSON traces or screenshots contain request headers or session data? Which derived files can safely be uploaded? Default to withholding uncertain files. — *Owner: sdd-worker*
- [ ] Should exit 1 ever be BLOCKED for a missing browser? Default to error unless preflight proves a missing prerequisite. — *Owner: Jesus*
- [ ] Who triages nightly findings, and do confirmed regressions enter Jira NAV or the SDD work ledger? — *Owner: Jesus*
- [ ] Confirm `ui/bombadil/` as proposed in the impact table versus placement beside the wrapper in `tests/e2e/bombadil/`. — *Owner: Jesus*
- [ ] Confirm exact release tags with manual upgrades for the binary and matching dev package. — *Owner: Jesus*
- [x] **Fallback if S1 or S3 fails** — resolved by the operator at spec intake. Choose Option D, the Python Playwright + Hypothesis explorer compatible with Obscura. Revisit authenticated scope before implementing D.

---

## 9. Design Research Cross-Check

Status: skipped (the supplied brainstorm is marked `exploration`, not `accepted`, and there was no interview).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: required.
- **Pages**
  - `wiki/bots/testing/property-tester-ui.md` — create the English operating guide and S1–S6 record.
    Include versions, explicit installation, scope and opt-ins, observed auth proof, cleanup,
    statuses, sample sanitized report, retention, private replay and triage. Document the stop
    condition for Option D and why randomized runs never count as deterministic evidence.
- **API modules**: none. This feature adds test and development tooling only.

## Worktree Strategy

- **Isolation**: per-spec. Use one feature worktree and task sub-worktrees.
- **Module graph**: M2 → M1 for verified provisioning and session feasibility, M3 → M1 for the
  API pair and control results, M4 → M1 for the runner setup. After the experiment decision,
  M2, M3 and M4 can proceed concurrently using the fixed node, spec and output paths in §3.
  Validate the combined result after all three land.
- **Shared files**: no two modules edit the same file. Coordinate concurrent backend stateful-test
  changes to `pytest.ini`, the suite conftest and `e2e.yml`. Recheck anchors before merging.
- **Exclusive resources**: M1 host installation and browser trials, M3 lockfile regeneration and
  the combined build in a shared checkout require exclusive access (`parallel: false` for those
  steps). Keep distinct runs in their own directories.
- **Cross-feature dependencies**: FEAT-581 is present. The FEAT-1103 stateful HTTP node is already
  listed in the deterministic plan. No additional feature must merge first.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2027-01-02 | Jesus Lara | Initial Option A draft with S1/S3 fallback to D. |
