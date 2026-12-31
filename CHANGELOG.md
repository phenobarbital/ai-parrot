# Changelog

All notable changes to AI-Parrot are documented here.
This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

---

## [3.1.5] — 2026-12-31 — A2A caller isolation, navigator-auth 1.0, tenant checks

### Security
- **A2A: verified caller, caller-scoped tasks and final cancellation** (FEAT-1102, GHSA-chw9-6998-pjgr;
  `ai-parrot`, `ai-parrot-server`, `ai-parrot-integrations`). Every A2A operation now requires a verified caller;
  anonymous clients receive `401` and need their own credentials. Tasks, push configuration and conversations are
  bound to the caller that created them, terminal task states are final, a mount with unusable authentication is
  not registered, and a dedicated listener binds `127.0.0.1` unless a host is configured. Upgrade the three
  packages together. See `wiki/architecture/02-a2a.md`.

### Changed
- **navigator-auth 1.0** (FEAT-1089): AI-Parrot is adapted to navigator-auth 1.0; AgentTalk turns, A2UI tool
  dispatch and direct method calls now require the matching permission.
- **Scheduler** (FEAT-1099): the scheduler API rejects foreign tenants and resolves crews per tenant; report
  variables work without an explicit `chatbot_id`.
- **Crews** (FEAT-1098, FEAT-1100): crew access is denied when the job is unknown, a legacy Redis key is used only
  for the default tenant's own crew, and new crew names may not contain `:`.
- **A2UI `parrot-catalog`** (FEAT-1095): section cards, head icon and note, ledger share total and split click.

### Fixed
- MCP: session changes and listings are bound to the admitted Navigator identity, and chat can no longer change
  MCP servers through `method_name`; MCP sessions persist in Redis.
- Navigator tenant resolver: crew tenancy goes through the installed scope resolver, and the broader superuser
  rule is limited to Studio.
- SDD: ledger issue closure and claim recovery are more reliable (FEAT-1031, FEAT-1101), and research artifacts
  stay private (FEAT-1096).

---

## [3.1.4] — 2026-12-30 — Chrome tab inspection, Loop questions, A2UI catalog 1.9.0

### Added
- **Chrome tab inspection** (FEAT-1087, `ai-parrot-tools`): with the opt-in `connection_mode: attach`,
  `WebBrowsingToolkit` connects to a running local Chrome and reads one selected tab's console, network, HAR and
  page metrics. JSON bodies, WebSocket frames and request interception are separate opt-ins. Use a dedicated Chrome
  profile. See `wiki/bots/web-navigator-agent.md`.
- **Loop question** (FEAT-1083, `parrot-formdesigner`): an `ARRAY` of `GROUP` with a `repeat` block repeats its
  questions, driven by a button or by an integer question. HTML, A2UI, PDF, Adaptive Card, Teams, Telegram and audio
  refuse a form with a Loop. See `wiki/outputs/formdesigner-loop-question.md`.
- **A2UI `parrot-catalog` 1.9.0** (FEAT-985, FEAT-1091): thermometer targets and category tiles for charts, plus the
  map, report and dashboard parity props. Renderers must support 1.9.0.
- **SDD acceptance contract** (FEAT-1093): new features map every acceptance criterion to its tasks, and `/sdd-done`
  blocks on uncovered or failed criteria. Existing indexes stay advisory. See `wiki/sdd-tooling/sdd/acceptance.md`.
- **`/sdd-brief --plan`** (FEAT-1092): one human-approved plan, implemented in the session or by a worker. See
  `wiki/sdd-tooling/sdd/plan-lane.md`.

### Changed
- **Form submissions are stricter** (FEAT-1083, `parrot-formdesigner`): the rows of every `ARRAY` are validated,
  except relational `embed` arrays, and non-finite numbers are rejected. Submissions that used to pass can now fail
  with keys like `names[0]`. Review forms with `ARRAY` fields before upgrading.
- `orjson` is replaced by its patched fork `meteorjson`, because `orjson` has unfixed critical advisories
  (GHSA-x24x-6cph-g679). `import orjson` keeps working and loads the fork. Other dependencies still install `orjson`;
  uv projects can add `exclude-dependencies = ["orjson"]` under `[tool.uv]`.
- Playwright moves to 1.60.0. Run `playwright install` after upgrading.
- `ai-parrot-server` now requires the matching `ai-parrot` core version or newer.
- SDD coder: Codex models are checked before dispatch, and installing the Codex integration migrates stale model IDs.
  The template now lets cheap seats take one-point tasks.
- SDD: E2E plans live in `sdd/tasks/e2e/`, and `/sdd-done` prunes delivered coder branches.

### Fixed
- **Updating or deleting a row could address another row's primary key** in the server's bot, prompt, skill, draft and
  notification models (FEAT-1079). 3.1.2 fixed this only for schedules.
- PostgreSQL cancellations and client timeouts are raised instead of being swallowed, and a failed infographic recipe
  save now raises (FEAT-1079).
- A2A: invisible formatting characters are removed from inbound message text.
- Redaction masks compound names such as `access_token` and `csrfToken`, and keeps boolean flags readable.
- Scraping: `Authenticate.custom_steps` keeps each step's typed fields (FEAT-1088).
- Forms: a blank optional number, rating, upload or similar answer no longer raises, and forms with conditions can be
  cloned.
- SDD: `finalize_task` refuses a task whose commits changed no files, `parrot self doctor` skips host checks inside
  the Claude Code sandbox, and coder sub-worktrees get the feature worktree's native builds.

---

## [3.1.3] — 2026-12-23 — SDD coder utility seat, automatic Jira tickets, auth SDK fixes

### Added
- **SDD coder utility seat** (FEAT-1048, `ai-parrot`): the worker records the non-code actions it performs
  (`coder_record_candidate`) and can condense a long validation log on a cheap MCP seat
  (`coder_condense_validation`), only when a measured cost baseline exists. See
  `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`.
- **Automatic Jira tickets for new SDD work** (FEAT-1081): in Jira-configured repositories, new specs, hotfix briefs
  and ledger feature groups get one ticket each. **On by default**, with a repository switch; no historical import.
  Adds `parrot sdd jira`. See `wiki/sdd-tooling/sdd/ledger-jira-sync.md`.
- **AgentTalk SDK** (`ai-parrot-server`): `listQuerySlugs()` lists the literal `ParrotAuth.query` / `TrocAuth.query`
  slugs in a report's inline scripts.
- `<NNN>` migration placeholder in task file lists, accepted by the fidelity gate (FEAT-1085).
- Pricing for `claude-sonnet-5` and `claude-sonnet-5-6`.

### Changed
- SDD coder seats rotate by weight, and the first strong seat varies between executions.

### Fixed
- Auth SDK: an explicit `data-agent-api-base` on an embedded report now wins over the agent host sent by the parent.
  Navigator's agent-host allowlist does not apply to it, so declare only hosts you trust with the user's token.
- Telegram: the permission context now carries the Telegram user id as `channel_user_id`.
- Redaction masks unlabelled GitHub, `sk-`, Slack, Google and NVIDIA tokens.
- SDD coder: large validation verdicts are read in full, and an unreadable one is reported as an engine error
  instead of a test failure (FEAT-1084).
- SDD worker: startup metadata reads are no longer blocked by the pre-engine gate.

---

## [3.1.2] — 2026-12-22 — AgentTalk Insights and infographic panels, scheduler ownership

### Added
- **AgentTalk infographic panel** (FEAT-1070, `ai-parrot-server`): the opt-in `infographic` option lets users pick
  dashboard widgets, generate an infographic, preview it in a sandbox and save it as HTML. See
  `wiki/server/agenttalk-standalone-infographic.md`.
- **AgentTalk Insights panel** (FEAT-1077, `ai-parrot-server`): the opt-in `explain` option asks the agent to explain
  the selected KPIs, with an optional focus. Selected values and filter text are sent to the configured agent.
  `ParrotAgentTalk.createWidgetSelection(root)` shares one selection between both panels.
- **Schedule ownership** (`ai-parrot-server`): with `SCHEDULER_OWNER` and the `scheduler` migration `002_owner`,
  applications sharing `navigator.service_scheduler` load only their own and unowned rows. **Upgrade every application
  that reads the table before migrating**: an older server loads no database schedule once the column exists, and
  `upgrade --all` applies it too. See `wiki/flows/scheduler/multi-worker.md`.

### Changed
- A `db` schedule whose target is not registered is skipped with a warning. It no longer counts as a failure or
  auto-disables the schedule.

### Fixed
- Auth SDK: reports embedded in Navigator wait for the host boot script and reuse its session before offering
  standalone sign-in.
- Infographics: `get_infographic()` validates and renders the structured document directly, accepts more block shapes
  from models, and fills in missing chart labels.
- Infographic and interactive artifacts are stored under the request's user and session instead of `_anon`, so they
  can be previewed and downloaded.
- Scheduler: updating or deleting a schedule no longer risks using another row's primary key.
- OAuth2 providers can bind after a late `AuthHandler.setup()`, through `BotManager.schedule_oauth2_startup()`.
- SDD: Vitest validation keeps option values out of the file list and provisions `node_modules`.

---

## [3.1.1] — 2026-12-22 — Standalone auth and AgentTalk browser SDKs, catalog snapshot exclusions

### Added
- **Standalone AgentTalk SDK** (FEAT-1068, `ai-parrot-server`): one script, `/sdk/agenttalk/v1/agenttalk.js`, gives
  any HTML page an AgentTalk chat panel (`ParrotAgentTalk.create()`) and a sanitized Markdown renderer
  (`markdownToHtml()`). See `wiki/server/agenttalk-standalone-sdk.md`.
- **Standalone HTML authentication SDK** (FEAT-1069, `ai-parrot-server`): `/sdk/auth/v1/parrot-auth.js` adds
  BasicAuth/MFA and OAuth device sign-in (generic, Azure, ADFS) to pages outside the admin UI. Device sign-in is off
  until `PARROT_AUTH_DEVICE_CLIENT_ID` is set; behind a TLS-terminating proxy also set `PARROT_AUTH_LOGIN_BASE`.
  See `wiki/server/standalone-html-auth-sdk.md`.
- Admin UI `/login`: MFA factor selection, and device sign-in when `PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID` is set
  (FEAT-1069).
- `AGENTTALK_CORS_ORIGINS`: optional origin allowlist for the AgentTalk chat views. Unset keeps the current behaviour;
  `none` refuses all cross-origin access.
- `DatasetCachePolicy.exclude_entries` keeps chosen catalog entries out of shared snapshots, so each session loads them
  on first use. The cache owner and its borrowers must declare the same set (FEAT-1072).
- Ontology Agent: named guards can also check tool results, through `NamedGuard` (FEAT-1051).
- **`/sdd-done` blocks a push that would publish a credential.** Every `pre_pr` run now starts with a blocking
  `secret-leaks` hook (`parrot sdd closeout check-secrets`) that compares each commit to be pushed with the values in
  the primary checkout's `env/`, and prints setting names only. It needs no configuration; a `pre_pr` hook named
  `secret-leaks` in `.parrot/sdd_hooks.toml` replaces or disables it.

### Changed
- `ToolLoopGuard`'s efficiency methods are public (`attach_efficiency`, `memo_get`, `close_efficiency_round`, …); the
  underscore names are gone. A bot warns once when its efficiency policy only shapes the prompt because the client's
  tool-loop guard is disabled (FEAT-1051).
- SDD: seats rotate by eligibility group, reviews and feedback keep durable attempt attribution (FEAT-1075), and host
  closeout runs the tests a worker's sandbox deferred (FEAT-1076).

