---
id: F014
query_id: Q044
type: git_log
intent: "Recent activity on metrics / catalog / semantic layer + unmerged remote branches or open PRs touching analyst, viz, chart, catalog, semantic."
executed_at: 2026-12-12T01:13:00Z
duration_ms: 2500
parent_id: null
depth: 0
merged_from: [FG-004]
---

# F014 — Metrics / catalog / semantic history and in-flight work

## Summary

`parrot/metrics` + `parrot_tools/metrics` saw 5 commits in 45 days: four closing FEAT-756 on 2026-10-28 and one FEAT-988
data-catalog task on 2026-12-08 (TASK-6233). Every remote branch whose name matches analyst|viz|chart|catalog|semantic|metric|dataset|pandas|forecast
(40 listed, from locally cached refs — no fetch run in this lane; the parent fetched `origin/dev` at session start) is **already merged**
into `origin/dev`. The 9 open PRs are 8 dependabot bumps plus #1288 (fireflies wiki agent) — none overlaps. No in-flight work collides.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/metrics`
  commit: `8ddda27f22` 2026-12-08 — feat(data-catalog): TASK-6233 — engine-committed coder deliverable

- path: `packages/ai-parrot/src/parrot/metrics`
  commits: `e48c89feab` (TASK-4854 MetricSuggestionProvider), `4b6e0c9125`, `cf6a9caa2f`, `1d77cae8d0` 2026-10-28 — FEAT-756 metric-definition-registry

- merged branches (tip, date):
  `origin/feat-FEAT-756-metric-definition-registry` 1d77cae8d0 2026-10-28 ·
  `origin/feat-FEAT-704-semantic-layer` 93e84914db 2026-10-27 · `origin/ci/release-semantic` 27c86d1f53 2026-10-29 (build and publish `ai-parrot-semantic`) ·
  `origin/feat-FEAT-769-semantic-layer-example` 8383b43dc9 2026-10-30 ·
  `origin/feat-FEAT-713-accounting-metrics-layer` b96a6167a2 2026-11-12 ·
  `origin/feat-FEAT-880-datasetmanager-semantic-source` 3260e17911 2026-11-12 ·
  `origin/feat-FEAT-931-pandas-agent-latency-and-dataset-router` cb84c12243 2026-12-02 ·
  `origin/feat-FEAT-949-agenttalk-dataset-context-profiles` 00c52f40dd 2026-12-04 ·
  `origin/feat-FEAT-972-a2ui-linked-host-source` e18572de35 2026-12-05 ·
  `origin/feat-FEAT-985-a2ui-coverage-parity-catalog` 439e132869 2026-12-07 · `origin/feat-a2ui-catalog-1-8-0` 5df151f436 2026-12-06 ·
  `origin/feat-326-dataagent-infographic` 361d56e7cb 2026-07-24

- open PRs: #2226, #2225, #2197, #2196, #2193, #1983, #1926, #1923 (dependabot → dev); #1288 `feat-481-fireflies-wiki-knowledgebase-agent` → dev (2026-09-18)

## Notes

<!-- from FG-004 -->
- **Already merged and unknown to / under-used by the reference report**: FEAT-704 semantic layer (a published `ai-parrot-semantic`
  distribution exists), FEAT-769 semantic-layer example, FEAT-713 accounting metrics layer, FEAT-880 DatasetManager semantic source,
  FEAT-988 data-catalog (which also touched `parrot_tools/metrics`), FEAT-972 linked host source. The report only knows FEAT-756.
  "Capa semántica" and "data-catalog" in the request are therefore integration work over shipped code.
- A "DataAgent" lineage exists (`feat-326-dataagent-infographic`, FEAT-983 "DataAgent's chart schema") — confirm whether DataAgent
  is PandasAgent or a separate class before naming a new `DataAnalystAgent`.
- No feature branch or PR exists for analyst / viz-toolkit / forecast: the FEAT for this proposal starts clean. No spec named
  `*viz*` or `*analyst*` beyond the artifacts drafts (per the parent's listing of sdd/specs and sdd/proposals).
- Metrics core is quiet since 2026-10-28, so VizToolkit's `MetricDefinition.unit` anchor (`metrics/models.py:179/:190`) is likely still exact.
- Caveat: branch list comes from cached remote-tracking refs; a branch pushed after the last full fetch would not appear.
- [cross-lane: type=wiki_query, intent=ai-parrot-semantic distribution (FEAT-704) and FEAT-713 accounting metrics layer — public surface an analyst agent can call]
- [cross-lane: type=grep, intent="class DataAgent" vs "class PandasAgent" — one class or two]
