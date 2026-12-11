---
id: FC-005
query_id: Q013
type: read
intent: "Read how GitHubReviewer builds and adopts its GitToolkit (post_configure, _build_git_toolkit)."
executed_at: 2026-12-11T19:05:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-005 — The reviewer builds ONE GitToolkit with only a default repository, never `repositories=`

## Summary

`_build_git_toolkit` constructs `GitToolkit(default_repository=self.repository, ...)` in both PAT and
GitHub App modes, reading single global credentials (`GITHUB_TOKEN`, or `GITHUB_APP_ID` /
`GITHUB_APP_INSTALLATION_ID` / key). It never passes the `repositories` registry. `post_configure`
first adopts any `GitToolkit` already registered in the agent's `ToolManager`
(`find_registered_toolkit(GitToolkit)`), so a deployment CAN inject a pre-built multi-repo toolkit
without code changes; `self.git_toolkit` is a single attribute.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1579-1594
  symbol: `GitHubReviewer._build_git_toolkit`
  excerpt: |
    auth_type = (config.get("GITHUB_AUTH_TYPE") or "pat").lower()
    default_branch = config.get("GIT_DEFAULT_BRANCH", fallback="main")
    if auth_type == "pat":
        token = config.get("GITHUB_TOKEN")
        ...
        return GitToolkit(
            default_repository=self.repository,
            default_branch=default_branch,
            github_token=token,
        )

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1618-1626
  symbol: `GitHubReviewer._build_git_toolkit`
  excerpt: |
    return GitToolkit(
        default_repository=self.repository,
        default_branch=default_branch,
        auth_type="github_app",
        app_id=int(app_id_raw),
        installation_id=int(installation_id_raw),
        private_key=private_key,
        private_key_path=private_key_path,
    )

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1267-1280
  symbol: `GitHubReviewer.post_configure`
  excerpt: |
    git_toolkit = self.tool_manager.find_registered_toolkit(GitToolkit)
    if git_toolkit is None:
        git_toolkit = self._build_git_toolkit()
    self.git_toolkit = git_toolkit
    if self._wiki_cache is None:
        self._wiki_cache = self._build_wiki_cache()
    ...
    self._attach_toolkit(self.git_toolkit, "Git")
    self._attach_toolkit(self.jira_toolkit, "Jira")

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1546-1551
  symbol: `GitHubReviewer._attach_toolkit`
  excerpt: |
    def _attach_toolkit(self, toolkit: Any, name: str) -> None:
        """Register ``toolkit`` and extend ``self.tools`` with exports not already present."""
        if toolkit is None:
            return
        try:
            tools = self.tool_manager.register_toolkit(toolkit)

## Notes

- With one global token/installation, the toolkit's ad-hoc fallback (FC-001) already lets this single
  toolkit call any repo the credential reaches; the reviewer passes `repository=repo` explicitly on
  most calls (FC-006). The missing piece on the credentials side is only repos needing DIFFERENT
  credentials (another org's App installation, a different PAT).
- Other `GitToolkit(` construction sites: `packages/ai-parrot/src/parrot/cli/devloop/bootstrap.py:506`,
  `examples/dev_loop/server.py:655`, `examples/tool/github.py:22` — none relevant to the reviewer.