### Removed
- **Breaking — Flowtask integration moved to the flowtask package.** `parrot_tools.flowtask.FlowtaskToolkit` (#2455) and
  `parrot.interfaces.FlowtaskInterface` now live in flowtask as `flowtask.parrot.tools.FlowtaskToolkit` and
  `flowtask.parrot.interfaces.FlowtaskInterface`, with no shims left behind. The `ai-parrot[flowtask]` and
  `ai-parrot-tools[flowtask]` extras are gone, and `ai-parrot[all]`, `ai-parrot-tools[all]` and
  `ai-parrot-tools[studio]` no longer install flowtask. The workspace overrides that existed only for flowtask's
  pins (`pgvector`, `uvloop`, `zeep`, `ortools`, `blinker`, `asyncssh`) are dropped too, so the workspace now
  resolves `pgvector` to 0.4.1, the version asyncdb and `ai-parrot-embeddings[pgvector]` already pin.
  `make install-all` no longer passes `--no-extra liveavatar-voice`, an extra that no longer exists.

### Fixed
- Google client: retry delays honour the retry policy's jitter and fractional seconds, and never go below the server's
  `retryDelay` hint; the `invoke()` tool loop gets its client through `_ensure_client` (FEAT-1051).
- OpenAI-compatible clients no longer send the round-limit instruction twice when a budget runs out on the final
  request (FEAT-1051).
- SDD coder: native recovery survives an engine restart, a test runner that cannot start counts as infrastructure
  instead of a failed delivery (FEAT-1074), and Vitest validation refuses a binary outside the worktree (FEAT-1071).
- `parrot sdd launch worker` tolerates the sandbox's transient `.git/config.lock`.

---

## [3.1.0] — 2026-12-20 — Semantic data access, Landlock-confined REPL workers, leaner agent-server startup

### Added
- **Semantic data access** (FEAT-1049, `ai-parrot-semantic`): an agent declares a semantic model in its existing
  dataset configuration (local alias, catalog reference, optional default query). Using it requires the catalog
  publication and every physical table in the model graph for the current subject and tenant. Discovery lists only
  declared, authorized models and visible members, and actual and saved queries pass the same checks. Credential
  targets and the final SQL are verified at dispatch and audited. Governed results materialize through
  `DatasetManager`, with permission rechecks that drop stale or cross-subject frames, in the REPL too. See
  `wiki/tools/semantic-layer.md`.
- **REPL worker pool lifecycle** (FEAT-1046, FEAT-1060): a private pool closes at its last consumer on every exit
  path, under a process-wide worker budget. Opt-in per-agent shared pools (`PYTHON_REPL_POOL_SCOPE=agent` or the
  agent's `repl_pool_scope`) are leased per session and confined with Landlock. Shutdown is supervised with a drain
  budget, pools of closed event loops are reclaimed, and an opt-in tool (`enable_repl_retirement_tool`) lets an
  authorized LLM retire its own worker.
- `OdooFieldServiceToolkit`: field-service activities (OCA `fieldservice_activity`). `get_fso_detail` returns the
  order's activities and pending required ones; `complete_fso` refuses before approval while a required activity
  would stay open and accepts `activity_ids` to complete them under the same approval; new
  `complete_fso_activities` tool. Activity writes are read back and attributed to the representative's Odoo user.
- `FileEnvelope.photo_uuid` (FEAT-1045, `parrot-formdesigner`): optional client-generated UUID, published in the
  JSON schema (`format: uuid`) and format-checked at submit for every upload shape.
- `AgentTalk` gets a read-only journal, and the authorized host identity is propagated at session entry on every
  request path (FEAT-1058). Dataset refresh status is exposed, turn summaries are typed and the first AgentTalk
  chunk is timed (FEAT-1057).
- `export_chart` helper in the REPL, so chart export keeps working under the file-IO gate (FEAT-1061).
- Settings to cut agent-server startup memory (`docs/config.md`): `PARROT_INJECTION_DETECTION_ENABLED`
  (process-wide off switch for prompt-injection detection, on by default), `PARROT_INJECTION_ONNX_DIR`
  (memory-mapped ONNX export of the classifier, ~570 MB of extra disk), `SKILL_EMBEDDING_MODEL`,
  `PYTHON_REPL_MAX_WORKERS`, `PYTHON_REPL_PREWARM_WORKERS`, `PYTHON_REPL_IDLE_TTL_SECONDS`. Startup RSS of a
  two-agent app went from 2,247 MB to 1,870 MB (1,423 MB with detection off).
- `DatabaseQueryToolkit` and `QuerySourceToolkit` log a startup warning when no `data_catalog` is
  configured (every call is denied since 3.0.0).
- SDD tooling: `parrot sdd spec-ladder check`, run before the manual Lean Review in `/sdd-spec` (FEAT-909); a
  cheap-tier utility seat for `sdd-coder` with routing bands derived from measured evidence (FEAT-1047); recovery
  metrics in `delivery_report` and one reviewed recovery handoff per task (FEAT-1050, FEAT-1055); portable Jira and
  QA instructions for the SDD agents (FEAT-1054); worktree commit signing and tmux env transport for the dev-loop
  launcher (FEAT-1059).

### Changed
- **REPL file-IO gate** (FEAT-1061, FEAT-1066): the categorical deny now covers NumPy, pandas, SciPy and Plotly
  file APIs (`save`, `load`, `savetxt`, `genfromtxt`, `tofile`, `fromfile`, `to_pickle`, `memmap`,
  `open_memmap`, `fromregex`, `DataSource`, `ndarray.dump`, pandas writers such as `ExcelWriter`/`HDFStore`),
  including aliased and wildcard imports. Served REPL report HTML is sandboxed.
- **Private (turn-scope) REPL workers are confined by Landlock** (FEAT-1065, FEAT-1066) to their own directory under
  `static/reports/repl_sessions/<session id>`. Read roots are granted by provenance; the application root and its
  `env/`, `settings/`, `agents/` and `plugins/` trees are never readable. `PARROT_REPL_REPORT_RETENTION_DAYS`
  (default 30) prunes unused session directories.
- Idle REPL pools now stop their prewarmed spares once unused for the TTL.
- Routing runs after `BeforeInvokeEvent`, so a failed route no longer leaves an orphan `InvokeFailedEvent`; direct
  clarification replies are stored before they return (FEAT-1056).
- `AgentTalk` preserves HTTP errors (410/503) and records a paused turn's status before finishing (FEAT-1058).
- `DatasetManager.seed_public_snapshot` is no longer exposed as an LLM tool, even with `expose_admin_tools=True`
  (FEAT-1063).
- SDD: a repository without its own `.agent/rules/codebase-conventions.md` no longer receives ai-parrot's
  conventions (FEAT-1042); installs work in other repositories (project-venv rung, coder gate fails closed,
  FEAT-1043); the `sdd-worker` coder fallback gate uses a fail-closed Bash allowlist (FEAT-1064).

### Fixed
- Data catalog: `DataCatalog.from_config()` shares one `PgCatalogStore` per DSN and pools its connections, so
  scoped `BotManager` instances borrow the startup snapshot cache instead of rebuilding it, and adoption no longer
  opens a connection per read.
- GraphIndex: Postgres extension bootstrap takes one database-wide lock and is race-safe across tenants; extension
  failures are reported instead of hidden by an `asyncpg` `NameError` (FEAT-1062).
- Skills: shared encoder pins and borrowing, clean store setup, agent identity and routing trust boundary; a rebuild
  fail-open deadlock is fixed and trigger conflicts are reported at load (FEAT-1053).
- `AgentTalk` streams no longer drop DataFrame payloads when normalizing labels (FEAT-1058). Catalog loading is
  bounded and adopted frames are isolated from shared snapshots (FEAT-1057).
- Experience index: generation publishing resumes, and wiki federation opens generation-published stores read-only.
- SDD: `migrate-index` honours `sdd/config.json` and the spec frontmatter (FEAT-1041); `finalize_task` accepts a
  review recorded after the task commit and the merge gate resolves `ruff` like the lint gate (FEAT-1052).

### Upgrade notes
- **Breaking — `PythonREPLTool` workers require Linux Landlock.** In the default `worker` execution mode the tool
  (and `PythonPandasTool`, used by `PandasAgent`) refuses to start its pool unless the host provides Landlock:
  Linux 5.13+ on x86_64 or aarch64, not blocked by a seccomp profile. macOS, Windows and older kernels raise
  `RuntimeError`. For trusted code only, use `execution_mode="inprocess"` or
  `PYTHON_REPL_EXECUTION_MODE=inprocess` (no OS sandbox). Below Landlock ABI 8 (Linux < 7.0), a worker whose
  `setup_code` starts a native thread pool (polars, for example) fails its bootstrap.
- Generated REPL code can no longer write or read files through the NumPy/pandas/SciPy/Plotly APIs above; export
  charts with `export_chart`.
- **Breaking — `ai-parrot-loaders[audio]` no longer installs WhisperX.** `whisperx` moved out of the
  `audio` extra (and so out of `all`) into its own `whisperx` extra: `whisperx==3.8.7rc1` contradicts
  the torch>=2.10 security floor and requires `pyannote-audio>=4` (whose `lightning` dependency was
  removed from PyPI), so `[audio]`/`[all]` could not be resolved by consumers — workspace
  `override-dependencies` are not shipped in wheels. Audio/video transcription users must install
  `ai-parrot-loaders[audio,whisperx]` and add these overrides to their own project
  (uv: `[tool.uv] override-dependencies`):
  `torch>=2.10,<2.11`, `torchaudio>=2.10,<2.11`, `torchvision>=0.25,<0.26`, `torchcodec>=0.10,<0.11`,
  `pyannote-audio ; sys_platform == 'never'`. Speaker diarization stays unavailable until upstream
  republishes `lightning`.
- `ai-parrot-visualizations[infographic|all]` plus `ai-parrot[db]` needs a consumer override
  `reportlab>=4.4.3,<5` (svglib vs querysource's `reportlab==4.1.0` pin).

---

## [3.0.2] — 2026-12-17 — Shared embedding/dataset caches, tool efficiency, turn metrics, SDD coder recovery

### Added
- **Shared embedding model registry** (FEAT-1035): raw encoder loads are coordinated with lease lifetimes; agents and `SkillRegistry` acquire shared encoders with tenant isolation and cleanup.
- **Shared catalog dataset snapshots**: private managers adopt authorized snapshots, the owner is polled and drained through `DatasetRefreshScheduler`, and server-resolved catalog query slugs are registered for adoption. Snapshot coalescing, change fencing, stale limits and failed-load back-off are enforced.
- **Adaptive tool-execution efficiency** (FEAT-1036): tool trust flags and authorized success reuse in `ToolManager`. Deferred PandasAgent data tools are counted.
- **Per-turn performance metrics** (FEAT-1037): turn performance recorder, `TurnPerformanceEvent` and turn histograms in `MetricsSubscriber`.
- SDD tooling: shared reuse-first procedure and skill with independent review (FEAT-1038); coder delivery recovery tools for `sdd-worker` (FEAT-1039); complexity planning report via `parrot sdd task complexity`, and `escalated_from` recorded on attempts (FEAT-1040).

### Fixed
- Recovery snapshots are protected, credential rename chains are excluded, and patch-layer transfer is refused when an earlier layer changed the path.
- SDD sandbox baseline checkout works without Git admin writes, and relative baseline scratch paths are handled.
- E2E accepts enumerated parametrized pytest node IDs. The SDD review checkpoint tolerates missing repository convention copies.

---

## [3.0.1] — 2026-12-15 — Odoo field-service toolkit, prompt caching, dataset REPL sync

### Added
- **Odoo field-service toolkit** (FEAT-936): `OdooFieldServiceToolkit` with kiosk and today's-orders
  reads, loading and return summaries, a rep-approval gate, `complete_fso`, `get_fso_detail` and
  `create_return_draft`. It is registered in `TOOL_REGISTRY`. Binary-source URLs are fetched from
  public hosts only (SSRF guard).
- `prompt_caching` is on by default, and Bedrock Converse prompt caching now works (including Haiku 5.5
  and strict `to_json` schemas).
- `gemini-flash-latest` now points to 3.6-flash, with a bounded thinking policy.
- Ontology Agent layers the company example over shared and tenant graph planes (FEAT-1008).
- Engine-committed coder deliverables and a `coder_preflight` handshake probe for the SDD worker
  (worker-coder-fallback-gate); tool source documents from `VectorStoreSearchTool`.

### Fixed
- **Dataset catalog REPL synchronization:** `DatasetManager.replay_datasources()` notifies change
  listeners after a batch with successful registrations, so catalog datasets are in the PandasAgent
  REPL before the first analysis call.
- Analytics binds session datasets and validates statistical inference. What-if scenarios honor scale
  factors and derived-metric aggregations (FEAT-1021).
- GraphIndex `ensure_schema` takes a session advisory lock. PageIndex partial search uses canonical
  units and thematic separators take no paragraph ordinal.
- Bedrock omits `temperature` for Kimi K3. Retired OpenAI and Anthropic models are removed.
  `GoogleEmbeddingModel` is usable again. Hooba sales-invoice drafts send the required fields.
- GitHub reviewer persists `gh` authentication during configuration. The multirepo git toolkit agent
  reuses wiki stores and releases webhook claims on shutdown.
- Governed peer consultation replays declarations when the evaluator attaches.
- SDD tooling: lint diff-scope hook timeouts, native sandbox shell-prefix and RTK handling, and the
  coder views paging markers.

---

## [3.0.0] — 2026-12-11 — Data Catalog, declarative Ontology Agent, session userdata, HITL card updates

Major release: the session userdata hard cut and the Data Catalog gate below break existing code.
Core and its siblings move to `3.0.0`; the `ai-parrot-client-*` satellites and
`ai-parrot-openlit-bridge` move to `2.0.0` (no breaking change of their own). Every sibling now
pins `ai-parrot>=3.0.0`.

### Breaking
- **Session userdata hard cut** (FEAT-999, #2338): `UserInfo`, `UserProfileKB`, `SessionStateKB`,
  `EmployeeHierarchyKB`, `UserinfoTool`, `EmployeesTool` and the ArangoDB employee hierarchy are
  removed. `UserPreferences` stays. Use the session userdata layer (below) instead.
- **Data Catalog is the only path to data** for the query and database toolkits (FEAT-988, #2326).
  A caller sees only the catalog entries its PBAC clearance allows, and a caller with no session
  sees `public` entries only. `allow_uncataloged` keeps existing `parrot mcp-local querysource`
  setups working during migration; it is off by default. Trusted in-process code passes
  `data_catalog=TRUSTED_INTERNAL`.

### Added
- **Declarative Ontology Agent** (FEAT-1007, #2347): an ontology-governed `OntologyAgent` with
  operation schemas, principal resolution, a policy catalog, policy-guarded tools, a per-turn tool
  scope, a governed context and a graph seed loader. It builds on the company Ontology Agent
  (FEAT-998, #2334) and the ontology agent and `IntentRouterMixin` fixes (FEAT-1003, #2340).
- **Data Catalog** (FEAT-988, #2326): global and per-tenant entries, ordered confidentiality levels,
  REST administration and refresh routes, and a migration set.
- **Session userdata layer** (FEAT-999, #2338): a `userdata` prompt layer, a session profile
  resolver, a Postgres employee hierarchy and self-scoped, authorized employee toolkits.
- **HITL:**
  - sent adaptive cards are updated in Teams (FEAT-993, #2328);
  - approvers can give a reason or comment with a decision (FEAT-996, #2333);
  - manager and channel fixes (FEAT-995, #2332).
- **Voice:** append mode on `/ws/speak`, for streamed text-in narration (FEAT-997, #2331).
- **A2UI:**
  - the coverage and dashboard parity catalog, with its gates closed (FEAT-985, #2303);
  - a catalog-driven A2UI authoring skill (FEAT-1002, #2339);
  - linked-source requested-limit parity (FEAT-994, #2329).
- **Amazon Ergo 1.0** (`us.amazon.ergo-1.0`, us-east-2) as a Bedrock model and an sdd-coder seat
  (FEAT-964, #2304).
- **Bots:** `AbstractBot` gains `agents_dir`, `assets_dir` and `skills_dir`, and
  `IntentRouterMixin` renders enriched clarifications.
- **SDD tooling:**
  - ledger-to-Jira sync (FEAT-986, #2321);
  - strong models are strong-only in the sdd-coder roster (FEAT-987, #2315, #2316);
  - Antigravity twins finish a delegated fix (FEAT-991, #2322);
  - installer asset gates in PR CI (FEAT-992, #2325);
  - `close_resolved_issues` refuses an unreadable `--index` cleanly (FEAT-990, #2313).

### Changed
- **Python 3.11.5** is the minimum supported version (was 3.11.4); the patched dependencies need
  it (#2352).
- **`BaseBot.invoke()` delegates to `ask()`**, so it now runs the intent router and the
  caller-identity binding; `VoiceBot` and `PandasAgent` follow (#2346). The governed ontology
  `invoke()` runs one turn through `ask()` (#2351).
- **Bedrock:** seven end-of-life models move to `RETIRED_MODELS`, and `translate()` raises
  `RetiredModelError` (#2304). Pricing rows for qwen3-coder-next and kimi-k3 (#2308), and Kimi K3
  routes to bedrock-runtime (#2314).
- **Server:** handlers resolve a request-scope tenant set (FEAT-989, #2317).

### Fixed
- **Security:**
  - CodeQL alerts: an employee ID in logs, SHA-1 over session keys, a backtracking regex, and
    exception text returned to the client (#2349);
  - Data Catalog: the UNPIVOT filter bypass, gaps in request-scoped tools, and table aliases that
    rename columns under a forced filter;
  - linked host-fetch hardening: an allow-list, a row cap and reactive hosts (FEAT-1004, #2342);
  - session PDP checks are fresh and assurance-aware (FEAT-1005, #2343);
  - `AbstractBot` tenant isolation and resilience (FEAT-1001, #2336);
  - infographic generation runs through the chat's tenant-scoped lease (#2330);
  - per-call tools are bound to the request instead of registered on the client.
- **Dependencies:** high and moderate Dependabot alerts in filelock, lxml-html-clean, semver,
  tornado, DOMPurify, unzipper, glob, svglib, Soup Sieve, PyTorch and Protobuf (#2350, #2352).
- **Ontology agent:** `CompanyPolicyExecutor` setup is bounded by the execution timeout (#2335),
  and demo mode recreates a stale seed database (#2344).
- **Tools:** `EmployeeToolkit` traversal visibility (FEAT-1006, #2341).
- **Bots:** the reserved agent-name env warning fires only when such a variable is set (#2327).
- **Bedrock:** temperature is omitted for Amazon Ergo.
- **SDD tooling:**
  - `ensure_worktree` no longer strands a branch on an interrupted create (#2311) and resolves the
    primary checkout from any directory (#2312);
  - ledger host delivery never inherits the sandbox push guard (#2306);
  - protected Codex reviews run from sandboxed workers (#2323);
  - the experience namespace registers a repository-relative store (#2324);
  - the packaged `AGY.md` is synced (#2318);
  - test-scope never caches a test that drives a JS toolchain.
- **Wiki:** the techwiki bundle's hyphenated titles and dangling links (#2348).
- **Tests:** PostgreSQL `search_path` contract live evidence (FEAT-1000, #2337), and the 2.3.0
  helper invocations in the wheel smoke (#2310).

---

## [2.3.0] — 2026-12-07 — A2UI parrot-catalog 1.8.0, schema-graph DatabaseToolkit, evolving user memory, voice endpoints

Minor release. Core and its siblings move to `2.3.0`; the `ai-parrot-client-*` satellites and
`ai-parrot-openlit-bridge` move to `1.3.0`. Every sibling now pins `ai-parrot>=2.3.0`.

### Added
- **A2UI parrot-catalog 1.8.0** with every gate open (#2300). The catalog exposes
  `PARROT_CATALOG_VERSION`, and `validate_envelope` takes `props_mode`. New in this release:
  - chart drill, tabs and selection phases (FEAT-983, #2299);
  - `PhotoGallery` (FEAT-981, #2298);
  - Map regions for us-states and ca-provinces (FEAT-982, #2297);
  - Chart micro-charts (minibars, dots, thermometer) and pivot `sort` / `mutedRows` (FEAT-984, #2296);
  - InfoCard `logo` and DataTable `pageSize` / `showCount` (FEAT-980, #2295);
  - InfoCard `titleStyle` (FEAT-979, #2294);
  - the overlays gate (#2293);
  - Carlos-fidelity props (FEAT-977, #2290);
  - linked host sources and a bindable KPICard trend (FEAT-972, #2288);
  - the cross-filter gate (FEAT-950, #2289);
  - the FilterBar v2 gate (FEAT-967, #2285).
- **Schema-graph DatabaseToolkit** (FEAT-938, #2259): an ontology graph with governed SQL. Its
  review gaps are closed: the SQL subset, column rights and legacy paths (FEAT-978, #2291),
  and enrichment fixes (FEAT-976, #2292).
- **Evolving user memory** (FEAT-942, #2260): confirmation, prospective intentions and a
  deterministic gate.
- **Voice speak and transcribe endpoints** over HTTP and WebSocket (FEAT-941, #2233).
- **HITL:** tier lifecycle callbacks, requester confirmation and simpler multi-tier
  definitions (FEAT-940, #2234).
- **Gemini 4 client** with the Interactions API and managed agents (FEAT-937, #2235).
- **AgentTalk:**
  - rate limiting (FEAT-953, #2262);
  - streamed messages carry data (FEAT-970, #2276);
  - a stream failure contract, `PublicAgentError` (FEAT-973, #2281).
- **Turns and events:** a `persist_turn` flag and host-authorized session identity (FEAT-975,
  #2287). `AfterInvokeEvent` / `InvokeFailedEvent` carry the question, the response and
  `turn_id` (FEAT-971, #2280).
- **Remote agents** through the registry write handlers (FEAT-948, #2243).
- **SDD tooling:**
  - the Antigravity Agent as an sdd-coder seat (FEAT-966, #2278);
  - `/sdd-brief` and `/sdd-fix` build through sdd-worker and sdd-coder seats (FEAT-965, #2277);
  - coder engine fixes (FEAT-974, #2279; FEAT-946, #2241).

### Changed
- **Google:** deprecated Gemini models are migrated and the pricing catalog is updated (#2227).
- **Agent handlers:** the LLM override policy lands (FEAT-956, #2253).
- **Toolkits:** a toolkit process no longer loads the A2UI catalog (#2282).
- **Wiki:**
  - SQLite timing records are opt-in, and mcp-local logging stays at WARNING (#2284);
  - federation routes bare overlay ids by `overlay_prefixes` (FEAT-945, #2240).

### Fixed
- **Security:** sandbox escapes through the CommandSanitizer path checks and ShellTool
  `work_dir` / `env` (FEAT-939, #2230).
- **Streaming:**
  - SSE events and WebSocket authentication (FEAT-952, #2258);
  - stream routes now match AgentTalk's identity handling (#2251);
  - the WS stream route's URI policy uses the token's identity (#2255).
- **Bots:**
  - Claude on Bedrock works from a bot, and `ask_stream` forwards `max_iterations` (#2301);
  - the custom-LLM opt-in persists and chat permissions are honored (#2257);
  - terminal invalid-index hydration and a visible wrapper BLOCK (FEAT-957, #2256).
- **Durable conversation memory:** the durable sequence-floor read on save is bounded (#2252).
- **Dream:** interrupted publications are recovered and retry starvation is prevented (FEAT-944, #2239).
- **HITL:** expense tier 3 sets its own requester message (#2244).
- **A2UI:** `measure_first_shot` counts a provider truncation as a failed prompt (#2286).
- **Observability:** agy (the Antigravity CLI) maps to `gen_ai.system` gemini (#2283).
- **Wiki:**
  - the glossary keeps the deprecated qualifier on expansion and per-sense lines (#2238);
  - dangling techwiki `ref:` links no longer fail the bundle check (#2254).
- **Tests:**
  - test-scope reports record non-pytest runners (#2261);
  - agent-memory test lifecycle debt (FEAT-947, #2242).

---

## [2.2.0] — 2026-12-02 — Agent Memory and Agent's Brain, durable conversation turns, procedural plane, wiki glossary

Minor release. Core and its siblings move to `2.2.0`; the fifteen `ai-parrot-client-*`
satellites and `ai-parrot-openlit-bridge` move to `1.2.0`. Every sibling now pins
`ai-parrot>=2.2.0`. The supported Python floor rises to `>=3.11.4`.

### Added
- **Agent Memory** (FEAT-892, FEAT-907): a unified memory mixin with user knowledge and
  dynamics, configuration contracts, and automatic recall for user and episodic memory,
  tested end to end (FEAT-904); cross-scope episodic citations and reviews (FEAT-903); shared
  local embeddings and scoped semantic recall tools.
- **Agent's Brain** (FEAT-889): an operational, tenant-scoped brain for any agent. Executed
  tool attempts become tool episodes, and a user-memory forget reaches the brain pages
  derived from that user's episodes.
- **Durable conversation memory** (FEAT-886): event-driven turn persistence through a
  ChatStorage subscriber, tombstone-first deletion, history hydration from ChatStorage, and
  rich history. Turns are saved outbox-first, one at a time per session (FEAT-895).
- **Procedural graph plane** (`procedure`, FEAT-891) with guards (FEAT-899).
- **Expert stages and dispatch modes** (FEAT-890): a generic gate host and SDD expert
  delegation (FEAT-778 phases 3–4).
- **Accounting metrics layer** (FEAT-713): chart-of-accounts rollups compiled to
  deterministic queries.
- **WikiToolkit glossary of terms** (FEAT-917): glossary tools, term files and write-through.
- **Agent as a local stdio MCP server** (FEAT-877).
- **Redis user stores** (FEAT-878): local installs no longer need MongoDB; Studio handlers
  dispatch BYOK Redis.
- **Packaged PostgreSQL migrations** (FEAT-884).
- **DatasetManager:** a semantic source via `add_semantic()` (FEAT-880), an optional dataset
  router, and lower PandasAgent latency (FEAT-931).
- **Bookstore:** notebooks over a shared PageIndex store (FEAT-876) and optional PyMuPDF
  layout for PDF ingestion (FEAT-875).
- **Per-agent environment LLM credentials** and a default key for AgentsFlow (FEAT-882).
- **Skills:** a token limit, `/trigger` caching and skill loading routed by the question
  (FEAT-910).
- **SDD:** experience memory (`experience.pitfall`, FEAT-887) and
  `parrot sdd experience export` (FEAT-905); the Necessity Ladder least-new-code gate
  (FEAT-908); `--env KEY=VALUE` for `parrot sdd launch worker` (FEAT-929);
  `parrot sdd task close` closes `/sdd-brief` tasks in place (FEAT-901); extra writable
  sandbox paths declared by the operator.
- **Voice:** a Gemini STT backend and a language hint for `AgentTranscribeOnly`.
- **Server:** an `ENABLE_UI_ADMIN` flag that turns the admin UI routes on or off.
- **OpenTelemetry attribution:** spans carry the agent and the tenant, including for agents
  that override `ask`, and record model client latency.

### Changed
- **Gemini 4 support:** `google-genai>=3.6.1`; the Gemini API-key path pins `v1beta`.
  Bookstore defaults to `google:gemini-3.5-flash`.
- **Anthropic SDK** upgraded to `anthropic>=2.7.0`, adding Claude Fable 5.2 to
  `AnthropicClient` (FEAT-911).
- Model deprecation follow-ups: the o3/o3-pro Responses-only path and the gpt-5-nano
  `max_tokens` exception are removed (FEAT-719).
- The Studio Assistant's LLM provider is configurable, and its client is built through
  `LLMFactory`.
- The Claude agent prefers Claude Code session auth over `ANTHROPIC_API_KEY`.
- Python floor `>=3.11.4` in every package and in both installers.
- Dependencies: `onnxruntime>=1.32.0`, `pytest-asyncio` 1.5.0, `ipython` 9.18.1,
  `mkdocs-glightbox>=0.5.3`.
- The sdd-worker format hook runs black only when the repository configures `[tool.black]`.

### Fixed
- **OUTPUT guardrails:** `PandasAgent.ask` answers are scanned (FEAT-893), as are
  presentation wrappers (FEAT-894) and the text answer beside a structured output
  (FEAT-898); PandasAgent reuses guardrail verdicts (FEAT-923); governed frames stay out of
  shared REPL state (FEAT-924).
- **Tool isolation:** TOOL_OUTPUT guards (FEAT-932) and execution-policy routing (FEAT-933)
  are applied per dispatch on shared tool instances; handler uploads and tools are isolated
  (FEAT-928).
- **ChatStorage hot tier:** it is never seeded partially or from the legacy prefix fallback,
  and deleted turns are not resurrected. Conversation listing reads session tombstones in
  one batch (FEAT-897).
- GroqClient's streaming tool loop and default model (FEAT-896); PandasAgent early-return
  persistence and Redis unset dimensions (FEAT-921).
- Wiki and ledger SQLite hardening (FEAT-902); atomic gate transitions (FEAT-918); ledger
  audit reports an invalid cursor and every append drains on cancellation (FEAT-919).
- MS Teams shrinks oversize Adaptive Cards instead of dropping the turn. Dataset fetch
  classifies terminal errors and stops retrying them. The formdesigner `promote()` upsert is
  fixed. `onAfterSubmit` carries the plausibility verdict and the submission id (FEAT-920).
  Telegram confirms browser logins (FEAT-906).
- Cross-session recall provenance (FEAT-925); execution plan recovery and a checkpoint import
  cycle (FEAT-926); the episodic cache and redacted reviews (FEAT-930).
- Tooling: xdist workers in a worktree collect that worktree's tests (FEAT-912); pytest 9
  strict markers (FEAT-913); the wheel smoke test (FEAT-915); wheel-only foreign repositories
  (FEAT-922); MCP config hardening and legacy shell-prefix fixes (FEAT-881); a symlinked
  legacy `bin/uv` guard (FEAT-872); Gemini Live envelope tests (FEAT-883).

---

## [2.1.3] — 2026-11-10 — PageIndex segment store and optimizer, ontology backend, AGY compatibility

Patch release. Core and its siblings move to `2.1.3`; the fifteen `ai-parrot-client-*`
satellites and `ai-parrot-openlit-bridge` move to `1.1.3`. Every sibling now pins
`ai-parrot>=2.1.3`.

### Added
- **PageIndex segment store:** immutable document revisions, `list_documents` / `outline` /
  `read_pages` / `read_segments` read tools, and an injection scan on every import path.
- **PageIndex layout structure builder:** heading detection, outline repair for out-of-order
  bookmarks, anchored attach, and framed LLM structure prompts.
- **PageIndex tree optimizer:** `optimize` with an evaluation harness, OKF alias resolution
  and bundle export rewriting, and bounded LLM inputs.
- **PageIndex local MCP toolkit:** `PageIndexToolkit` constructible without an LLM, bounded
  retrieve output (`max_result_chars`), and a packaged template and example.
- **Agentic retrieval** for PageIndex (deadline-bound snapshot) and for Bookstore
  (`BookstoreOrigin`, `ask` and `doctor` CLI commands, frozen evaluation fixture).
- **Ontology backend:** `PostgresOntologyStore`, snapshot store and sources, read-only
  vocabulary HTTP routes, a shared conformance suite, and a CI job for the vocabulary
  PostgreSQL tests.
- **Postgres crew storage** (FEAT-860).
- **Telegram browser auth and open mode:** dual-mode login pages (FEAT-854).
- **Queued commands for integrations:** Telegram topic and reply routing for every result
  type, paginated `GitToolkit` PR context reads, and full-review report rendering.
- **Client tool loop capability:** a `supports_tool_loop` flag; `AbstractBot` warns once at
  `configure()` when its client has no tool loop.
- **Roost:** `RoostEndpoint` runs `WAKE_LLM` / `RUN_TOOL` turns in tracked background tasks.
- **AGY (Google Antigravity) compatibility for SDD:** launcher preflight (refuses the snap
  build, fails closed on the worker sandbox), a ported `sdd-autopilot`, Google sub-agents
  (`sdd-coder`, `code-reviewer`, `qa-runner`), and an AGY permission hook.
- **Review evidence:** `record_review` publishes a `ReviewArtifact`.

### Changed
- Installers pin the uv SHA-256, add a PowerShell probe, `--install-cli`, and a `py`
  launcher; the POSIX and PowerShell installers resolve uv at runtime; the installers accept
  the `pageindex` component.
- Test scope: one green-cache namespace; contract runner settings reach the invocation.
- `parrot doctor` references corrected to `parrot self doctor`.

### Fixed
- Dangerous-actions guard matches protected branches as whole tokens and refuses to disable
  push protection over a common push URL.
- `mcp-local`: a portable `--config` resolves from the main checkout inside a linked worktree.
- The sandbox binds the sdd-coder evidence store (HOTFIX-c61e28722cca-1).
- Bookstore `add_book` upserts the card before invalidating the graph.
- Review-round fixes across PageIndex, ontology, Postgres crew storage, queued commands and
  AGY: `zip(strict=True)`, JSON parsing when wrapped in prose, the generation grace floor,
  and stdout purity of the stdio server.
- CI fails PRs whose `uv.lock` is stale; the `ontology-store` extra is fixed in CI and the
  lock is regenerated for the ontology extra.
- Test suite: nine test files realigned after nightly failures; a stub-isolation guard covers
  the whole `parrot` namespace; the Google installer tests stay out of the real `$HOME`.
- Wiki: 35 dangling references unlinked.

---

## [2.1.2] — 2026-11-07 — Worktree root under .parrot/, --stale work-loss fixes, A2UI body limits

Patch release. Core and its siblings move to `2.1.2`; the fifteen `ai-parrot-client-*`
satellites and `ai-parrot-openlit-bridge` move to `1.1.2`. Every sibling now pins
`ai-parrot>=2.1.2`.

### Changed
- **Worktree root moves to `.parrot/worktrees/` (FEAT-802, hard cut).** The SDD worktree
  root is resolved by `parrot.sdd.scripts.worktree_root` (`parrot sdd worktree root` prints
  it; `WORKTREE_BASE_PATH` overrides it; `conf.WORKTREE_ROOT` / `WORKTREE_DIR` follow).
  `parrot sdd install` and `parrot self doctor` refuse while worktrees remain registered
  under the legacy `.claude/worktrees/` and print the migration recipe (`mv` +
  `git worktree repair`); the dangerous-actions guard, the installer ignore block, the e2e
  supervisor, every command/agent/rule twin and the human docs name the new default.
  Orphan directories left under the legacy path are not scanned by `worktree remove --stale`.

### Removed
- **`/enable` OAuth2 compatibility route and `EnableResponse` (FEAT-821).** Integrations
  enable through the current endpoint only.

### Fixed
- **`parrot sdd worktree remove --stale` work-loss holes (FEAT-823):** an orphan pool
  directory still holding registered worktrees is refused (children listed with their
  dirty/unpushed counts), a deregistered checkout whose `.git` survives is refused when it
  has work to lose or its state cannot be read, and symlinks are skipped with a warning;
  regression tests and the orphan taxonomy are documented in `/remove-worktree`.
- **A2UI body limits (FEAT-822):** a capped body reader with `413` helpers, bound before the
  read, so a sub-app's `client_max_size` no longer goes unenforced.
- **Roost (FEAT-825/827):** `ask_agent` carries the conversation id; `MatrixCarrier` carries
  `RoostMessage.hops`, with a Matrix crew wake adapter and an endpoint factory seam.
- **`worktree sync-base` test gaps (FEAT-820):** `resolve_target` / `resolve_base_branch`,
  the never-push guards and up-to-date advisory, the push-protection truth table, an
  unrecovered abort and the CLI exit-code mapping are now covered.
- `parrot sdd launch worker --tmux` crashed under `python -S` when importing `parrot`.
- `parrot self doctor` gives each bwrap probe level a writable `/proc`.
- `formdesigner` quotes SQL identifiers as defense in depth.
- Dependencies: `pypdf` and `pyasn1` Dependabot high alerts patched; `maturin` 1.14.1 → 1.16.0.

---

## [2.1.1] — 2026-11-05 — First published 2.1.x; documentation site and technical-wiki fixes

Patch release. Core and its siblings move to `2.1.1`; the fifteen `ai-parrot-client-*`
satellites and `ai-parrot-openlit-bridge` move to `1.1.1`. Every sibling now pins
`ai-parrot>=2.1.1`.

**`2.1.0` never reached PyPI** — its `deploy` job was skipped because the
`smoke-sdd-foreign` release gate failed. `2.1.1` is therefore the first published
`2.1.x`: everything listed under `[2.1.0]` ships here as well.

### Added
- **Informative documentation site (FEAT-803):** a GitHub Pages site with chapter
  overviews (hub, core, data, integrations), tutorials (first chatbot, first agent,
  first tool, deployment), a minimal-configuration section and a curated tools page,
  built strictly with overlay verification.

### Fixed
- **Release gate (the `2.1.0` blocker):** `remove_worktree`, `techwiki_check`,
  `worktree_baseline`, `worktree_push_protection` and `worktree_sync` were documented in
  the installed markdown with no C3 scenario in `test_wheel_only_foreign_repo.py`, which
  failed `smoke-sdd-foreign` and skipped the PyPI publish.
- **Technical wiki (FEAT-818/819 + hotfixes):** generated API pages emit Markdown links
  instead of `[[wiki links]]`; artifact-forbidden characters are sanitized out of page
  names; a single API Reference index page is linked from the sidebar; links in generated
  pages are rewritten and validated; a re-export is linked only when its target has a
  page, and a generated page's final link is no longer re-resolved; a package with no
  public members of its own still renders an index page.
- `IdentifiedProduct` tolerates null LLM values.

---

## [2.1.0] — 2026-11-05 — Gemini 2.5 retirement, per-component LLM defaults, worktree sync-base, technical wiki

Minor release. Core and its siblings move to `2.1.0`; the fifteen `ai-parrot-client-*`
satellites and `ai-parrot-openlit-bridge` move to `1.1.0`. Every sibling now pins
`ai-parrot>=2.1.0`.

### Breaking changes
- **Gemini 2.5 retired from the catalogue (FEAT-798).** Google shuts down `gemini-2.5-pro` /
  `gemini-2.5-flash` on 2026-12-01 (2.5 TTS / native-audio on 2026-11-17). `GoogleModel` drops
  `GEMINI_2_5_PRO`, `GEMINI_2_5_FLASH` (+ `_PREVIEW`), `GEMINI_2_5_FLASH_TTS`, `GEMINI_2_5_PRO_TTS`
  and `GEMINI_COMPUTER_USE`; `VertexAIModel` drops its two 2.5 members; `GoogleVoiceModel` loses its
  2.5 members. Pro-class defaults move to `gemini-4-argon`, flash-class defaults to
  `gemini-3.8-flash`, Live to `gemini-3.8-live`, TTS to `gemini-3.8-flash-tts`. `flash-lite` and
  `flash-image` members stay. Code referencing the removed members must switch.

### Added
- **Per-component LLM defaults (FEAT-796):** `AGENT_LLM`, `CREW_LLM`,
  `EXPERT_{JUDGMENT,BALANCED,TEMPLATED}_LLM` and `<COMPONENT>_<PROVIDER>_API_KEY` settings, with
  per-component usage tags.
- **`parrot sdd worktree sync-base` (FEAT-806)** — cherry-pick a base fix into a sandboxed
  worktree, with a stale-base advisory; refusal classification and transport hardening
  (FEAT-813/814). **`parrot sdd worktree baseline`** — a runnable base-ref checkout with native
  `.so` files synced.
- **Technical reference wiki (FEAT-801):** technical docs moved to `wiki/` (275 pages), an API
  reference generator, a `techwiki.yml` sync workflow and the `ai-parrot[techwiki]` extra.
- **SDD worker lifecycle:** tmux completion receipts and host notifications (FEAT-793);
  `parrot sdd uninstall --stalled/--keep`, `parrot sdd worktree list|remove` and `/remove-worktree`
  shipped to all hosts (FEAT-795); `parrot self doctor` detects bwrap nested-userns support; SDD
  sandbox OS setup guide.
- **Form designer:** BOOLEAN fields render Yes/No radios in HTML5 and PDF (FEAT-800).
- **Studio prompt library:** `agent_id` and `sort_order` columns (migration 0009, FEAT-794).
- GitHub reviewer test matrix completed (FEAT-817).

### Fixed
- Installer portability: Google config forms inferred per file, shared portable toolkit entries in
  the user-global Gemini config, no guard hook baked to one machine's venv (FEAT-804).
- SDD decisions: snapshot compares stored page hashes; ingest re-encodes legacy ADR envelopes
  (fixes the `SNAPSHOT_UNSTABLE` gate); hashless pages refused (FEAT-807/808/809/810).
- Native Claude sandbox becomes the default backend when launcher markers are present; the Bash
  hook is idempotent so auto mode can review it; gh-only worker access with host-side `/sdd-done`;
  persistent tiktoken cache for sandboxed workers; dirty guard checks tracked changes only.
- sdd-coder: record tools accept validated review/feedback models; a failed native prepare frees
  its seat; re-dispatched attempts take the next free slot (FEAT-812).
- A2UI KPI: linked row-scalar bindings marked optional on empty snapshots (FEAT-816).
- Ledger outbox sets aside unclaims of terminal issues instead of blocking the batch; wiki prunes
  stale `wiki.db.bak-*` sidecars and reports malformed frontmatter as one warning.
- TUI composer awaits `TextArea._on_key`; prompt library keeps `created_by` on update.

### Dependencies
- `google-genai>=2.34.0`, `pytest-asyncio` 1.4.1, `pytest-mock` 3.17.0.

---

## [2.0.0] — 2026-11-03 — Parrot installer and noun-grouped SDD CLI, Connections, Domain Experts, Squawk

Major release. Core and its siblings move to `2.0.0`; the fifteen `ai-parrot-client-*`
satellites and `ai-parrot-openlit-bridge` move to `1.0.0`. Every sibling now pins
`ai-parrot>=2.0.0`.

### Breaking changes
- **SDD CLI is noun-grouped, with no aliases (FEAT-633 C26/C30).** `parrot sdd run <module>`
  is gone: use `parrot sdd <noun> <verb>` (`task close|finalize|heal|review validate`,
  `worktree ensure|guard`, `ids reserve|check`, `tests select|report|e2e-closeout`,
  `closeout run|resolve-issues`, `docs parse`, `hooks dangerous-actions`).
  `parrot devloop launch-worker` is now `parrot sdd launch worker` (+ `launch brief|fix`).
  Repo-local `scripts/sdd/*` invocations move into the package.
- **`bounded-source` toolkit moved to core** as `parrot.tools.optimizations` (FEAT-633 C35);
  `parrot_tools.tool_optimizations.*` remain as aliases of the same modules.

### Added
- **Parrot installer (FEAT-633):** `parrot sdd install|status|uninstall` and
  `parrot claude install` set up SDD in any git repo — commands, agents, hooks, ledger,
  a managed `.gitignore` block (navconfig `env/.env`, `/logs/`, `/outputs/`, `.parrot/`),
  base-branch preparation (`--base-branch`, `--hotfix-base`, `--push-base`), the
  `sdd-coder` and `bounded-source` MCP toolkits with a seat-availability report, and a
  portable Python dangerous-actions guard (`--no-dangerous-guard`). `parrot self doctor`
  checks host configs for cross-repo collisions.
- **Native Claude sandbox for SDD execution** (FEAT-768) and tmux worker sessions named
  `sdd-<feat-id>-<slug>`.
- **Connections** — principal-keyed delegated auth (FEAT-773) for CLI agents and local MCP
  (FEAT-774), Web + Slack (FEAT-777), MS Teams (FEAT-775) and Telegram (FEAT-776), with a
  default `allow_connections` policy.
- **Domain Experts** (FEAT-778) with per-expert model overrides and Roost query traces (FEAT-790).
- **Squawk**, a typed binary inter-agent protocol — tranche 1 (FEAT-746, `ai-parrot-squawk`).
- Passkey (WebAuthn) sign-in in the Admin UI (FEAT-772); Semantic Layer example agents
  (FEAT-769); unified usage and cost metrics per SDD spec (FEAT-783); SDD decision audit
  (FEAT-784); studio named test conversations.

### Fixed
- Roost: caller authority, fail-closed serving, runtime budget enforcement and
  PermissionContext binding (BRIEF-59d1cb0c9814, FEAT-786, FEAT-788).
- Security: RBAC gate on `POST /forms/export`; `MCPToolAdapter` rejects undeclared and
  reserved arguments; E2E exploration agents' Write tool confined; guard denies
  `+refspec` force-pushes to protected branches (FEAT-792).
- Identity Vault store bound at startup and AgentTalk wired into OAuth hydration;
  Jira web OAuth2 registration (FEAT-791).
- Gemini cache+tools 400 and verbatim stream chunks (FEAT-781); OpenAI completion params
  (FEAT-770); CVE toolkit OSV CVSS scoring and malformed-body handling.
- SDD: `ensure_worktree` recovers after a failed verification; `/sdd-spec` and `/sdd-task`
  publish the base branch; parallel `/sdd-fix` sessions cannot close each other's claims.
- OpenTelemetry and the default executor are torn down on shutdown.

### Dependencies
- `anthropic` 2.3.0, `claude-agent-sdk` 0.2.174, `sentence-transformers>=6.2.0`, `ruff>=0.17.2`,
  `pylint` 4.1.3, `mkdocs-material>=9.8.0`.

## [1.2.6] — 2026-10-29 — Follow-up suggestion chips, metric registry, A2UI diagrams, agent security guardrails

Every distribution moves one patch step (`ai-parrot-pipelines` to `1.3.6`, `ai-parrot-server` to `1.3.5`,
`parrot-formdesigner` to `1.3.2`, `ai-parrot-semantic` to `1.3.2`, the other core-line packages to `1.2.6`,
satellites to `0.4.6`). Satellites are re-pinned to `ai-parrot>=1.2.6`.

### Security

- **Agent security guardrails (FEAT-761)** — jailbreak classifier on an engine chassis (bake-off-pinned
  winner, DAN false-positive fixes, off-loop matcher), `PromptLeakageGuardrail` with canary redaction,
  retrieved vector chunks scanned through the `TOOL_OUTPUT` pipeline, rendered-prompt capture, and
  content-free security events.
- **Metric registry tenant isolation** (FEAT-756 review) — per-call tenant isolation, no LLM-supplied
  tenant argument, private metrics hidden from non-owners.
- **Browsing recordings** — recording path overrides are confined and symlink escapes rejected.

### Added

- **Follow-up suggestion chips (FEAT-752)** — `SuggestionProvider` protocol + `SuggestionEngine` (skill,
  presentation, explain and LLM providers, bounded total deadline), deferred suggestions in `ask_stream`
  with a stream trailer, `AIMessage.suggestions`, a Svelte `SuggestionChips` row in AgentChat, Telegram
  suggestion keyboards, and Studio configuration fields.
- **Metric definition registry (FEAT-756)** — Postgres `MetricDefinition` store with compare-and-set
  versioning, period presets / comparison windows / series buckets, source executors,
  `MetricDefinitionsHandler` REST lane, Flex `kpi-table.md` importer, and a `MetricSuggestionProvider`.
- **Inline A2UI component routing (FEAT-755)** — catalog JSON Schema → Pydantic structured output, inline
  prompt builder and feasibility rules, `a2ui_component` kwarg on `ask()`.
- **A2UI `MermaidDiagram` (FEAT-753)** — catalog component, builder and `MermaidDiagramTool`, fail-closed
  source validator, Svelte renderer (mermaid ^11.17.2), degradation for SSR-HTML/PDF, Adaptive Cards and
  interactive HTML.
- **A2UI C4 diagrams (FEAT-754)** — `build_graph(level=)` + `build_c4_diagram`, C4 types/symbols and
  projected boundary frames in `A2UIGraph`.
- **Browsing session recording** — opt-in recording on both driver paths, finalized recording exposed on
  close; Playwright is now the default driver.
- **E2E browser screencast logs (FEAT-762)** — active-page screencast capture for the e2e-ui-tester
  (`ai-parrot-server[screencast]` extra: `av`, `pillow`).
- **SDD tooling** — `/sdd-done` closeout hooks (FEAT-764: `jira.transition`, `telegram.send`,
  `push.send`, `webhook.post`; `--resolve-jira` removed), ledger outbox integration (FEAT-758), ADR-prefixed
  aliases with exact/local resolution (FEAT-760), per-seat `effort` for sdd-coder seats.

### Fixed

- **Jira** — issue links built from the site URL instead of the API gateway.
- **GitHub reviewer** — ticket / feature id resolved from branch and title, never the PR body.
- **Telegram** — suggestion-keyboard guard no longer raises when the store was never set.
- **Dev-loop sandbox** — sandboxed seats and `sdd-worker` never load the `user` setting source; RTK rewrite
  applied inside the sandbox hook with its data dir kept read-only.
- **sdd-coder** — stdin isolated at every MCP-served spawn site; silent exit paths logged.
- **Semantic layer packaging** — version unpinned in the packaging test; conflicting `--package` flag dropped
  from the CI sync.

### Dependencies

- `ruff` >=0.17.2 (dev), `mkdocs-material` >=9.8.0.

---

## [1.2.5] — 2026-10-27 — Semantic layer, Roost inter-agent protocol, MS Teams auth/forms hardening, ledger event sync

Every distribution moves one patch step (`ai-parrot-pipelines` to `1.3.5`, `ai-parrot-server` to `1.3.4`,
`parrot-formdesigner` to `1.3.1`, `ai-parrot-semantic` to `1.3.1`, the other core-line packages to `1.2.5`,
satellites to `0.4.5`). Satellites are re-pinned to `ai-parrot>=1.2.5`.

### Security

- **Dependency CVE/GHSA bumps**: `dompurify` → 3.4.17 (GHSA-cg2g-xh64-v4q7, `SAFE_FOR_TEMPLATES` shadow-root
  bypass), `Pillow` → >=13.0.0 (CVE-2026-112900), `pypdf` → 6.21.2 (CVE-2026-115572), `black` → 26.10.1
  (CVE-2026-114134), `brotli`/`brotlicffi` → 1.2.1 (GHSA-9v8h-qqgm-4m35).
- **Request-scoped RLS injection and non-shared dataset sources** (FEAT-738) — dataset-manager handlers no
  longer leak row-level-security context or a shared source instance across requests.
- **MS Teams submit-envelope fail-closed tenant isolation** (FEAT-733) — unsigned/mis-paired signing secrets
  are refused rather than silently accepted; documents the escape hatch and tenant resolution.
- **MS Teams user-auth lane hardening** (FEAT-729) — fail-closed exchange gate and Token Service user-id
  fixes from code review.
- **MS Teams FormDesigner mixin hardening** (FEAT-745) — wizard fall-through guard, fail-closed tenant map,
  state cleanup.
- **`repl_worker` unpickle allowlist widened** alongside the pandas-3 Arrow value fix (pre-existing allowlist
  was too narrow for legitimate Arrow-backed DataFrame payloads).

### Added

- **Semantic Layer (FEAT-704)** — new `ai-parrot-semantic` package: governed metric queries for agents, with
  security-gated raw SQL and guarded hand-off tools (M10b).
- **Roost — local inter-agent sub-protocol over Squawk (FEAT-747)** — performatives, agent registry,
  blackboard, Matrix/EventBus/working-memory integration for local inter-agent communication.
- **A2UI dialect for `parrot-formdesigner` (FEAT-650)** — serve, export, and translate `FormSchema` ⇄ A2UI.
- **Serve FormDesigner forms from a Teams agent (FEAT-734)** — `/getform` mixin + toolkit.
- **FormDesigner validation audit trail (FEAT-732)** and **FormBuilder LLM-validation enforcement policy +
  quota (FEAT-728)**.
- **Materialize a chat turn as a linked widget (FEAT-757)** — A2UI linked-surface materialization for
  agent-function/querysource-backed widgets.
- **Parrot telemetry event fan-out (FEAT-710)** — lifecycle events now fan out to the EventBus.
- **Shared Ledger Event Log (FEAT-694)** — cross-machine work-ledger sync via git hooks; retractable coder
  feedback via `insight.superseded` tombstones (FEAT-723).
- **`GitHubReviewer` — SDD spec as a second acceptance-criteria source (FEAT-759)**.
- **Double-`configure()` is not a crash (FEAT-721)** and **worktree native artifact sync (FEAT-722)** —
  `.so` artifacts now sync automatically into feature/attempt worktrees.
- **Model deprecation follow-ups (FEAT-719)** — Veo → Omni, Computer Use 3.8, `gpt-transcribe`.

### Fixed / Internal

- **One importable identity per package test tree (FEAT-618/720)** — resolves wheel-layout test collection
  collisions.
- **Re-armed the observability auto-boot** (`set_bootstrap_hook`, FEAT-725).
- **Configure-override idempotency & `speech_report` hardening** (FEAT-726); repaired
  `test_configure_applies_tooling`, red since birth (FEAT-727).
- **One owner for the Jira credential** (FEAT-735, vault token sync tech debt); `sdd_coder` MCP surface now
  accepts every id/tier its engine already accepts (FEAT-736); plausibility coverage reporting and prompt
  length caps (FEAT-737).
- **Admin UI accepts every upload the backend stores, and reports what it stored** (FEAT-739); formdesigner
  A2UI import/list membership + leak fixes (FEAT-743).
- **`/sdd-fix` Fast lane now runs in its own worktree**, never the main checkout (FEAT-740).
- **Reel unit tests**: repaired stale Veo fixtures and bounded per-test runtime (FEAT-744).
- **`repl_worker` protocol fixes**: Arrow transport for DataFrame values (FEAT-750); snapshot survives
  guard-refused values (FEAT-751).
- Routine dependency bumps: `mkdocstrings`, `onnxruntime`, `aiounittest`.

---

## [1.2.4] — 2026-10-22 — Per-tenant skills, Fireflies insights agent, Jira CLI, OTLP metrics fan-out

Every distribution moves one patch step (`ai-parrot-pipelines` to `1.3.4`, `ai-parrot-server` to `1.3.3`,
the other core-line packages to `1.2.4`, satellites to `0.4.4`). Satellites are re-pinned to `ai-parrot>=1.2.4`.

### Migration

- **`navigator.ai_bots` must be homologated with `BotModel`** — `sdd/migrations/ai-bots-homologate-botmodel.sql`.
  `BotModel` is `Meta.strict = True`, so asyncdb selects every declared field by name and a missing column
  (e.g. `toolkit_config`) fails *every* bot load. FEAT-716 restores tolerance for legacy columns via a kwargs
  fold, but running the migration is the supported path.

### Security

- **Locale-directory traversal in the narration engine** (CWE-22): locale directories are now selected from a
  directory listing instead of being built from the caller's locale string.
- **Chat-level authorization in `FirefliesInsightsAgent`** (FEAT-715), plus revision supersede and Jira markup
  escaping.
- **Per-tenant skill isolation (FEAT-707).** Tenant skill hardening, rejected empty tenant ids, tool-less
  tenant layers, and HTTP handlers that drop any client-supplied tenant before forwarding.
- **Wiki clone origin** is parsed as a host before matching (CodeQL `cs:228`); project/shared root walks never
  climb into the system temp directory.
- **Prompt-injection guardrail (FEAT-714).** `ThreatLevel` gains a total ordering so threat comparisons cannot
  silently mis-rank; malformed threat levels are surfaced at debug rather than swallowed.

### Added

- **Per-tenant skills for `SkillRegistryMixin` (FEAT-707).** `AGENTS_DIR/{agent_id}/tenants/{tenant}/skills/`
  shadows the global tree by name and `/trigger` per request (`global_only` skills cannot be shadowed, learned
  skills stay global). `ask(tenant=...)` / `ask_stream(tenant=...)` binding hooks, a tenant-aware
  `NarrativeMixin.narrate()`, and `parrot/skills/tenancy.py`. See `docs/skills/per-tenant-skills.md`.
- **`FirefliesInsightsAgent` (FEAT-715)** — meeting-transcript insights with human-approved Jira ticket
  creation — plus a wiki **inbox watcher** (`knowledge/wiki/inbox/watcher.py`) with a stability probe and a
  lazy watchdog gate. Docs: `docs/agents/fireflies-insights.md`.
- **Jira toolkit upgrades (FEAT-696).** Extracted 3LO OAuth helpers, a local token store and credential
  resolver, a Jira Knowledge Base model (`jira_kb.py`, ruamel round-trip), and a `jira` CLI
  (`auth`, `status`, `logout`, `sync-kb`). New dependency: `ruamel-yaml>=0.18`.
- **Workday worker event history and job changes (FEAT-706).** `worker_event_history` / `worker_job_changes`
  handlers and the `worker_event` model, plus `wd_get_position` and `wd_get_job_profile`. Docs:
  `docs/tools/workday-worker-history.md`.
- **OTLP metrics fan-out and env-level switches (FEAT-705).** `setup_telemetry()` now builds one metric
  exporter per `otlp_targets` entry (with per-target headers), matching the trace path, and trace/metric
  export can be toggled from the environment.
- **Language-agnostic validation runners (FEAT-709).** A runner registry with pytest, vitest, cargo (stable
  libtest text parser) and `parrot-e2e` adapters; verdict models and a `validation_failed` outcome; a
  fail-closed task-tier gate with same-seat repair; a dispatcher `run_validation` tool; repo
  `test_runners.toml` and UI vitest in the nightly matrix. Docs: `docs/dev_loop/validation-runners.md`.
- **Contract-driven test selection (FEAT-699).** A Validation Contract in the spec template and `/sdd-spec`,
  cached into the per-spec index header by `/sdd-task`; a content-addressed green cache across merges;
  baseline-aware verdicts; a nightly full package-suite workflow on `dev` that fails on new reds. Docs:
  `docs/sdd/test-selection-validation-contract.md`.
- **Shared ledger event log (FEAT-694).** `sdd/ledger/events.jsonl` with managed `parrot-ledger` git hooks,
  `/sdd-done` rotation, and a codex twin.
- **`/sdd-brief` hotfix flow (FEAT-698).** Research-first briefs for hotfixes and single-issue fixes — no
  FEAT/TASK ids, `HOTFIX-<KEY>-<N>` local ids, worktree provisioned via `ensure_worktree --brief-key`, and an
  Antigravity twin that keeps each host's hand-off native.
- **Parallel research for `/sdd-proposal` (FEAT-708).** Independent research lanes, citation-identity dedup
  into canonical `F001+` findings, and citation verification through the new `sdd-contract-probe` agent
  (which also gains a `file` check kind for `path:NN` citations).
- **Code-enforced E2E closeout gate** in `/sdd-done` and both its twins; **ledger snapshot removal guard**
  wired into CI (FEAT-712).
- **GitHubReviewer and Jira standup.** Reports the tickets resolved or closed in the last 24 h, its own Google
  key, open-only `today_pr`, a strict `/review_pr` gate. Docs: `docs/jira-standup.md`.

### Changed

- **`use_tools=False` is honoured** in `ask`, `ask_stream` and `conversation`, and in the generated prompt.
- **dev-loop seats.** `luna` replaced by `sol` and `opus` added to the strong seat roster; in-process seat
  `max_turns` scales with the task's declared file count; a `max_turns` overrun no longer suspends the seat.
- **Scheduler.** The aiohttp Redis attachment is configurable via `SCHEDULER_REDIS`.
- **Ledger audit (FEAT-717).** `claim_conflicts` is stateless; `live_claims()` filters superseded claims, and
  `issue.superseded` supersedes a claim.

### Fixed

- **Images.** `parrot-formdesigner` applies EXIF orientation before generating thumbnails; zero-denominator
  `IFDRational` and NaN/Inf convert to `None` for valid JSON (NAV-10288).
- **Google Drive.** Download retry seeks back on `BinaryIO`; resumable chunks expose `Retry-After`.
- **`AgentCrew.__init__`** honours all four Google credential signals.
- **Telegram** renders a `/call` result as a code block, not as prose.
- **Tool registration** keeps the class-name alias when every claimant is the same class.
- **E2E `up`** keeps the detached daemon alive when the launcher exits.
- **Wiki inbox** probes candidate stability concurrently.
- **SDD infra.** Ledger snapshots are compared at the merge base; `sdd-contract-probe` is invocable on every
  host; `check_task_graph` respects `parallelism_notes` that name the creator; `close_task.sh` resolves a
  parrot-capable interpreter for its `task.closed` emission.

---

## [1.2.3] — 2026-10-16 — GraphIndex core seams, planogram appearance rules, Gemini upgrade

Every distribution moves one patch step (`ai-parrot-pipelines` to `1.3.3`, `ai-parrot-server` to `1.3.2`,
the other core-line packages to `1.2.3`, satellites to `0.4.3`). Satellites are re-pinned to `ai-parrot>=1.2.3`.

### Removed

- **GraphIndex legacy aliases (FEAT-540).** `OntologyGraphStore` and `execute_traversal` aliases are gone;
  use `ArangoOntologyGraphStore` and its typed traversals. `persist.py` is now `persist_arango.py`
  (`ArangoPersistence`).

### Security

- **Knowledge uploads are authorized before download** (Teams/Telegram, FEAT-647 follow-up).
- **Google Drive `upload_file` path confinement** and conflict-behavior isolation (FEAT-690).
- **Share-token viewers** get a proper viewer permission context on authenticated UI surfaces (FEAT-691).
- **GitHub reviewer local repo wiki (FEAT-672).** Token-free git auth for private clone/pull, wiki build in
  its own process group with group-wide kill (SIGKILL escalation), bounded wiki wait + shared read lease.

### Added

- **GraphIndex core seams (FEAT-540).** Graph backend registry, `NullPersistence`, `file_hashes`, conformance
  suite; `WikiBackendSpec` registry with backend-neutral namespace dispatch; `query_templates` and
  `ResolvedIntent` query/dialect; golden MCP manifests; SDK transport descriptors built from the operations
  registry; actionable PG DSN errors.
- **Planogram appearance rule (FEAT-683)** plus comparison-rule work: opt-in `visual_features` checklist and
  superscript-cents prices on fact tags (FEAT-685), per-requirement text features (FEAT-687), fact-tag
  end-to-end compare test (FEAT-674).
- **Server web UI at site root.** `ai-parrot-server` serves navigator-auth login and the agent chat at `/`;
  admin pages move under `/admin`.
- **Wiki `ledger show` (FEAT-689)**; clock-safe, origin-checked last-writer-wins wiki sync with a cheap pull
  page; chunked remote `wiki_sync_push` with a capped, locked server tool.
- **`BasicAgent.setup_mcp_servers`.**

### Changed

- **Gemini upgrade (FEAT-688).** `google-genai` floor raised to `2.31.0`; `GoogleGenAIClient` routing gates.
- **Scheduler (FEAT-676).** Deterministic interval/once trigger anchor for claims.
- **`DatabaseAgent`** rejects unsupported `schema_plane` values (FEAT-679).
- **Core `pydantic` pin relaxed** to `>=2.12.5,<3`.
- **Dev tooling.** `flake8`, `black` and `py-spy` in the `ai-parrot` dev extra; flake8 config consolidated in
  `.flake8` with 120-column lines.

### Fixed

- **Browsing/scraping executors (FEAT-681, FEAT-682, FEAT-684).** Obscura-safe load waits, page reads and a
  CDP screenshot fallback in `PlaywrightDriver`; click text-contains and scroll-bottom height via
  `driver.evaluate`; escaped text XPath, focused-element clearing, submit pseudo stripping.
- **Compliance.** `TextMatcher` honours `match_type: "exact"`; out-of-vocabulary appearance answers coerce to
  `unknown`.
- **Decisions CLI (FEAT-675)** single-namespace `--ns` guard; narration engine fixes (FEAT-669).
- **SDD infra.** `/sdd-done` closes ledger issues resolved by verified tasks (FEAT-671); hardened
  `install_hooks` repo-root resolution; `sdd-next` workflow twin reconciled.

---

## [1.2.2] — 2026-10-14 — Voice-driven form filling, scheduler manager, wikitoolkit HTTP MCP

Every distribution moves one patch step (`ai-parrot-pipelines` to `1.3.2`, `ai-parrot-server` to `1.3.1`,
the other core-line packages to `1.2.2`, satellites to `0.4.2`). Satellites are re-pinned to `ai-parrot>=1.2.2`.

### Rollback

- **Do not downgrade below the audio-form voice post-processors (FEAT-653) once voice data exists.** Session
  snapshots and `VoiceEvidenceEnvelope`s now carry `normalized_by` / `llm_confidence`; older models declare
  `extra="forbid"` and reject them. No backward compatibility is provided.

### Security

- **Path traversal in the lexicon locale loader** (CWE-22): a crafted locale value could escape the lexicon
  directory; the loader now validates against traversal.
- **QuerySlug fetch-path authorization (FEAT-667).** Fail-closed slug authorization on the QuerySlugSource
  fetch path.
- **Tools hardening (PA-series).** Restricted `WeasyPrint` `url_fetcher` for PDF export; egress-guarded
  resolver for HTTP sessions tools open themselves; confined screenshot destination and file name; per-tenant
  built-in tool allow-list (`tenant_builtin_tools`); confined scraping/wiki/document_converter paths behind
  host switches; no `trust_env` on guarded sessions.
- **Studio hardening.** Per-tenant built-in/toolkit allow-lists enforced when a stored agent calls a tool;
  host param hook receives the canonical slug; wiki assign route forwards host-forced constructor switches.

### Added

- **Voice-driven form filling (FEAT-649, FEAT-653, FEAT-654, FEAT-655, FEAT-656).** A complete audio-form
  stack: protocol v2 events, voice evidence envelopes, narration engine (en/es lexicon), deterministic option
  matcher + LLM refiner, answer plausibility checker, spoken value normalizers (number, phone, email, date,
  time) with a calibration harness, WebSocket adapter rewrite, barge-in support with per-option narration
  segments, active-session resume with split TTLs, client-submit mode, and DB migrations 009/010.
- **Scheduler manager (FEAT-644).** `AgentSchedulerManager` with agent and crew resolvers, Redis-backed
  coordination with namespaced prefixes, schedule state preserved across updates and lifecycle transitions,
  and target-name-based callbacks.
- **Teams and Telegram knowledge upload (FEAT-647).** Users can upload documents to the agent's knowledge
  base through Teams and Telegram; `PageIndex` tree freshness check.
- **Wikitoolkit HTTP MCP server (FEAT-569).** Remote wiki access: push/sync build/upsert/ingest, bulk ingest
  tools, actor ContextVar, bearer auth, ArangoDB symbol plane, and `parrot claude install --remote` for Codex.
- **Eval answer-accuracy metrics (FEAT-652).** LLM-as-judge scoring with rubrics, judge cache, baseline
  store, and per-tag regression gating.
- **Products-found for every planogram type (FEAT-648).** `products_found` on endcap and every
  product-detecting type, with reporting docs and per-slot presence.
- **A2UI lazy imports (FEAT-668).** PEP 562 deferred imports across `parrot.tools` and server handlers,
  cutting cold-start time; import-isolation tests.
- **Studio enhancements.** Per-request LLM-client credentials and `key_source`; catalogue decoration hook
  with available/abstract flags; tenant-partitioned export store; host `TOOL_CALL` guardrails; host
  toolkit-parameter hook; shared Redis conversation backend with TTL for Studio bots and the assistant;
  model-param validation (Claude 5 unsupported params, Google anyOf/enum handling).

### Changed

- **Audio forms (FEAT-653):** the LLM value refiner can no longer turn a rules `confirm`/`rejected` into an
  accepted answer (at most a confirm with the refined value); `llm_refine_timeout_s` is capped at 10 s;
  relative dates/times never auto-accept without a valid session timezone; v1 `answer_accepted.value` stays a
  string for numeric fields.

### Fixed

- **Planogram.** ProductCounter and GraphicPanelDisplay resolve their own layout profile (FEAT-651);
  reference images skipped for types that do not use them.
- **LSP.** Session source fixes and tests (FEAT-657); toolkit logging, canonical-root URI, and pyrightconfig
  extends-chain follow (FEAT-658).
- **SDD infra.** Bound `_run_subprocess` output in bytes (FEAT-663); AttemptRecord metrics populated from
  trace, dead `result_limit` error code removed (FEAT-661); boundary-safe E2E bridge node-ID lookup
  (FEAT-660); dead cap-escalation plumbing removed, ScopePlan dict fields frozen (FEAT-659); `ruff` B039/B904
  in `openai_base.py` (FEAT-662).
- **Transport JSON-2.** Wider create fallback detection; `get_views` mapping added (FEAT-664). Canvas
  `InfographicCanvas` passes `shareToken` to `A2UISurface` (FEAT-666).
- **Formdesigner.** Organization resolved from the authenticated user; PBAC setup is idempotent per app.
- **Google client.** `anyOf` union values and optional-argument enum flattening preserved correctly.
- **Studio.** Assistant keeps its conversation ID when the instance is missing on the worker; ending a test
  session deletes its shared history; test/ask passes `user_id`/`session_id`.
- **Jiratoolkit.** Import hygiene (FEAT-637 TASK-4137): test import-time side effects no longer shadow
  `jira` / `parrot.interfaces.file`.
- **STT language** pinned to the session locale, English by default.

---

## [1.2.1] — 2026-10-09 — Session files and document attachments, ink-wall planogram reporting, dependency security sweep

Every distribution moves one patch step (`ai-parrot-pipelines` to `1.3.1`, the other core-line packages to `1.2.1`,
satellites to `0.4.1`). Satellites are re-pinned to `ai-parrot>=1.2.1`.

### Security

- **`SessionFileToolkit.import_remote_file` no longer reads local files (FEAT-643).** Only remote backends are
  accepted, so `fs`/`temp` are gone and a model can no longer pull files like `env/.env` from the server's working
  directory into a Jira attachment. `remote_path` is validated (no traversal), and both write paths enforce a
  per-file byte cap.
- **Dependency advisories cleared.** About 50 Dependabot advisories are fixed: docling, asyncssh, pymongo, geopy,
  `transformers>=5.3.0` (CVE-2026-4372), `weasyprint` 70.0, a `tinypool>=2.1.1` override, the admin UI (echarts 6,
  vitest 4, uuid 13) and the WhatsApp bridge (`gorilla/websocket` 1.5.3).

### Added

- **Documents of any type reach the agent (FEAT-639).** `Agent.handle_files` now saves every upload, not only
  tabular ones. An upload that comes with a prompt is ingested too. Telegram and MS Teams accept office documents,
  and Jira attachments keep their original filename. A new `SessionFileToolkit` hands the files to tools, with
  Jira attachment result models and a size limit. There are operator docs for the session file store.
- **Ink-wall slot presence (FEAT-645).** Under an opt-in reporting policy, expected, found and missing products
  are labelled by facing model or SKU, never by brand alone. Results include a per-slot presence list, and the
  `sku` descriptor is kept.

### Fixed

- **Ink-wall registration and completeness (FEAT-646).** Bottom-shelf slots are no longer lost when price tags are
  missing, and row blocks can span several bays. Completeness is graded, so one unresolved facing no longer makes
  a whole ink-wall photo `inconclusive`.
- Ink-wall reporting accepts SKUs given as integral floats. When `product` is `None`, the facing label is used.
- The BotManager test-collection hang (FEAT-641) and order-dependent graph test collisions (FEAT-642) are fixed.
- The jira-specialist daily standup greeting is localized, and its skip button works.
- `sdd-coder`: a `run_chunk` handle is settled even when the runner finishes before registration.
- The ledger's `close_issue` and `unclaim` are atomic, like `claim_issue`.
- The deterministic E2E gate no longer blocks CI.

---

## [1.2.0] — 2026-10-08 — Agent Studio visibility and storage phase 2, scheduler delivery correctness, wikitoolkit lint/standup/inbox

All twelve core-line distributions move one minor step (`ai-parrot-pipelines` to `1.3.0`, the rest to `1.2.0`).
The seventeen satellites move to `0.4.0` and are re-pinned to `ai-parrot>=1.2.0`.

Everything below comes after `1.1.0`; the FEAT-605 early subset (request-scope seam, `RequestScope`,
`setup_studio_routes(prefix=…, view_wrapper=…)`, `BotManager.setup_registry_only`, `GET /me`, scope-only route gates,
draft-activation `name_taken`, D1/D3) already shipped in `1.1.0`.

### Breaking / upgrade notes

- **Host tools without a declared `access` now require a human confirmation on every path.** A tool or toolkit
  method that belongs to the host (`plugins.tools`, declared in `TOOL_REGISTRY` or found by the deprecated walk
  fallback) and does not declare `access = "read"` (standalone tools) or list the method in `read_tools`
  (toolkits) is treated as a write tool: it is `confirmation_required` for registry/YAML agents, `AgentTalk`,
  crews, A2A, voice and the scheduler too — not only for Studio-built agents. Before upgrading, annotate every
  read-only host tool with `access = "read"` / `read_tools`; unannotated ones stop executing until confirmed.
- **The `database` storage backend now requires schema level 8.** Run the Studio migrations (`0006`–`0008`;
  `parrot-studio-migrate`, verify with `parrot-studio-migrate --verify`) BEFORE deploying this release. A host
  still at level 5 (`1.1.0`) resolves the backend to `unavailable` and every database-mode Studio route answers
  `503 studio_storage_unavailable`, whatever the `*_STORE` switches say.

### Added

- **Agent Studio — owner-controlled visibility (FEAT-605 W2+).** Per-record `visibility`
  (`private | tenant | groups`) with `allowed_groups`, and three new routes —
  `PATCH /astudio/agents/{name}/visibility`, `/drafts/{name}/visibility`, `/skills/{id}/visibility`. Every route
  follows one access rule (404 for an invisible record, identical to an absent one; 403 `not_manageable` for a
  visible record the caller cannot manage), the assistant is partitioned by (tenant, user), and tool calls from
  `test/ask`, chat and execute carry a `studio_scope`. Contract: `docs/agent_studio_api.md`; host guides
  `docs/agentstudio/db-storage.md` and `docs/toolkits/host-toolkits.md`.
- **Agent Studio database storage, waves 2–4 and phase 2 (FEAT-621).** Visibility columns and services over the
  partitioned repositories, per-user LLM keys, credentials and toolkit overrides (migrations `0006`–`0008`).
- **Agent Studio host toolkits, waves 2–4 (FEAT-622).** Tenant-bound tools and the scope gate, server-managed
  parameters, strictly confirmed host write tools (walk-discovered host entries included) and the tenant tooling
  policy on tooling writes.
- New Studio error codes: `declarative_only`, `tenant_required`, `groups_required`, `groups_not_allowed` (422),
  `studio_disabled` (404), `tenant_mismatch`, `authoring_denied`, `not_manageable` (403),
  `reserved_config_key` (400); `name_taken` (409) now also covers agents, draft saves and skills.
- `PUT`/`DELETE /astudio/agents/{name}/toolkits/{slug}` and `PUT …/mcp-servers` return the agent's `version` after the
  write when the agent is a database-backed Studio agent (additive).

### Changed

- **Agent Studio, plain hosts too (FEAT-605):** duplicate names on agents, draft saves and skills answer
  `409 name_taken` (no owner, source or tenant in the body) — previously `duplicate` / `name_collision` /
  `not_owner`. Every agent/draft/skill item gains additive `tenant`, `owner`, `visibility`, `allowed_groups`,
  `access` (`"global"` without a resolver) and, on single-record reads, `can_manage`. Non-private visibility
  without a tenant is `422 tenant_required`. Reload, files GET and tool execute keep their old, ungated behaviour
  without a resolver.
- **Agent Studio (FEAT-605):** the 403 for "visible but not manageable" on a database-backed Studio record is now
  `not_manageable` (it was `forbidden`).
- **Agent Studio storage:** with the `database` backend the required migration level is 8 (phase 2 is part of
  the release); `parrot-studio-migrate --verify` checks versions 1-8.
- **Agent Studio UI backend gaps (FEAT-634).** Agent reads return the full definition (`llm`, `description`,
  `system_prompt`, `model_params`, `category`), the LLM-client catalog lists models, BYOK personal-key clients are
  scoped to one ask, and the toolkit allow-list check is a delta (an unrelated edit is no longer blocked by a
  held disabled toolkit).
- **Tool registry:** 43 duplicate `TOOL_REGISTRY` slugs removed (no more resolver warning on every startup),
  class-name aliases normalise to the canonical slug, and the resolver is re-entrant, so a host module that
  instantiates tools at import time can no longer deadlock it.

### Added (other)

- **Google Drive file manager (FEAT-608).** A `FileManagerInterface` backend for Google Drive (service account
  or OAuth user), with uploads, downloads limited to the target directory, error mapping, a `gdrive` extra and an
  opt-in live test suite. Guides: `gdrive-filemanager.md`, `google-oauth2.md`.
- **JiraToolkit templates (FEAT-637).** Descriptions and comment bodies can be rendered from a house template
  (fixed sections, mandatory blocks) rather than passed verbatim. Jira attachments now support DOCX as well.
- **JiraSpecialist language split (FEAT-638).** The agent answers in the user's language but writes summaries,
  descriptions and comments in the team's configured Jira language. Operational messages come from a catalog
  with protected placeholders.
- **Linked A2UI Python transforms (FEAT-636).** A linked data source can declare `transform.python`, a
  registered `@infographic_transformer` that the server applies after the query slug runs. A new per-source data
  endpoint returns the transformed rows to the renderer.
- **wikitoolkit `lint` (FEAT-625).** A lint engine that works on any backend, with rule packs for the SQLite
  plane, ArangoDB, the markdown/OKF export and the memories/ADR plane. It is available as `wikitoolkit lint` and
  the `wiki_lint` MCP tool and returns a `LintReport`. OKF lint is now one of the rule packs.
- **wikitoolkit `standup` (FEAT-627).** A one-page summary of open tickets, meetings, proposed decisions and
  in-progress work, available as `wikitoolkit standup` and the `wiki_standup` MCP tool. It is built on a new,
  additive `page_attrs` entity-attribute table.
- **wikitoolkit `inbox` (FEAT-626).** One command ingests every document in the git-tracked `inbox/` folder,
  with no mode flag and no human checkpoint. It reuses the FEAT-402/451 ingestion pipeline.

### Fixed

- **Scheduler under multiple gunicorn workers (FEAT-631).** Job listeners now run on the aiohttp path, so
  successful DB schedules stamp `last_run`/`run_count`/`last_result`/`next_run`, send `send_result` and run
  `CALLBACK_REGISTRY` callbacks again. `_job_context` no longer leaks, and the multi-worker issues an external
  integrator reported are fixed.
- **Scheduler delivery status (FEAT-635).** Delivery callbacks report `"sent"` only when
  `notification_succeeded()` confirms the send, and `"failed"` with the provider error otherwise. Callbacks are
  isolated from each other, and delivery results are saved on the schedule row instead of being dropped.
- **Agent Studio:** a build whose version is no longer the head is never installed. An agent edited during every
  rebuild is still served. Tenant callers never fall through to the tooling of global legacy agents.
  `POST /agents/{name}/tools` fills server-managed parameters the same way `/toolkits` does.
- `IntegrationBotManager.shutdown()` closes the MS Teams wrapper sessions.
- Seasonal-detection tool output paths are sanitised (code scanning #218, #219).

---

## [1.1.0] — 2026-10-02 — Agent Studio multi-tenant storage, linked-dashboard derived sources, planogram fact tags

Eleven core-line distributions move to `1.1.0` (`ai-parrot-pipelines` to `1.2.0`).
The seventeen satellites move to `0.3.0` and are re-pinned to `ai-parrot>=1.1.0`.

### Added

- **FEAT-621: Agent Studio database storage.** Studio agents, drafts, assets,
  tooling and the skill catalog can live in a database instead of the
  filesystem: partitioned repositories (`StudioAgentRepository`,
  `StudioDraftRepository`, `StudioAssetRepository`, `StudioToolingRepository`,
  `StudioSkillCatalogRepository`) behind a `StudioRepositories` container,
  `studio_transaction` primitives, migrations `0001`–`0005` with a checksummed
  manifest and the `parrot-studio-migrate` CLI, backend selection through
  `ensure_studio_storage`, and an `InMemoryStudioRepositories` fake for
  DB-free tests.
- **FEAT-605: Agent Studio tenant visibility.** A request-scope seam, host
  mount hooks, a Studio base scope, scope-only route gates and a capabilities
  endpoint `GET /me`; the API contract is documented first.
- **FEAT-622: Agent Studio host toolkits.** `ToolkitResolver`, a tool-scope
  contract and a tenant tooling policy enforced by a build hook that runs the
  policy and secret checks before hydration (`precheck_toolkit` /
  `precheck_mcp`); unknown tool shapes are refused.
- **Linked dashboards: dashboard-owned data sources and derived views.**
  `parrot_data_sources` gains a second source kind, `derived`
  (`{"kind": "derived", "from": "<sibling>", "transform": {"ops": […]}}`): a
  view computed from a sibling source's full frame with the transform DSL,
  never fetched, snapshotted like any source and recomputed whenever its
  parent runs. The Python executor, `LinkedSurfaceService`, surface
  validation, the admin UI lane and the example lane all understand it, and
  every `query_slug` source is now fetched once per pass however many widgets
  bind it. `qs_build_linked_dashboard` takes a `sources` map owned by the
  dashboard; each widget declares one data origin — `source` (direct binding,
  or a derived view with `transform`), `slug` (its own source, the previous
  shape) or `data` (inline rows). The Polestar example loads with 4
  QuerySource calls instead of 8. Contract: regenerated `LinkedSources`
  schema/TS types, `envelopes/linked_dashboard_derived.json` and
  `parity/derived_dashboard.json`. Definition-only linked surfaces render
  from a one-row probe; a finance linked-dashboard example ships alongside.
- **FEAT-623: infographic / A2UI display hints.** Model display hints lowered
  losslessly by the adapter, typed table columns from dtypes, `format_cell`
  parity with `formatA2UIValue`, and admin-UI chart axis mapping with a dual
  value axis.
- **FEAT-624: planogram fact-tag rule.** Fact and price tags become a
  first-class compliance rule.
- **Planogram detection and registration.** Fixture ROI before LLM detection
  with native `box_2d` boxes; ROI components as observed zones
  (`roi_zone_labels`) and ROI unit boxes that split stacked detections and
  recover misses; free-order and tiered shelves; shape-is-slot fixtures keep
  one row per shelf and fill empty columns; identity resolved by contained
  name and matched reference; zone-crop phrases count as text evidence.
- **Teams notifications:** a card can play a podcast it does not host.

### Changed

- **Agent Studio drafts (FEAT-605, plain hosts too):** `POST /astudio/drafts/{name}/activate` now answers
  `409 name_taken` instead of `409 name_collision` / `409 not_owner`; the body never discloses the owner.
- **A2UI:** single query slugs and linked surfaces fetch from
  `/api/v2/services/queries` instead of MultiQS.
- **FEAT-620: test-scope impact.** `source_fanin` counts direct importers
  (threshold 30) and `CORE_PATHS` is re-derived from them (724 → 29 entries),
  so merge-tier selection stops escalating whole package suites.
- Dependencies: `onnxruntime>=1.30.0`; `coverage` 7.16.2 (dev).

### Fixed

- **Agent Studio D1:** `POST /astudio/drafts` no longer overwrites another user's draft file or row; it answers
  `409 name_taken` before anything is written (superusers and the owner are unaffected).
- **Agent Studio D3:** draft activation with `replace=true` over an agent without an owner, or owned by someone
  else, is refused (`409 name_taken`) unless the caller is a superuser.
- **Agent Studio storage:** draft-ownership lookup errors fail closed; tooling
  references key their sessions consistently; orphan deletes, atomic purge,
  commit rollback and a `503` when storage is unavailable.
- **Tooling policy** honours the global opt-in and requires host-toolkit
  prefixes; a malformed dotted path resolves as unavailable.
- **A2UI linked lane:** deadlock, stale derived joins, ignored params and
  cycle-check findings fixed.
- **Planogram:** surplus identities, foreign strays and mangled reference
  labels; references never rename a product read as something else; oversized
  fixture ROIs cut back; no synthesized bottom row once every shelf is
  anchored; `reference_id` dropped without references; truncated responses
  retried; converter no longer loses rules.
- **Teams notifications:** no more `Action.OpenUrl` with a placeholder URL.

---

## [1.0.7] — 2026-10-01 — A2UI linked surfaces, SharePoint file manager, Hooba and Odoo toolkits

Twelve core-line distributions move to `1.0.7` (`ai-parrot-pipelines` to `1.1.1`).
The sixteen satellites move to `0.2.7` and are re-pinned to `ai-parrot>=1.0.7`.

### Added

- **FEAT-611 / FEAT-610: A2UI linked surfaces.** `qs_build_linked_surface`,
  multi-slug query surfaces, an A2UI output mode in the chat selector, a Svelte
  renderer that resolves v1.0 id-referenced children, and an end-to-end lane
  (linked + parallel) with golden fixtures and PBAC grants.
- **FEAT-603: SharePoint file manager.**
- **FEAT-601: training agent** — durable guided-mode state, export tips,
  WhatsApp `media_urls`.
- **Hooba toolkit** working against the real Hooba API.
- **Odoo toolkit upgrades** — `odoo_helpdesk` registered in `TOOL_REGISTRY`,
  `get_ticket(include_history)`, `mass_update` post-condition checks.
- **Form designer: idempotent file upload** via `X-Parrot-Client-Upload-Id`.
- **Bookstore: `update_card` + `bookstore update`**, atomic re-index swap,
  manual card edits preserved on in-place re-index.
- **Admin UI:** canvas swap-with-chat layout and maximize.

### Fixed

- PBAC is built in `BotManager.setup()` before the app freezes; middleware
  order corrected.
- `frame_to_records`: UUID/inet cells stringified, non-UTF-8 cells sanitised,
  float precision kept; pivot/join dtype parity between TS and pandas.
- `jira_add_comment` now forwards `is_internal`.
- Pillow bumped to `>=12.3.0` (Dependabot); CodeQL clear-text logging alert.
- **sdd-coder merge-tier validation scope.** `coder_run_validation(tier='merge')`
  planned its selection from the feature branch's whole cumulative diff against
  `origin/dev`, so every merge re-validated every task merged before it; past a
  few dozen changed files the impact cap and the core-path list escalate whole
  package suites and the "changed scope" check degenerated into a serial,
  monorepo-wide sweep (26 full suites on a mid-size feature). The engine now
  resolves the fork point of the merged tasks' own attempt branches and plans
  from there, falling back to the cumulative base when it cannot resolve one
  (slower, never less covered). `tier='feature'` keeps the cumulative base on
  purpose — it is the whole-feature gate.
- **`coder_bg_wait`: the missing blocking wait for a background handle.** A
  `coder_run_validation` handle raises no host task notification and
  `coder_bg_status` is non-blocking by contract, so an orchestrator holding one
  had no sanctioned way to wait — it ended its turn expecting a wake-up that
  structurally never arrives, stalling unattended runs until a human intervened.
  The new tool mirrors `coder_wait`'s bounded-blocking contract (1..300s),
  checks ownership before waiting, and never cancels the supervised run.
- **`sdd-worker` prompt twins reconciled.** `.claude/agents/sdd-worker.md` and
  the packaged `_subagent_data/sdd-worker.md` had drifted into contradicting
  each other about MCP server concurrency; `test_prompt_parity[sdd-worker]`
  was red on `dev`. The packaged copy is byte-identical to the repo copy again.

---

## [1.0.6] — 2026-09-24 — Plan-then-execute hardening, tool-call delegates and Agent Studio tooling

Twelve core-line distributions move to `1.0.6`. The sixteen satellites
(`ai-parrot-client-*`, `ai-parrot-openlit-bridge`) move to `0.2.6` and are
re-pinned to `ai-parrot>=1.0.6`.

Code changed in eight distributions: `ai-parrot` (220 files),
`ai-parrot-pipelines` (74), `ai-parrot-server` (61),
`ai-parrot-integrations`, `ai-parrot-tools`, `ai-parrot-client-google`,
`ai-parrot-client-anthropic`, `navrules`. The rest are version-only bumps.

### Added

- **FEAT-585: plan-then-execute hardening.** Checkpoint run resolver,
  `PlanPlanner.replan` / `repair_delta`, delta eligibility/merge/validation
  (`repair.py`) and a bounded `plan_repair(run_id)` runtime tool, covered by
  crash-matrix, contention and budget integration tests.
- **FEAT-590: tool-call delegates.** Plan-language discriminated union,
  `PlanToolNode` invoke-hook refactor, `DelegateToolNode` + factory, and
  `LlamaCppDelegate` / `NeedleDelegate` backends (new `needle` extra on
  `ai-parrot`).
- **FEAT-593: tool configuration in Agent Studio.** JSON Schema envelope for
  toolkit config (`GET /toolkits/{slug}/schema`), `DatasourceSpec`
  discriminated union, `AgentRegistry.update_agent_tooling()` atomic YAML
  rewrite, per-session tooling persistence, schema-driven `SchemaForm` in the
  Admin UI and a Chat "My tool settings" tab.
- **FEAT-574: new planogram pipeline.** Provider-neutral `VisionAdapter` and
  call sites, perceive/identify/compare cycle template, deterministic
  registration, slot geometry, scoring and multi-photo merge, plus an
  optional lazy `OcrReader` (`planogram` extra). `roi_client` and the
  Google-only client are removed from `AbstractPipeline`.
- **FEAT-592: Nova image planogram** example on AWS.
- **FEAT-591: speech-report models** — multiple TTS backends for
  `speech_report()`, documented.
- **FEAT-578: ADR decision plane in the wiki.** Decision models, parser,
  `DecisionService` (sync/generate/review/why), `compare_and_swap_page` on
  every wiki store, `adr` CLI group and MCP decision tools.
- **FEAT-589: Laya adoption** — async `LayaWorker`, token-budget preflight
  and a paired primary/routed evaluation harness.
- **FEAT-584: SDD execution optimization.** Durable execution evidence,
  background validation supervisor, `coder_bg_status`, compact coder
  responses and bounded concurrent read-only inspection.
- **FEAT-572: `/sdd-fix` ledger lane** completed; **FEAT-586** install guide.

### Changed

- **FEAT-595:** a dedicated light `wikitoolkit` console entry for the Claude
  hook, with stdlib prefilter and lazy imports.
- **Import-time cuts:** `clients/base.py` no longer imports pandas or
  `PythonREPLTool` eagerly; wiki/graphindex imports are lazy and excluded
  directories are pruned during the walk.

### Fixed

- **FEAT-597 / FEAT-594 sdd-coder engine:** an attempt that changed nothing is
  never merged; declared `sdd/` targets pass fidelity; retry-ladder hygiene;
  outstanding MCP jobs count only still-running jobs; the engine extracts and
  force-stages gitignored declared files.
- **SDD tasks** no longer stall in `sdd/tasks/active`; worktree agents can
  file ledger issues.
- **Sandbox:** Claude's scratchpad root is bound through the private `/tmp`;
  the command timeout is a backstop rather than the first kill.
- **Scheduler:** the required checkpoint barrier fires in definition-driven
  mode.
- **Telegram:** `/add_mcp` DocumentDB persistence is gated behind
  `USE_DOCUMENTDB` with a 10 s connect timeout.
- **Google GenAI client** ensures its client before model calls.
- **`speech_report()`** uses exactly `num_speakers` speakers.
- **`DetectionBox`** `class_id` / `class_name` / `area` are optional.
- **codex seats** receive a strict output schema and surface stdout errors.

---

## [1.0.5] — 2026-09-20 — SDD tooling, CLI agent UI and client reliability

Twelve core-line distributions move to `1.0.5`. The sixteen satellites
(`ai-parrot-client-*`, `ai-parrot-openlit-bridge`) move to `0.2.5` and are
re-pinned to `ai-parrot>=1.0.5`.

Code changed in eight distributions: `ai-parrot` (185 files),
`ai-parrot-tools`, `ai-parrot-integrations`, `ai-parrot-client-google`,
`ai-parrot-server`, `ai-parrot-client-jev`, `parrot-formdesigner`,
`navrules`. The rest are version-only bumps.

### Added

- **FEAT-573: interactive `parrot agent <agent_id>` CLI.** The agent REPL
  becomes a real terminal application — usable composer, readable
  conversation rendering, discoverable commands and visible progress.
- **FEAT-563: scoped test selection.** The SDD cycle no longer runs all
  ~2,900 `test_*.py` modules; tasks select the tests that cover their scope,
  with guard-bypass checks closed by code review.
- **FEAT-564: video-reel Omni/Veo reliability.** Owner-checked job polling
  and artifact delivery in `GoogleGenAIClient.generate_video_reel`; the owned
  async Veo client is now closed on every exit path.
- **FEAT-565: autonomous planogram compliance.** `examples/planogram/
  planogram_check.py` runs the compliance algorithm end to end.
- **FEAT-570: local-MCP toolkit exposure.** Builtin-consumer audit, a
  cross-host command matrix and a no-secret integration test on top of the
  FEAT-485/556 local-MCP machinery.
- **FEAT-582: worktree-aware `/sdd-status`.** Task state is now read from the
  feature's worktree, not only from the per-spec index on `dev`; `/sdd-next`
  gains worktree progress annotations.
- **FEAT-577 / FEAT-576: grounded, scoped SDD specs.** Specs record which
  project and part of the codebase they concern, and spec authoring is
  grounded in a brainstorm/proposal.
- **FEAT-579: `invoke()` lifecycle telemetry** on the OpenAI-base clients,
  wiring `BeforeClientCallEvent` / `AfterClientCallEvent` /
  `ClientCallFailedEvent` through the invoke path.
- **FEAT-580 (15/16 tasks): LSP evidence for SDD seats.** Bounded LSP
  framing with a scripted fake server, Pyright process ownership, versioned
  diagnostics, hash-verified definition/reference tools, checkpoint
  diagnostics and a bounded CLI pilot runner. TASK-3514 remains in progress.

### Changed

- **FEAT-562 CI remediation closed out** — `test-core` workspace install and
  the drifted-test repairs are complete.
- **sdd-coder** requires strong-model seats for `unknown`-complexity tasks.
- **`parrot codex install`** no longer accepts `--toolkits` /
  `--all-toolkits`.
- **FEAT-571 memory-dynamics** landed as research spikes (attribution
  precision, brain-page state/lineage) rather than shipped behaviour, plus a
  real repair to `UnifiedMemoryManager` episodic recording.

### Fixed

- **Security (CWE-209):** video-reel error responses no longer expose stack
  traces.
- **sdd-coder:** pool-based retry crashed on the native seat; retry-label
  eligibility now fails closed (TASK-3554).
- **sdd-worker:** sandboxed Bash calls are bounded, `aiosqlite` threads no
  longer leak, and a worktree sandbox may administer sibling worktrees.
- **`/sdd-done`** refuses `--merge` and `--sync-down` from inside a worktree.
- **jev client:** session timeout is enforced and the answer kind
  cross-checked.
- **`GoogleGenAIClient`** API-key resolution.
- **CLI console** TTY detection.
- **Agent methods** are exposed correctly as MCP tools.
- **CI `test-core`:** optional `duckduckgo-search` and `arxiv` imports are
  guarded so core imports without those extras.
- **`wikitoolkit status`** hints when the `sqlite3` CLI is missing.

### Docs

- SDD specs and task graphs landed for in-flight features: FEAT-572
  (`/sdd-fix` ledger lane, 10/13), FEAT-574 (planogram pipeline),
  FEAT-578 (spec wiki ADR), FEAT-581 (agentic E2E testing).

---

## [1.0.4] — 2026-09-17

Twelve core-line distributions move to `1.0.4`. The sixteen satellites
(`ai-parrot-client-*`, `ai-parrot-openlit-bridge`) move to `0.2.4` and are
re-pinned to `ai-parrot>=1.0.4`.

### Fixed

- **`wikitoolkit` crashed at startup in every installed copy** (hotfix PR
  #1410). `parrot.knowledge.wiki.ledger.sdd_ingest` imported the repo-local
  `scripts.sdd.sdd_meta`, which no wheel ships. The parser now lives in
  `parrot.knowledge.wiki.ledger.sdd_meta` (`scripts/sdd/sdd_meta.py` is a
  re-export shim), and the CLI imports `SDDGraphIngest` lazily in the two
  ledger commands that use it. New guard test: no `packages/*/src` module may
  import `scripts.*`.
- **parrot-formdesigner:** same packaging bug — `tools/snippet_authoring`
  imported `scripts.check_snippet_conformance`. The gate moved to
  `parrot_formdesigner.services.snippets.conformance` (old path kept as shim).
- **`wikitoolkit ledger open`** on a read-only shared ledger now reports
  "NOT filed" instead of raising.
- **Crew execution history handler:** the authenticated user id was silently
  dropped (`await self.session()` raised under `@user_session()`), so a
  client-supplied `user_id` always won.
- **`parrot.tools` redirector** aliased every `parrot_tools.*` module onto
  `parrot.tools.*`, clobbering core `parrot.tools.abstract` once any
  redirected tool was imported.
- **NavigatorToolkit** could not be constructed (merge resurrected a second
  `super().__init__` without `dsn`).
- **CrewExecutionDocument** dropped FlowResult's `infographic` key.
- **Planogram endcap:** a failed illumination check crashed detection.
- **`parrot.interfaces.http`:** unused top-level `googleapiclient` imports
  broke core import without that optional dependency.
- **CI:** `test-core` installs the whole workspace; ~200 drifted tests
  repaired, optional-extra / live-service tests skip cleanly.

### Changed

- **BREAKING — FEAT-558: `QuerysourceToolkit` replaces `QSourceTool`.**
  `parrot_tools/qsource.py` is removed (hard cut). The new
  `parrot_tools.querysource` toolkit offers `list_slugs`, `describe_slug`,
  `execute_slug` (typed conditions), `run_multiquery` / `save_multiquery`,
  `list_components`, `validate_pipeline` and `get_dialect_reference`, with
  tenant guarding over `public.queries` and bounded JSON-safe results.
  The `ai-parrot-tools[db]` extra now requires `querysource>=4.5.11`.
- **sdd-codereview / sdd-worker** prompt updates.

### Docs

- SDD specs: FEAT-563 (scoped-test-selection), FEAT-564
  (video-reel Omni/Veo reliability).

---

## [1.0.3] — 2026-09-17

Twelve core-line distributions move to `1.0.3`. The sixteen satellites
(`ai-parrot-client-*`, `ai-parrot-openlit-bridge`) move to `0.2.3` and are
re-pinned to `ai-parrot>=1.0.3`.

### Added

- **FEAT-561: Task complexity measurement for sdd-coder.** Typed complexity
  evidence/policy/response contracts, Ruff+wiki+scope+dependency evidence
  collection, deterministic complexity evaluation, complexity-restricted
  dispatch and routing, MCP diagnostics surface, and measurable task contracts
  in both SDD authoring hosts.
- **FEAT-559: Execution pool suspensions for sdd-coder.** Private execution
  pool with atomic admission, durable suspension records with strict ledger
  replay, failure-classified dispatch gating, execution lifecycle (begin/end)
  with history-gated startup, execution attribution in telemetry and review
  history, and execution lifecycle MCP tools.
- **FEAT-560: Exclusive-task wave scheduling in dev-loop.** Shared
  exclusive-wave partition helpers, dispatch exclusive tasks alone in pool
  rounds, and parallel-width pool sizing from the task graph.
- **FEAT-526: Meta (Llama) LLM client.** `ai-parrot-client-meta` wired into
  the client satellite matrix with `search_tools` mapped to native
  `tool_search`.
- **FEAT-540: GraphIndex core-seams** — spec approved + 13 tasks committed
  (implementation pending).
- **Configurable infographic theme** on `CrewDefinition`/`AgentCrew`.

### Fixed

- **Security:** upgrade Vite 5→6, svelte-vite-plugin 4→5 (CVE-2026-53571);
  remove chromadb dependency (CVE-2026-45833/45831/45830).
- **FormDesigner:** upload gates rejected every file the presets allow;
  fixed-format text labeling; image-pair count gate; fourth gate exact-match
  defect.
- **Codex dispatch stdin isolation** (hotfix PR #1391): isolated Codex stdin
  and bounded subprocess diagnostics with offline regression suite.
- **CI:** declare `tqdm` as core dependency; install wiki stack in
  `test-wiki-extras`.
- **sdd-worker:** restore FEAT-543 delegated step; scope FEAT-549 absence
  tests; protect shared environments from worker mutations.
- **F4: Telegram/CLI token persistence.** `SessionVault` rejected `:` in key
  names, so `VaultTokenSync.store_tokens()` silently stored nothing (the error
  was swallowed). Vault keys may contain `:` now and the tokens are persisted.

### Changed

- **BREAKING — Vault crypto hardening (FEAT-099).** Requires
  `navigator-session>=1.0.0` and the offline vault migration
  (`navigator-vault migrate`; see navigator-session
  `docs/vault/migration-runbook.md`).
  - `parrot.security.credentials_utils` seals credentials with envelope v2
    bound to their document and field: `encrypt_credential(credential, context,
    keyring)` / `decrypt_credential(encrypted, context, keyring)` with
    `credential_context(user_id, name)` and `llm_key_context(user_id, provider)`.
    A credential copied to another user, name or provider no longer decrypts.
  - `parrot.security.vault_utils.get_vault_keyring()` replaces `load_vault_keys()`,
    which was removed.
  - `users_bots.mcp_config` / `tools_config` bind their context through AEAD
    instead of the in-plaintext `_ctx` envelope.
  - `user_credentials`, `user_llm_keys` and `users_bots` are registered as vault
    targets for rotation and migration.
  - `VaultTokenSync.read_tokens_result()` distinguishes missing from unreadable
    tokens; integrations report `status: needs_reconnect` when stored tokens
    cannot be used.
- Navigator stack deps pinned to Python 3.13+ builds.

---

## [1.0.2] — 2026-09-15

Twelve core-line distributions move to `1.0.2`. The sixteen satellites
(`ai-parrot-client-*`, `ai-parrot-openlit-bridge`) move to `0.2.2` and are
re-pinned to `ai-parrot>=1.0.2`.

### Added

- **FEAT-566: Shared SDD work ledger.** An append-only, atomic ledger log
  (`wikitoolkit ledger` CLI group + MCP tools) that ingests SDD spec/task
  graphs, reduces events with a replay cursor and atomic claim, and adds
  federation overlay namespace routing so ledgers from different repos don't
  collide. Wired into `/sdd-start`, `/sdd-next`, `/sdd-done`, and Claude/Codex/
  Antigravity review twins; a worktree structural-hook guard installs it
  post-merge. Retrofitted with async I/O and fsync durability.
- **FEAT-557: SQLite reliability for wikitoolkit.** A `SQLitePragmaPolicy`
  model and typed `WikiStoreBusy` error, a `_open`/`_read`/`_write` connection
  policy using `BEGIN IMMEDIATE`, non-fatal WAL checkpoints, and a busy
  timeout with explicit write transactions on `SourceCollectionManager`. All
  21 store call sites migrated off the old `_connect` path. `wikitoolkit
  status` gains a SQLite diagnostics block, and a multiprocess contention
  test covers the read path.
- **FEAT-551: MS Teams FormDesigner renderer.** New `TeamsFormRenderer` and
  `TeamsSubmitEnvelope`, a `_formdesigner` branch in
  `MSTeamsAgentWrapper._handle_card_submission`, bot-side pure submit
  helpers, and Teams upload-field posture (`Action.OpenUrl` +
  `RenderWarning`, since Teams cards can't accept file uploads directly).
  Registered via `setup_form_api` with tenant pass-through. Existing
  `AdaptiveCardRenderer` output is unchanged (verified via a byte-identical
  golden fixture); its hooks are now overridable for renderer subclasses.
- **A2UI / report charts.** Combined bar+line charts, a KPI card that states
  what its number means (including "no good direction" metrics), and a
  chart key rendered in words under the chart instead of only in color.

### Fixed

- **Printed/exported reports:** charts now size from a CSS box instead of
  the measuring moment, keep their proportion instead of being boxed,
  survive being printed, and no longer waste whole sheets or force
  horizontal scrolling on a phone-width table. The trend line, KPI values,
  and chart grid column count now match between the live app and the
  exported/print surface.
- **hotfix/WIKI-FTS-RESCAN:** external-content FTS5 indexing so re-ingesting
  a wiki source no longer rescans the entire index.
- **ci(release):** restored the eight client-satellite publish legs that had
  dropped out of `release.yml`.
- **stores/kb:** dropped an unused `duckdb` import and repaired the stale
  tests it was masking.

---

## [1.0.1] — 2026-09-13

Everything in this release is additive or opt-in. No public API was removed.
Twelve core-line distributions move to `1.0.1`. The sixteen satellites
(`ai-parrot-client-*`, `ai-parrot-openlit-bridge`) move to `0.2.1` and are
re-pinned to `ai-parrot>=1.0.1`.

### Added

- **FEAT-550: Token budgets for Bedrock and Mantle.** New `parrot.clients.budget`
  entry module: an atomic `QuestionBudget` ledger, `BudgetScope` / `BudgetRegistry`,
  and an `AbstractClient` budget gate. Also adds `BedrockBudgetAdapter` and
  `MantleBudgetAdapter` (opt-in), with per-attempt reservation, a no-retry
  transport and tools-disabled finalization. When the budget runs out, the caller
  gets a partial `AIMessage` instead of an exception.
  `InvokeResult.budget_report` is new. Calls without a budget are unaffected.
- **FEAT-542: LanceDB vector store** (`ai-parrot-embeddings[lancedb]`). Exact
  cosine search, model-free full-text search and native hybrid search. Mutations
  are process-safe. Includes a fully offline local-agent profile.
- **FEAT-539: Contracts card ontology.** Typed contract cards in a Postgres
  catalog, O365 SharePoint/OneDrive delta ingestion, and GraphIndex temporal
  publishing. Answers go through a citation and claim verification gate. Adds a
  ReAct `ContractsAgent`, renewal and obligation reports, and an operator CLI.
- **FEAT-538: Durable task memory for `WorkingMemoryToolkit`.** Opt-in. Task,
  plan and decision journals, versioned artifacts and evidence pins, bounded
  recall injected into Stage 2 rendering, and a PostgreSQL durable backend with
  retention.
- **FEAT-459: Custom code in form builder** (`parrot-formdesigner`). Snippet and
  manifest models; git and tenant-DB snippet sources with a tenant approval
  service; a tier router over subprocess (tiers 1–2) and gVisor (tiers 3–4)
  worker pools; a `HostBroker`; a Web Worker runtime with a TS bundler; and an
  LLM authoring surface. Existing `@register_form_event` handlers are unchanged.
- **FEAT-544: A2UI form output renderer.** `A2UIFormRenderer` is registered as
  the `a2ui` render format. The form `.../data` and `.../validate` endpoints are
  now dual-wire: they accept A2UI action envelopes as well as the existing format.
- **FEAT-535: Tenant visibility for UI surfaces.** New `SurfaceScope` /
  `SurfaceScopeResolver`, scope-aware listing, and a visibility `PATCH`. Existing
  rows read as `private`.
- **FEAT-536 / FEAT-537: VoiceBot avatars.** LiveAvatar dual output (Gemini/Nova
  through real tools) in the Voice UI. Multi-room HeyGen broadcast mode:
  `BroadcastSession`, a Redis-backed cross-worker registry, floor control, and
  the voice-broadcast HTTP/WebSocket API.
- **FEAT-543: Tool optimizations.** New toolkits `LocalGitToolkit`,
  `BoundedSourceToolkit` and `TargetedWriterToolkit` (hash-gated `writer_apply`
  with a journal and rollback). Adds opt-in PreToolUse read guards for Claude Code
  and Codex, and `ToolkitSection.llm_kwargs`.
- **FEAT-555: Dev-loop in Slack.** New `/devloop` Slack command, confirm and gate
  cards, a live status card, and a headless `parrot devloop run --headless` child
  mode. Installable via the `devloop` extra.
- **FEAT-549: `sdd-coder` orchestrator** behind the `parrot-sdd-coder` MCP server.
  It dispatches one task per sub-agent across a roster of different model seats.
  Adds `GeminiOpenAICompatClient` and the `google-compat` dev-loop backend.
- **FEAT-554: sdd-coder attempt telemetry.** An append-only telemetry sink, an
  observational token-budget mode, and an analysis script for tuning budgets.
- **FEAT-553: Shared coder conventions.** New `codebase-conventions.md`, injected
  into every dispatch prompt. A ruff `TID251` banned-import gate now runs on sdd-coder
  attempts.
- **FEAT-556: `parrot claude install` enables MCP servers automatically.** It
  seeds `.parrot/mcp-toolkits.yaml` (opt-in via `--toolkits` / `--all-toolkits`)
  and approves managed servers in `.claude/settings.local.json`. Codex and Google
  installers get the same behaviour.
- **FEAT-548: Observability.** Ships an AI-Parrot usage and cost Grafana dashboard.
  The `[observability]` env block now targets Prometheus instead of OpenLIT.
- **FEAT-494:** Fable models in the catalog, plus a `research_primary` model role.

### Changed

- **Dev-loop:** the default in-process turn budget rises from 24 to 40 (FEAT-553).
- **SDD tooling:** `/sdd-task` no longer creates worktrees. The implementing lane
  creates them through `python -m scripts.sdd.ensure_worktree` (FEAT-552).
  `/sdd-spec` gains an optional Codex design-research cross-check (FEAT-545,
  hardened in FEAT-546).

### Fixed

- `ClientCallFailedEvent` is now emitted on every client error path (FEAT-548).
- Voice: reply text is no longer duplicated, Gemini Live token usage is reported,
  and playback is gapless. A participant who leaves no longer strands their seat.
- `ui_surfaces` jsonb columns are no longer double-encoded. Hyphenated A2UI
  renderer ids now resolve to the right module.
- Wiki: `~` is escaped in ArangoDB document keys.
- The missing `ContractsToolkit` entry is now registered.
- The TASK-ID collision checker no longer crashes on hotfix ids.
- sdd-coder: native sub-worktrees are kept until they are merged, and a merge that
  did not land is never reported as done.
- `codex exec` no longer receives the unsupported `--ask-for-approval` flag.

---

## [1.0.0] — 2026-09-07 — First stable release

**First stable release.** `ai-parrot` and its eleven sibling distributions —
`ai-parrot-server`, `-tools`, `-loaders`, `-embeddings`, `-pipelines`,
`-visualizations`, `-integrations`, `-advisors`, `parrot-formdesigner`,
`navrules` and `parrot-codec` — all move to `1.0.0` together. The fifteen
`ai-parrot-client-<provider>` satellites and `ai-parrot-openlit-bridge` stay on
their own `0.2.0` line; they were first published two days ago and are
versioned independently of the core.

`0.29.0` was version-bumped in the tree (`c390e9e56c`) but never tagged or
published — PyPI goes `0.28.1` → `1.0.0`. Everything documented under the old
`[0.29.0]` heading (FEAT-520 … FEAT-526) therefore reaches users **for the
first time here**, and has been folded into this section rather than left as a
release nobody can install.

### Breaking Changes

#### FEAT-523: PEP 420 LLM clients — every provider ships from its own `ai-parrot-client-<provider>` satellite

Core `ai-parrot` no longer bundles any provider client. Each provider is a
separate distribution — a PEP 420 namespace package under
`parrot.clients.<provider>` that registers itself with `LLMFactory` through
the `parrot.clients` entry-point group. Hard cut: no deprecation shims.

Spec: `sdd/specs/pep-420-llm-clients.spec.md`.

**15 new distributions**: `ai-parrot-client-openai`, `-anthropic`,
`-google`, `-amazon`, `-meta`, `-gemma4`, `-hf`, `-groq`, `-grok`, `-zai`,
`-nvidia`, `-moonshot`, `-openrouter`, `-local`, `-vllm`.

- **Extras install satellites.** `ai-parrot[anthropic]`, `[openai]`,
  `[google]`, `[groq]`, `[bedrock-native]`, … each pull the matching
  satellite; `ai-parrot[llms]` pulls all 15. `openai` / `tiktoken` stay core
  dependencies because `OpenAIBaseClient` stays in core (subclassed by seven
  satellites).
- **`LLMFactory.create()` for a provider whose satellite is not installed
  raises `ImportError` naming the distribution to install.**
- **Module renames** (callers updated in-feature):
  `parrot.clients.gpt` → `parrot.clients.openai`;
  `.claude` / `.claude_agent` / `.claude_agent_bridge` / `.anthropic_backends`
  → `.anthropic`; `.bedrock` + `.nova` → `.amazon`; `.live` → `.google.live`;
  `.localllm` → `.local`; `gemma4`, `hf`, `groq`, `grok`, `zai`, `nvidia`,
  `moonshot`, `openrouter`, `vllm` become `clients/<provider>/` folder
  subpackages (`{__init__,client,models}.py`).
- **Provider enums left `parrot.models`.** Every `parrot.models.<provider>`
  enum now lives in `parrot.clients.<provider>.models`;
  `parrot/models/{openai,claude,groq,localllm,moonshot,nvidia,openrouter,zai,bedrock_models}.py`
  are deleted. `LiveVoiceResponse` moved to `parrot.models.voice`.
- Added `LLMFactory.list_providers()` / `list_models()` (entry-point-backed
  catalogue); the server LLM handler lists models through it.
- Release tooling now covers 28 distributions: `scripts/release.py`,
  `make bump-all` and `release.yml` discover the satellites;
  `make build-clients publish-clients` bootstraps a never-published
  satellite on PyPI with twine.

#### FEAT-524: Conversation History Ownership — memory-less clients

`ConversationHistory` had two owners: `AbstractClient` and `AbstractBot` both
read and both wrote it under the same key. Every stateful round persisted **two**
turns and sent the history to the provider **twice** — once as replayed messages
from the client, once as a text digest injected into the system prompt.
`AbstractBot` is now the sole owner. Hard cut: no deprecation shims.

Guide: `docs/memory/conversation-history-ownership.md`.
Spec: `sdd/specs/conversation-history-ownership.spec.md`.

**`AbstractClient` (base + all 19 concrete clients)**
- `conversation_memory` constructor kwarg removed (and its `InMemoryConversation()`
  default).
- `user_id` / `session_id` removed from `ask()` and `ask_stream()`. Pass
  `history: Sequence[HistoryMessage]` instead. Telemetry still resolves ids from
  the `parrot.observability.context` ContextVars that `BaseBot` binds.
- `stateless` removed from `ask()` / `ask_stream()` — a stateless call is one with
  no `history`.
- Removed: `start_conversation`, `get_conversation`, `clear_conversation`,
  `delete_conversation`, `list_user_conversations`, `_get_chatbot_key`,
  `_prepare_conversation_context`, `_update_conversation_memory`,
  `create_conversation_memory`.
- Added: `_format_history()` (the single per-provider override point),
  `_build_messages()`, `_existing_files()`.

**`parrot.memory`**
- `ConversationHistory.get_messages_for_api()` removed → new pure
  `parrot.memory.render_history()`, exported alongside `HistoryMessage`.
- `ConversationTurn.chatbot_id` added (last field; legacy records deserialize to
  `None`) plus the canonical `ConversationTurn.from_ai_message()` constructor.

**`AbstractBot`**
- `build_conversation_context()` removed, with the `conversation_context` kwarg on
  `create_system_prompt()` / `_build_prompt()` and the `## Conversation Context:`
  block. History never appears in a system prompt again.
- `save_conversation_turn()` lost its `chatbot_id` parameter and is now the single
  writer; it raises `ValueError` if `turn.chatbot_id != memory_key_id`.
- `_create_llm_client()` lost its `conversation_memory` parameter.
- New `memory_key_id` property: the explicit `chatbot_id` if configured, else
  `self.name` (never the random per-process `uuid4()` default).

**Storage key** — unified to `(chatbot, user, session)` on all three backends.
Legacy un-segmented Redis/File histories are **re-keyed lazily on first read**;
the legacy record is left in place for rollback. No offline migration job.

### Added

#### FEAT-534: `LyriaToolkit` — natural-language music generation

- `LyriaToolkit(AbstractToolkit)` in `parrot_tools.google.lyria` exposes Lyria
  to tool-calling agents for the first time: `generate_music`,
  `list_genres_and_moods`, and the standalone `parse_music_prompt` heuristic.
- Free-form text ("a soft ambient music with slow tempo") maps to structured
  Lyria controls — `bpm`, `genre`, `mood`, `density`, `brightness`,
  `temperature`, `negative_prompt`, `seed` — through documented ranges the LLM
  reads off the tool schema.
- Exact `n`-second output (default 10s, range 1–120s): the RealTime stream is
  collected as 48kHz 16-bit stereo PCM and framed into a valid WAV, so both
  streaming and the fixed-30s Vertex `lyria-002` batch path honour the
  requested duration.

#### FEAT-533: Bookstore conceptual relations — a book graph with communities

- The flat ficha catalog gains a relation graph: deterministic relations from
  existing `BookCard` fields (authorship, topic, language, era), classification
  relations from new LLM-filled card fields written at carding time, and
  LLM-judged conceptual relations with a persisted judgement log.
- Communities are derived through `graphindex` with LLM-generated labels and
  persisted alongside the catalog; `bookstore relate` and `export-wiki` (into a
  `wikitoolkit` plane, with namespace registration) are the CLI surface.
- Three new agent tools plus `related_books`; edge weights land in the
  graphindex payload. Docs: `docs/bookstore-graph.md`.

#### FEAT-532: Luau / Roblox support for wikitoolkit

- `.luau` / `.lua` are indexed by the offline build, with comments, functions,
  signatures, exported types and module-table exports in the outline.
- Static `require` resolution walks `sourcemap.json`, then
  `default.project.json`, then relative string imports; DataModel and external
  references are attached to offline scans without changing file identity.
- A federated **Roblox API plane** — one page per platform class and enum,
  generated from the official API dump and enriched with SHA-pinned
  creator-docs prose, with no LLM calls and no vendored dumps. Shared under
  `PARROT_HOME`, queried through namespace `roblox`, and published as immutable
  generations with an explicit refresh.

#### FEAT-531: wikitoolkit / bookstore CLIs auto-detect a coding-agent LLM

- When `PARROT_BOOKSTORE_LLM` / `WIKI_MODEL` / `WIKI_LIGHTWEIGHT_MODEL` /
  `WIKI_EXTRACT_LLM` are unset, both CLIs now detect an authenticated Claude
  Code or Codex session on the machine and default to it, instead of silently
  degrading to BM25 / deterministic carding.
- Detection is non-invasive: no subprocess spawn, no network call, no LLM
  request. Claude Code wins when both are present, on a cheap model (Haiku).
- The auto-selection is announced with an unmissable warning naming the
  provider, the model, and the env var that overrides it. Detection or
  construction failures degrade gracefully to the previous behaviour.

#### FEAT-530: Supervised Obscura headless browser

- `ObscuraProcessManager` supervises the pinned Linux Obscura `v0.2.2` binary;
  `PlaywrightDriver` gains an explicit connect-over-CDP mode selected through
  the existing `DriverFactory`, leaving `AbstractDriver`, the scraping plan and
  the browsing toolkit contracts untouched.
- Obscura's native MCP server is registered as a first-class agent/Codex
  browser capability, alongside — not replacing — Chrome DevTools MCP.
- New CLI commands start, stop and inspect the supervised process. The Selenium
  ChromeDriver backend is unchanged, and Obscura is not yet the default engine.

#### FEAT-529: A2UI `Graph` component under the new `viz-core` catalog

- The first graph/DAG/flow component in any Parrot A2UI catalog, shipped
  together with the **`viz-core` catalog shell** and its resolution contract.
- The wire carries **typed nodes and edges**, not a mermaid string: per-node
  state is bindable to the data model, and per-node clicks dispatch v1.0
  actions. Mermaid remains a *codec* (import text → typed shape, export back).
- Native rendering in all four lanes — ECharts, interactive HTML, SSR
  HTML/PDF, and the bundled Svelte canvas — over a shared `Graph` SVG contract
  and a deterministic layered layout. A `FlowDefinition` adapter renders
  `AgentsFlow` graphs directly.

#### FEAT-528: `PgRecipeStore` + parent-agnostic agent packages

- `PgRecipeStore` is a third `AbstractRecipeStore`: one relational row per
  recipe, so a recipe becomes editable, backed-up, queryable data living
  alongside the `navigator.ui_surfaces` it produces. `FileRecipeStore` and the
  Redis-backed `DBRecipeStore` are unchanged.
- The `flex_dashboard` agent package is now importable under **any** parent
  package name — a host whose repo root already owns an `agents/` package no
  longer gets `ModuleNotFoundError`.
- `load_transformer_module()` lets a host register a recipe's transformers
  without importing the agent class, its LLM or its toolkit.
  `parrot.handlers.models.recipes.PgRecipeStore` and
  `parrot.tools.infographic_recipes.load_transformer_module` are public
  contract paths.

#### FEAT-527: Infographic → A2UI migration (dual-emit)

- `InfographicToolkit.emit_a2ui` defaults to `True` and the HTML-lane
  `DeprecationWarning` is dropped: infographic turns now dual-emit an A2UI
  envelope alongside the legacy HTML document, ending the G7 policy
  contradiction.
- New `HtmlDocument` catalog component and `build_html_document()`;
  `render_template` / `render_data_template` emit it as a surface, rendered in
  a sandboxed iframe and degrading to a titled link elsewhere. A `tool_only`
  registration gate rejects tool-only components in LLM-origin envelopes.
- Chart-type parity: `ChartType` gains five types, donut/radar are no longer
  collapsed, and `KPICard` / `DataTable` props plus half-width `Row` lowering
  land in the adapter pass-through.
- The bundled Svelte UI opens the infographic canvas in a2ui mode from chat
  turns behind a `features.a2ui` flag, with a Rendered/HTML toggle.

#### Bookstore — indexed book library for Claude Code

New core package `parrot.knowledge.bookstore`: a *library* on top of PageIndex,
where each book carries a consultable catalog card ("ficha hemeroteca") so a
research agent decides which book to open before opening it.

- SQLite + FTS5 `library.db` (WAL, additive migrations, sanitized MATCH, LIKE
  fallback when FTS5 is absent) with multi-scope merge, project scope winning.
- LLM carding with a deterministic no-LLM fallback; `BookstoreToolkit` as the
  read-only agent surface, a `bookstore` console script (also
  `parrot bookstore`), and an MCP stdio server.
- Bulk `add-folder` ingest, plus EPUB, MOBI and DOCX readers shared with
  wikitoolkit ingestion. Ships with a Claude Code skill and a `/bookstore`
  command.

#### FEAT-525: Per-turn conversation compaction

Deterministic, budget-driven retention of conversation history — the
extension point FEAT-524 left open. Guide:
`docs/memory/per-turn-conversation-compaction.md`.

- `ConversationMemory.add_turn()` is now a concrete template method
  (Stage 0 normalize → Stage 0.5 token count → write-time oversize offload →
  one write via the abstract `_store_turn()`). Custom backends implement
  `_store_turn`, never `add_turn`.
- `parrot.memory.compaction.compact_history()` — pure three-tier pre-pass
  (verbatim / pruned / dropped) driven by a `ContextBudget` auto-resolved
  per model from `MODEL_WINDOWS`; kill switch `context_budget=False` or
  `PARROT_COMPACTION_DISABLED=1`. `PrunePolicy` registry with built-ins.
- Pruned tool output is offloaded to a memory-owned `OmissionStore`
  (InMemory / Redis / File) and recoverable through the
  `read_omitted_content` tool (ContextVar-scoped, fails closed; excluded
  from `search_tools`).
- `AbstractBot.render_context_history()` feeds every bot entry point;
  `save_conversation_turn(compaction=)`; `ConversationTurn` schema v2;
  `render_history()` also accepts `Sequence[TurnView]`.

#### FEAT-526: Meta (Muse) LLM client — `ai-parrot-client-meta`

- `MetaClient` in `parrot.clients.meta` (subclass of `OpenAIBaseClient`),
  `LLMFactory.create("meta:muse-spark-1.3")`, with a `MetaModel` catalogue
  of the seven live-verified model ids and capability sets.
- Chat Completions path (chat, tool calling, structured output, streaming,
  `invoke()`) plus a client-local Responses API path unlocking search
  grounding and `count_input_tokens()`. Live e2e suite mirrors the OpenAI
  one.

#### FEAT-522: Interactive HTML `Map` components + generated Tailwind CSS

- `Map` renders as a real interactive Leaflet map — top-level and
  Infographic-nested — inside `interactive-html` documents through a shared
  `build_map_document()`; `MarkerCluster` wraps a layer past 500 points
  (per-layer overridable).
- Genuinely offline: folium CDN resources are swapped for vendored
  data URIs (license manifest included), which also closes the CDN leak in
  the standalone `folium_map` renderer.
- `scripts/generate_a2ui_css.py` AST-scans every class `interactive_html.py`
  emits and generates Tailwind v4 CSS folded into
  `DesignSystem.stylesheet()`; a CI freshness gate (`--check`) keeps the
  generated CSS and vendored assets from drifting.

#### FEAT-521: Python REPL worker — idle detection and memory guardrails

- `ProcessObserver` samples every live worker (CPU time, RSS, state, thread
  count) and derives `settled` / `computing` / `stalled` verdicts; every
  timeout, bootstrap failure and namespace-loss error names the verdict and
  the last sample.
- Two-stage deadline: SIGINT first (the worker returns a bounded
  `interrupted` result and keeps its namespace), SIGKILL only after
  `interrupt_grace_ms`.
- `WorkerPool` enforces a host memory reserve with pressure eviction.
  `execution_mode="inprocess"` escape hatch and worker bootstrap
  diagnostics; `python_repl_execution_mode` exposed on `flex_dashboard` /
  `finance_reporter`.

#### FEAT-520: GraphIndex Postgres Backend — Bitemporal Plane + One-Pass Hybrid Retrieval

Third GraphIndex persistence backend (`PostgresPersistence`) at parity
with `SQLitePersistence`/`GraphIndexPersistence`, plus a fourth
`BaseWikiStore` implementation (`PostgresWikiStore`) — both over ONE
shared, engine-enforced bitemporal `graphindex.*` schema. asyncpg only;
zero SQLAlchemy; `PgVectorStore` is explicitly not reused.

- `PostgresPersistence` — full parity surface (`persist_graph`,
  `replace_document_slice`, `is_stale`, `load_graph`) plus the graph
  commit protocol (`apply_update`/`get_commit`/`list_commits`/
  `revert_commit`) on real transactions.
- Bitemporal writes: `node_versions.validity` is a `tstzrange` protected
  by a GiST `EXCLUDE` constraint — overlapping versions of one concept
  are rejected by the ENGINE, not ingest discipline. Corrections
  close-and-insert; content is never `UPDATE`d.
- Temporal read contract (Postgres-only in v1): `as_of(t)`, `history
  (concept_id)`, `diff(concept_id, t1, t2)`.
- `hybrid_retrieve` — graph expansion + pgvector KNN + `ts_rank_cd` FTS as
  CTEs of ONE SQL statement, RRF-fused (`Σ w/(60+rank)`) in SQL, with
  cross-encoder re-ranking through the existing `parrot.rerankers` seam.
- `PostgresWikiStore` — full `BaseWikiStore` surface over the same
  schema, including the schema-v2 symbol surface (`upsert_symbols`,
  `find_symbols`, trigram+FTS `search_symbols_fts`).
- In-schema pgvector embeddings (`graphindex.embeddings`) with a
  config-driven ANN index (`ivfflat` default — see the TASK-2770 spike
  artifact for the measured HNSW-vs-IVFFlat tradeoff).
- `build_graph_memory_toolkit(backend="postgres", ...)` factory path; four
  mono-purpose temporal/hybrid agent tools (`graph_as_of`,
  `graph_concept_history`, `graph_diff`, `graph_hybrid_retrieve`),
  registered only when the bound persistence exposes the temporal surface
  (duck-typed).
- Docs: [`docs/graphindex.md`](docs/graphindex.md) backend matrix,
  Temporal API, and Hybrid Retrieval sections.

### Fixed

#### Hotfix `chromemanager-async-migration`: async `ChromeManager` (requests → aiohttp)

`ChromeManager` (`parrot.mcp.chrome`, ai-parrot-server) probed and launched
Chrome with `requests`, `subprocess` and `time.sleep`, and was reached from the
async `add_chrome_devtools_mcp_server()` hook — so `WebAgent.configure()` could
block the event loop for 10+ seconds while Chrome came up.
Spec: `sdd/specs/chromemanager-async-migration.spec.md`.

- `ChromeManager.is_running()`, `start(headless=True, timeout=10.0)` and
  `stop()` are now coroutines (aiohttp probe of `/json/version`,
  `asyncio.create_subprocess_exec`, `asyncio.sleep`/`wait_for`). The
  `requests` import is gone. `is_chrome_running()` remains as a deprecated
  coroutine alias of `is_running()`; `is_port_open()` was removed.
- `create_chrome_devtools_mcp_server()` no longer launches Chrome as a side
  effect — it is a pure `MCPServerConfig` builder. Callers that built a
  config and called `add_mcp_server()` themselves must now call the new
  `ensure_chrome_running(browser_url, headless=False)` coroutine (or use the
  mixin hook).
- `MCPEnabledMixin.add_chrome_devtools_mcp_server()` gained
  `ensure_running: bool = True`: it awaits `ensure_chrome_running()` before
  connecting (skipped when `auto_connect=True`). `WebAgent` behaviour is
  unchanged. `MCPEnabledMixin.shutdown()` now awaits `ChromeManager.stop()`.
- The `WebAgent` unit tests no longer spawn a real Chrome when calling the
  factory with default arguments.

#### Other fixes

- **Security** — closed a path-injection on `PandasAgent.report_dir`
  (CodeQL alert #213).
- Google client: `invoke()` recovers a raw-string structured parse; no
  longer forces `thinking_budget=0` on `gemini-3.5-flash-lite`.
- OpenAI-family `ask()` no longer double-encodes the current turn;
  gemma4 / hf `ask_stream()` forward `history=`.
- dev-loop: dropped the unusable `model: gpt-5.5` from `sdd-secondopinion`;
  SDD command frontmatter uses the valid `haiku` alias.

---

## [0.28.0] — 2026-08-26

### Added

#### FEAT-463: Matrix Agents Swarm

Matrix-protocol agent swarm infrastructure — agents coordinate over
Matrix rooms via an Application Service, with dedicated channels, tunnels,
and swarm-policy dispatch.

- `ChannelManager` — room provisioning with optional Spaces.
- `TunnelRegistry` & `AgentTunnel` — bidirectional agent-to-agent
  communication via `m.parrot.task` / `m.parrot.result` events.
- Inbound task handler: `handle_task → m.parrot.result`.
- `AgentSwarmToolkit` — LLM-callable tools for swarm operations.
- Transport wiring, swarm policy dispatch, and concurrent sessions.
- Session trigger reply-to & tunnel cross-pollination.
- Matrix dev stack: `docker-compose`, bridges profile, bootstrap script.
- Documentation: `CLIENTS.md`, `BRIDGES.md`, swarm example & usage guide.

#### FEAT-462: Unified Telemetry Bus

Replaces the fragmented telemetry layer with a single OTEL + OpenLIT
pipeline — configure once, export to any combination of endpoints.

- `ObservabilityConfig` model extensions for multi-target OTLP.
- `make_span_exporters` multi-endpoint exporter factory.
- GenAI SemConv attribute additions (token-level, model metadata).
- `OpenLitUsageRecorder` — async usage recording via OpenLIT.
- `OpenLIT Bridge` optional-extra package (`parrot-openlit`).
- Setup telemetry refactor & bootstrap cleanup (delete legacy
  integration paths, consolidate `_do_bootstrap`).

#### FEAT-460: Raw Upload Field Types

File-upload support for FormBuilder — upload, validate, thumbnail,
and serve binary attachments declaratively.

- `FileEnvelope` model & `UPLOAD_FIELD_TYPES` constant.
- `FieldConstraints.max_inline_size_bytes` extension.
- `ThumbnailService` — on-demand thumbnail generation.
- `/file-upload` route handler and route registration.
- Validator dual-read coercer (base64 ↔ multipart).
- JSON Schema, HTML5, PDF, and adaptive-card renderer updates.
- `/thumbnail` serving route.
- Integration & regression test suite.

### Fixed

- **Scheduler input sanitization** — env and DB inputs now sanitized
  before they reach APScheduler, closing an injection vector.
- **NetworkNinja multi-photo import** — a multi-photo question now
  imports as `MULTI_UPLOAD` instead of `FILE` with a flag.
- **OTLP endpoint bug (FEAT-462)** — critical exporter target
  resolution fixed during code review.

### Changed

- Project-local RTK filters configuration (`.rtk.local.toml`).

---

## [0.27.1] — 2026-08-25

### Added

#### FEAT-457: FormBuilder FormSchema Persistency

Autonomous submission persistence pipeline for FormBuilder — forms declare
a `persistence` block and submissions route to the appropriate sink
automatically, no handler-side wiring.

- `parrot.forms.core.persistence` — `PersistenceConfig`, `SinkType`,
  `SinkCoordinate` (immutable after validation).
- `AbstractSubmissionSink` ABC with capability model and typed error taxonomy.
- Six built-in sinks: `PostgresTableSink` (provision + extend), `AsyncDBSink`
  (Mongo/Arango nested, BigQuery tabular), `CsvFileSink` (lock-free),
  `GoogleSheetSink` (with `[gsheet]` optional extra).
- `SubmissionMapper` — tabular flattening and document nesting.
- `SinkAliasRegistry` — tenant-scoped credential allowlist.
- `SinkFactory` + `SinkDispatchTable` — coordinate-driven dispatch.
- `AutonomousFormStorage` — pointer-indexed form definitions.
- Application wiring via alias registry app key and factory injection.
- End-to-end integration suite and reference documentation.

#### FEAT-456: FormBuilder Relational Field Types

Relational cardinality support for FormBuilder fields — define entity
references and relation specs declaratively in field extractors.

- `EntityRef`, `RelationSpec` models.
- `FormField.relation` aspect with combination validator.
- Extractor `relation:` block (YAML) + JSON Schema `x-relation` emission.
- `FormValidator` shape validation for relational submissions.
- Documentation and end-to-end integration tests.

#### FEAT-455: Web Automation Fixture-Site Tests

Test infrastructure for the web-automation toolkit: local fixture site,
`fake_broker` fixture, real-browser smoke tests, resume-without-duplicates
and submit-gate end-to-end coverage.

### Fixed

- **`wikitoolkit ingest-jira` fetched only the first page (FEAT-454
  follow-up).** Jira Cloud's cursor-based pagination now handled correctly;
  `--backfill`, `--concurrency`, and `--progress-every` flags added for
  large-corpus ingestion.
- **`setup_form_api` clobbered host-wired blob storage** — the API setup
  no longer overwrites a storage instance already attached by the host app.
- **`notification_succeeded` clobbered by NotificationMixin homologation** —
  restored after the `send_*` wrapper refactor.
- **`azure-identity==1.23.0` broke uv resolution** — pinned override added.
- **CodeQL pipeline unblocked** — last real alert closed.

### Changed

- CI release workflow: allow manual `workflow_dispatch` runs; drop retired
  `macos-13` build leg from `build-parrot-codec`.
- `release.py` now tracks `parrot-codec` as a managed distribution.
- MkDocs: 74 orphaned pages added to nav; new Knowledge Graph section
  (LLM Wiki, PageIndex, GraphIndex).

---

## [0.27.0] — 2026-08-24

A major feature release spanning 481 commits across 11 packages: the
integration satellite (`ai-parrot-integrations`), tool-result compression,
Claude Agent tool bridging, Jira ticket corpus federation, OpenAI-compatible
base clients, SaaS auth hardening, web automation infrastructure, and
comprehensive LLM Wiki documentation.

### Breaking Changes

#### FEAT-202: ai-parrot-integrations — dependencies removed from BASE install

The following SDKs are **no longer installed** when you run `pip install ai-parrot`.
Install the new satellite package with the appropriate extra instead:

| Removed dependency | Reason | Replacement |
|---|---|---|
| `pywa>=3.8.0` | WhatsApp SDK only needed for WA channel | `pip install ai-parrot-integrations[whatsapp]` |
| `aiogram>=3.12` | Telegram SDK only needed for Telegram channel | `pip install ai-parrot-integrations[telegram]` |
| `azure-teambots>=0.1.1` | MS Teams SDK only needed for Teams channel | `pip install ai-parrot-integrations[msteams]` |
| `mautrix>=0.20` | Matrix SDK only needed for Matrix channel | `pip install ai-parrot-integrations[matrix]` |
| `python-olm>=3.2.16` | Matrix E2E encryption only needed for Matrix | `pip install ai-parrot-integrations[matrix]` |
| `async-notify[default]` | Channel-specific; now in messaging extra | `pip install ai-parrot-integrations[messaging]` |

**If your code breaks** after upgrading `ai-parrot`, install the extras you need:

```bash
# Individual channels
pip install "ai-parrot-integrations[telegram]"
pip install "ai-parrot-integrations[slack]"
pip install "ai-parrot-integrations[msteams]"
pip install "ai-parrot-integrations[whatsapp]"
pip install "ai-parrot-integrations[matrix]"

# All channels
pip install "ai-parrot-integrations[all]"

# Backward-compat alias via ai-parrot meta-extra
pip install "ai-parrot[messaging]"  # maps to ai-parrot-integrations[messaging]
```

See [Migration Guide](docs/migration/feat-202-ai-parrot-integrations.md) for
detailed upgrade instructions.

#### OAuth2 import path changed (FEAT-202)

```python
# OLD (raises ImportError with guidance)
from parrot.integrations.oauth2.service import IntegrationsService

# NEW
from parrot.auth.oauth2.service import IntegrationsService
```

All sub-modules moved identically:

| Old path | New path |
|---|---|
| `parrot.integrations.oauth2.service` | `parrot.auth.oauth2.service` |
| `parrot.integrations.oauth2.registry` | `parrot.auth.oauth2.registry` |
| `parrot.integrations.oauth2.models` | `parrot.auth.oauth2.models` |
| `parrot.integrations.oauth2.persistence` | `parrot.auth.oauth2.persistence` |
| `parrot.integrations.oauth2.jira_provider` | `parrot.auth.oauth2.jira_provider` |
| `parrot.integrations.oauth2.o365_provider` | `parrot.auth.oauth2.o365_provider` |

#### Zoom import path changed (FEAT-202)

```python
# OLD (raises ImportError with guidance)
from parrot.integrations.zoom.client import ZoomUsInterface

# NEW
from parrot_tools.zoom.client import ZoomUsInterface
```

### Behavior Changes

- **`ToolManager.search_tools()` results are now relevance-ordered, not
  alphabetical — and the match set can differ.** (FEAT-434)
  A new lexical ranker, `ToolManager.rank_tools()`, is the source of truth;
  `search_tools()` is now a thin JSON-formatting wrapper over it. The new
  scorer awards partial credit per individual token, so multi-word queries
  can now match tools whose text contains those words separately (not just
  contiguously). A blank query still matches the full registry.
- **`AfterToolCallEvent.result_size_bytes` now reports the POST-compression
  size; the pre-compression size moved to
  `result_size_bytes_original`.** (FEAT-380)
  Update any dashboard/alert that assumed the old (pre-compression)
  semantics to read `result_size_bytes_original` instead.
- **`GoogleGenAIClient.MAX_TOOL_RESULT_CHARS` is now a last line of defense,
  not the primary one.** (FEAT-380) Payloads typically pass through the
  compression pipeline first.
- **`HookManager.route_to_bus` auto-routing** (FEAT-319):
  `navigator-eventbus>=0.1.0` changes `route_to_bus` to auto-enable when a
  bus is attached via `set_event_bus`. Pass `route_to_bus=False` explicitly to
  restore the old behavior.

### Added

#### FEAT-454: Jira Ticket Extractor → LLM Wiki (`issues` namespace)

Zero-LLM, byte-deterministic extraction of Jira tickets into a federated
`issues` wiki namespace. One markdown document per ticket, incremental via
watermark, off-repo storage. See
[`docs/guides/jira-ticket-extractor.md`](docs/guides/jira-ticket-extractor.md).

- `parrot/interfaces/jira/` — shared Jira read interface (4 auth modes,
  lazy `jira` import, `JiraIssue`/`JiraPerson` pydantic models).
- `parrot/knowledge/wiki/jira_render.py` — deterministic `JiraIssue` →
  markdown renderer with sync-marker preservation.
- `parrot/knowledge/wiki/jira_sync.py` — sweep engine with watermark,
  orphan detection, entity notes (people/projects/components/labels).
- `wikitoolkit ingest-jira` CLI command — build + optional `--enrich`.
- `ConceptType.ISSUE`, `.PERSON`, `.PROJECT` added to OKF ontology.
- `JiraToolkit` delegation refactor — all read methods now route through
  `JiraInterface`; zero public-surface change.
- Host `jira` extra: `pip install 'ai-parrot[jira]'`.

#### FEAT-434: Claude Agent Tool Bridge

`ClaudeAgentClient` now bridges the agent's registered tools to local
Claude Code sub-agents as an in-process `mcp__parrot__<tool>` SDK-MCP
server. See
[`docs/tools.md`](docs/tools.md#claude-agent-tool-bridge-feat-434).

- `parrot.clients.claude_agent_bridge.ClaudeAgentToolBridge`.
- `ToolManager.rank_tools(query, limit)` — lexical relevance ranking.
- `ClaudeAgentRunOptions.mcp_servers` / `.expose_parrot_tools` /
  `.max_exposed_tools` / `.tool_timeout`.
- agentd caller identity (`SO_PEERCRED` → OS user, service-identity fallback).
- agentd bridged-HITL wiring with `ConfirmationGuard`.

#### FEAT-380: Tool-Result Compression Pipeline

Client-agnostic compression stage inside `ToolManager.execute_tool()`. See
[`docs/tools/compression.md`](docs/tools/compression.md).

- `parrot.tools.compression` — `FilterLevel`, `ResultCompressor`, codec
  registry, `CompressionStage`, `BudgetRouter` + `CircuitBreaker`,
  `CompressionTee`, `CompressionReport`.
- Built-in codecs: `json_compact` (lossless) and `columnar` (row-oriented).
- `PARROT_COMPRESSION_DISABLED=1` — global kill switch.
- Optional Rust extension `parrot_codec` (PyO3, accelerates `columnar`).
- `clients/live.py` voice-session tool execution now routes through
  `AbstractTool.execute()` (restoring permission checks, credential broker,
  redaction, and lifecycle events).

#### FEAT-438: OpenAI-Compatible Base Clients

`OpenAIBaseClient` — shared skeleton for OpenAI-API-compatible providers
(OpenAI, DeepSeek, xAI, local servers). Single completion funnel for
`ask_stream`/`invoke`. `OpenAIClient` rebased onto it.

#### FEAT-446: SaaS Auth Hardening

Cross-tenant isolation fixes: WebSocket subprotocol JWT auth restored,
WhatsApp allowlist fail-closed financial control, negative-path integration
test suite.

#### FEAT-447: AgentsFlow Result Fidelity

Result preservation improvements in the `AgentsFlow` DAG executor.

#### FEAT-453: Web Automation Infrastructure

`BusinessAutomationToolkit` with `PlanDirectoryStore` wiring for browser-based
business process automation.

#### FEAT-452: Audio Notes Capture

`AudioNoteCaptureToolkit` extracted to `parrot_tools` — voice/text note
capture via `FirefliesWikiAgent`, structuring prompt, Obsidian persistence,
wiki ingestion.

#### FEAT-202: ai-parrot-integrations

- **`ai-parrot-integrations`** satellite package with granular extras:
  `[slack|telegram|msteams|whatsapp|matrix|voice|messaging|all]`.
- **`MessagingHook` Protocol** and **`HookRegistry`** — pluggable messaging
  channel hooks.
- **`ChannelRegistry`** — satellite packages self-register `HumanChannel`
  implementations.
- All `from parrot.integrations.X import Y` paths continue to work unchanged
  via PEP 420 namespace extension.

#### FEAT-319: EventBus Consolidation

- **navigator-eventbus pinned to `>=0.1.0,<0.2`** (was a git commit hash).
- `test_no_internal_bus_copy` migration guard.

#### Documentation

- `docs/guides/llm-wiki-guide.md` — comprehensive LLM Wiki guide covering
  build, query, remember, namespaces, backends (SQLite/ArangoDB), Claude/
  Codex/Gemini integration, git hooks, Obsidian vaults, and configuration.
- `docs/guides/jira-ticket-extractor.md` — Jira Ticket Extractor user guide.
- `docs/guides/jira-wiki-agent-integration.md` — integrating the `issues`
  namespace with existing agents.
- `docs/runbooks/jira-issues-namespace.md` — operator runbook for the
  `issues` namespace (credentials, cron, troubleshooting).
- AWS Bedrock / Amazon Nova sample agents and generation CLIs.

### Fixed

#### FEAT-380: Tool-Result Compression (adversarial review)

- G3 violation: lossy compression with a failed tee now falls back to the
  uncompressed original.
- `minimal_budget_ms` was dead code — MINIMAL-level calls now judged
  correctly.
- `estimate_size()` no longer does a full recursive walk for dict payloads.
- `ToolManager.execute_tool()` metadata aliasing bug fixed.
- Circuit-breaker half-open probing race condition.
- Error-path tee call now wrapped in try/except.
- `parrot_codec`: `catch_unwind` for Rust panics; consistent int/float
  comparison in constant-column factoring.

#### Other fixes

- `codex-agent`: do not require the SDK when backend is "cli".
- `claude-agent`: resume a conversation instead of re-creating its session.
- Bedrock: make the API key authoritative; wire the PageIndex plane.
- CLI: stop blaming optional extras for inner ImportErrors.
- Suppress SyntaxWarning for invalid escape sequences in docstrings.

### Known Limitations

- The live voice route (`clients/live.py`) does not yet apply compression
  itself — only the permission/broker/redaction/event restoration.
- The `compression_*` fields are not yet populated on the literal
  `AfterToolCallEvent` instance; the real values are in `ToolResult.metadata`.
- `CompressionReport` has no automatic `ToolManager` listener yet.
