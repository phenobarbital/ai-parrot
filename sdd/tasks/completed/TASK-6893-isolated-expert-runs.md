# TASK-6893: Isolate consultation output by run

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6888
**Assigned-to**: unassigned

## Context

Two consultations may have the same expert and document slug. Sharing their output directory corrupts triage and stale flags.

## Scope

**Ladder**: R6 · reuses `contribution_dir` — verified: `packages/ai-parrot/src/parrot/experts/contributions.py:37`, `tempfile.mkdtemp` · est. ~40 LOC

- Resolve the feature or document parent under shared research.
- Allocate one exclusive directory for each matched consult call.
- Replace flat path and cross-run stale assumptions.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/experts/contributions.py` | MODIFY | Resolve the feature or document parent under shared research |
| `packages/ai-parrot/src/parrot/sdd/experts_cli.py` | MODIFY | Allocate one exclusive directory for each matched consult call |
| `packages/ai-parrot/tests/sdd/test_experts_consult.py` | MODIFY | Replace flat path and cross-run stale assumptions |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

`from parrot.sdd.scripts.worktree_environment import research_root` from the prerequisite. Use stdlib asyncio, tempfile, pathlib.Path and typing.Any. ScopeGrid comes from parrot.experts.grid.models. Retain the existing parrot.experts.contributions imports and pytest.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/experts/contributions.py:37` — `def contribution_dir(repo_root: Path, *, feature_id: str | None, doc_slug: str) -> Path`
- `packages/ai-parrot/src/parrot/experts/contributions.py:59` — `def save_contribution(path: Path, c: Contribution) -> None`
- `packages/ai-parrot/src/parrot/experts/contributions.py:54` — `def load_contribution(path: Path) -> Contribution`
- `packages/ai-parrot/src/parrot/sdd/experts_cli.py:185` — `async def consult(*, repo_root: Path, doc: Path, feature_id: str | None, registry: Any, scopes: dict[str, ScopeGrid]) -> list[Path]`
- `packages/ai-parrot/src/parrot/sdd/experts_cli.py:240` — `def _mark_stale(out_dir: Path, digest: str) -> None`
- `packages/ai-parrot/src/parrot/sdd/experts_cli.py:49` — `def _slug(name: str) -> str`
- `packages/ai-parrot/src/parrot/sdd/experts_cli.py:42` — `_FEATURE_ID`
- `packages/ai-parrot/src/parrot/sdd/experts_cli.py:261` — `def consult_cmd(doc: Path, feature_id: str | None, root: Path) -> None`
- `packages/ai-parrot/src/parrot/sdd/experts_cli.py:284` — `def _consult_cli(doc: Path, feature_id: str | None, root: Path) -> list[Path] | None`
- `packages/ai-parrot/src/parrot/sdd/experts_cli.py:309` — `def triage_cmd(contribution: Path, finding_id: str, action: str, reason: str, root: Path) -> None`
- `packages/ai-parrot/tests/sdd/test_experts_consult.py:33` — `class FakeRegistry`
- `packages/ai-parrot/tests/sdd/test_experts_consult.py:48` — `def _scope(projects: list[str], tags: list[str]) -> ScopeGrid`
- `packages/ai-parrot/tests/sdd/test_experts_consult.py:58` — `def _doc(root: Path, body: str='hello') -> Path`
- `packages/ai-parrot/tests/sdd/test_experts_consult.py:66` — `async def test_consult_writes_and_marks_stale(tmp_path: Path) -> None`
- `packages/ai-parrot/tests/sdd/test_experts_consult.py:139` — `def test_cli_consult_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None`
- `packages/ai-parrot/tests/sdd/test_experts_consult.py:108` — `async def test_no_match_and_fallback_and_no_feature(tmp_path: Path) -> None`
- `packages/ai-parrot/src/parrot/experts/grid/models.py:56` — `class ScopeGrid`

### Does NOT Exist

