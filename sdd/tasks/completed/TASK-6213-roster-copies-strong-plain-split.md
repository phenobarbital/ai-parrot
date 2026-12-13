# TASK-6213: Apply the strong / plain split to the tracked roster copies

**Feature**: FEAT-987 — Strong models are strong-only in the sdd-coder roster
**Spec**: `sdd/specs/strong-only-seats.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6211
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4 (YAML part) and G6. Once strong models are exclusive, the shipped roster must list as strong only
the expensive thinking models. The owner's split: strong = `opus`, `gpt-5.6-sol`, `kimi-k3`,
`gemini-4-neon-high`; plain = `sonnet`, `haiku`, `gpt-5.6-terra` and the cheap seats. The same change migrates
`qwen` to `qwen.qwen3-coder-next` and adds the `minimax` seat.

---

## Scope

**Ladder**: R6 · reuses the shipped template (`parrot/mcp/_toolkit_templates/sdd-coder.yaml:24`), the example (`examples/sdd-coder-mcp.yaml:67`) · est. 30 LOC

- Template: update the roster and `strong_models` to the decided content below; rewrite the comments that
  describe `strong_models` as only an allowlist.
- Example: same split for the seats it has; add the missing `gpt-5.6-sol`, `opus`, `minimax` and `kimi-k3` seats.
- Add `test_shipped_template_strong_plain_split` to `test_roster.py`.

**NOT in scope**: the wiki page (TASK-6214); the operator-local `.parrot/mcp-toolkits.yaml`; pricing tables;
`gpt-5.6-luna` (a plain model that the template does not ship — add no seat for it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` | MODIFY | roster, `strong_models`, comments |
| `examples/sdd-coder-mcp.yaml` | MODIFY | roster, `strong_models`, comments |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` | MODIFY | one test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# test_roster.py already has (lines 1-10):
from importlib.resources import files
import yaml
from parrot.flows.dev_loop.sdd_coder import ChunkAssigner, RosterConfig, RosterProbe, RosterSeat, available_seats
from parrot.flows.dev_loop.sdd_coder.roster import eligible_seats   # TASK-6211 adds is_strong_seat to this line
```

### Existing Signatures to Use
```yaml
# packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml — roster at lines 24-42
      roster:
        - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}   # line 25
        - {label: ergo,        kind: mcp,    backend: nova,          model: us.amazon.ergo-1.0}
        - {label: gemini,      kind: mcp,    backend: google-compat, model: gemini-3.6-flash}
        - {label: codex-spark, kind: mcp,    backend: codex,         model: gpt-5.3-codex-spark}
        - {label: haiku,       kind: native, model: haiku}
        - {label: gpt-5.6-terra, kind: mcp,  backend: codex,         model: gpt-5.6-terra}
        - {label: gpt-5.6-sol,  kind: mcp,   backend: codex,         model: gpt-5.6-sol}
        - {label: opus,         kind: native, model: opus}
        - {label: sonnet,       kind: native, model: sonnet}
# strong_models at lines 50-55
      complexity:
        strong_models:
          - {canonical_model: gpt-5.6-terra, backend: codex, model: gpt-5.6-terra}
          - {canonical_model: gpt-5.6-sol, backend: codex, model: gpt-5.6-sol}
          - {canonical_model: opus-4, backend: native, model: opus}
          - {canonical_model: sonnet-5, backend: native, model: sonnet}

# examples/sdd-coder-mcp.yaml — roster at lines 67-76, strong_models at lines 93-97
        - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}   # line 68
        - {label: ergo,        kind: mcp,    backend: nova,          model: us.amazon.ergo-1.0}
        - {label: gemini,      kind: mcp,    backend: google-compat, model: gemini-3.5-flash}
        - {label: codex-spark, kind: mcp,    backend: codex,         model: gpt-5.3-codex-spark}
        - {label: gpt-5.6-terra, kind: mcp,  backend: codex,         model: gpt-5.6-terra}
        - {label: antigravity, kind: mcp,    backend: google_antigravity, model: gemini-4-neon}
        - {label: agy,         kind: mcp,    backend: google_coding,      model: gemini-4-neon-high}
        - {label: sonnet-5,    kind: native, model: sonnet-5}
        - {label: haiku,       kind: native, model: haiku}
        strong_models:
          - {canonical_model: gpt-5.6-terra, backend: codex, model: gpt-5.6-terra}
          - {canonical_model: sonnet-5, backend: native, model: sonnet-5}
          - {canonical_model: gemini-4-neon, backend: google_antigravity, model: gemini-4-neon}
          - {canonical_model: gemini-4-neon, backend: google_coding, model: gemini-4-neon-high}
```
```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py
def test_shipped_template_has_two_retry_capable_strong_seats():     # line 467 — loads the template; must keep passing
def _assessment(classification: str) -> ComplexityAssessment:       # line 131
```
`DevAgentBackend` (`packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py:429`) accepts `nova`,
`google_coding`, `google_antigravity`, `google-compat`, `codex`.

