---
id: FEAT-1014
title: GitHubReviewer watches several repositories through its single multi-repo GitToolkit
slug: multirepo-git-toolkit-agent
type: feature
mode: enrichment
status: discussion
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-11
  summary_oneline: Evaluate whether GitHubReviewer + GitToolkit can work multi-repo, or run one GitToolkit instance per repository
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, ai-parrot-tools]
tags: [github-reviewer, gittoolkit, multi-repo, webhooks, code-review]
research_state: sdd/state/FEAT-1014/
created: 2026-12-11
updated: 2026-12-11
---

# FEAT-1014 — GitHubReviewer watches several repositories through its single multi-repo GitToolkit

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline`
> **Audit**: [`sdd/state/FEAT-1014/`](../state/FEAT-1014/)

---

## 0. Origin

The original request, preserved verbatim. The full source is at
`sdd/state/FEAT-1014/source.md`.

> Git Toolkit is used by GithubReviewer Agent to evaluate PRs and do code analysis and reviews, but is
> now working one repository at time, this proposal is for do a research evaluation about if Agent (and
> toolkit) is able to work multi-repo or, at least, launch different instances of git toolkit per
> repository and instruct the agent how to work with different repositories at the same time

**Initial signals** (extracted, not interpreted):
- Verbs: "research evaluation", "is able to work multi-repo", "launch different instances", "instruct the agent" → capability evaluation, feature-shaped
- Named entities: Git Toolkit (`GitToolkit`), GithubReviewer Agent (`GitHubReviewer`)
- Components / labels: none (inline source)
- Acceptance criteria provided: no

---

## 1. Synthesis Summary

The request asks whether the reviewer agent and its Git toolkit can work on several repositories at once,
or whether one toolkit instance per repository is needed. The toolkit is not the limit: one `GitToolkit`
already serves several repositories through its `repositories` registry and `GitToolkit._resolve_connection`,
and almost every tool takes a per-call `repository`. The limit is `GitHubReviewer`, which is one repository
per instance by design and pins it in four places: `GitHubReviewer.handle_hook_event`,
`GitHubReviewer._ensure_webhook_subscription`, `GitHubReviewer._refresh_wiki_context` and the scheduled
reports such as `GitHubReviewer.today_pr`. One toolkit instance per repository is the worse path:
`ToolManager.register_toolkit` drops a second unprefixed instance, and prefixed instances multiply the tool
surface. The recommendation is one reviewer that watches a set of repositories with its single toolkit, and
that tells the model which repository to use by pinning it into the tool binding, as `register_audited_tools`
already does for full reviews.

---

## 2. Codebase Findings

> All entries in this section are grounded in the research findings persisted
> at `sdd/state/FEAT-1014/findings/`. Each cites the finding ID(s) that justify
> its inclusion. **No fabricated paths or symbols.**

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py` | `GitToolkit._resolve_connection` | 1125-1168 | maps `None` / alias / `owner/name` to a per-repository connection; an unknown slug gets an ad-hoc connection on the global credentials | F001, F003 |
| 2 | `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py` | `GitToolkit.__init__` | 987-1104 | accepts the `repositories` registry beside the legacy default repository | F001, F012 |
| 3 | `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py` | `RepositoryCredential` | 100-159 | per-repository credentials and default branch (PAT or its own GitHub App installation) | F001, F014 |
| 4 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `GitHubReviewer.__init__` | 998-1035 | takes one required `repository`; stores `self.repository` / `self._repository_lc` | F004 |
| 5 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `GitHubReviewer._build_git_toolkit` | 1567-1639 | builds one toolkit with `default_repository=self.repository` and one global credential; never passes `repositories=` | F005 |
| 6 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `GitHubReviewer.post_configure` | 1267-1280 | adopts a `GitToolkit` already registered in the `ToolManager` before building its own; single `self.git_toolkit` | F005 |
| 7 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `GitHubReviewer.handle_hook_event` | 1766-1783 | **pin 1** — webhook guard drops any delivery whose repository is not `self.repository` | F006 |
| 8 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `GitHubReviewer._ensure_webhook_subscription` | 1716-1726 | **pin 2** — subscribes the webhook for `self.repository` only | F006 |
| 9 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `GitHubReviewer._refresh_wiki_context` | 1382-1387 | **pin 3** — wiki-cache wrapper refuses any other repository | F006, F007 |
| 10 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `GitHubReviewer.today_pr` | 4791 | **pin 4** — scheduled reports bound to `self.repository` (also the stale-PR report at 4678 and `GitHubReviewer.report_weekly_activity` at 6445-6446) | F006 |
| 11 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `GitHubReviewer.review_pull_request` | 1941-1942 | already repository-parametric: `repo = payload.get("repository") or self.repository` | F006, F009 |
| 12 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `GitHubReviewer.allowed_repositories` | 3695-3706 | optional allowlist for the queued PR commands; `None` means any repository the token reaches | F006 |
| 13 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `register_audited_tools` | 4376-4381 | full-review path pins `repository` into the model's tool binding per review | F009 |
| 14 | `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | `_SYSTEM_PROMPT` | 676-722 | Tool Use Guide names three context tools without a `repository` argument | F008 |
| 15 | `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py` | `RepoWikiCache.paths_for` | 138-159 | per-repository cache paths; only a bare `owner/name` slug, never a registry alias | F007, F015 |
| 16 | `packages/ai-parrot/src/parrot/tools/manager.py` | `ToolManager.register_toolkit` | 1294-1302 | same class + same `tool_prefix` is a no-op that keeps the first instance | F008 |
| 17 | `packages/ai-parrot/src/parrot/conf.py` | `GITHUB_REVIEW_REPOSITORY` | 856 | the single scalar setting that selects the watched repository | F004 |
| 18 | `agents/backup/git.py` | `ParrotReviewer` | 19-52 | the only reviewer subclass found; reads the scalar setting | F004 |
| 19 | `wiki/integrations/github-reviewer.md` | — | 89-94 | documents "one subclass per watched repository" | F006 |

### 2.2 Constraints Discovered

- **The toolkit contract is already tested.** `packages/ai-parrot-tools/tests/test_gittoolkit_multirepo.py`
  pins aliases, slugs, per-entry credentials and the ad-hoc fallback; 21 of 23 public tools take a per-call
  `repository`.
  *Implication*: the toolkit needs no change; the reviewer must pass `repository` on every call.
  *Evidence*: F002, F003

- **A second toolkit instance is dropped.** `ToolManager.register_toolkit` keeps only the first instance of
  a class with the same `tool_prefix`, and `GitToolkit` sets none.
  *Implication*: one instance per repository needs distinct prefixes, which multiplies the tool surface (23
  tools each) and breaks the unprefixed names in `_SYSTEM_PROMPT`.
  *Evidence*: F008

- **GitHub App credentials are bound to one explicit installation.** Auto-discovery by repository is a
  recorded non-goal in `sdd/specs/github-app-auth-gittoolkit.spec.md`.
  *Implication*: a repository under another org or installation needs its own registry entry. Not needed
  here: all target repositories are under the same org / installation (§5).
  *Evidence*: F014, F001

- **The wiki cache takes slugs and global limits.** `RepoWikiCache.paths_for` rejects registry aliases; one
  clone branch name and one size cap (5 GiB) apply to all repositories.
  *Implication*: the reviewer hands the cache canonical `owner/name` slugs; N clones share one cap.
  *Evidence*: F007, F015

- **One webhook route, many listeners.** Every delivery fans out to all registered reviewer listeners, and
  tests assert the foreign-repository refusals.
  *Implication*: widening the guard must keep cross-instance filtering correct and update
  `test_enrichment_ignores_foreign_payload_repository`.
  *Evidence*: F007, F006

- **Jira project is per instance.** `jira_project` and `sdd_feature_prefix` are scalars on the reviewer.
  *Implication*: acceptable here, since all repositories share one Jira project and one chat (§5).
  *Evidence*: F004

- **No live work to collide with.** No in-flight branch or open PR touches the reviewer or the toolkit; the
  reviewer file has been quiet since 2026-11-09.
  *Evidence*: F013, F011, F010

### 2.3 Recent History (Relevant)

| Commit | When | Author | Message | Touched files |
|--------|------|--------|---------|---------------|
| `723eb758bd` | 2026-12-02 | Jesus Lara | google deprecation models | `github_reviewer.py` |
| `009a2a07ae` … `831ed938d0` | 2026-11-09 | Jesus | FEAT-851 queued-commands-integrations: full-review models, context gathering, report rendering | `github_reviewer.py`, `gittoolkit.py` |
| `321c15551a` … `c50477c0a4` | 2026-10-27 | Jesus | FEAT-759 github-reviewer-sdd-spec-acceptance | `github_reviewer.py`, `gittoolkit.py` |
| `400faeb788` | 2026-10-22 | Jesus Lara | TASK-4599 — `GitHubReviewer.post_configure` adopts toolkits | `github_reviewer.py` |
| `2ab54ab5cc` | 2026-10-22 | Jesus Lara | own Google key, open-only today_pr, strict /review_pr gate | `github_reviewer.py`, `gittoolkit.py` |
| `8b4c3f3837` | 2026-07-06 | Jesus | fix(gittoolkit): remove silent env-var credential fallback | `gittoolkit.py` |
| `c7cb27ecde` | 2026-06-01 | Jesus | fix(gittoolkit): address code review issues for multi-repo registry | `gittoolkit.py`, `test_gittoolkit_multirepo.py` |
| `e5f33b3fe0` | 2026-05-31 | Claude | feat(gittoolkit): add multi-repository credentials registry | `gittoolkit.py`, `test_gittoolkit_multirepo.py` |

The registry landed outside SDD (no FEAT id) six months ago and was never wired into the reviewer
(F012). The reviewer history query hit its 30-commit cap, so October is incomplete (F011).

---

## 3. Probable Scope

### What's New

- **A watched-repositories setting on `GitHubReviewer`** — the primary `repository` plus further
  `owner/name` slugs; a plain list, since Jira project and chats are shared.
  *If not built*: the agent cannot work with several repositories at the same time; coverage stays at one
  agent subclass, one bot and one LLM client per repository.
- **A list-shaped setting beside `GITHUB_REVIEW_REPOSITORY`** in `packages/ai-parrot/src/parrot/conf.py`.
  *If not built*: the watched set can only be declared in subclass code, not in deployment configuration.

### What Changes

- **`packages/ai-parrot/src/parrot/bots/github_reviewer.py`::`GitHubReviewer.__init__`** — accept the
  watched set; the single-`repository` form keeps working unchanged.  *Evidence*: F004
- **`packages/ai-parrot/src/parrot/bots/github_reviewer.py`::`GitHubReviewer.handle_hook_event`** — admit a
  delivery when its repository is in the watched set.  *Evidence*: F006
- **`packages/ai-parrot/src/parrot/bots/github_reviewer.py`::`GitHubReviewer._ensure_webhook_subscription`**
  — subscribe the webhook for every watched repository.  *Evidence*: F006
- **`packages/ai-parrot/src/parrot/bots/github_reviewer.py`::`GitHubReviewer._refresh_wiki_context`** —
  refresh the cache for any watched repository, passing the canonical slug.  *Evidence*: F006, F007
- **`packages/ai-parrot/src/parrot/bots/github_reviewer.py`::`GitHubReviewer.today_pr`** and the other
  scheduled reports — iterate the watched set.  *Evidence*: F006
- **`packages/ai-parrot/src/parrot/bots/github_reviewer.py`::`_SYSTEM_PROMPT`** and the webhook-review tool
  binding — state the PR's repository and pin `repository` the way the full-review path does.
  *Evidence*: F008, F009
- **`wiki/integrations/github-reviewer.md`** — document the multi-repository mode beside "one subclass per
  watched repository".  *Evidence*: F006

### What's Untouched (Non-Goals)

- `GitToolkit`'s registry, `GitToolkit._resolve_connection` and tool signatures — already multi-repo.
- `ToolManager` / `AbstractToolkit` prefix machinery.
- `RepoWikiCache` internals — already keyed per repository slug.
- The shared webhook route and the navigator-eventbus GitHub hook.
- `GitToolkit`'s synchronous `requests` HTTP layer.
- Deferred: one `GitToolkit` instance per repository (prefixed tool sets) — justified only if two
  repositories' tools must be exposed to the model under different names in the same turn.
- Deferred: per-repository GitHub credentials wired from reviewer settings into `repositories=` — justified
  by a watched repository outside the reach of the reviewer's single token or App installation.
- Deferred: GitHub App installation auto-discovery by repository — justified when listing installation ids
  by hand becomes an operational cost.
- Deferred: per-repository clone branch and size cap for the wiki cache — justified by watched repositories
  whose default branch differs from `GITHUB_REVIEW_CLONE_BRANCH`, or by eviction thrash.

### Patterns to Follow

- Per-review repository pinning: `register_audited_tools(..., pins={"repository": context.repository})`.
  *Evidence*: F009
- Repository-parametric pipelines: `repo = payload.get("repository") or self.repository`, then
  `repository=repo` on every toolkit call.  *Evidence*: F006, F009
- Allowlist check for user-typed targets: `_ensure_repository_allowed` with `allowed_repositories`.
  *Evidence*: F006
- State keyed by repository: `_reviewed_shas` on `(repo.lower(), pr_number)`, cache entries by slug.
  *Evidence*: F006, F015

### Integration Risks

- **Double reviews**: two reviewer instances that both watch the same repository would each review a
  delivery, because the route fans out to every listener. Mitigation: reject overlapping watched sets at
  attach time, or dedupe per (repository, PR, sha) across listeners.  *Evidence*: F007
- **Wrong repository in model tool calls**: the webhook-driven tool-assisted review may rely on the toolkit
  default repository for its three context tools. Mitigation: trace that binding in the spec and pin
  `repository`.  *Evidence*: F008, F009
- **Cache pressure**: N clones under one 5 GiB cap; eviction behaviour was not read. Mitigation: read
  `RepoWikiCache.ensure_fresh` and eviction in the spec; raise the cap if needed.  *Evidence*: F007, F015

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | One `GitToolkit` instance already serves several repositories through a `repositories` registry and per-call `repository` | F001, F003, F012 | high | constructor and resolver read; pinned by a test suite; anchors probe-verified |
| C2 | An unknown `owner/name` resolves to an ad-hoc connection on the global credentials, so one credential reaches every repository it can access | F001, F003 | high | code comment and `test_unknown_slug_uses_global_token_and_caches` verified |
| C3 | 21 of 23 public tools accept `repository`; the other two are repository-agnostic | F002 | medium | measured by scanning signatures, not bodies |
| C4 | `GitHubReviewer` is one repository per instance and never passes `repositories=` | F004, F005, F006 | high | constructor, docstrings and both build branches read; absence probe returned no match |
| C5 | The hard single-repository sites are four: webhook guard, webhook subscription, wiki-cache wrappers, scheduled reports | F006, F007 | high | each read with line numbers; report headers and retry task names follow the reports |
| C6 | The review pipelines and `/review_pr` / `/pr_review` already work on a foreign repository | F006, F009 | medium | 26 `repository=repo` call sites seen, not every downstream call read; runs without wiki enrichment |
| C7 | A second `GitToolkit` in one `ToolManager` is a no-op unless it has a different `tool_prefix` | F008 | high | `register_toolkit` docstring and `_match_registered_toolkit` read |
| C8 | `tool_prefix` is a class attribute and cannot be set per instance through the constructor | F008, F009 | low | only lines 366-390 of `AbstractToolkit.__init__` read |
| C9 | The full-review path tells the model which repository to use by pinning it into the tool binding | F009 | high | `pins={"repository": context.repository}` read and probe-verified |
| C10 | The webhook-driven tool-assisted review relies on the toolkit default repository for its three context tools | F008, F009 | low | inferred from `_SYSTEM_PROMPT`; binding not traced |
| C11 | The wiki cache is keyed per repository slug; the reviewer wrapper is what restricts it | F007, F015 | high | spec decision plus signatures and the wrapper's guard |
| C12 | A repository under another org or installation needs its own registry entry | F001, F014 | medium | follows from installation-scoped tokens; not exercised against GitHub |
| C13 | Several reviewer subclasses (one per repository) on one webhook route work today | F007, F004 | medium | route docstring says so; no two-subclass deployment observed |
| C14 | No in-flight work touches the reviewer or the toolkit | F013 | medium | remote refs other than `origin/dev` not re-fetched |

Distribution: **7** high, **5** medium, **2** low.

Neither low claim changes the recommendation: C8 only affects the deferred per-instance option, and C10
names a change site the spec must trace.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **Which shape: one reviewer agent that watches several repositories, or one reviewer agent per
  repository?** — *Resolved*: One agent, many repos (Recommended)
  *Resolves claims*: C5, C13
- [x] **Are the target repositories all reachable by the reviewer's current token or GitHub App
  installation?** — *Resolved*: Same org / installation
  *Resolves claims*: C12
- [x] **Do the repositories share one Jira project and one Telegram chat?** — *Resolved*: All shared
  *Resolves claims*: C6

### Unresolved (defer to spec / implementation)

- [ ] **Should the scheduled reports (stale PRs, today's PRs, weekly activity) come as one combined message
  or one message per repository?** — *Owner*: tbd
  *Blocks claims*: C5
  *Plausible answers*: a) one combined report grouped by repository · b) one report per repository

Code questions for the spec (answerable by reading, not by the user):
- How the webhook-driven tool-assisted review binds `get_file_content_at_ref`, `compare_pr_versions` and
  `search_repo_code` to a repository (C10).
- Whether `AbstractToolkit.__init__` accepts `tool_prefix` past line 390 (C8).
- The bodies of `RepoWikiCache.ensure_fresh` and eviction under several large repositories.
- Whether `agents/backup/git.py` is the live deployment definition.

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-1014`** — *Rationale*: the architectural fork (one toolkit with per-call repository vs one
toolkit instance per repository) is settled by the evidence, the change sites in `GitHubReviewer` are
localized with line numbers, and three of the four product questions are answered.

### Alternatives

- **`/sdd-brainstorm FEAT-1014`** — to weigh the watched-set design against keeping one agent per
  repository as a supported second mode.
- **Manual review** — to read the four code questions in §5 before specifying.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-1014/state.json` |
| Source (raw) | `sdd/state/FEAT-1014/source.md` |
| Research plan | `sdd/state/FEAT-1014/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-1014/findings/F001-*.md` … `F015-*.md` |
| Lane originals | `sdd/state/FEAT-1014/findings/.audit/` (19 files) |
| Synthesis (JSON) | `sdd/state/FEAT-1014/synthesis.json` |

**Budget consumed** (profile `default`):
- Files read: 15 / 40
- Grep calls: 20 / 25
- Git calls: 8 / 10
- Truncated: **no** (the codebase lane ran past its 255 s lane allowance but completed all 17 queries)

**Parallel research**: three lanes (codebase 9 findings incl. one depth-2 follow-up, git 4, wiki 6); 19
lane findings merged into 15.

**Citation check**: 40 of 40 probed anchors verified; none stale or missing.

**Mode determination**: `auto` → resolved to `enrichment` (capability evaluation, no failure verb).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Claude Code (Fable 5.2) |
