# HOTFIX-experience-generations-2: Open generation-published stores through their marker in wiki federation

**Feature**: experience-generations — The experience plane is unreadable through wiki federation and has stopped publishing
**Spec**: `sdd/briefs/experience-generations.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: HOTFIX-experience-generations-1
**Assigned-to**: unassigned
**Discovered-from**: owner report 2026-12-19

---

## Context

Every federated `wikitoolkit` command logs `Namespace experience could not be opened: read-only wiki store has no plane at <repo>/.parrot/experience/wiki.db`. For a `store` namespace, `open_namespace_store` opens `<store>/wiki.db`, but the experience plane publishes `generations/<generation>/wiki.db` selected by its `index.json` marker, so the namespace can never open. The skip hint then recommends `wikitoolkit build --store …`, an option that does not exist. Task 1 adds `published_generation_dir()`; this task makes federation, its skip hints and `ns list` use it. See the brief's Root cause section.

---

## Scope

1. In `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`:
   - Add `class UnpublishedGenerationError(FileNotFoundError)` next to `StalePlaneError` (line 139), docstring: a generation-published store has no valid published generation.
   - Add `_generation_plane(storage_dir: Path) -> tuple[Path | None, bool]`. It imports `published_generation_dir` lazily from `parrot.knowledge.wiki.experience.index` (keeps federation import-light) and returns `(published, managed)`:
     - `published = published_generation_dir(storage_dir)`;
     - `managed = published is not None or (storage_dir / "generations").is_dir() or (storage_dir / "events.jsonl").is_file()`.
   - In `open_namespace_store`, branch `if kind == "store":` (line 408), after `storage_dir` is resolved (line 413) and only when `cfg.backend == "sqlite"`:
     - `managed and not read_only` → raise `ValueError(f"namespace {name!r}: {storage_dir} is a generation-published plane rebuilt from its event log; it cannot be written through a namespace")`. This covers the `--ns <name>` write path (`_resolve_write_store`, `cli.py:4823`), which would otherwise create a root `wiki.db` inside the plane.
     - `published is not None` → `store = _open_local_plane(published, wiki_name=name, backend="sqlite", read_only=True)`, `await _assert_plane_readable(store)`, `return store, published`.
     - `managed` without a published generation → raise `UnpublishedGenerationError(f"generation-published plane at {storage_dir} has no published generation")`.
     - Otherwise the existing code path runs unchanged.
   - In `_skip_for` (line 449):
     - Check `UnpublishedGenerationError` first: `NamespaceSkip(name=name, reason="unbuilt", detail=str(exc), hint="parrot sdd experience rebuild")`.
     - Generic `FileNotFoundError`: keep `wikitoolkit build --path <target>` for `path`/`vault`; for `store` the hint is `""` (`wikitoolkit build` has no `--store` option and cannot build a bare store).
     - `StalePlaneError`: keep `wikitoolkit build --path <target> --force` for `path`/`vault`; for `store` the hint is `""`. Remove the `flag = "--store" …` construction (line 465).
2. In `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`, `_namespace_built` (line 3018): the final `return (target / "wiki.db").exists()` (line 3044) also returns `True` when `published_generation_dir(target) is not None` (local import inside the function).
3. In `tests/knowledge/wiki/test_federation.py`:
   - `test_stale_plane_is_reported_with_a_rebuild_hint` (line 526) uses a `store` namespace and asserts `"wikitoolkit build" in skipped[0].hint` (line 542), i.e. the non-existent `--store … --force`. Change that assertion to `assert "--store" not in skipped[0].hint`; keep the other assertions.
   - Add the tests in the Test Specification.

**NOT in scope**:

- `ExperienceIndex` and `published_generation_dir` themselves (task 1).
- `register_namespace` (`experience/sync.py`): the registration is correct; only the reader was wrong.
- Downgrading the `logger.warning` at `federation.py:526`: it stays a warning for namespaces that genuinely cannot open.
- ArangoDB / `database` namespaces, `path`/`vault` namespaces (behaviour unchanged).
- `wikitoolkit status --ns` reporting (`cli.py:2574`): display only.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py` | MODIFY | `UnpublishedGenerationError`, `_generation_plane`, store branch of `open_namespace_store`, `_skip_for` hints |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `_namespace_built` recognises a published generation |
| `tests/knowledge/wiki/test_federation.py` | MODIFY | generation-published store tests; stale-hint assertion |