### Does NOT Exist
- ~~a `strong_only:` key on a seat~~ — rejected design; `RosterSeat` has no such field and YAML with it fails to load.
- ~~a `gpt-5.6-luna` seat in the template~~ — do not add one.
- ~~`moonshot` backend for the kimi-k3 seat~~ — the seat is `backend: nova`, model `moonshotai.kimi-k3` (Bedrock).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml", "action": "MODIFY"},
    {"path": "examples/sdd-coder-mcp.yaml", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#eligible_seats"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The first two lines of the template (`# parrot:summary:` / `# parrot:requires_llm:`) and its two-space top
  indentation are read by the installer; do not touch them.
- Keep the comment that explains why multiple strong MCP seats are required (issue:569e81756247).
- After the change the template has three non-native strong seats (`gpt-5.6-sol`, `kimi-k3`, `agy`), so
  `test_shipped_template_has_two_retry_capable_strong_seats` still passes.
- `packages/ai-parrot/tests/mcp/test_toolkit_seed_install_metadata.py` and
  `packages/ai-parrot/tests/tools/test_optimizations_core.py` also read the template directory. Run them; if one
  pins a seat or a strong model this task changes, update that expectation and say so in the Completion Note.

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite the template roster and `strong_models` — *why*: this is the roster every new install receives.
2. Rewrite the template comments about strong seats — *why*: they still describe an allowlist that also serves
   standard tasks.
3. Apply the same split to the example.
4. Add the template test — *why*: pins the owner's split so a later edit cannot silently move a model.

### `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` (MODIFY)
```yaml
# occurrences: 1 (verified: grep -c 'label: qwen,' sdd-coder.yaml)
# REPLACE the seat lines under `roster:` (lines 25-42, keeping the explanatory comments between them,
# reworded per step 2) so that the seats are, in this order:
        - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-next}
        - {label: ergo,        kind: mcp,    backend: nova,          model: us.amazon.ergo-1.0}
        - {label: minimax,     kind: mcp,    backend: nova,          model: minimax.minimax-m2.5}
        - {label: gemini,      kind: mcp,    backend: google-compat, model: gemini-3.6-flash}
        - {label: codex-spark, kind: mcp,    backend: codex,         model: gpt-5.3-codex-spark}
        - {label: gpt-5.6-terra, kind: mcp,  backend: codex,         model: gpt-5.6-terra}
        - {label: haiku,       kind: native, model: haiku}
        - {label: sonnet,       kind: native, model: sonnet}
        - {label: gpt-5.6-sol,  kind: mcp,   backend: codex,         model: gpt-5.6-sol}
        - {label: kimi-k3,      kind: mcp,   backend: nova,          model: moonshotai.kimi-k3}
        - {label: agy,          kind: mcp,   backend: google_coding, model: gemini-4-neon-high}
        - {label: opus,         kind: native, model: opus}
```
```yaml
# occurrences: 1 (verified: grep -c '        strong_models:' sdd-coder.yaml)
# REPLACE the four rows under `strong_models:` (lines 52-55) WITH
          - {canonical_model: gpt-5.6-sol, backend: codex, model: gpt-5.6-sol}
          - {canonical_model: kimi-k3, backend: nova, model: moonshotai.kimi-k3}
          - {canonical_model: gemini-4-neon, backend: google_coding, model: gemini-4-neon-high}
          - {canonical_model: opus-4, backend: native, model: opus}
```
**Why this shape**: plain seats first, strong seats last, so the split is visible in the file. Comments to
reword (FILL IN): the block at lines 30-34 ("FEAT-561 strong seats ...") and at lines 43-49 ("strong-model
allowlist ...") must now say that a seat listed under `strong_models` serves complex / unknown tasks and
**nothing else**, that every other seat serves only standard tasks, and that a roster with no plain seat blocks
standard tasks with `standard_seat_unavailable`. Also add the nova line of the credentials comment at the top
only if a new backend needs it (`google_coding -> the agy CLI's own login`).

### `examples/sdd-coder-mcp.yaml` (MODIFY)
```yaml
# occurrences: 1 (verified: grep -c 'label: qwen,' examples/sdd-coder-mcp.yaml)
# In the roster (lines 68-76): change the qwen model to `qwen.qwen3-coder-next`, and ADD these four seats:
        - {label: minimax,     kind: mcp,    backend: nova,          model: minimax.minimax-m2.5}
        - {label: gpt-5.6-sol,  kind: mcp,   backend: codex,         model: gpt-5.6-sol}
        - {label: kimi-k3,      kind: mcp,   backend: nova,          model: moonshotai.kimi-k3}
        - {label: opus,         kind: native, model: opus}
# REPLACE the rows under `strong_models:` (lines 94-97) WITH
          - {canonical_model: gpt-5.6-sol, backend: codex, model: gpt-5.6-sol}
          - {canonical_model: kimi-k3, backend: nova, model: moonshotai.kimi-k3}
          - {canonical_model: gemini-4-neon, backend: google_antigravity, model: gemini-4-neon}
          - {canonical_model: gemini-4-neon, backend: google_coding, model: gemini-4-neon-high}
          - {canonical_model: opus-4, backend: native, model: opus}
```
**Why**: `gpt-5.6-terra` and `sonnet-5` leave `strong_models` and stay as plain seats. FILL IN: reword the
example's comments about `strong_models` (around lines 78-92) the same way as the template's.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` (MODIFY)
```python
# Append below `test_shipped_template_has_two_retry_capable_strong_seats` (line 467).
def test_shipped_template_strong_plain_split():
    """FEAT-987 AC10: the shipped roster's strong seats are exactly the owner's list."""
    template_path = files("parrot.mcp") / "_toolkit_templates" / "sdd-coder.yaml"
    kwargs = yaml.safe_load(template_path.read_text())["sdd-coder"]["kwargs"]
    seats = [RosterSeat(**seat) for seat in kwargs["roster"]]
    policy = ComplexityPolicy(
        strong_models=tuple(StrongModelIdentity(**sm) for sm in kwargs["complexity"]["strong_models"])
    )

    strong = {seat.label for seat in eligible_seats(_assessment("complex"), seats, policy)}
    plain = {seat.label for seat in eligible_seats(_assessment("standard"), seats, policy)}

    assert strong == {"gpt-5.6-sol", "opus", "kimi-k3", "agy"}
    assert plain == {"qwen", "ergo", "minimax", "gemini", "codex-spark", "gpt-5.6-terra", "haiku", "sonnet"}
    assert next(seat.model for seat in seats if seat.label == "qwen") == "qwen.qwen3-coder-next"
```
**Why**: complete; no FILL IN. It relies on TASK-6211's rule for the `plain` set.

### FILL IN checklist
- [ ] `sdd-coder.yaml` comments — reworded; bounded by "strong seats serve complex/unknown only".
- [ ] `examples/sdd-coder-mcp.yaml` comments — same.

---

## Acceptance Criteria

- [ ] Template strong seats are exactly `gpt-5.6-sol`, `opus`, `kimi-k3`, `agy`; the other eight seats are plain
      (spec AC10).
- [ ] `qwen` is on `qwen.qwen3-coder-next` in both files; both have a `minimax` seat.
- [ ] `examples/sdd-coder-mcp.yaml` parses and every seat loads through `RosterSeat`.
- [ ] `test_shipped_template_has_two_retry_capable_strong_seats` still passes.
- [ ] All three validation commands pass.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`
- `pytest packages/ai-parrot/tests/mcp/test_toolkit_seed_install_metadata.py -q`
- `pytest packages/ai-parrot/tests/tools/test_optimizations_core.py -q`

---

## Test Specification

The test in the blueprint is the full specification.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug strong-only-seats --feature-id FEAT-987`).
2. Confirm TASK-6211 is `done` in `sdd/tasks/index/strong-only-seats.json`.
3. Verify the Codebase Contract (re-read both YAML files; line numbers may have moved).
4. Implement from the blueprint; complete every FILL IN marker.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the files this task lists.

---

## Completion Note

**Completed by**: sdd-worker (seat gpt-5.6-sol, backend codex, 1 attempt, 297.9s, tokens n/a)
**Date**: 2026-12-08
**Notes**: Implementation commit 126d86cfc2 (merge b9f32b7732) touches only the three declared files.
Merge-tier validation 272 passed (log artifact 463aa391be4b). Review artifact b645b9b35960, no corrections.
Closed with `close_task.sh`, not `task finalize`: the review was recorded after the TASK-6212 fix commit
c0cba4df39 reached HEAD, so finalize could not tie it to this task's own commit.

**Deviations from spec**: none
