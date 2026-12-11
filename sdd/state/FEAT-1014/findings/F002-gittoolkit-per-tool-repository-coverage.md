---
id: F002
query_id: Q011
type: grep
intent: "Measure coverage: which GitToolkit tools accept a per-call repository and route through _resolve_connection, and which still use the default only."
executed_at: 2026-12-11T19:05:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-002]
---

# F002 — Every GitHub-API tool in GitToolkit takes a per-call `repository`

## Summary

Of the 23 public `async def` tools in `GitToolkit`, 21 accept a `repository` argument (alias or
`owner/name`) and resolve it through `_resolve_connection` / `_resolve_repository`. The two that do
not are repository-agnostic by nature: `generate_git_apply_patch` (pure diff rendering) and
`pull_repo` (operates on a local clone path). `clone_repo` takes `repository` as a required argument
(alias, slug or full URL). There is no tool that is hard-wired to the default repository.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1802-1804
  symbol: `GitToolkit._resolve_repository`
  excerpt: |
    def _resolve_repository(self, repository: Optional[str]) -> str:
        ...
        return self._resolve_connection(repository).repository

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1271-1274
  symbol: `GitToolkit._prepare_github_context`
  excerpt: |
    def _prepare_github_context(self, repository: Optional[str], base_branch: Optional[str]) -> _GitHubContext:
        conn = self._resolve_connection(repository)
        branch = base_branch or conn.default_branch
        return _GitHubContext(repository=conn.repository, base_branch=branch, token=conn.token())

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1818-1833
  symbol: `GitToolkit.get_pull_request`
  excerpt: |
    async def get_pull_request(
    ...
        conn = self._resolve_connection(repository)

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1258-1266
  symbol: `GitToolkit.generate_git_apply_patch`
  excerpt: |
    async def generate_git_apply_patch(
        self,
        files: List[GitPatchFile],
        context_lines: int = 3,
        include_apply_snippet: bool = True,
    ) -> Dict[str, Any]:

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1738-1745
  symbol: `GitToolkit.pull_repo`
  excerpt: |
    async def pull_repo(
        self,
        repo_path: str,
        branch: Optional[str] = None,
        *,
        timeout: Optional[float] = None,
        private: bool = False,
    ) -> Dict[str, Any]:

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1661-1680
  symbol: `GitToolkit.clone_repo`
  excerpt: |
    async def clone_repo(
        self,
        repository: str,
        dest_dir: str,
        ...
            repository: An alias from the configured registry, an ``owner/name``
                slug, or a full clone URL.

## Notes

Tools with a `repository` parameter (start line): create_pull_request 1492, clone_repo 1661,
get_pull_request 1818, list_pull_requests 1842, get_pull_request_diff 1882, add_pr_comment 1906,
submit_pr_review 1936, list_pull_request_files 2228, list_pull_request_comments 2248,
list_pull_request_reviews 2267, list_pull_request_review_comments 2287, get_pr_checks 2310,
convert_pr_to_draft 2393, ensure_webhook 2476, get_file_content_at_ref 2662, list_repo_directory 2785,
compare_pr_versions 2830, search_repo_code 2929, get_contributor_stats 3019,
get_weekly_commit_activity 3056, get_code_frequency 3106. Coverage was measured by scanning each
signature's first lines for `repository` (awk), not by reading every body.
