---
type: feature
base_branch: dev
projects:
  - ai-parrot
  - ai-parrot-tools
tags:
  - github-reviewer
  - gittoolkit
  - multi-repo
  - webhooks
  - code-review
docs:
  policy: required
  pages:
    - wiki/integrations/github-reviewer.md
  api_modules:
    - parrot.bots.github_reviewer
---

# Feature Specification: GitHubReviewer watches several repositories through its single multi-repo GitToolkit

**Feature ID**: FEAT-1014
**Date**: 2026-12-11
**Author**: Jesus Lara
**Status**: approved
**Approved by**: Jesus Lara (2026-12-11; approval requested with the review corrections below)
**Target version**: 3.1.0

---

## 1. Motivation & Business Requirements

### Problem Statement

`GitToolkit` is used by the `GitHubReviewer` agent to evaluate PRs and do code analysis and reviews, but
the agent works on one repository at a time. The request (proposal
`sdd/proposals/multirepo-git-toolkit-agent.proposal.md`) asks whether the agent and the toolkit can work
multi-repo, or whether one toolkit instance per repository is needed.

The toolkit is not the limit: one `GitToolkit` already serves several repositories through its
`repositories` registry and `GitToolkit._resolve_connection`, and 21 of its 23 public tools take a per-call
`repository`. The limit is `GitHubReviewer`, which is one repository per instance by design and pins it in
four places: the webhook guard, the webhook subscription, the wiki-cache wrappers and the scheduled
reports. In addition, the review model call (`GitHubReviewer._ask_llm_for_review`) hands the model the
unpinned toolkit, so a context-tool call that omits `repository` reads the toolkit's default repository.
That is already wrong today for a `/review_pr` of a foreign repository, and it becomes the normal case
with a watched list.

Without this feature, covering N repositories takes N agent subclasses, N bots and N LLM clients.

### Goals

- **G1** — One `GitHubReviewer` instance watches a set of repositories (the primary `repository` plus
  further `owner/name` slugs) with its single `GitToolkit`. All watched repositories share the reviewer's
  token or GitHub App installation, Jira project and chats.
- **G2** — The single-`repository` form keeps working unchanged: same constructor call, same behaviour,
  same report return shape.
- **G3** — Webhook deliveries for every watched repository are reviewed, and the webhook is subscribed
  for every watched repository.
- **G4** — Every review binds the model's Git tools to the PR's repository, so the model cannot read or
  write another repository. This also fixes today's `/review_pr` on a foreign repository.
- **G5** — Every watched repository gets its own cached clone and its own wiki context block in the
  review prompt.
- **G6** — Each scheduled repository report (`report_stale_pull_requests`, `today_pr`,
  `report_weekly_activity`) sends one message per watched repository, in today's layout.
- **G7** — When a watched list is configured, `/review_pr` and `/pr_review` accept only repositories in it.
- **G8** — The watched set can be declared in deployment configuration
  (`GITHUB_REVIEW_REPOSITORIES`), not only in subclass code.
- **G9** — Two reviewer instances in one process never both review the same delivery.

Approval covers this specification; implementation and the acceptance checks remain pending.

### Non-Goals (explicitly out of scope)

- `GitToolkit`'s registry, `GitToolkit._resolve_connection` and tool signatures — already multi-repo.
- `ToolManager` / `AbstractToolkit` prefix machinery.
- `RepoWikiCache` internals — already keyed per repository slug.
- The shared webhook route and the navigator-eventbus GitHub hook.
- `GitToolkit`'s synchronous `requests` HTTP layer.
- The deployment's own `ParrotReviewer` subclass under the gitignored `agents/` directory. The feature
  ships as base-class behaviour, a setting and docs; each deployment updates its own subclass.
- Deferred: one `GitToolkit` instance per repository (prefixed tool sets) — justified only if two
  repositories' tools must be exposed to the model under different names in the same turn.
- Deferred: per-repository GitHub credentials wired from reviewer settings into `repositories=` —
  justified by a watched repository outside the reach of the reviewer's single token or App installation.
- Deferred: GitHub App installation auto-discovery by repository — justified when listing installation
  ids by hand becomes an operational cost.
- Deferred: per-repository clone branch and size cap for the wiki cache — justified only if
  `GITHUB_REVIEW_CLONE_BRANCH` must be set and the watched repositories do not share that branch name, or
  by eviction thrash.
- Deferred: model-callable wiki tools (`wiki_*`, code-structure tools) for the non-primary watched
  repositories — justified when the per-repository context block proves too thin for reviews of those
  repositories.
- Deferred: a per-repository Jira project or chat — justified by a watched repository that does not share
  the reviewer's Jira project and chats.
- Deferred: one combined report message for all repositories — justified if per-repository messages make
  the shared chat too noisy.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a4af2a22f53df5386a2d03bbf61c9468ef647ea3e66a090077aea114014af187 evaluation_digest=sha256:9a9ecc81cfe4af7397f3e92a85c9fc821f53ae064264f402157422fe207f99ad rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One reviewer, many repositories, one toolkit. `GitHubReviewer` gains a watched set: the primary
`repository` (unchanged, first) plus the slugs passed in the new `repositories` keyword. The reviewer
never builds a second `GitToolkit` and never passes `repositories=` to it: all watched repositories are
reachable with the reviewer's single credential, and an unknown `owner/name` already resolves to an
ad-hoc connection on the global credentials inside `GitToolkit._resolve_connection`.
Before cache warm-up, constructor validation rejects distinct watched slugs whose cache keys collide:
the existing cache lowercases `owner/name` and replaces `/` with `-`. For example,
`acme-tools/service` and `acme/tools-service` cannot be watched together. Case-only duplicates are
deduplicated first. This restriction applies even when wiki enrichment is disabled, so enabling it
cannot silently introduce a collision later.

The four single-repository pins become set-aware:

1. **Webhook guard** — `handle_hook_event` admits a delivery when its repository is watched and this
   instance holds the webhook claim for it.
2. **Webhook subscription** — `_ensure_webhook_subscription` subscribes every repository this instance
   holds the claim for; one failure does not stop the others and never blocks startup.
3. **Wiki cache** — the wrappers refresh, lease and search per repository. The reviewer keeps one plane
   record per watched repository and hands the cache the configured `owner/name` slug. Every watched
   repository gets a context block in the review prompt. The model-callable wiki tools stay bound to the
   primary repository.
4. **Scheduled reports** — the three repository reports iterate the watched set and send one message per
   repository, same layout as today.

**Repository pinning for reviews.** The webhook review and `/review_pr` run the model on a per-review copy
of the tool manager, bound context-locally so concurrent reviews of different repositories never share it.
The copy exposes only the nine audited Git read tools the full review already uses (the three context
tools included), each pinned to the PR's repository; every other `GitToolkit` tool is left out. The
reviewer's own code keeps posting comments through direct toolkit calls. In a review of a non-primary
repository the copy also leaves out the wiki tools, which belong to the primary repository's plane.
Pinning `repository` alone does not confine a file request: both `get_file_content_at_ref` and
`compare_pr_versions` interpolate `path` into a Contents API URL. Their review adapters must reject
unsafe paths before calling the toolkit, in both standard and full reviews. The exact path policy is
defined in M4; the toolkit's public signatures and HTTP implementation remain unchanged.

**Overlap between instances.** The webhook route fans out to every reviewer listener. A process-wide
claim registry on the aiohttp app gives each repository to the first instance that attaches; an instance
that attaches later drops the overlapping repository from its webhook handling and logs an ERROR. Startup
is not blocked. This also applies to two single-repository instances on the same repository.
Claims hold the owning reviewer object and compare it with `is self`; `agent_id` is diagnostic only.
Two instances of the same subclass can have the same default `agent_id` and must still compete for
the claim. Only reattaching the identical object is idempotent.

**Commands.** When a watched list is configured, `/review_pr` and `/pr_review` accept only watched
repositories. An explicit `allowed_repositories` class attribute still wins. With neither, today's
behaviour is kept (any repository the token reaches).

### Component Diagram

