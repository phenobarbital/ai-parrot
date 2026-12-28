---
type: feature
status: approved
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [security, repl-worker, landlock]
docs:
  policy: none
---

# Feature Specification — REPL I/O gate and filesystem confinement

**Feature ID**: FEAT-1066
**Status**: approved
**Date**: 2026-12-20
**Author**: agent:sdd-fix:bbabc821

## 1. Motivation

- `issue:38437ed5ab1a`: additional pandas/NumPy/SciPy/Plotly file APIs reach the filesystem past the gate.
- `issue:39da06b861f6`: open_memmap, fromregex, DataSource, ctypeslib.load_library, ndarray.dump and pandas writers evade categorical checks.
- `issue:b07c7571b417`: cross-directory reads, writes and renames are possible in unconfined workers. HTML exported from a caller-controlled object can be served on the application origin.

All three reports originate from TASK-6683. FEAT-1060 subsequently added Landlock for the agent-scope registry. Private turn-scope workers still use `WorkerConfig.fs_isolation=False` by default. FEAT-1065 independently strengthens the existing Landlock implementation (trusted read roots and native-thread confinement). FEAT-1066 extends the gate and adopts that boundary in the private worker path. Validate the integrated result with FEAT-1065 before closeout.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:f7ffcb497ccd1bae7c26fd7d2ab11086662a8c6ef785de1fcab4e6cf0edbf19c evaluation_digest=sha256:c05eb0a5999beee390cc89465d5c6a9289f6b7cd767682969c8348298868e740 rules_version=1 status=pass -->

## 2. Architecture

Continue to use the allowlist-first AST gate as defense in depth. Reuse the Landlock worker boundary already wired into `worker.serve` for private PythonREPLTool pools, using an individual directory beneath the existing static reports/repl_sessions hierarchy. Agent-scope leases continue through their existing registry. Secure generated-code execution must fail closed if confinement cannot be established. Explicit trusted `execution_mode="inprocess"` and the synchronous legacy API are outside the OS sandbox; continue applying the categorical AST gate in these modes. Avoid conflating ordinary pandas rename with Path mutation; rely on the runtime boundary for arbitrary receivers. Preserve the supported `export_chart` helper, and confine browser execution of report HTML using an enforced HTTP CSP sandbox, including scripts without same-origin privileges.

## 3. Module Breakdown

### Module 1 — Extend categorical I/O denial

- **Path**: `packages/ai-parrot/src/parrot/security/python_sanitizer.py` (existing)
- **Path**: `packages/ai-parrot/tests/test_pythonrepl_security.py` (existing)

Extend `_PANDAS_IO_NAMES` with at least `read_fwf`, `read_xml`, `ExcelFile`, `ExcelWriter`, `HDFStore`, `to_hdf`, `to_feather`, `to_xml`, `to_stata`, `to_markdown`, `to_html`, `to_string`, `write_array`, `fromtextfile`, `open_memmap`, `fromregex`, `DataSource`, `load_library`, `dump`, `loadmat`, `savemat`, `write_html`, `write_json`. Check `np.ctypeslib` access and full dotted imports of `numpy.ctypeslib` and `scipy.io` under `deny_data_io`, covering from-import aliases and nested submodules. Retain root allowlisting, wildcard denial, in-memory JSON, ordinary pandas/NumPy compute and trusted policy opt-out. The helper's internal chart render may continue to use `to_html`. Never permit arbitrary receiver access merely because a path argument was omitted.

### Module 2 — Apply worker confinement to the private pool

- **Path**: `packages/ai-parrot/src/parrot/tools/pythonrepl.py` (existing)
- **Path**: `packages/ai-parrot/tests/repl_worker/test_e2e.py` (existing)

