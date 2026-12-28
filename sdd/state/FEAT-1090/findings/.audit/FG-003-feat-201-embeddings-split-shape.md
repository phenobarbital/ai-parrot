---
id: FG-003
query_id: Q072
type: git_log
intent: "How FEAT-201 moved backends to ai-parrot-embeddings (commit shape of a satellite split)."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 1355
parent_id: null
depth: 0
---

# FG-003 — Commit shape of the FEAT-201 ai-parrot-embeddings split

## Summary

FEAT-201 was proposed, specified, decomposed (9 tasks, TASK-1333 to TASK-1341) and implemented on a single day, 2026-05-28, by one author. The order was: scaffold the empty satellite (pyproject, README, `.gitkeep` namespace dirs, a scaffold test) -> three move commits, one per subpackage, recorded by git as renames `packages/{ai-parrot => ai-parrot-embeddings}/src/parrot/...` with zero or near-zero content change plus a "backends present" test and small edits to the core `__init__.py` files -> redistribute the host `pyproject.toml` extras (with a test) -> wheel-content test -> cross-distribution namespace-resolution tests -> regression suite -> docs/migration notes. Later messages matching the grep show the same pattern reused: `pep-420-llm-clients` (2026-09-04, three commits, one per pair/trio of client satellites), `ai-parrot-client-jev` (2026-09-18) and a move of `FlowtaskInterface` out to another package (2026-12-21).

## Citations

- 22cd263cb5 | 2026-05-28 | Jesus Lara | sdd: research-grounded proposal for FEAT-201 — ai-parrot-embeddings | 19 files, +2649 (file list not collected)
- 5c42b4ea3e | 2026-05-28 | Jesus Lara | sdd: add spec for FEAT-201 — ai-parrot-embeddings | 1 file, +926
- 54ab48bd48 | 2026-05-28 | Jesus Lara | sdd: add 9 tasks for FEAT-201 — ai-parrot-embeddings | 8 files, +2550
- f82ac73c9d | 2026-05-28 | Jesus Lara | feat(ai-parrot-embeddings): TASK-1333 — Scaffold the ai-parrot-embeddings satellite package (PEP 420) | 8 files, +107: `packages/ai-parrot-embeddings/README.md`, `packages/ai-parrot-embeddings/pyproject.toml`, `packages/ai-parrot-embeddings/src/parrot/.gitkeep`, `packages/ai-parrot-embeddings/src/parrot/embeddings/.gitkeep`, `packages/ai-parrot-embeddings/src/parrot/rerankers/.gitkeep`, `packages/ai-parrot-embeddings/src/parrot/stores/.gitkeep`, `packages/ai-parrot-embeddings/tests/__init__.py`, `packages/ai-parrot-embeddings/tests/test_scaffold.py`
- 7974022177 | 2026-05-28 | Jesus Lara | feat(ai-parrot-embeddings): TASK-1334 — Move embedding backends (google/huggingface/openai) to satellite | 8 files, +60/-3: renames of `src/parrot/embeddings/google.py` (2 lines changed), `huggingface.py`, `openai.py` (0 changed) from `packages/ai-parrot` to `packages/ai-parrot-embeddings`; `packages/ai-parrot-embeddings/pyproject.toml` (+24/-2); new `packages/ai-parrot-embeddings/tests/test_embedding_backends_present.py`; `packages/ai-parrot/src/parrot/embeddings/__init__.py` (+3), `packages/ai-parrot/src/parrot/rerankers/__init__.py` (+6), `packages/ai-parrot/src/parrot/stores/__init__.py` (+3)
- cd320f0c77 | 2026-05-28 | Jesus Lara | feat(ai-parrot-embeddings): TASK-1335 — Move vector-store backends (6 files) to satellite | 8 files, +74: pure renames of `src/parrot/stores/{arango,bigquery,faiss_store,milvus,pgvector,postgres}.py`; `packages/ai-parrot-embeddings/pyproject.toml` (+19); new `packages/ai-parrot-embeddings/tests/test_store_backends_present.py`
- d0089e691c | 2026-05-28 | Jesus Lara | feat(ai-parrot-embeddings): TASK-1336 — Move reranker backends (local/llm) to satellite | 4 files, +51
- 8f9d2df808 | 2026-05-28 | Jesus Lara | feat(ai-parrot-embeddings): TASK-1337 — Redistribute host pyproject extras after the move | `packages/ai-parrot/pyproject.toml` (+15/-38), new `packages/ai-parrot/tests/unit/test_host_pyproject_after_feat201.py` (+60)
- d99c4e7b81 | 2026-05-28 | Jesus Lara | feat(ai-parrot-embeddings): TASK-1338 — Add wheel-content verification test (lock pure PEP 420 into CI) | 2 files, +116
- 93b43ef74f | 2026-05-28 | Jesus Lara | feat(ai-parrot-embeddings): TASK-1339 — Cross-distribution namespace-resolution test suite | 2 files, +201
- 4758c554a8 | 2026-05-28 | Jesus Lara | feat(ai-parrot-embeddings): TASK-1340 — Matryoshka + contextual augmentation cross-distribution regression suite | 1 file, +114
- 0d06f81001 | 2026-05-28 | Jesus Lara | feat(ai-parrot-embeddings): TASK-1341 — Documentation, migration notes, CONTEXT.md update | 3 files, +199/-13
- 6a6212680a | 2026-05-28 | Jesus Lara | fix(ai-parrot-embeddings): add auto-skip for requires_* markers; fix matryoshka test | 2 files, +42/-7 (same-day follow-up)
- 89596abff4 | 2026-06-05 | Jesus Lara | sdd: remove orphan active task files for FEAT-201 — ai-parrot-embeddings | 9 files, -3044
- e3b37dbdd2 / c00b575cdd / 7f7f6f1659 | 2026-09-04 | Jesus | feat(pep-420-llm-clients): TASK-2849 / 2850 / 2851 — client satellites (openai+meta: 30 files +162/-4; anthropic+amazon: 36 files +170/-7; google+gemma4+hf: 40 files +13383/-12)
- a2c577f444 | 2026-09-18 | Claude | feat(clients): add ai-parrot-client-jev satellite for TypeSafe System One (Jev) | 18 files, +2439
- 5a19baac97 | 2026-12-21 | Jesus Lara | refactor(interfaces): move FlowtaskInterface to flowtask, drop the flowtask extra | 11 files, +41/-2547

## Notes

- In FEAT-201 the moved modules kept their import path (`parrot.embeddings.*`, `parrot.stores.*`, `parrot.rerankers.*`): the satellite has no `__init__.py` at `src/parrot/`, and the core subpackage `__init__.py` files stayed in core and were edited in the move commits. The subpackage `parrot.embeddings` therefore stayed owned by core; only individual backend modules moved. Whether a wholly owned subpackage (as `parrot.sdd` would be) was moved the same way in another split was not checked here.
- TASK-1336 file list and the three pep-420-llm-clients file lists were not expanded (git-call budget).
- [cross-lane: type=read, intent=read packages/ai-parrot-embeddings/pyproject.toml and one ai-parrot-client-* pyproject.toml to see how a satellite declares its dependency on core and its wheel packages]
- [cross-lane: type=wiki, intent=wiki/migration/feat-201-ai-parrot-embeddings.md for the documented migration steps]