```
GitHub delivery ──→ shared webhook route ──→ every GitHubReviewer.handle_hook_event
                                                   │  watched + claimed?
                                                   ▼
                                          review_pull_request(payload)
                                                   │
             ┌─────────────────────────────────────┼──────────────────────────────┐
             ▼                                     ▼                              ▼
  RepoWikiCache.ensure_fresh(slug)     _review_tool_manager(repo)        GitToolkit (single)
  _wiki_planes[slug] → context block   clone + pinned read tools         repository=repo per call
             │                                     │
             └───────────────→ _ask_llm_for_review: self.ask() inside local_attributes(...)

Scheduler ──→ report_stale_pull_requests / today_pr / report_weekly_activity
                 └─→ for repository in self.repositories: one message per repository
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `GitToolkit` | uses (unchanged) | one instance; `repository=` on every call; unknown slugs resolve on the global credentials |
| `ToolManager.clone` | uses | per-review copy of the reviewer's tool manager |
| `parrot.tools.context_bound.local_attributes` / `tool_manager_targets` | uses | binds the per-review manager for the bot and its tool clients, context-locally |
| `RepoWikiCache` | uses (unchanged) | `ensure_fresh`, `read_lease`, `paths_for` called with each watched slug |
| `create_wiki_store` / `WikiCombinedSearch` | uses | one store per watched repository for the context block |
| aiohttp `app` (webhook keys) | extends | new `WEBHOOK_REPOSITORIES_KEY` claim registry beside `WEBHOOK_LISTENERS_KEY` |
| `parrot.conf` | extends | new `GITHUB_REVIEW_REPOSITORIES` list setting |
| `_ensure_repository_allowed` | uses (unchanged) | receives the watched list as the allowlist |

### Data Models

```python
@dataclass
class _WikiPlane:
    """Wiki state of one watched repository (replaces the reviewer's scalar wiki attributes)."""
    store: Any = None
    branch: Optional[str] = None
    built_at: Optional[datetime] = None
    available: bool = False
```

### New Public Interfaces

```python
class GitHubReviewer(Agent):
    WEBHOOK_REPOSITORIES_KEY: str = "github_review_hook_repositories"

    def __init__(self, repository: str, *, repositories: Optional[Sequence[str]] = None, ...): ...

    repositories: Tuple[str, ...]   # primary first, then the further watched slugs

# parrot/conf.py
GITHUB_REVIEW_REPOSITORIES: list[str]
```

Report return shape: the top-level dict of each scheduled report stays the primary repository's result
(unchanged keys). When more than one repository is watched it also carries
`by_repository: Dict[str, Dict[str, Any]]` (configured slug → that repository's result dict).

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Watched-repositories setting | R7 | `_ensure_repository_allowed` — verified: `packages/ai-parrot/src/parrot/bots/github_reviewer.py:561`; `config.getlist` — verified: `packages/ai-parrot/src/parrot/conf.py:832`; cache key rule — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py:159-160`. Nothing holds a watched set: Does NOT Exist `GitHubReviewer.repositories` | G1, G2, G7, G8, AC1–AC4, AC27 | 1 keyword, 3 small methods, constructor collision check, 1 conf line | ~55 |
| M2: Webhook admission, subscription and claim | R7 | `GitToolkit.ensure_webhook` — verified: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py:2476`; listener registry — verified: `github_reviewer.py:838`; same-class default agent ids — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:1555-1574`. No claim registry: Does NOT Exist `WEBHOOK_REPOSITORIES_KEY` | G3, G9, AC5–AC8, AC28 | 1 app key, 2 methods, guard change | ~55 |
| M3: Per-repository wiki context | R7 | `RepoWikiCache.ensure_fresh` / `read_lease` / `paths_for` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py:181`, `:222`, `:138`; `create_wiki_store` — verified: `github_reviewer.py:1465`. No per-repository state: Does NOT Exist `_WikiPlane`, `_wiki_planes` (query: `grep -cF '_wiki_planes' github_reviewer.py` → 0) | G5, AC9–AC12 | 1 dataclass, state keyed by slug, 5 method changes | ~90 |
| M4: Per-review pinned tool manager | R7 | `ToolManager.clone` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:3047`; `local_attributes` / `tool_manager_targets` — verified: `packages/ai-parrot/src/parrot/tools/context_bound.py:112`, `:94`; `pin_arguments` — verified: `github_reviewer.py:4277`; `_FULL_REVIEW_GIT_READ_TOOLS` — verified: `github_reviewer.py:146`. No argument pinning or file-path confinement API in the manager | G4, AC13–AC17, AC29 | 1 method, 1 lifted helper, 1 path validator, call-site binding, prompt lines | ~90 |
| M5: Scheduled reports per repository | R7 | `GitToolkit.list_pull_requests` / `get_contributor_stats` / `get_code_frequency` — verified: `gittoolkit.py:1842`, `:3019`, `:3106`; `_format_pr_digest` — verified: `github_reviewer.py:4593`. No per-repository retry state: Does NOT Exist `_weekly_retry_tasks` (query: `grep -cF '_weekly_retry_tasks' github_reviewer.py` → 0) | G6, G2, AC18–AC21 | 3 per-repository helpers, retry state keyed by slug | ~90 |
| M6: Documentation | R6 | existing section "Watching multiple repositories" — verified: `wiki/integrations/github-reviewer.md:879` | AC22 | rewrite of one section, 3 small edits | 0 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 5 · deferred 7 · est. new LOC 380

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not
  here goes back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it (around twice) is a review
  finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | signatures, validation rule and allowlist precedence fixed in the skeleton | — |
| M2 | yes | app key name, object-identity claim rule (first wins, ERROR log), per-repository subscription fixed | — |
| M3 | no | — | replaces scalar wiki state used by ~25 existing tests; the test migration needs judgement |
| M4 | no | — | context-local binding around `self.ask` and tool replacement in a cloned manager need care with client wiring |
| M5 | yes | helper names, return shape and retry keying fixed in the skeleton | — |
| M6 | yes | page and sections listed in §10 | — |

### Module 1: Watched-repositories setting

- **Path**: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`, `packages/ai-parrot/src/parrot/conf.py`
- **Responsibility**: accept and validate the watched set; expose it; make it the command allowlist.
  The base class does not read `GITHUB_REVIEW_REPOSITORIES` itself: like `GITHUB_REVIEW_REPOSITORY`, the
  deployment subclass passes it, so two legacy one-per-repository subclasses never pick up the list by
  accident.
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/conf.py  (modifies, after line 856)
  # Further 'owner/name' repositories watched by the same GitHubReviewer, beside
  # GITHUB_REVIEW_REPOSITORY. Empty = single-repository mode.
  GITHUB_REVIEW_REPOSITORIES: list[str] = config.getlist("GITHUB_REVIEW_REPOSITORIES", fallback=[]) or []

  # packages/ai-parrot/src/parrot/bots/github_reviewer.py  (modifies)
  class GitHubReviewer(Agent):  # verified: github_reviewer.py:748
      _REPO_SLUG_RE = re.compile(r"^[\w.-]+/[\w.-]+$")

      def __init__(
          self,
          repository: str,  # verified: github_reviewer.py:1000
          *,
          repositories: Optional[Sequence[str]] = None,
          ...
      ) -> None:
          """``repositories``: further ``owner/name`` slugs watched beside ``repository``.

          Sets ``self.repositories`` (primary first, duplicates dropped case-insensitively,
          configured spelling kept) and ``self._watched_list_configured`` (True when
          ``repositories`` named at least one slug other than the primary).

          After case-insensitive deduplication, compute each watched slug's cache key with
          ``slug.lower().replace("/", "-")`` (the existing ``RepoWikiCache.paths_for`` rule).
          Reject a key shared by distinct slugs before scheduling or registering anything,
          regardless of whether wiki enrichment is enabled. The error names both slugs.

          Raises:
              ValueError: an entry is not a string matching ``owner/name``, or two distinct
                  watched repositories map to the same cache key.
          """

      def _watches(self, repository: Any) -> bool:
          """True when ``repository`` is a string naming a watched repository (case-insensitive)."""

      def _canonical_repository(self, repository: Any) -> Optional[str]:
          """Return the configured spelling of a watched repository, or ``None`` when not watched."""

      def _command_allowlist(self) -> Optional[Sequence[str]]:
          """Allowlist for ``/review_pr`` and ``/pr_review``.

          The ``allowed_repositories`` class attribute when it is not ``None``; otherwise
          ``self.repositories`` when a watched list is configured; otherwise ``None``
          (any repository the token reaches, as today).
          """
  ```
  `_prepare_review_pr` (`github_reviewer.py:3706`) and `_prepare_pr_review` (`github_reviewer.py:3737`)
  pass `self._command_allowlist()` as the third argument of `_ensure_repository_allowed` in place of
  `getattr(self, "allowed_repositories", None)`.

### Module 2: Webhook admission, subscription and claim

- **Path**: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
- **Responsibility**: admit deliveries for watched repositories; subscribe each one; give each repository
  to exactly one instance per process.
