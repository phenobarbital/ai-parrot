---
id: F037
query_id: Q072
type: git_log
intent: "How FEAT-201 moved backends to ai-parrot-embeddings (commit shape of a satellite split)."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 1355
parent_id: null
depth: 0
lane_ids: [FG-003]
---

# F037 — Commit shape of the FEAT-201 ai-parrot-embeddings split

## Summary

FEAT-201 was proposed, specified, decomposed (9 tasks, TASK-1333 to TASK-1341) and implemented on a single day, 2026-05-28, by one author. The order was: scaffold the empty satellite (pyproject, README, `.gitkeep` namespace dirs, a scaffold test) -> three move commits, one per subpackage, recorded by git as renames `packages/{ai-parrot => ai-parrot-embeddings}/src/parrot/...` with zero or near-zero content change plus a "backends present" test and small edits to the core `__init__.py` files -> redistribute the host `pyproject.toml` extras (with a test) -> wheel-content test -> cross-distribution namespace-resolution tests -> regression suite -> docs/migration notes. Later messages matching the grep show the same pattern reused: `pep-420-llm-clients` (2026-09-04, three commits, one per pair/trio of client satellites), `ai-parrot-client-jev` (2026-09-18) and a move of `FlowtaskInterface` out to another package (2026-12-21).

## Citations



## Notes

- In FEAT-201 the moved modules kept their import path (`parrot.embeddings.*`, `parrot.stores.*`, `parrot.rerankers.*`): the satellite has no `__init__.py` at `src/parrot/`, and the core subpackage `__init__.py` files stayed in core and were edited in the move commits. The subpackage `parrot.embeddings` therefore stayed owned by core; only individual backend modules moved. Whether a wholly owned subpackage (as `parrot.sdd` would be) was moved the same way in another split was not checked here.
- TASK-1336 file list and the three pep-420-llm-clients file lists were not expanded (git-call budget).
- [cross-lane: type=read, intent=read packages/ai-parrot-embeddings/pyproject.toml and one ai-parrot-client-* pyproject.toml to see how a satellite declares its dependency on core and its wheel packages]
- [cross-lane: type=wiki, intent=wiki/migration/feat-201-ai-parrot-embeddings.md for the documented migration steps]
