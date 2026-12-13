---
id: FC-001
query_id: Q001
type: read
intent: "Wiki federation helpers: are fan-out, merge, skip and stale-plane handling reusable outside FederatedWikiStore?"
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-001 — Wiki federation: what is importable and what is bound to FederatedWikiStore

## Summary

`open_namespace_store` is a public module-level coroutine that opens ONE plane read-only from a
`WikiNamespaceConfig` and already runs the stale-schema probe; it needs no repository and no local
writable plane. M4 (`PlanePageResolver`) can reuse it as is. `NamespaceSkip` is a public Pydantic model
with almost the shape the spec gives `PlaneSkip`. The fan-out, merge and routing logic are *methods* of
`FederatedWikiStore` operating on wiki page rows and a module ContextVar; they are a pattern for M2,
not importable helpers. Skip classification (`_skip_for`) and the stale probe (`_assert_plane_readable`)
are private.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 81-95
  symbol: `NamespaceSkip`
  excerpt: |
    class NamespaceSkip(BaseModel):
        name: str
        reason: Literal["unbuilt", "unreachable", "invalid"]
        detail: str = ""
        hint: str = ""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 139-147
  symbol: `StalePlaneError`
  excerpt: |
    class StalePlaneError(RuntimeError):
        """A foreign plane predates the current schema and needs a rebuild.

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 149-190
  symbol: `_assert_plane_readable`
  excerpt: |
    async def _assert_plane_readable(store: BaseWikiStore) -> None:
        if not isinstance(store, SQLiteWikiStore) or not store.read_only:
            return

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 368-447
  symbol: `open_namespace_store`
  excerpt: |
    async def open_namespace_store(
        name: str, cfg: WikiNamespaceConfig, *, base_dir: Path,
        read_only: bool = True, arango_timeout: float = DEFAULT_ARANGO_TIMEOUT,
    ) -> tuple[BaseWikiStore, Path | None]:
        ...
        if kind == "store":
            ...
            store = _open_local_plane(storage_dir, wiki_name=name, backend=cfg.backend, read_only=read_only)
            await _assert_plane_readable(store)
            return store, storage_dir
    # Raises FileNotFoundError (plane missing), TimeoutError (ArangoDB), StalePlaneError, ValueError

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 449-468
  symbol: `_skip_for`
  excerpt: |
    def _skip_for(name: str, cfg: WikiNamespaceConfig, exc: BaseException) -> NamespaceSkip:
        if isinstance(exc, FileNotFoundError): ... reason="unbuilt", hint="wikitoolkit build --store ..."
        if isinstance(exc, (StalePlaneError, ValueError, TypeError)): ... reason="invalid"
        return NamespaceSkip(name=name, reason="unreachable", detail=str(exc))

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 785-835
  symbol: `FederatedWikiStore._fan_out`
  excerpt: |
    async def _fan_out(self, call: str, *args, **kwargs) -> list[tuple[str | None, float, list[dict[str, Any]]]]:
        skips: list[NamespaceSkip] = []
        _CALL_SKIPS.set(skips)
        tasks = [getattr(self._local, call)(*args, **kwargs)]
        tasks += [getattr(handle.store, call)(*args, **kwargs) for handle in handles]
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 895-925
  symbol: `FederatedWikiStore._route`
  excerpt: |
    namespace, local_id = split_namespaced_id(page_id)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 970-984
  symbol: `FederatedWikiStore.get_page`
  excerpt: |
    try:
        row = await store.get_page(local_id, include_body=include_body)
    except Exception as exc:  # noqa: BLE001 — a broken namespace is a note
        return None

## Notes

- Reuse verdict, M4: `open_namespace_store` — reuse as is. It already distinguishes "unbuilt"
  (`FileNotFoundError`), "stale" (`StalePlaneError`) and unreachable, so `PlanePageResolver` only maps
  those exceptions to required/optional behaviour; it must not re-implement a readability probe.
- Reuse verdict, M2 `PlaneSkip`: the spec's `PlaneSkip(name, owner, detail)` duplicates `NamespaceSkip`
  minus `reason`/`hint`, plus `owner`. Either reuse `NamespaceSkip` (owner in `detail`) or keep a
  separate model deliberately because `schema.py`/`ontology` must not import `parrot.knowledge.wiki`
  (the spec's own rule, §7). That is a decision to state, not an accident to repeat.
- Reuse verdict, M2 fan-out: no counterpart to import. `_fan_out` gathers with `return_exceptions=True`
  and records skips in a ContextVar (`_CALL_SKIPS`) so `last_skipped` is per task — the exact mechanism
  the spec describes for `FederatedOntologyStore.last_skipped`. Model on it; it cannot be called.
- Behaviour difference to keep explicit: wiki `get_page` swallows every exception and returns `None`
  (a broken namespace is a note). The spec's fail-closed rule for policies is the opposite and has no
  existing implementation.
- `_skip_for` is private. If M4 wants the same build hints, FEAT-1008 either imports a private name or
  the amendment promotes it to public — say which.
