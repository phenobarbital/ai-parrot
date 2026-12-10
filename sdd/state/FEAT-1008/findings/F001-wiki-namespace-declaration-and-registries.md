---
id: F001
query_id: Q002
type: read
intent: "Namespace declaration and registries: WikiNamespaceConfig, merge_namespaces, global registry, resolve_entry_base — a reusable plane declaration?"
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F001 — WikiNamespaceConfig already is the declaration of a wiki plane

## Summary

`WikiNamespaceConfig` (extra="forbid") is a complete, validated declaration of one read-only plane:
exactly one of `path` / `store` / `database` / `vault`, a `backend` validated against the wiki backend
registry, `credentials_env` (env-var *prefix*, not a secret), `description`, `weight` and
`overlay_prefixes`. A name-keyed "more specific wins" merge already exists (`merge_namespaces`), as does
the rule for resolving relative paths (`resolve_entry_base`). For `kind: wiki` planes the spec's
`PlaneDef.wiki` mapping reuses this model as is. For `kind: graph` planes nothing equivalent exists.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/project.py`
  lines: 188-284
  symbol: `WikiNamespaceConfig`
  excerpt: |
    class WikiNamespaceConfig(BaseModel):
        model_config = ConfigDict(extra="forbid")
        path: str | None
        store: str | None
        backend: str = "sqlite"        # validated against the wiki backend registry on load
        database: str | None
        credentials_env: str = "ARANGODB"   # Env var prefix for ArangoDB credentials
        vault: str | None
        description: str = ""
        weight: float = 1.0
        overlay_prefixes: list[str] = []

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/project.py`
  lines: 1484-1503
  symbol: `merge_namespaces`
  excerpt: |
    merged = {name: (cfg, "global") for name, cfg in global_.items()}
    merged.update({name: (cfg, "repo") for name, cfg in repo.items()})

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/project.py`
  lines: 1506-1512
  symbol: `resolve_entry_base`
  excerpt: |
    def resolve_entry_base(origin: str, root: Path, target: str | None = None) -> Path:
        """Directory a namespace entry's relative paths resolve against.

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/project.py`
  lines: 883-883
  symbol: `resolve_setting`
  excerpt: |
    def resolve_setting(

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/project.py`
  lines: 937-960
  symbol: `resolve_arango_params`
  excerpt: |
    prefix = config.arango_credentials_env

## Notes

- Merged from lanes: FC-002.
- Reuse verdict, M1/M4: `PlaneDef.wiki` = `WikiNamespaceConfig` as is. The spec already says so; the
  finding confirms the model forbids extra keys, so an ontology YAML cannot smuggle options into it.
- `WikiNamespaceConfig.description` and `weight` overlap with what the spec puts on `PlaneDef`
  (`owner`). `owner` has no wiki counterpart — genuinely new field.
- Spec Q2 (connection per environment): the wiki side already answers it for wiki planes —
  `credentials_env` names an env-var prefix and `resolve_arango_params` / `resolve_setting` read it.
  The open part of Q2 is only the `kind: graph` planes (`PlaneDef.options`, `database`).
- `resolve_entry_base(origin, root, target)` is repo/worktree-aware (it falls back to the primary
  checkout). `PlanePageResolver(base_dir=...)` in the spec passes a plain directory to
  `open_namespace_store(base_dir=...)`, which is enough; `resolve_entry_base` is not needed for an
  agent without a repository.
- A wiki also has a per-environment overlay (`WikiEnvOverlay`, `load_effective_config`,
  project.py:1144, :1294) — not read in this lane.
  [cross-lane: type=wiki_query, intent=does WikiEnvOverlay cover per-environment plane locations, as a model for spec Q2]
