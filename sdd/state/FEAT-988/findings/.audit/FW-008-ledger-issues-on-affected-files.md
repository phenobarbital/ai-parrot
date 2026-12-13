---
id: FW-008
query_id: Q040
type: wiki_query
intent: "Known open issues on the affected files."
executed_at: 2026-12-08T01:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-008 — No open ledger issue asks for a data catalog; the related authorization issues are closed, several on branches recorded as not yet merged

## Summary

A ledger query on dataset manager, querysource and database toolkit authorization returned sixteen issues. The
five that concern dataset authorization or session isolation are all `status: closed`: `374a39c55bac` (dataset
REST endpoints applied no dataset PBAC), `0a382d18cf15` (composites bypassed dataset PBAC on session catalogs),
`2877b9c820a1` (dataset tools ignored the active context), `edfc35a915bf` (`attach_dm` mutated the shared agent),
and `176ec55ba7c3` (slug authorization adapter, resolved by FEAT-667). Three of them record their fix as living on
a feature branch "not merged yet" (FEAT-949, FEAT-931). The remaining hits are unrelated or adjacent.

## Citations

- wiki: `ledger::issue:176ec55ba7c3` (Q040 score=1.00), `ledger::issue:0a382d18cf15` (0.13), `ledger::issue:2877b9c820a1` (0.13), `ledger::issue:edfc35a915bf` (0.07), `ledger::issue:8dee3ae7091d` (0.21), `ledger::issue:4cecdcffd46e` (0.15), `ledger::issue:8488c3fc6cca` (0.15), `ledger::issue:0bb88dcb6f43` (0.15), `ledger::issue:8b543a041f35` (0.13)

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/composite.py`
  symbol: `CompositeDataSource`
  excerpt: |
    issue:0a382d18cf15 — closed_reason: "Fixed on the FEAT-949 branch (dce2ce32cc, 6e5ebc29a7); branch not
    merged yet"; resolved_by commit:9f9424c0a186b3824ad9e1c8edb46203e44af25a

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  symbol: `PandasAgent.session_dataset_manager_scope`
  excerpt: |
    issue:edfc35a915bf — "PandasAgent._dataset_manager is a ContextVar-backed property; AgentTalk binds the
    session DatasetManager with session_dataset_manager_scope() instead of attach_dm()"

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  symbol: `PandasAgent._get_default_tools`
  excerpt: |
    issue:2877b9c820a1 — "registers the bound methods of the agent's own DatasetManager in the persistent
    tool_manager ... Only router-enabled agents rebuild tools per request." (closed, fixed on the FEAT-949 branch)

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/dialect.py`
  symbol: `build_conditions`
  excerpt: |
    issue:8dee3ae7091d — "merges the operator-supplied forced_conditions dict LAST ... if an operator's
    forced_conditions includes 'querylimit' ..." (status not read in this lane)

## Notes

- **Meaning for the data catalog — nothing to close, three things to respect.**
  - The session catalog is now the unit of isolation: a per-request `DatasetManager` bound through a ContextVar
    (`session_dataset_manager_scope`), filtered by `filter_datasets_for_request`, with composites resolved against
    the manager serving the request. A catalog-resolved entry set must be registered into that session catalog,
    never into the agent's shared `DatasetManager` — the same class of bug as `edfc35a915bf` and `0a382d18cf15`.
  - `2877b9c820a1` shows that tools bound at agent build time do not follow a per-request catalog unless the agent
    rebuilds or redirects them. A per-request catalog view for `QuerysourceToolkit` and `DatabaseToolkit` (shared
    toolkit instances) has the same problem and needs a ContextVar or request-scoped view, not instance state.
  - `forced_conditions` is merged last in `build_conditions` (`8dee3ae7091d`): it is the existing place where a
    tenant-bound filter for a global template could be forced on a slug.
- **Timing.** The closed reasons say the FEAT-949 and FEAT-931 fixes were on unmerged branches when written
  (2026-12-01 / 2026-12-04). The parent read `handlers/dataset_policy.py` in the main checkout, so FEAT-949 has
  landed there; FEAT-931's state was not checked.
- Issues `4cecdcffd46e` / `8488c3fc6cca` (duplicates) name `producers/live.py toolkit_for()` as a constructor of
  `PostgresToolkit` / `BigQueryToolkit` — see FW-007.
- [cross-lane: type=git_log, intent=confirm FEAT-949 and FEAT-931 are merged into origin/dev, since the catalog builds on session_dataset_manager_scope and filter_datasets_for_request]
