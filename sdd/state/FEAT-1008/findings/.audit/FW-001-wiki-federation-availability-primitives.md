---
id: FW-001
query_id: Q023
type: wiki_query
intent: "Orient: federated stores, namespaces and overlays in the knowledge graph."
executed_at: 2026-12-10T12:49:57Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-001 — Wiki federation already owns open-read-only, fan-out, merge, skip classification and stale-plane detection

## Summary

`wiki/federation.py` holds every availability and composition primitive FEAT-1008 M3 describes for the wiki side: a typed skip record (`NamespaceSkip`, reasons `unbuilt` / `unreachable` / `invalid`), a stale-plane error raised at open time, a classifier that turns an open failure into a skip with a fix hint, a read-only-by-default opener for one namespace, a resolver for all of them, and `FederatedWikiStore` with `_fan_out` / `_merge`. Writes go only to the local plane (`_assert_local`). The helpers are module-level functions typed on `WikiNamespaceConfig` / `BaseWikiStore`, so they are reusable as is for the **wiki-kind** planes; for graph-kind planes only the *shape* (skip record, reasons) is reusable, not the code.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 81-96
  symbol: `NamespaceSkip`
  wiki_page_id: file:tests/knowledge/wiki/test_federation_overlay.py (score 1.00, query "federated store namespace overlay read-only plane")
  excerpt: |
    class NamespaceSkip(BaseModel):
        name: str
        reason: Literal["unbuilt", "unreachable", "invalid"]
        detail: str = ""
        hint: str = ""
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 139-148
  symbol: `StalePlaneError`
  excerpt: |
    class StalePlaneError(RuntimeError):
        """A foreign plane predates the current schema and needs a rebuild.
        Read-only mode deliberately never migrates a foreign plane ...
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 149-189
  symbol: `_assert_plane_readable`
  excerpt: |
    async def _assert_plane_readable(store: BaseWikiStore) -> None:
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 449-467
  symbol: `_skip_for`
  excerpt: |
    def _skip_for(name: str, cfg: WikiNamespaceConfig, exc: BaseException) -> NamespaceSkip:
        if isinstance(exc, FileNotFoundError): ... reason="unbuilt"
        if isinstance(exc, (StalePlaneError, ValueError, TypeError)): ... reason="invalid"
        return NamespaceSkip(name=name, reason="unreachable", detail=str(exc))
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 368-373
  symbol: `open_namespace_store`
  excerpt: |
    async def open_namespace_store(
        ...
        read_only: bool = True,
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 471-477
  symbol: `resolve_namespaces`
  excerpt: |
    async def resolve_namespaces(
        ...
        read_only: bool = True,
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 632-632
  symbol: `FederatedWikiStore`
  excerpt: |
    class FederatedWikiStore(BaseWikiStore):
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 785-785
  symbol: `FederatedWikiStore._fan_out`
  excerpt: |
    async def _fan_out(
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 837-837
  symbol: `FederatedWikiStore._merge`
  excerpt: |
    def _merge(
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 1393-1393
  symbol: `FederatedWikiStore._assert_local`
  excerpt: |
    def _assert_local(self, page_id: str) -> str:
- path: `sdd/state/FEAT-566/findings/F004-federation-contract.md`
  lines: -
  wiki_page_id: file:sdd/state/FEAT-566/findings/F004-federation-contract.md (score 1.00, query "cross-plane edges federation qualified id namespace")
  excerpt: |
    opens namespace stores read-only by default, fans out reads ... sends writes only to the local plane

## Notes

- The wiki rule is *skip and warn* (observed live: `namespace 'experience' skipped: unbuilt` on every query in this lane). FEAT-1008's fail-closed rule for policy reads is therefore genuinely new behaviour; only the record type and the classifier are reusable.
- Memory `mem-4ef0fa02d26e` (score in query "cross-plane edges ...") states that FederatedWikiStore rejects cross-namespace edges on write via `_assert_local()`; its page body came back empty, so only the title is evidence. A second writer `_assert_local_or_foreign_destination` exists at federation.py:1435 and was not read.
- [cross-lane: type=read, intent=read federation.py:785-945 to decide whether _fan_out/_merge can be lifted into a store-agnostic helper or are bound to BaseWikiStore row shapes (concept_id, score)]
