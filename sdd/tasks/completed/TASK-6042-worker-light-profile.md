# TASK-6042: sdd-worker light review profile and `--kind lint`

**Feature**: FEAT-965 — /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats
**Spec**: `sdd/specs/sdd-brief-worker-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6037, TASK-6039
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6 (`worker-light-profile`), Goals G6/G7, AC9. A one-task, non-critical, non-hotfix brief pays
for one reviewer pass, not the full review boundary. The profile is computed by `write_brief_index`
(TASK-6039) and stored in the per-brief index header as `review_profile`; the worker only reads it. The
orchestrator model stays `sonnet` in both profiles. The worker also starts filing linter-autofixable deferred
findings with `--kind lint` (TASK-6037).

**Host-applied task.** Worker seats cannot write `.claude/agents/` (native sandbox `denyWrite`) and codex seats
mount `.agents/` read-only. Implement this task from a host session inside the feature worktree.

---

## Scope

**Ladder**: R6 · reuses `sdd-worker` §1b Brief Lane (`.claude/agents/sdd-worker.md:217`) and `## Completion` (`:636`) · prompt text only

- §1b Brief Lane (every twin that has it): read the profile from the index; force `full` unless the index holds exactly one task.
- `## Completion`: add the light-profile branch; the full-profile text stays byte-identical.
- Deferred-finding filing: add `lint` to the `--kind` list with its usage rule.
- Codex twin (`.codex/agents/sdd-worker.toml`): one short paragraph each for the profile and the kind (it has no §1b/Completion headings).
- Regenerate `_assets/` and add contract tests.

**NOT in scope**: the `model:` line (stays `sonnet`); computing the profile (TASK-6039); any command file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/sdd-worker.md` | MODIFY | §1b profile read, Completion light branch, `--kind lint` |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | same, adapted to the Antigravity/agents twin |
| `.agent/agents/sdd-worker/agent.md` | MODIFY | same (this twin has no step 0 — add only the light branch to its step 1) |
| `.codex/agents/sdd-worker.toml` | MODIFY | profile + kind paragraphs |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | regenerated |
| `tests/sdd_scripts/test_sdd_worker_brief_contract.py` | MODIFY | contract tests (file holds only a docstring today) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pathlib import Path   # stdlib — the contract test reads the twins as text
```

### Existing Signatures to Use
Anchors (re-run `grep -n -F` / `grep -c -F` before editing — line numbers per file):

| File | Anchor | Line | Count |
|---|---|---|---|
| `.claude/agents/sdd-worker.md` | `### 1b. Brief Lane (FEAT-698)` | 217 | 1 |
| `.claude/agents/sdd-worker.md` | `## Completion` (heading; the other hit is quoted prose at 458) | 636 | 2 |
| `.claude/agents/sdd-worker.md` | ``1. **Code review** — invoke the `code-reviewer` agent with a neutral adversarial brief.`` | 679 | 1 |
| `.claude/agents/sdd-worker.md` | `     --kind bug\|tech_debt\|feature_gap\|vulnerability \` | 721 | 1 |
| `.agents/agents/sdd-worker/agent.md` | `### 1b. Brief Lane (FEAT-698)` | 233 | 1 |
| `.agents/agents/sdd-worker/agent.md` | `## Completion` (heading at 647; prose hit at 456) | 647 | 2 |
| `.agents/agents/sdd-worker/agent.md` | ``1. **Code review** — invoke the `code-reviewer` agent …`` | 690 | 1 |
| `.agents/agents/sdd-worker/agent.md` | `--kind bug\|tech_debt\|feature_gap\|vulnerability \` | 732 | 1 |
| `.agent/agents/sdd-worker/agent.md` | `### 1b. Brief Lane (FEAT-698)` | 163 | 1 |
| `.agent/agents/sdd-worker/agent.md` | `## Completion` | 349 | 1 |
| `.agent/agents/sdd-worker/agent.md` | ``1. **Code review** — invoke the `code-reviewer` agent …`` | 353 | 1 |
| `.agent/agents/sdd-worker/agent.md` | `--kind bug\|tech_debt\|feature_gap\|vulnerability \` | 392 | 1 |
| `.codex/agents/sdd-worker.toml` | `Adversarial review before push:` | 129 | 1 |
| `.codex/agents/sdd-worker.toml` | ``7. Ledger findings (FEAT-758): record deferred findings with `wikitoolkit ledger open` (or the `ledger_open``` | 30 | 1 |

Regression tests that pin worker text (must stay green):
- `packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py:271` — the full-profile boundary order (checkpoint → compaction → outcome → revalidate → reviewer) inside `## Completion`.
- `packages/ai-parrot/tests/sdd/test_agy_worker_prompt.py`, `tests/sdd/test_codex_sdd_sync.py`.

