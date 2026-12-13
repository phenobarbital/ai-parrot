---
id: FW-002
query_id: Q003
type: wiki_query
intent: "Orient: how GitHubReviewer is configured with a repository and receives webhook events."
executed_at: 2026-12-11T18:47:30Z
duration_ms: 3000
parent_id: null
depth: 1
---

# FW-002 — The reviewer is documented as one repository per agent subclass

## Summary

The authored page `wiki/integrations/github-reviewer.md` documents the deployment model as "deployments
subclass it (one subclass per watched repository)": the reference subclass sets a single `repository`
kwarg from `GITHUB_REVIEW_REPOSITORY`, and every setting in the configuration table is a scalar
(one repository, one webhook URL, one webhook secret, one set of chat ids). In code,
`_ensure_webhook_subscription` subscribes exactly `self.repository`. The chat commands, however, already
accept a foreign repository: `<PR>` may be a PR URL or `owner/repo#123`, and only a bare number falls back
to "the configured repository". The webhook is routed by `target_id="github_reviewer"`, i.e. to one agent.

## Citations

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

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1716-1726
  symbol: `GitHubReviewer._ensure_webhook_subscription`
  wiki: `sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._ensure_webhook_subscription` (score=1.00; method spans L1716-1760)
  excerpt: |
    if not self.webhook_public_url or self.git_toolkit is None:
        return
    result = await self.git_toolkit.ensure_webhook(
        webhook_url=self.webhook_public_url,
        repository=self.repository,
        secret=self.webhook_secret,
        events=["pull_request"],
    )

## Notes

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