- **Depends on**: Module 1 (`self.repositories`, `_watches`)
- **Interface Skeleton**:
  ```python
  class GitHubReviewer(Agent):
      WEBHOOK_REPOSITORIES_KEY: str = "github_review_hook_repositories"
      # app[WEBHOOK_REPOSITORIES_KEY]: Dict[str, GitHubReviewer]
      # Lower-cased slug -> owning instance; compare by object identity, never agent_id.

      async def _attach_webhook_listener(self) -> None:  # verified: github_reviewer.py:1515
          """Also claims the watched repositories for this instance.

          For each watched repository: the first instance to attach holds the claim. A repository
          already claimed by another instance is dropped from this instance's webhook handling and
          logged at ERROR with both agent ids; startup continues. Equal agent ids do not mean
          equal instances. An absent key is claimed by storing ``self``; an existing value is
          owned only when ``owner is self``. Complete claim checks and writes before the first
          await. Re-attaching the identical instance is idempotent. Without an app, every
          watched repository is handled.
          """

      def _handles_webhook_for(self, repository: Any) -> bool:
          """True when watched and this object owns its app claim (``owner is self``).

          Without an app, return whether the repository is watched. With an app, an absent
          claim is not ownership; only attachment may acquire it.
          """

      async def _ensure_webhook_subscription(self) -> None:  # verified: github_reviewer.py:1716
          """Subscribe the webhook for every repository this instance handles.

          No-op when ``webhook_public_url`` is unset. A failure for one repository is logged and
          never stops the others or blocks startup.
          """

      async def _subscribe_webhook(self, repository: str) -> None:
          """Today's body of ``_ensure_webhook_subscription`` for one repository."""

      async def handle_hook_event(self, event: HookEvent) -> Optional[Dict[str, Any]]:  # verified: github_reviewer.py:1766
          """Unchanged contract; the guard becomes ``repo and not self._handles_webhook_for(repo)``."""
  ```
  A payload without a repository keeps passing the guard, as today.

### Module 3: Per-repository wiki context

- **Path**: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
- **Responsibility**: one cached clone, one store and one context block per watched repository; wiki tools
  stay on the primary repository.
- **Depends on**: Module 1 (`_watches`, `_canonical_repository`)
- **Interface Skeleton**:
  ```python
  @dataclass
  class _WikiPlane:
      """Wiki state of one watched repository."""
      store: Any = None
      branch: Optional[str] = None
      built_at: Optional[datetime] = None
      available: bool = False

  class GitHubReviewer(Agent):
      # __init__ state (replaces _wiki_store, _wiki_branch, _wiki_built_at,
      # _wiki_context_available and _wiki_refresh_task; verified: github_reviewer.py:1105-1118):
      #   self._wiki_planes: Dict[str, _WikiPlane]                       keyed by lower-cased slug
      #   self._wiki_refresh_tasks: Dict[str, asyncio.Task[Optional[Path]]]
      # _wiki_toolkits_attached and _wiki_warmup_task stay.

      async def _schedule_wiki_warmup(self) -> None:  # verified: github_reviewer.py:1342
          """One owned task refreshes every watched repository in turn, primary first.

          The task is registered as the in-flight refresh of every watched repository.
          """

      async def _refresh_wiki_context(self, repository: str) -> Optional[Path]:  # verified: github_reviewer.py:1382
          """Refresh the plane of a watched repository; ``None`` for any other repository.

          Calls ``RepoWikiCache.ensure_fresh`` with the configured slug. For the primary repository
          it attaches the wiki toolkits as today; for the others it only opens the plane's store.
          Records the result in ``self._wiki_planes``. Failures are contained: the plane is marked
          unavailable and the review stays diff-only.
          """

      def _start_wiki_refresh(self, repository: str) -> Optional[asyncio.Task[Optional[Path]]]:  # verified: github_reviewer.py:1403
          """Start or reuse the single in-flight refresh of that watched repository."""

      @asynccontextmanager
      async def _wiki_review_lease(self, repository: str) -> AsyncIterator[bool]:  # verified: github_reviewer.py:1441
          """Hold a shared read lease on that repository's plane for one review."""

      async def _build_wiki_context(
          self, payload: Dict[str, Any], diff_text: str, *, enabled: bool = True
      ) -> Optional[str]:  # verified: github_reviewer.py:2551
          """Unchanged contract; reads the plane of ``payload['repository']`` (primary when absent)."""
  ```
  The three `async with self._wiki_review_lease() as wiki_leased:` call sites
  (`github_reviewer.py:2001`, `:3423`, `:4012`) pass their local `repo`.
  For a non-primary repository `available` is true once the store opened and the branch and build time
  are known; for the primary it stays tied to `_wiki_toolkits_attached`, as today.

### Module 4: Per-review pinned tool manager

- **Path**: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
- **Responsibility**: bind the review model's Git tools to the PR's repository, per review, without
  touching the shared tool manager.
- **Depends on**: Module 1 (`_repository_lc` semantics only); independent of Modules 2, 3 and 5
- **Interface Skeleton**:
  ```python
  def _validate_review_file_path(path: Any) -> str:
      """Return a safe repository-relative file path, or raise ``ValueError``.

      Require a non-empty string with non-empty slash-separated components, no leading
      slash and no component equal to ``.`` or ``..``. Reject backslashes, percent signs,
      question marks, hash signs, ASCII control characters (U+0000–U+001F) and DEL.
      Do not decode, normalize or repair a rejected path. Percent signs are rejected to
      exclude both encoded and multiply encoded traversal. Ordinary nested paths,
      dotfiles, spaces and Unicode filenames remain valid and are passed unchanged.
      """

  def _pin_arguments(method: Any, pins: Dict[str, Any], *, confine_path: bool = False) -> Any:
      """Module-level form of the nested ``pin_arguments`` (verified: github_reviewer.py:4277).

      Wrap a read callable so the model cannot retarget the pinned arguments. Bind invocation
      arguments to the wrapped signature and force the pinned values. When ``confine_path``
      is true, validate the effective ``path`` before invoking the method, including positional
      invocations. Invalid paths never reach the toolkit or initiate any network/cache access.
      The full-review path calls this one definition; the nested copy is removed.
      """

  class GitHubReviewer(Agent):
      def _review_tool_manager(self, repository: str) -> ToolManager:
          """Return a per-review copy of ``self.tool_manager`` bound to ``repository``.

          Built with ``ToolManager.clone()``. In the copy, every tool owned by ``self.git_toolkit``:
            - named in ``_FULL_REVIEW_GIT_READ_TOOLS`` is replaced by a definition with the same
              name, description and schema whose callable forces ``repository``;
              for ``get_file_content_at_ref`` and ``compare_pr_versions``, that wrapper
              also sets ``confine_path=True``;
            - any other is removed.
          When ``repository`` is not the primary, tools owned by ``LLMWikiToolkit`` or
          ``CodeStructuralToolkit`` are removed too. The shared manager is never modified.
          """

      async def _ask_llm_for_review(self, *, payload, ticket_key, ticket, diff_text,
                                    diff_truncated, diff_available, use_wiki=True) -> PRReviewResult:  # verified: github_reviewer.py:2622
          """Unchanged contract. The ``self.ask(...)`` call (github_reviewer.py:2674) runs inside
          ``local_attributes(*tool_manager_targets(self))`` with ``self.tool_manager`` set to
          ``self._review_tool_manager(repo)`` followed by ``self.sync_tools()``, where ``repo`` is
          ``payload.get('repository') or self.repository``. On exit the shared manager serves again.
          """
  ```
  Further edits owned by this module:
  - `register_audited_tools` in `_ask_llm_for_full_review`: use the same `_pin_arguments`
    wrapper with `confine_path=True` for the two Git file-read methods above. Select by audited
    method identity/name on `self.git_toolkit`, not by model input or a toolkit prefix. Jira
    reads keep argument pinning without the file-path policy. Reject unsafe paths before
    `compare_pr_versions` can fetch even its PR metadata.
  - `_SYSTEM_PROMPT` Tool Use Guide (`github_reviewer.py:701`): add that the tools are bound to the pull
    request's repository and that a `repository` argument is ignored.
  - Review question in `_ask_llm_for_review`: when wiki toolkits are attached and the review's repository
    is not the primary, add one line saying the wiki and code-structure tools are not available for this
    repository.
  - `register_attached_wiki_reads` in `_ask_llm_for_full_review` (`github_reviewer.py:4327`): skipped when
    `context.repository` is not the primary repository.

  The file-path policy intentionally makes unusual filenames containing `%`, `?`, `#` or backslashes
  unavailable through the review model's file tools. Report a validation error and continue with
  the supplied diff; never retry the rejected input through an unguarded tool. This limitation belongs
  in the tool guidance and documentation. Direct host toolkit calls retain their existing contract.