- No latest-run API exists. The experts promote verb concerns a finding, separate from moving a run.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/experts/contributions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/experts_cli.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_experts_consult.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/experts/contributions.py#contribution_dir",
    "sym:packages/ai-parrot/src/parrot/experts/contributions.py#save_contribution",
    "sym:packages/ai-parrot/src/parrot/experts/contributions.py#load_contribution",
    "sym:packages/ai-parrot/src/parrot/sdd/experts_cli.py#consult",
    "sym:packages/ai-parrot/src/parrot/sdd/experts_cli.py#_mark_stale",
    "sym:packages/ai-parrot/src/parrot/sdd/experts_cli.py#_slug",
    "sym:packages/ai-parrot/src/parrot/sdd/experts_cli.py#_FEATURE_ID",
    "sym:packages/ai-parrot/src/parrot/sdd/experts_cli.py#consult_cmd",
    "sym:packages/ai-parrot/src/parrot/sdd/experts_cli.py#_consult_cli",
    "sym:packages/ai-parrot/src/parrot/sdd/experts_cli.py#triage_cmd",
    "sym:packages/ai-parrot/tests/sdd/test_experts_consult.py#FakeRegistry",
    "sym:packages/ai-parrot/tests/sdd/test_experts_consult.py#_scope",
    "sym:packages/ai-parrot/tests/sdd/test_experts_consult.py#_doc",
    "sym:packages/ai-parrot/tests/sdd/test_experts_consult.py#test_consult_writes_and_marks_stale",
    "sym:packages/ai-parrot/tests/sdd/test_experts_consult.py#test_cli_consult_runs",
    "sym:packages/ai-parrot/tests/sdd/test_experts_consult.py#test_no_match_and_fallback_and_no_feature",
    "sym:packages/ai-parrot/src/parrot/experts/grid/models.py#ScopeGrid"
  ]
}
```

## Implementation Notes

TASK-6888 supplies research_root for contribution_dir.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Keep the parent selector separate from per-call allocation so repeated lookups remain deterministic.
2. Allocate a fresh directory only for a matched consultation. Restrict stale marking and returned paths to files in that run.
3. Consult concurrently from linked checkouts with different digests, with and without a feature. Triage one run and compare sibling bytes, including promotion collisions.

### `packages/ai-parrot/src/parrot/experts/contributions.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/experts/contributions.py:48 · occurrences: 1 (grep -Fc)
# Anchor: state = Path(repo_root) / "sdd" / "state"
def contribution_dir(repo_root: Path, *, feature_id: str | None, doc_slug: str) -> Path:
    """Return the parent of isolated feature or document consultations."""
    state = research_root(repo_root)
    # FILL IN: AC3 validate single components and reject redirected parents.
    # Select state / feature_id / "contributions" or state / ".contributions" / doc_slug.
```

**Why** — Two consultations may have the same expert and document slug. Sharing their output directory corrupts triage and stale flags.

### `packages/ai-parrot/src/parrot/sdd/experts_cli.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/sdd/experts_cli.py:204 · occurrences: 1 (grep -Fc)
# Anchor: out_dir = contribution_dir(repo_root, feature_id=feature_id, doc_slug=_slug(doc.name))
# REPLACE the out_dir assignment within consult. Keep the existing async signature.
    parent = contribution_dir(repo_root, feature_id=feature_id, doc_slug=_slug(doc.name))
    # FILL IN: AC3 validate before creating each missing parent and recheck before use.
    out_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, dir=parent))
    # Keep outputs under out_dir. Validate expert filename components. Preserve the
    # feature regex, no-match [] and advisory behavior. Never return partial paths
    # for a failed consultation. Pass only out_dir to _mark_stale and emit returned paths.
```

**Why** — Two consultations may have the same expert and document slug. Sharing their output directory corrupts triage and stale flags.

### `packages/ai-parrot/tests/sdd/test_experts_consult.py` (MODIFY)

```python
# packages/ai-parrot/tests/sdd/test_experts_consult.py:66 · occurrences: 1 (grep -Fc)
# Anchor: async def test_consult_writes_and_marks_stale(tmp_path: Path) -> None:
# Update CLI assertions to read the paths returned for this invocation.
@pytest.mark.asyncio
async def test_consult_runs_do_not_interfere(tmp_path: Path) -> None:
    """Parallel runs retain independent triage and digests."""
    # FILL IN: AC3 use FakeRegistry and separate worktrees. Exercise both path layouts,
    # empty/advisory failure, redirected parents and unsafe components. Move only one
    # returned run in the fixture. Verify collision preserves both originals.
```

**Why** — Two consultations may have the same expert and document slug. Sharing their output directory corrupts triage and stale flags.

### FILL IN checklist

- [ ] `contributions.py` — Resolve the feature or document parent under shared research. Check AC3, AC17 as applicable.
- [ ] `experts_cli.py` — Allocate one exclusive directory for each matched consult call. Check AC3, AC17 as applicable.
- [ ] `test_experts_consult.py` — Replace flat path and cross-run stale assumptions. Check AC3, AC17 as applicable.

## Acceptance Criteria

Covers: AC3, AC17

- [ ] Both layouts include fresh run directories. No sibling is read for stale marking or mutated.
- [ ] No match or advisory failure exposes promotion candidates. CLI output identifies only current files.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_experts_consult.py -q`

## Test Specification

Consult concurrently from linked checkouts with different digests, with and without a feature. Triage one run and compare sibling bytes, including promotion collisions. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6893
- Feature: private-sdd-research
- Implementation SHA: 02218547a545c601b99f9493d5bb1bb2c010810f
- Closed at (UTC): 2026-12-30T01:10:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: 109794 total |
