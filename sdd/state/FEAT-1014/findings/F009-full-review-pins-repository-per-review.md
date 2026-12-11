---
id: F009
query_id: Q021
type: grep
intent: "How the reviewer's prompts and tool binding tell the LLM which repository to use (what must change to teach multi-repo use)."
executed_at: 2026-12-11T19:20:00Z
duration_ms: 0
parent_id: FC-008  # lane id
depth: 2
merged_from: [FC-009]
---

# F009 — The full-review path already pins `repository` per review; the LLM never chooses it

## Summary

The `/pr_review` full-review path builds a fresh, sealed `_FullReviewToolManager` per review and
registers nine read-only GitToolkit tools into it with `pins={"repository": context.repository}` — the
PR's repository is fixed in the tool binding, so the model cannot address another repository and does
not need to be told which one to pass. All deterministic toolkit calls in the review pipelines pass
`repository=repo` explicitly (26 call sites). The base `AbstractToolkit.__init__` does not read a
`tool_prefix` kwarg in its visible configuration block; the prefix is a class attribute.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 146-156
  symbol: `_FULL_REVIEW_GIT_READ_TOOLS`
  excerpt: |
    _FULL_REVIEW_GIT_READ_TOOLS: tuple[str, ...] = (
        "get_pull_request",
        "get_pull_request_diff",
        "list_pull_request_files",
        ...
        "get_file_content_at_ref",
        "compare_pr_versions",
        "search_repo_code",
    )

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 160-181
  symbol: `_FullReviewToolManager`
  excerpt: |
    class _FullReviewToolManager(ToolManager):
        """Per-review dispatcher that cannot execute outside its frozen allowlist."""
        ...
        def register_toolkit(self, *args: Any, **kwargs: Any) -> List[Any]:
            """Reject whole-toolkit registration; callers must select audited callables."""
            raise PermissionError("Full reviews cannot register whole toolkits")

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 4376-4381
  symbol: `register_audited_tools`
  excerpt: |
    register_audited_tools(
        self.git_toolkit,
        _FULL_REVIEW_GIT_READ_TOOLS,
        required=True,
        pins={"repository": context.repository},
    )

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 2331-2331
  symbol: `(review pipeline toolkit calls)`
  excerpt: |
    result = await self.git_toolkit.get_file_content_at_ref(path, ref, repository=repo)

- path: `packages/ai-parrot/src/parrot/tools/toolkit.py`
  lines: 366-390
  symbol: `AbstractToolkit.__init__`
  excerpt: |
    def __init__(self, **kwargs):
        ...
        self.return_direct = kwargs.get("return_direct", self.return_direct)
        self.base_url = kwargs.get("base_url", self.base_url)
        self.credential_provider = kwargs.get("credential_provider", self.credential_provider)

## Notes

- This is the existing in-repo answer to "instruct the agent how to work with different repositories":
  bind the repository into the tool call per review instead of describing repositories in the prompt.
- Not traced: whether the older webhook-driven tool-assisted review (the `_SYSTEM_PROMPT` "Tool Use
  Guide" in F008, three tools documented without a `repository` argument) pins the repository the same
  way or relies on the toolkit default. For a webhook review today the two are equal (the guard only
  admits `self.repository`), so the gap only matters once the guard admits several repositories.
- `AbstractToolkit.__init__` was read for lines 366-390 only; a later line could still accept
  `tool_prefix`, so "class attribute only" is medium confidence.