### Module 5: Scheduled reports per repository

- **Path**: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
- **Responsibility**: run the three repository reports once per watched repository; one message each.
- **Depends on**: Module 1 (`self.repositories`)
- **Interface Skeleton**:
  ```python
  class GitHubReviewer(Agent):
      # __init__ state (replaces _weekly_retry_task and _weekly_retry_attempt;
      # verified: github_reviewer.py:1110-1111):
      #   self._weekly_retry_tasks: Dict[str, asyncio.Task[None]]   keyed by lower-cased slug
      #   self._weekly_retry_attempts: Dict[str, int]

      async def _report_stale_pull_requests_for(self, repository: str) -> Dict[str, Any]:
          """Today's body of ``report_stale_pull_requests`` for one repository."""

      async def _today_pr_for(self, repository: str, window_hours: int) -> Dict[str, Any]:
          """Today's body of ``today_pr`` for one repository."""

      async def _report_weekly_activity_for(self, repository: str) -> Dict[str, Any]:
          """Today's body of ``report_weekly_activity`` for one repository.

          A deferred retry re-runs this helper for that repository only.
          """

      @schedule_daily_report
      async def report_stale_pull_requests(self) -> Dict[str, Any]:  # verified: github_reviewer.py:4661
      @schedule_daily_report
      async def today_pr(self, window_hours: Optional[int] = None) -> Dict[str, Any]:  # verified: github_reviewer.py:4762
      @schedule_weekly_report
      async def report_weekly_activity(self) -> Dict[str, Any]:  # verified: github_reviewer.py:6423
          """Each runs its ``_for`` helper for every watched repository in turn, primary first.

          An exception in one repository is logged, recorded as ``{"status": "error", ...}`` for
          that repository and does not stop the others. Returns the primary repository's dict;
          with more than one watched repository it also carries ``by_repository``.
          """
  ```
  Helpers that read `self.repository` today take the repository as a keyword that defaults to the
  primary: `_format_pr_digest`, `_format_stale_prs_digest`, `_format_today_prs_digest`
  (`repository: Optional[str] = None`), `_build_weekly_summary` (`repository: Optional[str] = None`),
  `_defer_weekly_report(exc, repository: Optional[str] = None)`. `_shutdown_weekly_retry`
  (`github_reviewer.py:1303`) cancels and awaits every pending retry. Retry task names stay
  `github-reviewer-weekly-retry:<lower-cased slug>`.

### Module 6: Documentation

- **Path**: `wiki/integrations/github-reviewer.md`
- **Responsibility**: document the multi-repository mode (see §10).
- **Depends on**: Modules 1–5

---

## 4. Test Specification

### Unit Tests

New file `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py`.

| Test | Module | Description |
|---|---|---|
| `test_single_repository_form_unchanged` | M1 | `repositories` omitted → `self.repositories == (repository,)`, no watched list configured |
| `test_repositories_primary_first_and_deduped` | M1 | primary first; case-insensitive duplicates dropped; configured spelling kept |
| `test_malformed_slug_rejected` | M1 | a non-`owner/name` entry or a non-string raises `ValueError` |
| `test_cache_key_collision_rejected_before_startup` | M1 | `acme-tools/service` and `acme/tools-service` raise `ValueError` naming both repositories before cache, listener or subscription work; parameterize wiki enabled/disabled and a primary/additional or additional/additional collision |
| `test_cache_key_validation_preserves_case_deduplication` | M1 | `acme/service` and `ACME/SERVICE` still deduplicate successfully; distinct non-colliding repositories remain valid |
| `test_command_allowlist_uses_watched_list` | M1 | with a watched list, `/review_pr` and `/pr_review` refuse an unwatched repository |
| `test_command_allowlist_none_without_list` | M1 | without a list and without `allowed_repositories`, any repository is accepted |
| `test_explicit_allowed_repositories_wins` | M1 | the class attribute overrides the watched list |
| `test_hook_admits_watched_repository` | M2 | a delivery for a non-primary watched repository reaches `review_pull_request` |
| `test_hook_drops_unwatched_repository` | M2 | a delivery for any other repository returns `None` |
| `test_subscription_covers_every_watched_repository` | M2 | `ensure_webhook` is called once per watched repository |
| `test_subscription_failure_does_not_stop_others` | M2 | one failing repository is logged; the rest are subscribed |
| `test_overlap_first_instance_wins` | M2 | the later instance drops the shared repository, logs ERROR, and does not review or subscribe it |
| `test_overlap_same_agent_id_still_first_instance_wins` | M2 | two distinct instances with the same default or explicit `agent_id` share an app; only the first subscribes/reviews the overlapping repository; the second keeps non-overlapping claims |
| `test_same_instance_reattach_preserves_claims` | M2 | repeated attachment of the identical object preserves its claims and one listener registration without overlap errors; an unclaimed repository is not handled before attachment |
| `test_refresh_uses_configured_slug` | M3 | `ensure_fresh` receives the configured spelling for a watched repository given in another case |
| `test_refresh_refuses_unwatched_repository` | M3 | an unwatched payload repository cannot select a cache entry |
| `test_wiki_context_selected_by_payload_repository` | M3 | the context block comes from the plane of the PR's repository |
| `test_wiki_tools_attached_for_primary_only` | M3 | refreshing a non-primary repository opens a store and attaches no toolkit |
| `test_warmup_refreshes_every_watched_repository` | M3 | one warm-up task covers every watched repository, primary first |
| `test_review_manager_pins_repository` | M4 | a model call that omits or changes `repository` reaches the toolkit with the PR's repository |
| `test_review_file_paths_rejected_before_dispatch` | M4 | parameterize standard/full review, both file-read tools and positional/keyword wrapper calls; reject traversal, absolute paths, empty/dot components, backslashes, `%2e%2e`, `%252e%252e`, `%2f`, query/fragment delimiters and control characters before any toolkit invocation |
| `test_review_file_paths_preserve_safe_names` | M4 | both review paths and both file-read tools accept nested paths, dotfiles, spaces and Unicode unchanged while forcing the PR repository |
| `test_review_manager_drops_non_read_git_tools` | M4 | only the nine audited read tools of `GitToolkit` remain in the copy |
| `test_review_manager_drops_wiki_tools_for_non_primary` | M4 | wiki and structural tools are absent for a non-primary repository, present for the primary |
| `test_ask_runs_on_review_manager_and_restores_shared` | M4 | inside the call the bot and its client use the copy; afterwards the shared manager is unchanged |
| `test_concurrent_reviews_keep_their_own_repository` | M4 | two reviews of different repositories running concurrently each see their own pin |
| `test_full_review_skips_wiki_reads_for_non_primary` | M4 | the full review registers no wiki reads for a non-primary repository |
| `test_reports_send_one_message_per_repository` | M5 | each of the three reports sends per repository, with that repository in the header |
| `test_report_single_repository_shape_unchanged` | M5 | one watched repository → same dict as today, no `by_repository` key |
| `test_report_failure_in_one_repository_does_not_stop_others` | M5 | an error in one repository is recorded and the others still report |
| `test_weekly_retry_is_per_repository` | M5 | a deferred retry re-runs only the repository whose stats were not ready |

Existing tests that pin the old single-repository behaviour are updated in the module that changes it:
`TestWikiLifecycle.test_enrichment_ignores_foreign_payload_repository`
(`packages/ai-parrot/tests/bots/test_github_reviewer.py:331`) and the tests that set the scalar wiki or
weekly-retry attributes.

### Integration Tests

| Test | Description |
|---|---|
| `test_webhook_review_of_second_repository_end_to_end` | a delivery for a non-primary watched repository runs the whole review with fakes: toolkit calls carry that repository, the model's tool call is pinned to it, the comment goes to it |
| `test_review_file_request_confinement_end_to_end` | exercise both review managers through real tool dispatch and the existing GitToolkit, with HTTP sending mocked; `../../../other/private/contents/README.md` and encoded variants cause validation errors and zero requests for both file-read tools; valid paths prepare requests only beneath the pinned repository (including both comparison reads) |

### Validation Contract

tests:
- packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py
- packages/ai-parrot/tests/bots/test_github_reviewer.py
- packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py
- packages/ai-parrot/tests/test_github_reviewer_caching.py
- packages/ai-parrot/tests/test_github_reviewer_auth.py
- packages/ai-parrot-tools/tests/test_gittoolkit_multirepo.py
markers: none

