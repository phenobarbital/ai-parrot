---
id: FW-001
query_id: Q001
type: wiki_query
intent: "Orient: find documentation and code for GitToolkit multi-repository connections."
executed_at: 2026-12-11T18:47:00Z
duration_ms: 3000
parent_id: null
depth: 1
---

# FW-001 — GitToolkit already has a multi-repository credentials registry

## Summary

`GitToolkit` is not single-repo. One instance holds an `alias -> _RepoConnection` registry: the legacy
`default_repository` becomes the `"default"` entry, the `repositories=` constructor argument adds named
entries (each a `RepositoryCredential` with its own slug, default branch, auth type, PAT or GitHub App
`app_id`/`installation_id`/key), and `_resolve_connection(repository)` accepts `None` (default), an alias, a
registered `owner/name` slug, or an **unknown** slug — which gets an ad-hoc connection built from the
instance's global credentials and is cached. A dedicated suite
(`test_gittoolkit_multirepo.py`, "multi-repository credentials registry") covers registry resolution,
per-alias token selection, isolated App token providers, per-repo default branch, ad-hoc fallback and
thread safety.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1125-1168
  symbol: `GitToolkit._resolve_connection`
  wiki: `sym:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py#GitToolkit._resolve_connection` (score=1.00)
  excerpt: |
    def _resolve_connection(self, repository: Optional[str]) -> _RepoConnection:
        """Map None / alias / ``owner/name`` slug to a ``_RepoConnection``."""
        if repository is None:
            conn = self._connections.get("default")
        ...
            # Unknown slug -> ad-hoc connection from global/default creds.
            conn = _RepoConnection(repository=repository, default_branch=self.default_branch,
                                   auth_type=self.auth_type, github_token=self.github_token,
                                   token_provider=self._token_provider)
            self._connections[repository] = conn

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1070-1105
  symbol: `GitToolkit.__init__`
  wiki: `sym:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py#GitToolkit.__init__` (signature L987-1105)
  excerpt: |
    # Multi-repository registry (alias -> _RepoConnection)
    self._connections: Dict[str, _RepoConnection] = {}
    self._connections_lock = threading.Lock()
    if self.default_repository:
        self._connections["default"] = _RepoConnection(...)
    if repositories:
        if "default" in repositories and self.default_repository:
            raise GitToolkitError("A 'default' alias in repositories collides with the legacy "
                                  "default_repository argument; use one or the other.")
        for alias, value in repositories.items():
            cred = value if isinstance(value, RepositoryCredential) else RepositoryCredential.model_validate(value)

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 100-159
  symbol: `RepositoryCredential`
  wiki: `sym:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py#RepositoryCredential` (line range from the wiki page, not re-read)
  excerpt: |
    class RepositoryCredential(BaseModel):
        """Credentials + defaults for a single named repository in a registry."""
        repository: str            # 'owner/name'
        default_branch: str = "main"
        auth_type: Literal["pat", "github_app"] = "pat"
        github_token / app_id / installation_id / private_key / private_key_path

- path: `packages/ai-parrot-tools/tests/test_gittoolkit_multirepo.py`
  lines: null
  symbol: `TestRegistryResolution`, `TestPerRepoTokenSelection`, `TestPerRepoDefaultBranch`, `TestAdHocFallback`, `TestThreadSafety`, `TestDefaultAliasInRegistry`
  wiki: `file:packages/ai-parrot-tools/tests/test_gittoolkit_multirepo.py` (score=0.90) — class/test names from the wiki outline, lines not read
  excerpt: |
    test_raw_slug_resolves_to_registered_connection, test_none_without_default_raises,
    test_authorization_header_per_alias, test_app_mode_providers_are_isolated,
    test_unknown_slug_uses_global_token_and_caches, test_ad_hoc_reuses_global_app_provider,
    test_concurrent_ad_hoc_resolution_single_entry

## Notes

- Registry entries are explicit-config only: the `__init__` docstring says they do NOT inherit `GITHUB_*`
  env vars (wiki page of `GitToolkit.__init__`).
- Also surfaced: `GitToolkit._clone_slug` — "Resolve `repository` (alias | `owner/name` | URL) to a
  slug/URL" (wiki score 0.91), so clone/pull accept the same three forms.
- The ad-hoc fallback means a single-credential toolkit can already reach any repository its PAT / App
  installation can see; only repositories under a *different* installation or token need a registry entry.
- [cross-lane: type=grep, intent=count which public GitToolkit tools take a `repository` argument and route through `_resolve_connection`, and which still read only the default]
- [cross-lane: type=git_log, intent=find the feature/commit that introduced `_RepoConnection` and `test_gittoolkit_multirepo.py`]
