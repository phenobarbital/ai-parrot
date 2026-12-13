---
id: FW-004
query_id: Q008
type: wiki_page
intent: "Data catalog feature: what shipped (spec data-catalog), where it lives, what it exposes to agents (Q008)."
executed_at: 2026-12-12T01:15:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-004 — FEAT-988 Data Catalog shipped four days ago (24/24): `parrot.datacatalog` is the default-deny path to curated datasets and `DatasetManager` consumes it through a declarative grant

## Summary

`sdd/tasks/index/data-catalog.json` reports FEAT-988 complete (24 tasks done, 2026-12-08). The package `packages/ai-parrot/src/parrot/datacatalog/` has eight modules: `catalog.py` (per-caller immutable views), `models.py` (`CatalogEntry`, `CatalogGrant`, `Confidentiality`, `TRUSTED_INTERNAL`), `caller.py` (`CallerScope`), `confine.py` (confines model-written requests to what an entry grants), `pg.py` / `store.py` (Postgres + in-memory stores), `refresh.py` (metadata-only refresh). Entries are organized by tenant, category, `data_type` and product, and an agent-facing `DatasetManager` is configured with a `data_catalog:` grant (categories / data_types), never credentials.

## Citations

- path: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`
  symbol: `DataCatalog`
  wiki_page_id: dir:packages/ai-parrot/src/parrot/datacatalog; file:wiki/tools/data-catalog.md
  excerpt: |
    catalog.py — Resolve catalog rows into immutable per-caller capabilities.
    DataCatalog — resolves an immutable catalog view for a caller.

- path: `packages/ai-parrot/src/parrot/datacatalog/models.py`
  symbol: `CatalogEntry`
  excerpt: |
    models.py — Catalog shapes, validation, and the code-only trusted sentinel.
    Each catalog entry has a lowercase name, optional fixed tenant, category, optional data_type and product,
    confidentiality, a typed datasource payload, and optional connection_env.

- path: `packages/ai-parrot/src/parrot/datacatalog/models.py`
  symbol: `CatalogGrant`
  excerpt: |
    CatalogGrant — agent-side category, type, product, name, and tenant filter.

- path: `packages/ai-parrot/src/parrot/datacatalog/confine.py`
  symbol: `confine` (module)
  excerpt: |
    confine.py — Confine model-written requests to what one catalog entry grants.

- path: `packages/ai-parrot/src/parrot/datacatalog/refresh.py`
  symbol: `refresh` (module)
  excerpt: |
    refresh.py — Metadata-only catalog refresh through existing datasource adapters.

- path: `wiki/tools/data-catalog.md`
  symbol: `dataset_manager.data_catalog`
  wiki_page_id: file:wiki/tools/data-catalog.md
  excerpt: |
    dataset_manager:
      data_catalog:
        categories: [finance]
        data_types: [fact]

- path: `sdd/specs/data-catalog.spec.md`
  symbol: `FEAT-988`
  wiki_page_id: file:sdd/specs/data-catalog.spec.md
  excerpt: |
    Feature Specification: Data Catalog — the only path to data for the query and database toolkits
    projects: [ai-parrot, ai-parrot-tools, ai-parrot-server, ai-parrot-semantic, docs]

- path: `sdd/tasks/index/data-catalog.json`
  symbol: `completed_at`
  excerpt: |
    {"feature_id":"FEAT-988","completed_at":"2026-12-08T05:52:02+00:00","n":24,"status":{"done":24}}

## Notes

- **Reuse (zero new code)**: "data-catalog integrated" for the analyst = configure its `DatasetManager` with a `data_catalog` grant. The report never mentions this package (it predates it); its "DatasetManager++ catalog" layer is already built.
- **Constraint**: the catalog is declared "the only path to data for the query and database toolkits". A report-style `QueryToolkit` running DuckDB SQL over arbitrary sources must not open a second path around `confine.py`; DuckDB-over-already-materialized-frames is compatible, DuckDB attaching external sources is not.
- `refresh.py` persists *metadata* per entry — a possible home for a cached DatasetCard (**extend**, to verify).
- [cross-lane: type=read, intent=what metadata `refresh.py` stores per entry (columns/types/row counts?) and whether CatalogEntry has a free metadata field usable for chart_hint/card]