### Test Data / Fixtures

```python
# Reuse the stand-ins of packages/ai-parrot/tests/bots/test_github_reviewer.py:
# _MinimalReviewer (line 59) and _StubEvent (line 259). No real GitHub, Jira or LLM call.
WATCHED = ("acme/primary", "acme/second", "acme/third")
```

---

## 5. Acceptance Criteria

- [ ] **AC1** — `GitHubReviewer(repository="o/a")` behaves as before: `repositories == ("o/a",)`, no
      watched list configured.
- [ ] **AC2** — `GitHubReviewer(repository="o/a", repositories=["o/b", "O/A"])` gives
      `repositories == ("o/a", "o/b")`; a malformed entry raises `ValueError`; distinct repositories
      with colliding cache keys are rejected as specified in AC27.
- [ ] **AC3** — `parrot.conf.GITHUB_REVIEW_REPOSITORIES` exists and is a list (empty by default); the base
      class does not read it.
- [ ] **AC4** — With a watched list, `/review_pr` and `/pr_review` refuse an unwatched repository with the
      existing "not enabled for this command" message; an explicit `allowed_repositories` wins; with
      neither, any repository is accepted.
- [ ] **AC5** — A webhook delivery for any watched repository is reviewed; a delivery for an unwatched
      repository is dropped.
- [ ] **AC6** — The webhook is subscribed once per watched repository; a failing subscription does not
      stop the others and does not block startup.
- [ ] **AC7** — When two instances in one process watch the same repository, only the first to attach
      reviews and subscribes it; the later one logs an ERROR naming both agent ids and keeps its other
      repositories, including when both instances have identical agent ids (AC28).
- [ ] **AC8** — A delivery without a repository still passes the guard, as today.
- [ ] **AC9** — `RepoWikiCache` receives the configured `owner/name` slug for every watched repository and
      is never called for an unwatched one.
- [ ] **AC10** — The review prompt of a watched repository carries the context block built from that
      repository's plane; a failed refresh leaves the review diff-only.
- [ ] **AC11** — Wiki toolkits are attached once, for the primary repository only.
- [ ] **AC12** — The warm-up refreshes every watched repository in one owned task that shutdown cancels.
- [ ] **AC13** — During a webhook review or `/review_pr`, a model tool call reaches `GitToolkit` with the
      PR's repository whatever `repository` the model sent or omitted. File-path confinement applies
      to standard and full reviews as specified in AC29.
- [ ] **AC14** — During those reviews the model sees only the nine tools of `_FULL_REVIEW_GIT_READ_TOOLS`
      from `GitToolkit`.
- [ ] **AC15** — In a review of a non-primary repository the model sees no wiki or code-structure tool, in
      both the standard and the full review.
- [ ] **AC16** — The shared tool manager is unchanged after a review, and two concurrent reviews of
      different repositories each keep their own pin.
- [ ] **AC17** — `_pin_arguments` has one definition used by both review paths.
- [ ] **AC18** — `report_stale_pull_requests`, `today_pr` and `report_weekly_activity` send one message per
      watched repository, each headed with its repository.
- [ ] **AC19** — With one watched repository each report returns the same dict as today, without
      `by_repository`; with several it returns the primary's dict plus `by_repository`.
- [ ] **AC20** — A failure in one repository's report does not stop the other repositories.
- [ ] **AC21** — A deferred weekly retry re-runs only the repository whose stats were not ready, and
      shutdown cancels every pending retry.
- [ ] **AC22** — `wiki/integrations/github-reviewer.md` documents the multi-repository mode
      (`parrot sdd techwiki check`).
- [ ] **AC23** — The Validation Contract passes:
      `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest <the six files above> -q`.
- [ ] **AC24** — `ruff check packages/ai-parrot/src/parrot/bots/github_reviewer.py packages/ai-parrot/src/parrot/conf.py`
      is clean.
- [ ] **AC25** — `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`,
      `packages/ai-parrot/src/parrot/tools/manager.py` and
      `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py` are not modified.
- [ ] **AC26** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7
      External Dependencies (the §3 Necessity Ladder holds).
- [ ] **AC27** — After case-insensitive deduplication, constructor validation rejects distinct watched
      repositories with the same `slug.lower().replace("/", "-")` cache key, naming both slugs in
      `ValueError`, before cache warm-up, listener registration or subscriptions. This holds with wiki
      enrichment enabled or disabled, and includes collisions between two additional repositories.
- [ ] **AC28** — The claim registry stores the owning object and compares with `is self`, never
      `agent_id`. Two distinct instances sharing a default or explicit agent id do not share ownership;
      reattaching the identical object is idempotent. With an app, a missing claim does not permit
      webhook handling. Claim assignment occurs before an attachment await.
- [ ] **AC29** — In standard and full reviews, both `get_file_content_at_ref` and `compare_pr_versions`
      use the shared path validator via `_pin_arguments(..., confine_path=True)`. Every input rejected
      by M4's path policy fails before invoking the toolkit, including positional calls and percent-
      encoded traversal. Safe paths remain unchanged. HTTP-mocked integration tests demonstrate that
      rejected inputs send no request and accepted requests stay under the pinned repository. Tool
      guidance documents the restricted filenames and never offers an unguarded retry.

---

## 6. Codebase Contract

> Verified against `origin/dev` at `9e20def7e2`. `GR` below is
> `packages/ai-parrot/src/parrot/bots/github_reviewer.py` (6603 lines).

### Verified Imports

