---
id: FC-001
query_id: Q010
type: read
intent: "Read GitToolkit construction and connection resolution: _RepoConnection, __init__, _default_token, _resolve_connection."
executed_at: 2026-12-11T19:05:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-001 — GitToolkit already holds a multi-repository connection registry

## Summary

`GitToolkit.__init__` accepts `repositories: Dict[alias, RepositoryCredential|dict]` beside the legacy
`default_repository` + global credentials, and builds `self._connections` (alias → `_RepoConnection`).
`_resolve_connection(repository)` maps `None` → the `"default"` entry, an alias → its entry, a raw
`owner/name` slug → the registered entry with that slug, and an **unknown slug → an ad-hoc connection
built from the global/default credentials and cached**. Each registry entry carries its own auth
(`pat` or `github_app` with its own app/installation/key) and its own `default_branch`. Credentials are
explicit-config only (no `GITHUB_*` env fallback for auth); only the default repository/branch read env.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 987-999
  symbol: `GitToolkit.__init__`
  excerpt: |
    def __init__(
        self,
        default_repository: Optional[str] = None,
        default_branch: str = "main",
        github_token: Optional[str] = None,
        auth_type: Literal["pat", "github_app"] = "pat",
        ...
        repositories: Optional[Dict[str, Union[RepositoryCredential, dict]]] = None,
        **kwargs: Any,
    ) -> None:

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1033-1035
  symbol: `GitToolkit.__init__`
  excerpt: |
    self.default_repository = (
        default_repository or os.getenv("GIT_DEFAULT_REPOSITORY") or os.getenv("GITHUB_REPOSITORY")
    )

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1072-1104
  symbol: `GitToolkit.__init__`
  excerpt: |
    self._connections: Dict[str, _RepoConnection] = {}
    self._connections_lock = threading.Lock()
    if self.default_repository:
        self._connections["default"] = _RepoConnection(...)
    if repositories:
        if "default" in repositories and self.default_repository:
            raise GitToolkitError("A 'default' alias in repositories collides with the legacy ...")
        for alias, value in repositories.items():
            cred = value if isinstance(value, RepositoryCredential) else RepositoryCredential.model_validate(value)
            self._connections[alias] = _RepoConnection(...)

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1125-1168
  symbol: `GitToolkit._resolve_connection`
  excerpt: |
    def _resolve_connection(self, repository: Optional[str]) -> _RepoConnection:
        """Map None / alias / ``owner/name`` slug to a ``_RepoConnection``."""
        if repository is None:
            conn = self._connections.get("default")
        ...
            # Unknown slug -> ad-hoc connection from global/default creds.
            conn = _RepoConnection(repository=repository, default_branch=self.default_branch, ...)
            self._connections[repository] = conn
            return conn

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 162-208
  symbol: `GitToolkitInput`
  excerpt: |
    repositories: Optional[Dict[str, RepositoryCredential]] = Field(
        default=None,
        description=(
            "Named registry mapping an alias to that repository's credentials "
            "and defaults. All credentials are explicit-config only: ..."

## Notes

- Ad-hoc fallback means a single-default toolkit already reaches ANY repository its global token /
  App installation can access — no registry entry needed. A GitHub App installation token is scoped to
  one installation (org/account), so repos in another org need their own registry entry.
- `_blob_cache` is a class-level shared cache keyed by `(repository, sha)` (lines 923, 955, 985) — safe
  across repositories.
- [cross-lane: type=git_log, intent=which feature introduced `repositories` / `_RepoConnection` and when]
