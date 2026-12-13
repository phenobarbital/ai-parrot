---
id: F003
query_id: Q012
type: read
intent: "Read the multi-repo test suite to learn the supported contract (aliases, slugs, per-repo credentials)."
executed_at: 2026-12-11T19:05:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-003]
---

# F003 — test_gittoolkit_multirepo.py pins the multi-repo contract

## Summary

The 308-line suite proves: registry built from dicts or `RepositoryCredential`; alias and raw slug
resolve to the same connection; `None` resolves `"default"` (legacy arg or a `"default"` alias) and
raises without one; per-alias `Authorization` header and URL at request time; App-mode token providers
isolated per entry; per-repo `default_branch`; unknown slug falls back to global creds and is cached
(reusing the global App provider); thread-safe ad-hoc resolution.

## Citations

- path: `packages/ai-parrot-tools/tests/test_gittoolkit_multirepo.py`
  lines: 102-119
  symbol: `TestPerRepoTokenSelection.test_authorization_header_per_alias`
  excerpt: |
    tk = GitToolkit(
        repositories={
            "a": {"repository": "org/a", "github_token": "ta"},
            "b": {"repository": "org/b", "github_token": "tb"},
        }
    )
    ...
    await tk.get_pull_request(pr_number=1, repository="a")
    assert "/repos/org/a/pulls/1" in mocked.call_args.args[1]
    assert mocked.call_args.kwargs["headers"]["Authorization"] == "Bearer ta"

- path: `packages/ai-parrot-tools/tests/test_gittoolkit_multirepo.py`
  lines: 191-203
  symbol: `TestAdHocFallback.test_unknown_slug_uses_global_token_and_caches`
  excerpt: |
    tk = GitToolkit(default_repository="org/d", github_token="g")
    ...
        await tk.get_pull_request(pr_number=1, repository="x/y")
    assert "/repos/x/y/pulls/1" in mocked.call_args.args[1]
    assert mocked.call_args.kwargs["headers"]["Authorization"] == "Bearer g"
    assert "x/y" in tk._connections

- path: `packages/ai-parrot-tools/tests/test_gittoolkit_multirepo.py`
  lines: 121-148
  symbol: `TestPerRepoTokenSelection.test_app_mode_providers_are_isolated`
  excerpt: |
    prov_a = tk._connections["a"]._token_provider
    prov_b = tk._connections["b"]._token_provider
    assert prov_a is not None and prov_b is not None
    assert prov_a is not prov_b

- path: `packages/ai-parrot-tools/tests/test_gittoolkit_multirepo.py`
  lines: 76-81
  symbol: `TestRegistryResolution.test_none_without_default_raises`
  excerpt: |
    tk = GitToolkit(
        repositories={"a": {"repository": "org/a", "github_token": "ta"}}
    )
    with pytest.raises(GitToolkitError):
        tk._resolve_connection(None)

## Notes

The suite patches `parrot_tools.gittoolkit.requests.request` (line 110) — GitToolkit's HTTP layer is
the sync `requests` library, which the codebase conventions ban for new code. Not in scope here, but a
spec touching this file should know.