```python
from parrot import conf                                              # verified: GR:63
from parrot.knowledge.wiki.repo_cache import RepoWikiCache           # verified: GR:69
from parrot.knowledge.wiki.search import WikiCombinedSearch          # verified: GR:70
from parrot.knowledge.wiki.store import create_wiki_store, estimate_tokens  # verified: GR:71
from parrot.knowledge.wiki.structural.toolkit import CodeStructuralToolkit  # verified: GR:72
from parrot.knowledge.wiki.toolkit import LLMWikiToolkit             # verified: GR:73
from parrot.tools.manager import ToolManager                         # verified: GR:87
from parrot_tools.gittoolkit import (...)                            # verified: GR:88
# NEW import for Module 4 (module exists, not yet imported by GR):
from parrot.tools.context_bound import local_attributes, tool_manager_targets
#   verified: packages/ai-parrot/src/parrot/tools/context_bound.py:112, :94
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/bots/github_reviewer.py
_FULL_REVIEW_GIT_READ_TOOLS: tuple[str, ...] = (                     # line 146 — 9 names:
    "get_pull_request", "get_pull_request_diff", "list_pull_request_files",
    "list_pull_request_comments", "list_pull_request_reviews",
    "list_pull_request_review_comments", "get_file_content_at_ref",
    "compare_pr_versions", "search_repo_code",
)
class _FullReviewToolManager(ToolManager): ...                        # line 160
def _ensure_repository_allowed(repo: str, default: str, allowed: Optional[Sequence[str]]) -> None:  # line 561
_SYSTEM_PROMPT = """\                                                 # line 676 (Tool Use Guide at 699-722)

class GitHubReviewer(Agent):                                          # line 748
    WEBHOOK_APP_KEY: str = "github_review_hook"                       # line 837
    WEBHOOK_LISTENERS_KEY: str = "github_review_hook_listeners"       # line 838
    WEBHOOK_TASKS_KEY: str = "github_review_hook_tasks"               # line 842
    def __init__(self, repository: str, *, jira_project: str = "NAV", ...)  # line 998
        self.repository = repository                                  # line 1034
        self._repository_lc = repository.lower()                      # line 1035
        self._wiki_warmup_task: Optional[asyncio.Task[None]] = None   # line 1105
        self._wiki_refresh_task: Optional[asyncio.Task[Optional[Path]]] = None  # line 1106
        self._weekly_retry_task: Optional[asyncio.Task[None]] = None  # line 1110
        self._weekly_retry_attempt = 0                                # line 1111
        self._wiki_toolkits_attached = False                          # line 1114
        self._wiki_store: Any = None                                  # line 1115
        self._wiki_branch: Optional[str] = None                       # line 1116
        self._wiki_built_at: Optional[datetime] = None                # line 1117
        self._wiki_context_available = False                          # line 1118
        self._reviewed_shas: Dict[Tuple[str, int], str] = {}          # line 1123
    async def post_configure(self) -> None:                           # line 1230
        # ... find_registered_toolkit(GitToolkit) or _build_git_toolkit()   (1267-1270)
        # ... await self._attach_webhook_listener(); await self._ensure_webhook_subscription()  (1292-1293)
    async def _shutdown_weekly_retry(self) -> None:                   # line 1303
    def _build_wiki_cache(self) -> Optional[RepoWikiCache]:           # line 1317
    async def _schedule_wiki_warmup(self) -> None:                    # line 1342
    async def _refresh_wiki_context(self, repository: str) -> Optional[Path]:  # line 1382
    def _start_wiki_refresh(self, repository: str) -> Optional[asyncio.Task[Optional[Path]]]:  # line 1403
    async def _await_wiki_refresh(self, task) -> bool:                # line 1427
    async def _wiki_review_lease(self) -> AsyncIterator[bool]:        # line 1441
    def _attach_wiki_toolkits(self, clone_root: Path) -> None:        # line 1454
    async def _attach_webhook_listener(self) -> None:                 # line 1515
    def _attach_toolkit(self, toolkit: Any, name: str) -> None:       # line 1546
    def _build_git_toolkit(self) -> Optional[GitToolkit]:             # line 1567
    async def _ensure_webhook_subscription(self) -> None:             # line 1716
    async def handle_hook_event(self, event: HookEvent) -> Optional[Dict[str, Any]]:  # line 1766
    #   review_pull_request: repo = payload.get("repository") or self.repository      # line 1941
    async def _build_wiki_context(self, payload, diff_text, *, enabled=True) -> Optional[str]:  # line 2551
    async def _ask_llm_for_review(self, *, payload, ticket_key, ticket, diff_text,
                                  diff_truncated, diff_available, use_wiki=True) -> PRReviewResult:  # line 2622
    _PR_SLUG_RE = re.compile(r"^(?P<repo>[\w.-]+/[\w.-]+?)(?:#|/pull/)(?P<number>\d+)$")  # line 2854
    def _parse_pr_target(cls, text: str) -> Tuple[Optional[str], Optional[int], Optional[str]]:  # line 2859
    allowed_repositories: Optional[Sequence[str]] = None              # line 3698
    async def _prepare_review_pr(self, raw: str) -> PreparedCommand:  # line 3700 (allow check at 3706)
    async def _prepare_pr_review(self, raw: str) -> PreparedCommand:  # line 3713 (allow check at 3737)
    async def _ask_llm_for_full_review(self, context: "FullReviewContext") -> FullPRReview:  # line 4257
    #   nested: pin_arguments (4277), register_audited_tools (4289), register_attached_wiki_reads (4327)
    #   register_audited_tools(self.git_toolkit, _FULL_REVIEW_GIT_READ_TOOLS, required=True,
    #                          pins={"repository": context.repository})   # lines 4377-4382
    def _format_pr_digest(self, prs, *, heading, subtitle, detail) -> List[Tuple[str, int]]:  # line 4593
    async def report_stale_pull_requests(self) -> Dict[str, Any]:     # line 4661
    async def today_pr(self, window_hours: Optional[int] = None) -> Dict[str, Any]:  # line 4762
    def _build_weekly_summary(self, contributors, code_freq, *, threshold_weeks, top_n=10, now=None)  # line 6017
    def _defer_weekly_report(self, exc: StatsNotReadyError) -> Dict[str, Any]:  # line 6348
    async def report_weekly_activity(self) -> Dict[str, Any]:         # line 6423

# packages/ai-parrot/src/parrot/tools/manager.py
class ToolManager(MCPToolManagerMixin):                               # line 303
    def register_tool(self, tool=None, name=None, description=None, input_schema=None, function=None) -> None:  # line 957
    #   a dict {"name", "description", "parameters", "_tool_instance"} becomes a ToolDefinition;
    #   a name already registered is SKIPPED with a warning — remove it first
    def remove_tool(self, tool_name: str) -> None:                    # line 1560
    def get_tools(self) -> Dict[str, Any]:                            # line 1529
    def clone(self, *, include_search_tool: bool = False) -> "ToolManager":  # line 3047
    #   shares tool instances by reference; carries guardrail pipelines and execution policy

# packages/ai-parrot/src/parrot/tools/toolkit.py
#   ToolkitTool.bound_method — the toolkit's bound coroutine (owner = bound_method.__self__)  # line 57

# packages/ai-parrot/src/parrot/tools/context_bound.py
def tool_manager_targets(bot: Any) -> List[Tuple[Any, Tuple[str, ...]]]:   # line 94
def local_attributes(*targets) -> Iterator[None]:                          # line 112 (context manager)
# AbstractBot.tool_manager is a ContextBoundAttribute — packages/ai-parrot/src/parrot/bots/abstract.py:333
# AbstractClient.tool_manager is a ContextBoundAttribute — packages/ai-parrot/src/parrot/clients/base.py:1079
# AbstractBot.tool_clients() -> List[AbstractClient] — packages/ai-parrot/src/parrot/bots/abstract.py:1880
# AbstractBot._default_agent_id — abstract.py:1555-1574: non-generic subclasses use their class slug;
# two instances of GitHubReviewer therefore share the default id. It is not an instance identity.

# packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py
class RepoWikiCache:                                                  # line 98
    def paths_for(self, repository: str) -> RepoCachePaths:           # line 138 — bare owner/name only
    async def ensure_fresh(self, repository: str) -> Optional[RepoCachePaths]:  # line 181
    async def read_lease(self, repository: str, *, timeout: float = 0.0) -> AsyncIterator[Optional[RepoCachePaths]]:  # line 222
# paths_for: lower-case repository, replace '/' with '-' (lines 159-160); not injective across owners.
# read_lease checks _usable (line 235), which checks plane artifacts, not repository identity (323-325).

# packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py
class RepositoryCredential(BaseModel):                                # line 100
    def _resolve_connection(self, repository: Optional[str]) -> _RepoConnection:  # line 1125
    async def list_pull_requests(...)                                 # line 1842
    async def ensure_webhook(...)                                     # line 2476
    async def get_contributor_stats(...)                              # line 3019
    async def get_code_frequency(...)                                 # line 3106
# GetFileContentInput.path is an unconstrained string — line 428.
# _get_file_content_sync interpolates path into /repos/{repo}/contents/{path} — lines 2545-2550.
# _compare_pr_versions_sync calls that helper for both base and head — lines 2819-2820.
# Both require reviewer-side path validation before dispatch; repository pinning alone is insufficient.

# packages/ai-parrot/src/parrot/conf.py
GITHUB_REVIEW_REPOSITORY: str | None = config.get("GITHUB_REVIEW_REPOSITORY", fallback=None)  # line 856
_raw_pr_chat_ids = config.getlist("GITHUB_REVIEW_TELEGRAM_CHAT_IDS", fallback=[]) or []       # line 832
GITHUB_REVIEW_CLONE_BRANCH                                            # line 918
GITHUB_REVIEW_CACHE_MAX_BYTES (5 GiB default)                         # line 920
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_command_allowlist()` | `_ensure_repository_allowed` | third argument | `GR:3706`, `GR:3737` |
| `_handles_webhook_for()` | `handle_hook_event` guard | replaces the `_repository_lc` comparison | `GR:1779` |
| claim registry | aiohttp `app` | `app.setdefault(WEBHOOK_REPOSITORIES_KEY, {})` beside the listener list; values are reviewer objects, ownership is `owner is self` | `GR:1530` |
| constructor collision check | `RepoWikiCache.paths_for` cache-key rule | reject duplicate normalized cache keys after repository deduplication, without creating a cache | `repo_cache.py:159-160` |
| `_subscribe_webhook()` | `GitToolkit.ensure_webhook` | `repository=<slug>` | `GR:1721-1726` |
| `_wiki_planes` | `RepoWikiCache.ensure_fresh` / `read_lease` | called with the configured slug | `GR:1387`, `GR:1448` |
| non-primary plane store | `create_wiki_store(paths.plane_dir, wiki_name=paths.slug, backend="sqlite")` | same call as the primary | `GR:1465` |
| `_review_tool_manager()` | `ToolManager.clone` + `remove_tool` + `register_tool(dict)` | per-review copy | `manager.py:3047`, `:1560`, `:957` |
| `_validate_review_file_path()` | `_pin_arguments` in standard and full review registration | `confine_path=True` for both Git file-read methods; validate before the bound method runs | `GR:4277`, `GR:4289`; `gittoolkit.py:2548`, `:2819-2820` |
| `_ask_llm_for_review` binding | `local_attributes(*tool_manager_targets(self))`, then `self.tool_manager = ...; self.sync_tools()` | same pattern as the HTTP handler | `packages/ai-parrot-server/src/parrot/handlers/agent.py:2486`, `:2709-2712` |
| per-repository reports | `GitToolkit.list_pull_requests` / `get_contributor_stats` / `get_code_frequency` | `repository=<slug>` | `GR:4678`, `GR:4791`, `GR:6445-6446` |