---

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/dev 7db9a5ca1d, 2026-12-19)

- `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`:
  - line 65 — `logger = logging.getLogger(__name__)`
  - line 81 — `class NamespaceSkip(BaseModel):`
  - line 139 — `class StalePlaneError(RuntimeError):`
  - line 149 — `async def _assert_plane_readable(store: BaseWikiStore) -> None:`
  - line 270 — `def _open_local_plane(` (`storage_dir`, keyword-only `wiki_name`, `backend`, `read_only`); lines 303-304 build `SQLiteWikiStore(storage_dir / "wiki.db", …, read_only=True, …)`
  - line 368 — `async def open_namespace_store(` (`name`, `cfg`, keyword-only `base_dir`, `read_only=True`, `arango_timeout`) `-> tuple[BaseWikiStore, Path | None]`
  - line 408 — `if kind == "store":`; line 413 — `storage_dir = _resolve_dir(cfg.store or "", base_dir)`
  - line 449 — `def _skip_for(name: str, cfg: WikiNamespaceConfig, exc: BaseException) -> NamespaceSkip:`; line 451 — `if isinstance(exc, FileNotFoundError):`; line 456 — `hint = f"wikitoolkit build --store {cfg.target}"`; line 458 — `if isinstance(exc, (StalePlaneError, ValueError, TypeError)):`; line 465 — `flag = "--store" if cfg.kind == "store" else "--path"`
  - line 526 — `logger.warning("Namespace %s could not be opened: %s", name, exc)`
- `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`: line 3018 — `def _namespace_built(cfg: WikiNamespaceConfig, base_dir: Path) -> bool | None:`; line 3044 — `return (target / "wiki.db").exists()`; line 4823 — `def _resolve_write_store(`
- `parrot.knowledge.wiki.experience.index.published_generation_dir(plane_dir: Path) -> Path | None` — added by HOTFIX-experience-generations-1 (verify it exists before starting).
- `tests/knowledge/wiki/test_federation.py`: line 36 — `async def _build_plane(storage_dir, pages, edges=None) -> SQLiteWikiStore` (writes `storage_dir / "wiki.db"`); line 295 — `class TestResolveNamespaces:`; line 324 — `test_skips_unbuilt_with_hint` (path kind; must keep passing); line 432 — `test_open_namespace_store_writable` (must keep passing); line 526 — `test_stale_plane_is_reported_with_a_rebuild_hint`; line 542 — `assert "wikitoolkit build" in skipped[0].hint`
- `tests/knowledge/wiki/test_env_call_sites.py:127` — `test_ns_list_built_check_uses_foreign_overlay` (must keep passing)
- `parrot sdd experience rebuild` exists (`packages/ai-parrot/src/parrot/sdd/cli.py:346`).

### Does NOT Exist

