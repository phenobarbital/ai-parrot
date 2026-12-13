---
id: F006
query_id: Q015
type: grep
intent: "Find every place the reviewer pins a single repository."
executed_at: 2026-12-11T19:05:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-006, FW-002]
---

# F006 — Where GitHubReviewer pins `self.repository` (and where it already does not)

## Summary

[FC-006] ~70 references to `self.repository` cluster in six areas. **Hard single-repo**: the webhook guard
(drops any delivery whose repository differs), webhook auto-subscription (one `ensure_webhook`), the
wiki cache (refuses any repository other than its own), and the scheduled reports (`today_pr`, stale
PRs, weekly activity all call the toolkit with `repository=self.repository`). **Already
repository-parametric**: the review pipelines (`review_pull_request`, `strict_review_pull_request`,
full review) take `repo = payload.get("repository") or self.repository` and pass `repository=repo` to
the toolkit; the `/review_pr` and `/pr_review` commands parse a foreign `owner/repo#N` or URL and, by
default (`allowed_repositories = None`), accept any repository the token can reach.

[FW-002] The authored page `wiki/integrations/github-reviewer.md` documents the deployment model as "deployments
subclass it (one subclass per watched repository)": the reference subclass sets a single `repository`
kwarg from `GITHUB_REVIEW_REPOSITORY`, and every setting in the configuration table is a scalar
(one repository, one webhook URL, one webhook secret, one set of chat ids). In code,
`_ensure_webhook_subscription` subscribes exactly `self.repository`. The chat commands, however, already
accept a foreign repository: `<PR>` may be a PR URL or `owner/repo#123`, and only a bare number falls back
to "the configured repository". The webhook is routed by `target_id="github_reviewer"`, i.e. to one agent.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1766-1783
  symbol: `GitHubReviewer.handle_hook_event`
  excerpt: |
    payload = event.payload or {}
    # Multi-tenant guard. GitHub's full_name is canonical, but operator
    # config may differ in case; compare lower-cased.
    repo = payload.get("repository")
    if repo and repo.lower() != self._repository_lc:
        return None

    return await self.review_pull_request(payload)

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1716-1726
  symbol: `GitHubReviewer._ensure_webhook_subscription`
  excerpt: |
    result = await self.git_toolkit.ensure_webhook(
        webhook_url=self.webhook_public_url,
        repository=self.repository,
        secret=self.webhook_secret,
        events=["pull_request"],
    )

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1382-1387
  symbol: `GitHubReviewer._refresh_wiki_context`
  excerpt: |
    async def _refresh_wiki_context(self, repository: str) -> Optional[Path]:
        ...
        if self._wiki_cache is None or not isinstance(repository, str) or repository.lower() != self._repository_lc:
        ...
            paths = await self._wiki_cache.ensure_fresh(self.repository)

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1941-1942
  symbol: `GitHubReviewer.review_pull_request`
  excerpt: |
    repo = payload.get("repository") or self.repository
    repo_key = (repo.lower(), int(pr_number))

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 3397-3397
  symbol: `GitHubReviewer.strict_review_pull_request`
  excerpt: |
    repo = payload.get("repository") or self.repository

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 3665-3676
  symbol: `GitHubReviewer.review_pr`
  excerpt: |
    repo, pr_number, error = self._parse_pr_target(target)
    ...
    repo = repo or self.repository
    if self.git_toolkit is None:
        return "⚠️ GitHub is not configured on this agent, so no PR can be reviewed."

    payload = await self._fetch_pr_payload(repo, pr_number)

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 2859-2882
  symbol: `GitHubReviewer._parse_pr_target`
  excerpt: |
    """Resolve a user-typed PR reference to ``(repository, number, error)``.

    Accepts a full PR URL, ``owner/repo#123``, ``owner/repo/pull/123`` or a
    bare number (which uses the configured repository). ...
    match = cls._PR_URL_RE.match(token)
    if match:
        return (match.group("repo"), int(match.group("number")), None)

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 3695-3706
  symbol: `GitHubReviewer.allowed_repositories`
  excerpt: |
    #: Optional allowlist of ``owner/name`` slugs the queued PR commands may target.
    #: ``None`` keeps the historical behaviour (any repository the token can reach);
    #: subclasses can narrow it, e.g. ``allowed_repositories = ("org/repo",)``.
    allowed_repositories: Optional[Sequence[str]] = None
    ...
    repo = repo or self.repository
    _ensure_repository_allowed(repo, self.repository, getattr(self, "allowed_repositories", None))

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 561-566
  symbol: `_ensure_repository_allowed`
  excerpt: |
    def _ensure_repository_allowed(repo: str, default: str, allowed: Optional[Sequence[str]]) -> None:
        """Reject a PR target outside the optional ``allowed`` slugs (the default repo is always allowed)."""
        if allowed is None:
            return
        if repo.lower() not in {str(default).lower(), *(str(item).lower() for item in allowed)}:
            raise CommandUsageError(f"Repository `{_one_line(repo, 100)}` is not enabled for this command.")

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 4678-4678
  symbol: `(stale-PR report)`
  excerpt: |
    pulls = await self.git_toolkit.list_pull_requests(repository=self.repository, state="open", per_page=100)

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 4791-4791
  symbol: `GitHubReviewer.today_pr`
  excerpt: |
    pulls = await self.git_toolkit.list_pull_requests(repository=self.repository, state="open", per_page=100)

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 6445-6446
  symbol: `GitHubReviewer.report_weekly_activity`
  excerpt: |
    self.git_toolkit.get_contributor_stats(repository=self.repository),
    self.git_toolkit.get_code_frequency(repository=self.repository),

- path: `wiki/integrations/github-reviewer.md`
  lines: 89-94
  symbol: null
  wiki: authored page `wiki/integrations/github-reviewer.md` (found by listing `wiki/integrations/`; not ranked by Q003)
  excerpt: |
    The agent is shipped as `parrot.bots.github_reviewer.GitHubReviewer`
    and follows the same pattern as `JiraSpecialist`: deployments subclass it
    (one subclass per watched repository) and register the subclass with
    `@register_agent`.

- path: `wiki/integrations/github-reviewer.md`
  lines: 38-39
  symbol: null
  excerpt: |
    `<PR>` may be a PR URL, `owner/repo#123`, or a bare number for the configured
    repository.

- path: `wiki/integrations/github-reviewer.md`
  lines: 111-127
  symbol: null
  excerpt: |
    @register_agent(name="github_reviewer", at_startup=True)
    ...
            "repository",
            GITHUB_REVIEW_REPOSITORY or "phenobarbital/ai-parrot",
    kwargs.setdefault("webhook_public_url", GITHUB_REVIEW_WEBHOOK_PUBLIC_URL)
    kwargs.setdefault("webhook_secret", GITHUB_REVIEW_WEBHOOK_SECRET)
  note: lines 111-127 come from a grep with line numbers, not a ranged read

- path: `wiki/integrations/github-reviewer.md`
  lines: 207-220
  symbol: null
  excerpt: |
    | `GITHUB_REVIEW_REPOSITORY`         | Default `owner/name` watched by the bundled subclass |
    | `GITHUB_REVIEW_WEBHOOK_PUBLIC_URL` | Public HTTPS URL of `/api/v1/hooks/github` (enables auto-subscription) |
    | `GITHUB_REVIEW_WEBHOOK_SECRET`     | Shared secret used to sign and verify webhook deliveries |
  note: from a grep with line numbers, not a ranged read

## Notes

[FC-006]
- So on-demand command reviews of a foreign repository already work today with one toolkit (subject
  to the token's reach) but run WITHOUT wiki enrichment (the cache refuses foreign repos) and with the
  instance's single `jira_project`. Webhook-driven reviews and all scheduled reports are single-repo.
- Report formatters embed the single repository in headers (lines 4624, 6510) and result dicts
  (4737, 4827, 6365, 6585); retry task names are keyed on `_repository_lc` (6402).
- The dedup map `_reviewed_shas` is already keyed by `(repo.lower(), pr_number)` (line 1942).
- Tests assert the foreign-repo refusals: `packages/ai-parrot/tests/bots/test_github_reviewer.py:331`
  (`test_enrichment_ignores_foreign_payload_repository`), `:632`.
- The pipelines were sampled at their `repo = ...` lines; not every downstream toolkit call inside the
  review bodies was read to confirm it passes `repository=repo` (lines 1901, 2331, 2436, 2902, 3482,
  3873 do).

[FW-002]
- The webhook receiver config lives in another repo: `GitHubWebhookConfig` is
  `eventbus::sym:src/navigator_eventbus/hooks/models.py#GitHubWebhookConfig` (score=0.94). Whether one
  receiver endpoint can fan out to several agents, or carries the payload's repository, is decided there
  and in `GitHubReviewer.handle_hook_event`, not in this wiki page.
- "One subclass per watched repository" is a second, already-documented way to cover N repositories
  today: N agent subclasses, each with its own `agent_id`/registered name. The docs do not say how N
  subclasses share one webhook endpoint (`target_id` is a single agent name).
- Existing saved memory `mem-9fdba91ed676`: `GitHubWebhookHook._build_event_payload` already forwards
  `pull_request.base.ref` as `base_ref` (FEAT-759) — not about repositories, no multi-repo memory exists.
- [cross-lane: type=read, intent=read `GitHubReviewer.handle_hook_event` to see whether a delivery from a repository other than `self.repository` is rejected, ignored or reviewed]
- [cross-lane: type=grep, intent=in github_reviewer.py, check whether the scheduled reports (daily stale-PR, today_pr, weekly digest) iterate only `self.repository`]