### Does NOT Exist (Anti-Hallucination)

- ~~`GitHubReviewer.repositories`~~, ~~`repositories=` on `GitHubReviewer.__init__`~~ — added by M1
  (`grep -cF 'self.repositories' GR` → 0; `grep -cF 'repositories=' GR` → 0).
- ~~`GitHubReviewer._watches`~~, ~~`_canonical_repository`~~, ~~`_command_allowlist`~~, ~~`_REPO_SLUG_RE`~~ —
  added by M1.
- ~~`parrot.conf.GITHUB_REVIEW_REPOSITORIES`~~ — added by M1 (`grep -c` in `conf.py` → 0).
- ~~`GitHubReviewer.WEBHOOK_REPOSITORIES_KEY`~~, ~~`_handles_webhook_for`~~, ~~`_subscribe_webhook`~~ — added
  by M2.
- ~~`_WikiPlane`~~, ~~`_wiki_planes`~~, ~~`_wiki_refresh_tasks`~~ — added by M3.
- ~~`GitHubReviewer._review_tool_manager`~~, ~~module-level `_pin_arguments`~~ — added by M4; today
  `pin_arguments` is a closure inside `_ask_llm_for_full_review`.
- ~~`_validate_review_file_path`~~, ~~`confine_path` on `_pin_arguments`~~ — added by M4; neither exists
  in the current reviewer. Existing Git file tools do not enforce this path policy.
- ~~`_weekly_retry_tasks`~~, ~~`_weekly_retry_attempts`~~, ~~`_report_stale_pull_requests_for`~~,
  ~~`_today_pr_for`~~, ~~`_report_weekly_activity_for`~~, ~~`by_repository`~~ — added by M5.
- ~~A `ToolManager` API that pins or forces tool arguments~~ — none (`grep -c 'pins' tools/manager.py` → 0).
- ~~`tool_prefix` as a constructor argument of `AbstractToolkit`~~ — it is a class attribute only.
- ~~`GitHubReviewer` passing `repositories=` to `GitToolkit`~~ — it never does, and this feature does not
  add it.
- ~~`RepoWikiCache` accepting a registry alias~~ — `paths_for` takes a bare `owner/name` slug only.
- ~~`packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py`~~ — created by this feature.
- ~~`from parrot.tools.context_bound import ...` in `github_reviewer.py`~~ — not imported yet
  (`grep -cF 'local_attributes' GR` → 0).

### Edit Sites (Blueprint Anchors)

Verified against: `9e20def7e2`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/conf.py` | MODIFY | `GITHUB_REVIEW_REPOSITORY: str \| None = config.get("GITHUB_REVIEW_REPOSITORY", fallback=None)` | `conf.py:856` | 1 |
| `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | MODIFY (M1) | `        repository: str,` | `GR:1000` | 1 |
| same | MODIFY (M1) | `        self._repository_lc = repository.lower()` | `GR:1035` | 1 |
| same | MODIFY (M1) | `    allowed_repositories: Optional[Sequence[str]] = None` | `GR:3698` | 1 |
| same | MODIFY (M2) | `    async def _attach_webhook_listener(self) -> None:` | `GR:1515` | 1 |
| same | MODIFY (M2) | `    async def _ensure_webhook_subscription(self) -> None:` | `GR:1716` | 1 |
| same | MODIFY (M2) | `        if repo and repo.lower() != self._repository_lc:` | `GR:1779` | 1 |
| same | MODIFY (M3) | `    async def _schedule_wiki_warmup(self) -> None:` | `GR:1342` | 1 |
| same | MODIFY (M3) | `    async def _refresh_wiki_context(self, repository: str) -> Optional[Path]:` | `GR:1382` | 1 |
| same | MODIFY (M3) | `    def _start_wiki_refresh(self, repository: str) -> Optional[asyncio.Task[Optional[Path]]]:` | `GR:1403` | 1 |
| same | MODIFY (M3) | `    async def _wiki_review_lease(self) -> AsyncIterator[bool]:` | `GR:1441` | 1 |
| same | MODIFY (M3) | `    async def _build_wiki_context(` | `GR:2551` | 1 |
| same | MODIFY (M3) | `async with self._wiki_review_lease() as wiki_leased:` — three call sites, all change | `GR:2001`, `GR:3423`, `GR:4012` | 3 |
| same | MODIFY (M4) | `    async def _ask_llm_for_review(` then, inside it, `            response = await self.ask(` (the first of two; the second is in another method) | `GR:2622`, `GR:2674` | 1 / 2 |
| same | MODIFY (M4) | `        def pin_arguments(method: Any, pins: Dict[str, Any]) -> Any:` | `GR:4277` | 1 |
| same | MODIFY (M4) | `        def register_audited_tools(` | `GR:4289` | 1 |
| same | ADD (M4) | module-level `_validate_review_file_path` beside the lifted `_pin_arguments` | new symbols; existing nested helper at `GR:4277` | — |
| same | MODIFY (M4) | `When reviewing the PR diff, you have three tools to pull additional` | `GR:701` | 1 |
| same | MODIFY (M5) | `    async def report_stale_pull_requests(self) -> Dict[str, Any]:` | `GR:4661` | 1 |
| same | MODIFY (M5) | `    async def today_pr(self, window_hours: Optional[int] = None) -> Dict[str, Any]:` | `GR:4762` | 1 |
| same | MODIFY (M5) | `    async def report_weekly_activity(self) -> Dict[str, Any]:` | `GR:6423` | 1 |
| same | MODIFY (M5) | `    def _defer_weekly_report(self, exc: StatsNotReadyError) -> Dict[str, Any]:` | `GR:6348` | 1 |
| `packages/ai-parrot/tests/bots/test_github_reviewer.py` | MODIFY (M3, M5) | `    async def test_enrichment_ignores_foreign_payload_repository(self) -> None:` | `test_github_reviewer.py:331` | 1 |
| `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` | CREATE (M1; extended by M2–M5) | — | — | — |
| `wiki/integrations/github-reviewer.md` | MODIFY (M6) | `## Watching multiple repositories` | `github-reviewer.md:879` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Per-review repository pinning, as the full review does:
  `register_audited_tools(..., pins={"repository": context.repository})` (`GR:4377-4382`).
  Both review paths additionally validate file paths through the shared wrapper before toolkit dispatch.
- Repository-parametric pipelines: `repo = payload.get("repository") or self.repository`, then
  `repository=repo` on every toolkit call (`GR:1941`).
- Request-scoped tool manager: `with local_attributes(*tool_manager_targets(agent)):` then assign
  `agent.tool_manager` and call `agent.sync_tools()` (`handlers/agent.py:2486`, `:2709-2712`). Never write
  the shared manager.
- State keyed by repository: `_reviewed_shas` on `(repo.lower(), pr_number)` (`GR:1942`); new state uses
  the lower-cased slug as key and the configured spelling as value passed outward.
- Allowlist check for user-typed targets: `_ensure_repository_allowed` (`GR:561`).
- Owned background tasks are named, tracked and cancelled in `shutdown` (`GR:1350`, `GR:1303`).
- Startup never blocks on GitHub: subscription failures are logged, not raised (`GR:1727`).
- Async-first, `self.logger` only, Google-style docstrings, strict type hints.

### Known Risks / Gotchas

- **Double reviews** — the route fans out to every listener. Mitigated by the claim registry (M2). The
  claim covers webhook handling only: two instances that list the same repository both run its scheduled
  reports. Claims compare owning objects by identity, not agent ids, which can repeat across instances.
  The ERROR log names the overlap so the operator fixes the configuration.
- **Wrong repository in model tool calls** — fixed by M4 for the webhook review, `/review_pr` and the
  full review. In the pinned copy a replaced tool is a plain definition around the toolkit's bound method,
  as in the full review today; the copy keeps the bot's guardrail pipelines and execution policy because
  `ToolManager.clone` carries them.
- **File-path escape despite a pinned repository** — the existing Git file tools interpolate `path`
  into request URLs, and the HTTP client normalizes `..` segments. M4 rejects traversal and URL syntax
  before either file tool is invoked, on both review paths. The rejected filename characters are an
  explicit limitation of model tools; direct toolkit behavior is outside this feature's edit scope.