`PythonREPLTool._acquire_worker_pool()` is the common private worker entry point, including PythonPandasTool turn clones. Allocate an exclusive, private session output directory under `self.static_dir / "reports" / "repl_sessions"` (reuse the existing registry directory convention and random session identity). Pass a `WorkerConfig.model_copy(update={"fs_isolation": True, "chdir_to_output": True})` and this directory into `WorkerPool`, retaining shared config immutability and the existing lease path. Ensure the host-side artifact resolution/output directory follows the actual worker directory. Fail before spawning when the directory cannot be established. Repeated acquisition reuses the same pool/directory and no unconfined fallback is allowed. Ensure old sibling files are never overwritten and that trusted direct/synchronous execution and report helpers keep their documented behavior. Keep the existing worker bootstrap and Arrow payload transport. FEAT-1065 owns changes to Landlock internals and its tests; rebase/merge its verified implementation before integrated security closeout. No overlapping edits to those internals in this feature.

### Module 3 — Sandbox generated report HTML on the application origin

- **Path**: `packages/ai-parrot-server/src/parrot/manager/manager.py` (existing)
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/csp.py` (existing)
- **Path**: `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py` (existing)

Use aiohttp's `app.on_response_prepare` hook registered in `BotManager._bind_repl_registry` to protect static report HTML, including default legacy reports and registry/private worker output. Match the decoded normalized `/static/reports/` path and HTML responses, including conditional/range responses; reject path-prefix lookalikes. Build a restrictive CSP header in the existing CSP module that includes `sandbox allow-scripts` without `allow-same-origin`, `object-src 'none'`, `base-uri 'none'`, `form-action 'none'`, `connect-src 'none'`, a narrow script/style/image allowlist for actually supported chart renderers, `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer`. Preserve any existing CSP by adding a separate enforced policy. No HTML meta-only CSP. Chart scripts may execute in an opaque origin; no app-origin DOM, storage or credentialed API capability. Exercise real aiohttp static serving, including malicious caller-rendered HTML, and ordinary unrelated static assets. If an external reverse proxy serves these files directly, document that it must enforce the same header or use a separate origin.

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: categorical gate | R6 | `_PANDAS_IO_NAMES`, `_walk`, `_check_attribute` | AC1 | Extend existing deny sets and checks | 40 |
| M2: private worker confinement | R6 | `WorkerPool`, `WorkerConfig.fs_isolation`, `worker.serve`, registry output convention | AC2–AC3 | Wire existing confinement and private directory | 35 |
| M3: report response sandbox | R6 | `BotManager._bind_repl_registry`, aiohttp response prepare, `handlers/csp.py` | AC4 | Add report policy and header hook | 35 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 0 · deferred 0 · est. new LOC 110

### Interface skeletons

Keep `PythonCodeSanitizer.validate(self, code: str) -> ValidationResult`, `PythonREPLTool._acquire_worker_pool(self) -> "WorkerPool"` and `BotManager._bind_repl_registry(self, app: web.Application) -> None` unchanged. Add a private/report-specific CSP builder in `parrot.handlers.csp` returning `Mapping[str, str]` and a typed response-prepare coroutine inside the existing manager method. No new public tool interface.

## 4. Test Specification

Parameterized gate regressions in both profiles (direct, alias, from-import and captured attributes), trusted opt-out and safe compute. Genuine isolated subprocess tests should demonstrate cross-directory reads/writes/rename failing even via a trusted bootstrap probe, healthy compute and chart export, multiple independent tool/clone workers, and failure when confinement is unavailable. Use temporary sentinel files only. Run agent-scope regression tests after FEAT-1065 merges. Exercise actual static responses with CSP and unaffected non-report assets.

### Validation Contract

tests:
- packages/ai-parrot/tests/test_pythonrepl_security.py
- packages/ai-parrot/tests/repl_worker/test_e2e.py
- packages/ai-parrot/tests/repl_worker/test_fs_isolation.py
- packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py
markers: none

## 5. Acceptance Criteria

- [ ] AC1 Every reported named I/O route denied in both profiles, including direct dotted imports, aliasing and captured attributes. Safe compute, chart helper and opt-out regressions pass.
- [ ] AC2 Normal asynchronous private workers (including turn clones) cannot read, write, rename or overwrite outside their own output area except existing explicitly allowed read-only runtime roots. No unrestricted fallback on failure. Agent-scope behavior stays confined.
- [ ] AC3 Workers independently resolve output paths, preserve Arrow data injection and supported chart export, and do not share writable session directories. Confirm FEAT-1065 integration closes native-thread and app-root gaps.
- [ ] AC4 HTTP-served report HTML receives enforced opaque-origin CSP sandbox, with valid chart rendering and unrelated static routes unaffected.

## 6. Codebase Contract

Verified at `db4bc86e0a`:
- `python_sanitizer.py`: `_PANDAS_IO_NAMES` :213, `validate` :375, `_walk` :423, `_check_import_root` :483, `_check_attribute` :536. Both profiles share this walker.
- `pythonrepl.py`: `_setup_environment` :422, `export_chart` nested within it, `_acquire_worker_pool` :1021, `_get_worker_handle` :1120, `_execute` :1265, `execute_sync` :1379. `pythonpandas.py` clone implementation :259 assigns its own session ID and private pool.
- `repl_worker/protocol.py`: `WorkerConfig` :837 and `fs_isolation: bool = False` :881. `repl_worker/worker.py` :371 restricts before ready. `registry.py` :227 sets isolation and chdir for agent scope, :294 creates exclusive report directories. `fs_isolation.py` :125 `worker_read_paths`, :166 `restrict_filesystem`. No new confinement backend required.
- `manager.py` :3213 `_bind_repl_registry` constructs an aiohttp app registry and appends logout middleware. `handlers/csp.py` already builds HTTP CSP headers for infographic serving, a different policy. No existing report-specific response sandbox hook.
- Test fixtures and classes exist in the three listed test modules. E2E uses `repl_output_dir` and real worker config. Server tests use aiohttp `web` and `BotManager`.

### Edit Sites (Blueprint Anchors)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/security/python_sanitizer.py` | MODIFY | `_PANDAS_IO_NAMES: FrozenSet[str] = frozenset(` | :213 | 1 |
| `packages/ai-parrot/src/parrot/tools/pythonrepl.py` | MODIFY | `self._worker_pool = WorkerPool(` | :1046 | 1 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `app.middlewares.append(repl_session_end)` | :3226 | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/csp.py` | MODIFY | `def build_csp_headers(` | :69 | 1 |

## 7. External Dependencies

None. Use existing Landlock and aiohttp facilities. External dependency on FEAT-1065's verified Landlock corrections for integrated closeout.

## Consequences

<!-- decision-audit: input_digest=sha256:f7ffcb497ccd1bae7c26fd7d2ab11086662a8c6ef785de1fcab4e6cf0edbf19c evaluation_digest=sha256:c05eb0a5999beee390cc89465d5c6a9289f6b7cd767682969c8348298868e740 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/security-python-sanitizer-fixes-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: landlock, repl-worker, security
- Targets resolved: 0/0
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
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "landlock",
      "repl-worker",
      "security"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/security-python-sanitizer-fixes-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:c05eb0a5999beee390cc89465d5c6a9289f6b7cd767682969c8348298868e740",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:f7ffcb497ccd1bae7c26fd7d2ab11086662a8c6ef785de1fcab4e6cf0edbf19c",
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
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Worktree Strategy

One feature worktree. Independent gate, pool wiring and server header tasks; test integration at feature tier. Security review must include the complete issue reproductions and explicitly confirm FEAT-1065 is incorporated before closure.

## 9. Design research

Prior FEAT-1061 and FEAT-1065 specs, three ledger reports, source inspection and existing tests. The wrapper intentionally reuses the OS boundary instead of asserting completeness of an API denylist.
