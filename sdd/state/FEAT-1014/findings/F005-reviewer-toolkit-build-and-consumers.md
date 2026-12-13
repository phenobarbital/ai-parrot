---
id: F005
query_id: Q013
type: read
intent: "Read how GitHubReviewer builds and adopts its GitToolkit (post_configure, _build_git_toolkit)."
executed_at: 2026-12-11T19:05:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-005, FW-006]
---

# F005 — The reviewer builds ONE GitToolkit with only a default repository, never `repositories=`

## Summary

[FC-005] `_build_git_toolkit` constructs `GitToolkit(default_repository=self.repository, ...)` in both PAT and
GitHub App modes, reading single global credentials (`GITHUB_TOKEN`, or `GITHUB_APP_ID` /
`GITHUB_APP_INSTALLATION_ID` / key). It never passes the `repositories` registry. `post_configure`
first adopts any `GitToolkit` already registered in the agent's `ToolManager`
(`find_registered_toolkit(GitToolkit)`), so a deployment CAN inject a pre-built multi-repo toolkit
without code changes; `self.git_toolkit` is a single attribute.

[FW-006] `wikitoolkit related file:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py` returned only outgoing
`defines` edges (the first 50 rows are input models and `GitToolkit` methods); no inbound `references`
edges were shown, so the wiki does not answer "who uses GitToolkit" through this query. The symbol index
does name the builders: `GitHubReviewer._build_git_toolkit`, the dev-loop bootstrap `_build_git_toolkit`,
the dev-loop example server, and a `FakeGit` double in the repo wiki-cache tests. The same edge list shows
the toolkit's surface includes `_ensure_webhook_sync`, `_clone_slug`/`_clone_url`, PR read/write and
repository statistics methods, each a candidate for per-call `repository` routing.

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

- path: `packages/ai-parrot/src/parrot/cli/devloop/bootstrap.py`
  lines: 491-512
  symbol: `_build_git_toolkit`
  wiki: `sym:packages/ai-parrot/src/parrot/cli/devloop/bootstrap.py#_build_git_toolkit` (symbol lookup; lines from the index, not read)
  excerpt: |
    "Build the ``GitToolkit`` for repo clone/pull operations."

- path: `examples/dev_loop/server.py`
  lines: 642-658
  symbol: `_build_git_toolkit`
  wiki: `sym:examples/dev_loop/server.py#_build_git_toolkit` (symbol lookup; lines from the index, not read)
  excerpt: |
    () -> GitToolkit — "Build a GitToolkit for repo clone/pull operations (FEAT-253)."

- path: `packages/ai-parrot/tests/knowledge/wiki/test_repo_cache.py`
  lines: 17-54
  symbol: `FakeGit`
  wiki: `sym:packages/ai-parrot/tests/knowledge/wiki/test_repo_cache.py#FakeGit` (symbol lookup; lines from the index, not read)
  excerpt: |
    "Hermetic GitToolkit double for repository cache lifecycle tests."

## Notes

[FC-005]
- With one global token/installation, the toolkit's ad-hoc fallback (FC-001) already lets this single
  toolkit call any repo the credential reaches; the reviewer passes `repository=repo` explicitly on
  most calls (FC-006). The missing piece on the credentials side is only repos needing DIFFERENT
  credentials (another org's App installation, a different PAT).
- Other `GitToolkit(` construction sites: `packages/ai-parrot/src/parrot/cli/devloop/bootstrap.py:506`,
  `examples/dev_loop/server.py:655`, `examples/tool/github.py:22` — none relevant to the reviewer.

[FW-006]
- Line ranges in this finding come from the symbol index only; none was confirmed by a ranged read
  (lane read budget spent on FW-001..FW-005).
- [cross-lane: type=grep, intent=grep `GitToolkit\(` across packages/ to list every instantiation and whether any passes `repositories=`]