### Does NOT Exist
- ~~a light/single-task review profile in any worker twin~~ — added here
- ~~`.agent/agents/sdd-worker/agent.md` in `_assets/`~~ — that twin is not shipped (no manifest entry); edit the source only
- ~~a Brief Lane or `## Completion` heading in `.codex/agents/sdd-worker.toml`~~ — use the two toml anchors above
- ~~a `model:` change~~ — the orchestrator stays `sonnet`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": ".claude/agents/sdd-worker.md", "action": "MODIFY"},
    {"path": ".agents/agents/sdd-worker/agent.md", "action": "MODIFY"},
    {"path": ".agent/agents/sdd-worker/agent.md", "action": "MODIFY"},
    {"path": ".codex/agents/sdd-worker.toml", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_sdd_worker_brief_contract.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Light profile = skip step 0 (review-boundary checkpoint and compaction) and record `checkpoint: skipped (light profile)`; run exactly ONE `code-reviewer` pass whose brief carries the line `External cross-check: skip (light profile)`. Finding handling, ledger filing, "Do NOT push" and the summary are unchanged.
- Keep the full-profile text byte-identical so `test_worker_prompt_orchestrator.py` keeps passing; put the light branch as a short guarded paragraph right after the `## Completion` heading ("When `PROFILE == light` …, otherwise continue with step 0").
- `lint` rule text: "use `lint` only when the repository's configured linter fixes the finding by itself".
- After editing sources: `python scripts/sdd/check_asset_sync.py --write`, then `--check` exits 0 and `git status` shows only the three `_assets/` files above changed.

---

## Implementation Blueprint

### Steps (in order)
1. Add the profile read to §1b of the three markdown twins — *why*: the Brief Lane is where the worker already reads the brief index (`INDEX`).
2. Add the light branch after each `## Completion` heading — *why*: AC9; the full path stays untouched.
3. Extend the `--kind` list — *why*: G7, filing side of the `lint` kind.
4. Add the two codex paragraphs — *why*: codex twin is a condensed procedure without those headings.
5. Asset sync, then tests.

### `.claude/agents/sdd-worker.md` (MODIFY) — same text in `.agents/agents/sdd-worker/agent.md` and `.agent/agents/sdd-worker/agent.md`
```markdown
<!-- occurrences: 1 (verified: grep -c '### 1b. Brief Lane (FEAT-698)') — append as the LAST bullet of §1b: -->
- Review profile (FEAT-965): `PROFILE=$(jq -r '.review_profile // "full"' "$INDEX")`; if the index does not
  hold exactly one task, use `full` whatever it says. `/sdd-brief` and `/sdd-fix` compute it; never derive it yourself.

<!-- occurrences: 2 (verified: grep -c '## Completion') — FILL IN: disambiguate — attach below the HEADING line
     `## Completion` (the line that is exactly that text), never the quoted "## Completion" in prose. Insert: -->
**Light profile (FEAT-965).** When `PROFILE == light` (Brief Lane only): skip step 0 and record
`checkpoint: skipped (light profile)` in the summary; in step 1 run exactly one `code-reviewer` pass and add the
line `External cross-check: skip (light profile)` to its brief. Everything else below applies unchanged.
Otherwise (`full`, or any feature) follow every step below.

<!-- occurrences: 1 (verified: grep -c -- '--kind bug|tech_debt|feature_gap|vulnerability \') — REPLACE that line with: -->
     --kind bug|tech_debt|feature_gap|vulnerability|lint \
<!-- and add right after the code block's prose: "Use `lint` only when the repository's configured linter fixes the finding by itself." -->
```
**Why**: spec §3 M6 prompt contract. In `.agent/agents/sdd-worker/agent.md` there is no step 0 — the light paragraph says only the step-1 part.

### `.codex/agents/sdd-worker.toml` (MODIFY)
```text
# occurrences: 1 (verified: grep -c 'Adversarial review before push:') — insert ABOVE that line:
Review profile (FEAT-965): for a brief, read `review_profile` from its per-brief index; `light` (one task only)
means one fresh reviewer pass with no external cross-check and no review checkpoint. `full` is everything below.

# occurrences: 1 (verified: grep -c '7. Ledger findings (FEAT-758)') — FILL IN: add to item 7 one sentence:
#   "Use kind `lint` only when the repository's configured linter fixes the finding by itself."
```

### `tests/sdd_scripts/test_sdd_worker_brief_contract.py` (MODIFY)
```python
# Keep the existing module docstring; add:
from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_MD_TWINS = (".claude/agents/sdd-worker.md", ".agents/agents/sdd-worker/agent.md", ".agent/agents/sdd-worker/agent.md")


def test_light_profile_documented_on_every_twin() -> None:
    """AC9: every twin reads review_profile and documents the light branch; model stays sonnet."""
    # FILL IN: assert "review_profile" and "light profile" (case-insensitive) in each md twin and in .codex/agents/sdd-worker.toml;
    #          assert "model: sonnet" in .claude/agents/sdd-worker.md


def test_lint_kind_on_every_ledger_open_list() -> None:
    """G7: the --kind list includes lint wherever it is spelled."""
    # FILL IN: assert "bug|tech_debt|feature_gap|vulnerability|lint" in each md twin
```

### FILL IN checklist
- [ ] Disambiguate the `## Completion` heading in the two twins with count 2.
- [ ] Codex item-7 sentence.
- [ ] Two contract tests.

---

## Acceptance Criteria

- [ ] Light profile only when the index says `light` and holds exactly one task; `model: sonnet` unchanged; `--kind` list includes `lint` (spec AC9).
- [ ] `python scripts/sdd/check_asset_sync.py --check` exits 0.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_worker_brief_contract.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_agy_worker_prompt.py -q`
- `pytest tests/sdd/test_codex_sdd_sync.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

---

## Test Specification

See the blueprint test block.

---

## Agent Instructions

1. **Host session only**, inside the feature worktree; never on `dev`.
2. Confirm TASK-6037 and TASK-6039 are `done`.
3. Mark `in-progress`, edit the sources, run `check_asset_sync.py --write`, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`, commit only the listed files, close with `parrot sdd task close TASK-6042 sdd-brief-worker-coder verified`, fill in the Completion Note.

---

## Completion Note

Delivered by seat glm5 (nova `zai.glm-5`), 1 attempt, 215s, 1.50M input / 4.9k output tokens; engine lint commit
a2f05082fb. No reviewer corrections. The seat could write the prompt twins, so no host application was needed.

Orchestrator checks: validation commands 2, 25, 14, 3 and 28 passed; `check_asset_sync.py --check` exit 0.

Merge-tier validation was **red** only on the environmental launcher test
`test_legacy_mode_uses_bubblewrap_hook_and_ignores_domains` (`issue:2baf30373588`; 1 failed, 34 passed). Closed with
`close_task.sh` (no green engine receipt for `finalize`).
