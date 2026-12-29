# TASK-6876: finalize writes the completion note outside fenced blocks

**Feature**: FEAT-1094 — finalize_task and doctor fixes (fenced note heading, empty diff, sandbox-aware checks)
**Spec**: `sdd/specs/scripts-finalize-task-tech-debt-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:11deac127bdc`

---

## Context

Spec §1 A, §2 M1. finalize takes the first line that matches the note heading, also when a blueprint quotes it inside a
fenced block. It writes the note there and deletes everything up to the next `## ` line (TASK-6856 lost 173 lines).

---

## Scope

**Ladder**: R2 · reuses `_mask_fences` (check_spec_ladder.py:106) · est. 25 LOC

- Add `_note_section_span` and use it in `_strip_note_section` and `_apply_completion_note`.
- Add three tests.

**NOT in scope**: the ancestry and empty-diff changes (TASK-6877); repairing old task files; `scripts/sdd/finalize_task.py` (a shim).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `_note_section_span` and its two users |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py` | MODIFY | three tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `783e72f14f`. Locate every edit by its anchor text, not by its line number.

### Verified Imports
```python
from parrot.sdd.scripts.check_spec_ladder import _mask_fences  # check_spec_ladder.py:106 (new import in finalize_task.py)
# test_finalize_task.py imports from scripts.sdd.finalize_task (the shim exposes every private name)
```

### Existing Signatures to Use
```python
# finalize_task.py
_NOTE_HEADING = re.compile(r"^## Completion Note\s*$", re.M)  # :59
_NEXT_HEADING = re.compile(r"^## ", re.M)  # :60
def _strip_note_section(text: str) -> str  # :315
def _apply_completion_note(task_md: str, note: str) -> str  # :393
def _ensure_note_applied(path: Path, note: str) -> None  # :406 ; unchanged
# check_spec_ladder.py:106 ; splitlines(), every fenced line becomes "", joined with "\n": same number of lines
def _mask_fences(spec_md: str) -> str
# test_finalize_task.py
def _review_binding_setup(tmp_path, monkeypatch, *, task_id, feature_slug) -> tuple[Path, Path, Path, str]  # (task_md_path, repo_root, durable_root, implementation_sha)
def _build_evidence(durable_root, *, task_id, feature_slug, implementation_sha, completion_facts=None) -> TaskCompletionEvidence
```

### Does NOT Exist
- ~~`_note_section_span`~~ — added here.
- ~~a public fence helper~~ — import `_mask_fences` as is; do not copy or rename it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#_strip_note_section",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py#_apply_completion_note",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py#_mask_fences",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py#_review_binding_setup",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py#_build_evidence"
  ]
}
```

---

## Implementation Notes

- `_mask_fences` keeps the line count, not the character offsets, so offsets are summed over the original lines.
- An unbalanced fence hides the real heading. The note is then appended; the `note in task_md` guard keeps a resumed
  close from appending it twice.
- In tests build the fenced heading with escapes on one source line (`"\n## Completion Note\n"`).
- Commit the changed task file in the test repository before finalizing only if the helper needs a clean tree; the
  existing tests edit `sdd/` files without committing.

---

## Implementation Blueprint

### Steps (in order)
1. Add the import and `_note_section_span` above `_strip_note_section` — *why*: both users need it.
2. Replace the two function bodies — *why*: the heading and the section end must both ignore fences.
3. Add the tests; check that the first and third fail when the two bodies are reverted.

### `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` (MODIFY)
```python
# occurrences: 1 — insert below `from parrot.flows.dev_loop.sdd_coder.telemetry import resolve_durable_root` (:51)
from parrot.sdd.scripts.check_spec_ladder import _mask_fences

# occurrences: 1 — REPLACES `def _strip_note_section(text: str) -> str:` (:315) and its body
def _note_section_span(text: str) -> tuple[int, int, int] | None:
    """Locate the note section, ignoring headings quoted inside fenced blocks (issue:11deac127bdc).

    Returns:
        ``(heading start, heading line end, section end)`` as offsets into *text*, or None when no note heading exists
        outside a fence. The section ends at the next unfenced ``## `` heading or at the end of *text*.
    """
    start = body = None
    offset = 0
    for raw, line in zip(text.splitlines(keepends=True), _mask_fences(text).split("\n")):
        if start is None:
            if _NOTE_HEADING.match(line):
                start, body = offset, offset + len(line)
        elif _NEXT_HEADING.match(line):
            return start, body, offset
        offset += len(raw)
    return None if start is None else (start, body, len(text))


def _strip_note_section(text: str) -> str:
    """Return *text* with everything from its (unfenced) '## Completion Note' heading onward removed."""
    span = _note_section_span(text)
    return text if span is None else text[: span[0]]

# occurrences: 1 — REPLACES the body of `def _apply_completion_note(task_md: str, note: str) -> str:` (:393)
    """Replace the body of the (unfenced) '## Completion Note' section with *note* (idempotent)."""
    span = _note_section_span(task_md)
    if span is None:
        if note in task_md:
            return task_md
        sep = "" if task_md.endswith("\n") else "\n"
        return f"{task_md}{sep}\n## Completion Note\n\n{note}"
    _, body, end = span
    return f"{task_md[:body]}\n\n{note}{task_md[end:]}"
```
**Why this shape**: prototyped over 7,062 task records: no text lost, idempotent on all of them. If the type checker
complains about `body`, keep the logic and narrow the type; do not change the return shape.

### FILL IN checklist
- [ ] `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py` — the three test bodies; bounded by the Test Specification.

---

## Acceptance Criteria

- [ ] AC1 A heading inside a fence is never the note section and the text around it is kept.
- [ ] AC2 Applying the same note twice changes nothing the second time, also with no unfenced heading.
- [ ] AC3 Twin comparison ignores only the real note section.
- [ ] The Validation Commands pass and `ruff check` is clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py -q`

---

## Test Specification

- `test_fenced_note_heading_is_not_the_note_section` (`TASK-9170`, `finalize-fence-a`): insert a fenced block with the
  heading, a line and a `## Next` line before the real heading; finalize; the completed file still holds the whole block
  and the note comes after the last heading.
- `test_apply_completion_note_is_idempotent`: parametrize on real heading, no heading, heading only inside a never-closed
  fence. `apply(apply(md)) == apply(md)`; for the last two `result.startswith(md)`.
- `test_twin_comparison_sees_text_after_a_fenced_heading`: `_strip_note_section` differs for two texts that differ only
  between the fenced heading and the real one.

---

## Agent Instructions

1. Work in the feature worktree; run tests with `PYTHONPATH=packages/ai-parrot/src`.
2. Verify the Codebase Contract, then implement from the Blueprint; change only the listed files.
3. Commit the code, then close the task as `docs/sdd/WORKFLOW.md` describes.
4. Fill in the note below.

---

## Completion Note

- Task: TASK-6876
- Feature: scripts-finalize-task-tech-debt-2
- Implementation SHA: 2a32db4b902d0207f3d999fc39229a6f0ee59be5
- Closed at (UTC): 2026-12-29T13:25:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 163.8s · Tokens: n/a |