- ~~`UnpublishedGenerationError`~~, ~~`_generation_plane`~~: this task adds them.
- ~~`wikitoolkit build --store`~~: `wikitoolkit build` accepts `--path` and `--storage-dir` only; never suggest `--store`.
- ~~`WikiNamespaceConfig.generation`~~ or any new namespace field: the marker is detected on disk; the config schema does not change.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/federation.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/cli.py", "action": "MODIFY"},
    {"path": "tests/knowledge/wiki/test_federation.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/federation.py#open_namespace_store",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/federation.py#_skip_for",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#_namespace_built"
  ]
}
```

---

## Implementation Notes

- The marker wins over a root `wiki.db`: when both exist, the published generation is what readers must see.
- Return the generation directory as `storage_dir` so `NamespaceHandle.storage_dir` names the plane actually opened.
- A read-only `SQLiteWikiStore` must never create files: after resolving, assert in tests that `<store>/wiki.db` still does not exist.
- Keep the diff minimal; do not reformat unrelated lines.

---

## Acceptance Criteria

- [ ] **AC-1**: A `store` namespace whose directory holds a valid `index.json` marker and `generations/<generation>/wiki.db` resolves with no skip: `handle.storage_dir` is the generation directory, `handle.read_only` is true, a page in that generation is found by search, and no `<store>/wiki.db` is created.
- [ ] **AC-2**: A store with `generations/` or `events.jsonl` but no valid marker — including a marker naming `"generation-../x"` — is skipped as `unbuilt` with hint `parrot sdd experience rebuild`.
- [ ] **AC-3**: `open_namespace_store(..., read_only=False)` on a generation-managed store raises `ValueError` and creates no `<store>/wiki.db`. `test_open_namespace_store_writable` (plain store) still passes.
- [ ] **AC-4**: A plain unbuilt store and a stale store plane get hints without `--store`; the path-kind hint is still `wikitoolkit build --path …` (`test_skips_unbuilt_with_hint` passes).
- [ ] **AC-5**: `_namespace_built` returns `True` for a published-generation store, `False` for an empty store directory, `True` for a store with a root `wiki.db`.
- [ ] **AC-6**: The validation commands pass and `ruff check` is clean on the changed files.

---

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest tests/knowledge/wiki/test_federation.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest tests/knowledge/wiki/test_env_call_sites.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/wiki/experience/test_index.py -q`

---

## Test Specification

```python
# tests/knowledge/wiki/test_federation.py — additions. Reuse _build_plane.

_GEN = "generation-" + "a" * 32


async def _publish(plane: Path, pages: list[tuple[str, str, str]]) -> Path:
    """Build generations/<_GEN>/wiki.db and write index.json naming it (the layout ExperienceIndex.rebuild writes)."""


class TestGenerationPublishedStore:
    async def test_store_opens_published_generation(self, tmp_path: Path): ...      # AC-1
    async def test_unpublished_generation_store_is_unbuilt(self, tmp_path: Path): ...  # AC-2 (events.jsonl only; traversal marker)
    async def test_generation_store_refuses_writes(self, tmp_path: Path): ...       # AC-3
    async def test_plain_store_hint_names_no_store_flag(self, tmp_path: Path): ...  # AC-4
    async def test_namespace_built_sees_published_generation(self, tmp_path: Path): ...  # AC-5, via parrot.knowledge.wiki.cli._namespace_built
```

---

## Agent Instructions

1. Work in the brief worktree (`fix-experience-generations-experience-generations`), never on `dev`.
2. Start only after HOTFIX-experience-generations-1 is done; confirm `published_generation_dir` exists in `index.py`.
3. Verify every anchor in the Codebase Contract before editing; if one moved, update the contract first.
4. Implement exactly the Scope; stage only the files listed above.
5. Run the Validation Commands, then commit the code.
6. Close the task with the SDD tooling (never move the file by hand) and fill in the Completion Note.

---

## Completion Note

**Completed by**: kimi (nova:moonshotai.kimi-k2.5), reviewed by sdd-worker
**Date**: 2026-12-19
**Notes**:
- Seat: kimi · Attempts: 1 · Duration: 256 s · Tokens: 1184357 in / 8651 out.
- Commits: df9b0b85ee, engine lint 478f4f44ca, merge a60969e765, review fix 956fc3a426 (missing AC-2 traversal test).
- test_federation.py: 47 passed. Feedback: coder-feedback:ec45b8ef8e7c1b910c9a8b86.
- Merge-tier: the engine run aborted one group on a duplicate basename (`inbox/test_end_to_end.py`); the group was
  run by hand and compared with an origin/dev baseline on the failing files. New failures: the task 1 quarantine
  test, and a sandbox PermissionError on `flows/dev_loop/codex_review.py` (placeholder, not from this branch).

**Deviations from spec**: none