- **`register_tool` skips an existing name** — in the copy, remove the tool before registering its pinned
  definition (`manager.py:957`).
- **Wiki tools belong to the primary plane** — the system prompt section appended by
  `_document_wiki_tools` names the primary repository's wiki. Reviews of other repositories run without
  those tools and say so in the question (M4).
- **Cache pressure** — N clones share one cap (`GITHUB_REVIEW_CACHE_MAX_BYTES`, 5 GiB by default); an
  evicted repository is re-cloned and rebuilt on its next review. The cap must be sized for the watched
  set (documented in M6).
- **Cache-key collisions** — the existing `owner/name` to `owner-name` mapping is not unique. M1 rejects
  collisions within the watched set before startup. Per-repository dictionaries do not fix shared disk
  addresses, and `read_lease` alone does not verify repository identity. Supporting a colliding pair,
  or preventing collisions across separately configured reviewers sharing a cache root, requires a
  separate cache-layout change; this feature does not claim to solve those cross-instance cache cases.
- **Clone branch** — if `GITHUB_REVIEW_CLONE_BRANCH` is set, every watched repository needs a branch of
  that name; unset, each clone follows its own default branch.
- **Message volume** — one message per repository multiplies the scheduled messages in the shared chat by
  the size of the watched set.
- **Warm-up duration** — the warm-up refreshes repositories one after another; a delivery that arrives
  meanwhile waits at most `GITHUB_REVIEW_WIKI_WAIT` and then reviews without fresh context, as today.
- **Existing tests** — tests that set `_wiki_store`, `_wiki_branch`, `_wiki_built_at`,
  `_wiki_context_available`, `_wiki_refresh_task`, `_weekly_retry_task` or `_weekly_retry_attempt` are
  migrated in M3 / M5. `test_enrichment_ignores_foreign_payload_repository` keeps its meaning for an
  unwatched repository.
- **Shared file** — Modules 1–5 all edit `github_reviewer.py`; see Worktree Strategy.
- **Local deployment subclass** — `agents/` is gitignored; a deployment opts in by passing
  `repositories=GITHUB_REVIEW_REPOSITORIES` from its own subclass.

### External Dependencies

None. No new package.

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec; the `sdd-coder` engine gives each task its own
  sub-worktree inside it.
- **Module dependency graph**:
  - M2 → M1 (uses `self.repositories`, `_watches`)
  - M3 → M1 (uses `_watches`, `_canonical_repository`)
  - M5 → M1 (iterates `self.repositories`)
  - M4 has no import-level dependency on M1–M3 or M5.
  - M6 → M1–M5 (documents their behaviour)
- **Shared files**: `packages/ai-parrot/src/parrot/bots/github_reviewer.py` is modified by M1, M2, M3, M4
  and M5; `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` is created by M1 and extended
  by M2–M5; `packages/ai-parrot/tests/bots/test_github_reviewer.py` is modified by M3 and M5. Tasks on
  these files are serialized.
- **Exclusive resources**: none (no lockfile, migration or extension rebuild).
- **Cross-feature dependencies**: none. No in-flight branch or open PR touches the reviewer or the
  toolkit (proposal finding F013).

---

## Consequences

<!-- decision-audit: input_digest=sha256:a4af2a22f53df5386a2d03bbf61c9468ef647ea3e66a090077aea114014af187 evaluation_digest=sha256:9a9ecc81cfe4af7397f3e92a85c9fc821f53ae064264f402157422fe207f99ad rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: sdd/specs/multirepo-git-toolkit-agent.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: code-review, github-reviewer, gittoolkit, multi-repo, webhooks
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
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "code-review",
      "github-reviewer",
      "gittoolkit",
      "multi-repo",
      "webhooks"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "sdd/specs/multirepo-git-toolkit-agent.spec.md"
    }
  ],
  "evaluation_digest": "sha256:9a9ecc81cfe4af7397f3e92a85c9fc821f53ae064264f402157422fe207f99ad",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a4af2a22f53df5386a2d03bbf61c9468ef647ea3e66a090077aea114014af187",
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

## 8. Open Questions

- [x] **Which shape: one reviewer agent that watches several repositories, or one reviewer agent per
  repository?** — *Resolved in proposal*: One agent, many repos (Recommended)
- [x] **Are the target repositories all reachable by the reviewer's current token or GitHub App
  installation?** — *Resolved in proposal*: Same org / installation
- [x] **Do the repositories share one Jira project and one Telegram chat?** — *Resolved in proposal*: All
  shared
- [x] **Should the scheduled reports come as one combined message or one message per repository?** —
  *Resolved in proposal*: One message per repo
- [x] **Once the reviewer has a watched list, should `/review_pr` and `/pr_review` be limited to it?** —
  *Resolved in proposal*: Limit to watched list (Recommended)
- [x] **How does the webhook-driven review bind its context tools to a repository?** — *Resolved in
  proposal by reading* (F016): it does not; `GitHubReviewer._ask_llm_for_review` uses the unpinned toolkit.
- [x] **Can `tool_prefix` be set per instance?** — *Resolved in proposal by reading* (F016): no, class
  attribute only.
- [x] **How does the wiki cache behave with several repositories?** — *Resolved in proposal by reading*
  (F016): per-slug locks, optional clone branch, LRU eviction under one total cap.
- [x] **Is `agents/backup/git.py` the live deployment definition?** — *Resolved in proposal by reading*
  (F016): the `agents/` directory is gitignored, so the deployment subclass is outside the repository and
  out of scope.
- [x] **How far should wiki enrichment go for the non-primary watched repositories?** — *Resolved by Jesus
  Lara (2026-12-11)*: Context block per repo. The model-callable wiki tools stay bound to the primary
  repository and are left out of reviews of the other repositories.
- [x] **What happens when two reviewer instances in one process watch the same repository?** — *Resolved
  by Jesus Lara (2026-12-11)*: First wins, log error. The later instance drops the overlapping repository
  from its webhook handling; startup is not blocked; this also applies to two single-repository instances.
- [x] **Which Git tools does the per-review copy of the tool manager expose to the review model?** —
  *Resolved by Jesus Lara (2026-12-11)*: Pinned read tools only — the nine audited Git read tools, each
  pinned to the PR's repository; every other `GitToolkit` tool is left out.
- [x] **How are the three code-review findings addressed without changing the toolkit or cache?** —
  *Resolved by the approved revision request (2026-12-11)*: M1 rejects cache-key collisions; M2 stores
  object-identity webhook claims; M4 validates file paths before both standard and full-review toolkit
  calls. AC27–AC29 and the regression cases make these requirements implementation gates.

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the accepted exploration doc.
> Status: skipped (the proposal's frontmatter status is `review`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/integrations/github-reviewer.md` — update:
    - "Watching multiple repositories" (line 879): the `repositories` keyword and
      `GITHUB_REVIEW_REPOSITORIES` as the recommended way, with a reference subclass; one subclass per
      repository stays as the alternative for repositories that need their own Jira project, chats or
      credentials; the first-wins claim when two instances list the same repository.
      Explain that ownership is per instance even when agent ids match, and that colliding watched
      cache keys such as `acme-tools/service` / `acme/tools-service` are rejected at construction.
    - Intro (lines 89-94): "one subclass per watched repository" becomes "one subclass per reviewer; a
      reviewer watches one or several repositories".
    - "Configuration": the new setting; sizing `GITHUB_REVIEW_CACHE_MAX_BYTES` for the watched set; the
      `GITHUB_REVIEW_CLONE_BRANCH` constraint.
    - "Codebase context (local clone + wiki)": one context block per watched repository, wiki tools for
      the primary only.
    - "Tool-Assisted Review": review tools are pinned to the PR's repository and limited to the audited
      read set; both file tools enforce M4's relative-path policy before dispatch, including on full
      reviews. Document unsupported filename characters and diff-only continuation after rejection.
    - Report sections: one message per repository and the `by_repository` key.
- **API modules**:
  - `parrot.bots.github_reviewer`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-11 | Jesus Lara | Initial draft from `sdd/proposals/multirepo-git-toolkit-agent.proposal.md`; three design questions resolved with the author (wiki depth, instance overlap, review tool surface) |
| 0.2 | 2026-12-11 | Codex, at Jesus Lara's request | Address review findings `2c5f9160a86a`, `4e40d3ee7bf3`, `d16bb25a6494`: file-path confinement in both review adapters, instance-identity webhook claims, watched-set cache-key collision rejection; add AC27–AC29 and regression tests; mark specification approved. Implementation remains pending. |
