---
id: F019
query_id: Q043
type: git_log
intent: "Diff of the REPL surface between tag 3.0.2 (08cf528d9d) and origin/dev."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FG-004]
parent_id: null
depth: 0
---

# F019 — parrot/tools between 3.0.2 and origin/dev: only pool.py and pythonrepl.py differ on the REPL side

## Summary

`git diff --stat 08cf528d9d..origin/dev -- packages/ai-parrot/src/parrot/tools/` shows 4 files, +75/-9. REPL-related: `pythonrepl.py` (42 lines, from `0df3794ff5`) and `repl_worker/pool.py` (26 lines, from `ccbd738fda`). `pythonpandas.py`, `repl_worker/handle.py`, `repl_worker/transport.py`, `repl_worker/protocol.py` and `manager.py` are identical in 3.0.2 and origin/dev. So the per-request clone path (`create_session_clone`) and the handle/transport cleanup behave the same in the deployed 3.0.2 image and in dev; only the spare eviction and the env-driven defaults differ.

## Citations

- range: `08cf528d9d..origin/dev`, path `packages/ai-parrot/src/parrot/tools/`
  stat: |
    .../src/parrot/tools/databasequery/toolkit.py      |  7 ++++
    .../src/parrot/tools/dataset_manager/tool.py       |  9 +++++
    packages/ai-parrot/src/parrot/tools/pythonrepl.py  | 42 ++++++++++++++++++----
    .../ai-parrot/src/parrot/tools/repl_worker/pool.py | 26 ++++++++++++--
    4 files changed, 75 insertions(+), 9 deletions(-)

- sha: `2c1952e74e` | 2026-12-17 | phenobarbital | Merge pull request #2377 from phenobarbital/fix/packaging-3-0-0-consumers

- sha: `0df3794ff5` | 2026-12-17 | Jesus Lara | feat(conf): settings to cut the startup memory of an agent server
  files: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`

- sha: `ccbd738fda` | 2026-12-17 | Jesus Lara | fix(repl-worker): evict the prewarmed spares of an idle pool
  files: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`

- sha: `0c5a01e178` | 2026-12-17 | Jesus Lara | feat(datacatalog-shared-store): HOTFIX-datacatalog-shared-store-2 — pool catalog connections on shared stores and verify adoption rows in one query

- sha: `abbfff6f7e` | 2026-12-13 | Juan2coder | fix(packaging): make 3.0.0 extras resolvable for consumers; warn when no data_catalog

## Notes

- Per-file attribution of `databasequery/toolkit.py` and `dataset_manager/tool.py` to `0c5a01e178` / `abbfff6f7e` is inferred from the subjects, not checked.
- The range was limited to `parrot/tools/`; `conf.py`, `bots/data.py` and `ai-parrot-server/.../handlers/agent.py` were not diffed against 3.0.2.
- [cross-lane: type=git_log, intent=diff 08cf528d9d..origin/dev for packages/ai-parrot/src/parrot/bots/data.py and packages/ai-parrot-server/src/parrot/handlers/agent.py]
