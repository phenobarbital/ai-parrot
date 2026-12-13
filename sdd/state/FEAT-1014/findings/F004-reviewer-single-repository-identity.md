---
id: F004
query_id: Q014
type: read
intent: "Read GitHubReviewer class attributes / __init__: the repository-related settings it holds."
executed_at: 2026-12-11T19:05:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-004]
---

# F004 — GitHubReviewer is one-repository-per-instance by design

## Summary

`GitHubReviewer.__init__` takes one required positional `repository: str` and stores it as
`self.repository` / `self._repository_lc`. The module and class docstrings state the intended scaling
model: **subclass once per watched repository** and register each with `@register_agent`. The only
deployed subclass, `ParrotReviewer` (`agents/backup/git.py`), reads a single
`GITHUB_REVIEW_REPOSITORY` setting. All other `GITHUB_REVIEW_*` settings (chat ids, webhook URL/secret,
Jira project, wiki cache, clone branch) are also scalar — one value per process.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 998-1001
  symbol: `GitHubReviewer.__init__`
  excerpt: |
    def __init__(
        self,
        repository: str,
        *,

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1034-1035
  symbol: `GitHubReviewer.__init__`
  excerpt: |
    self.repository = repository
    self._repository_lc = repository.lower()

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 748-756
  symbol: `GitHubReviewer`
  excerpt: |
    class GitHubReviewer(Agent):
        """Reviews GitHub PRs against linked Jira ticket acceptance criteria.

        Like :class:`JiraSpecialist`, this class is abstract by convention:
        deployments should subclass it (one subclass per repository) and apply
        ``@register_agent`` on the subclass.

        Args:
            repository: Target GitHub repository in ``"owner/name"`` format.

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 26-29
  symbol: `(module docstring)`
  excerpt: |
    Authentication, toolkit wiring and the LLM model selection follow the same
    pattern as :class:`JiraSpecialist` so a deployment that already runs
    JiraSpecialist needs no extra plumbing beyond a new ``@register_agent``
    subclass per watched repository.

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 856-856
  symbol: `GITHUB_REVIEW_REPOSITORY`
  excerpt: |
    GITHUB_REVIEW_REPOSITORY: str | None = config.get("GITHUB_REVIEW_REPOSITORY", fallback=None)

- path: `agents/backup/git.py`
  lines: 19-52
  symbol: `ParrotReviewer`
  excerpt: |
    @register_agent(name="parrot_reviewer", at_startup=True)
    class ParrotReviewer(GitHubReviewer):
        ...
        def __init__(self, **kwargs):
            if not GITHUB_REVIEW_REPOSITORY:
                raise RuntimeError(...)
            kwargs.setdefault("repository", GITHUB_REVIEW_REPOSITORY)
            kwargs.setdefault("jira_project", GITHUB_REVIEW_JIRA_PROJECT)

## Notes

- `conf.py` lines 832-925 hold ~35 scalar `GITHUB_REVIEW_*` settings; none is a list of repositories
  or a per-repository map. `jira_project` (line 862) and `sdd_feature_prefix` (864) are per-instance,
  so two repos with different Jira projects need two instances today.
- "One subclass per repository" means N agents, N LLM clients, N Telegram wrappers (each agent is a
  separately registered bot) — the documented path is multi-instance, not multi-repo.
- `agents/backup/git.py` lives under a `backup/` directory; whether it is the live deployment
  definition was not verified.
