# FilterBar source-resolution parity (FEAT-967 Q2 / FEAT-1078 M6 / FEAT-035 D4) — 4 Dec 2026

Decided by the maintainers, 4 Dec 2026 (operator session). Renderer reference: navigator-svelte `feat-FEAT-1078-a2ui-filterbar-completeness`
@ `0504256b6`, `src/lib/components/agents/canvas/a2ui/parrot/filter-sources.ts` (+ `filter-sources.test.ts`,
`filter-contracts.ts` `modelRowsFor` / `dataMetaFor`).

## Finding (blocking parity)
- FEAT-1078 §2 and FEAT-967 §2 say `optionsFrom.source` / `boundsFrom.source` "is a data-model key (a baked `/data/<id>` path or a lane key)".
- report-builder FEAT-035 lowers an inline source to the literal string `"/data/<id>"` (`reportbuilder/a2ui.py` `_lower_filter_sources`).
- The svelte resolver only accepts a **bare key**: `classify(key)` reads `dataModel.data[key]`, `dataModel[key].rows`, `dataSources[key]`, `dataMeta[key]`. `"/data/tbl"` resolves to nothing → `FILTER_COLUMN_ABSENT` on every published report.

## Decision
The canonical **written** forms are the ones the specs name; resolvers normalise them to the bare key first:

| Written `source` | Normalised key | Meaning |
|---|---|---|
| `/data/<id>` | `<id>` | baked / inline row set at `dataModel.data.<id>` |
| `/<key>/rows` | `<key>` | draft-preview / inline rows at `dataModel.<key>.rows` |
| `<key>` (no leading `/`) | `<key>` | bare key: data-model key or declared lane key (`parrot_data_sources`) |
| anything else starting with `/` | — | unresolvable → `FILTER_COLUMN_ABSENT` (svelte) / soft finding (parrot) |

`dataMeta` is always keyed by the **normalised** key (`/dataMeta/<id>`). Inference stores the bare table id (report-builder E5), which lowering then writes as `/data/<id>` (inline) or the linked key.

## Executable parity cases (both resolvers must agree)
Fixture: `dataModel = {data: {visits: ROWS}}` with `ROWS` rows carrying `region` (`filterbar-derived.json`), empty aggregate / widget-owned sets, unless stated.

| # | Input | Expected |
|---|---|---|
| P1 | `source: "/data/visits"`, column `region` | resolves key `visits`, kind `baked`, `complete: false`, named |
| P2 | P1 + `dataMeta: {visits: {complete: true}}` | `baked`, `complete: true` |
| P3 | `source: "visits"` (bare) | identical to P1 |
| P4 | `dataModel = {k: {rows: ROWS}}`, `source: "/k/rows"` | key `k`, kind `inline`, `complete: true` |
| P5 | P4 with `source: "k"` | identical to P4 |
| P6 | P4 + `dataSources: {k: <slug, snapshot_truncated: false>}` + `dataMeta: {k: {complete: true}}`, no lane | `lane-no-lane`, `complete: true`; without the marker or with `snapshot_truncated` ≠ false → `complete: false` |
| P7 | no `source` (inference), one set carries `region` | key `visits`, not named |
| P8 | inference, `data: {a: ROWS, b: ROWS}` | `FILTER_SOURCE_AMBIGUOUS` |
| P9 | inference, `data: {a: ROWS, chart: ROWS}`, `chart` is an aggregate key | key `a` |
| P10 | `source: "/data/visits"`, column `ghost` | `FILTER_COLUMN_ABSENT` |
| P11 | `source: "/data/nope"` and `source: "/nope/x"` | `FILTER_COLUMN_ABSENT` |
| P12 | `source: "w"`, `w` widget-owned | kind `widget-owned`, options not offered; date range → `FILTER_DATE_RANGE_SOURCE` |

## Who changes what
- **navigator-svelte FEAT-1078**: normalise in `resolveSource` before `classify` (one helper next to `modelRowsFor`), add P1–P5, P10, P11 to `filter-sources.test.ts`. Bare keys keep working.
- **ai-parrot FEAT-967**: M4's resolver normalises the same three forms; its tests carry P1–P12 by name; Q2 is resolved with this file and the svelte SHA that lands the normalisation.
- **report-builder FEAT-035**: no change (already emits `/data/<id>` or the linked key, and keys `dataMeta` by id).
