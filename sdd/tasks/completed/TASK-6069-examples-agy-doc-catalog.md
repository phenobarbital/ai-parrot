# TASK-6069: Example roster, AGY.md unattended entry point, google_coding catalog models

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6063, TASK-6068
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8, second part (G2, G3, AC-16). Operators learn the seats from `examples/sdd-coder-mcp.yaml` and
`docs/sdd/AGY.md`. Both Antigravity seats go into the example roster and into `complexity.strong_models` (owner
decision Q3), the documented `google_coding` effort range is corrected, and AGY.md documents guarded `google_coding`
attempts as a supported unattended entry point under the same hook preflight. The `google_coding` model list in
the catalog is refreshed from **`agy models`**, which the operator recorded in TASK-6063's Completion Note.

---

## Scope

**Ladder**: R6 · reuses `examples/sdd-coder-mcp.yaml` roster/strong_models blocks, `catalog.py` google_coding entry (`:280`), `docs/sdd/AGY.md` §4 (`:51`) · est. 20 LOC

- `examples/sdd-coder-mcp.yaml`: credential note for `google_antigravity` + `google_coding`; two roster seats;
  two `complexity.strong_models` entries; fix the `google_coding (low|medium|high)` effort comment to
  `google_coding (low|medium|high|xhigh|max)` and add `google_antigravity (thinking level; validated per model)`.
- `docs/sdd/AGY.md`: a short subsection documenting guarded `google_coding` sdd-coder attempts.
- `catalog.py`: `google_coding.models` from TASK-6063's `agy models` output; `test_catalog.py` assertion.

**NOT in scope**: the `google_antigravity` catalog entry (TASK-6068). Wiki pages (TASK-6073).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `examples/sdd-coder-mcp.yaml` | MODIFY | roster seats, strong_models, effort comment, credentials note |
| `docs/sdd/AGY.md` | MODIFY | guarded `google_coding` attempts subsection |
| `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` | MODIFY | `google_coding.models` refresh |
| `packages/ai-parrot/tests/flows/dev_loop/test_catalog.py` | MODIFY | refreshed-models assertion |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop import catalog   # used at tests/flows/dev_loop/test_catalog.py:64
```

### Existing Signatures to Use
```text
examples/sdd-coder-mcp.yaml
  :36-44   NOTE ON CREDENTIALS block (per-backend bullets)
  :58      "#   google_coding (low|medium|high), native seats (low|medium|high|xhigh|max, passed by"   (anchor, 1 occurrence)
  :64-70   roster: entries in flow style, e.g.
           - {label: gemini,      kind: mcp,    backend: google-compat, model: gemini-3.5-flash}
  :87-90   complexity:\n  strong_models:\n  - {canonical_model: gpt-5.6-terra, backend: codex, model: gpt-5.6-terra}
docs/sdd/AGY.md
  :51      "### 4. Approval semantics" (anchor, 1 occurrence); the section ends with the PARROT_ALLOW_DANGEROUS bullet
packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py
  :280-285 BackendInfo(id="google_coding", ..., models=("auto", "gemini-3.8-flash", "gemini-4-hydrogen", "gemini-4-neon"), ...)
GoogleCodingDispatchProfile.effort: Optional[Literal["low", "medium", "high", "xhigh", "max"]]  # models/google_coding.py:15
```

### Does NOT Exist
- ~~verified `agy` ids `gemini-4-carbon-medium`, `gemini-4-neon-medium`, `gemini-4-neon-high`~~ — (unverified —
  check before use): use ONLY ids that appear in TASK-6063's recorded `agy models` output
- ~~a `google_antigravity` roster seat in the example~~ — added here

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "examples/sdd-coder-mcp.yaml", "action": "MODIFY"},
    {"path": "docs/sdd/AGY.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_catalog.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py#BackendInfo"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Strong-model entries (owner decision Q3): `{canonical_model: gemini-4-neon, backend: google_antigravity, model:
  gemini-4-neon}` and `{canonical_model: gemini-4-neon, backend: google_coding, model: <the agy id for Neon high>}`.
  If `agy models` lists no Neon-high variant, use the Neon id it lists and say so in the Completion Note — never
  write an id that `agy models` did not print.
- Roster seats must match the strong_models `(backend, model)` pairs (matching is by pair, not by label).
- Adding to `strong_models` changes `policy_sha256` once — the example's own comment already says so.
- AGY.md subsection: guarded `google_coding` attempts run `agy --dangerously-skip-permissions` with
  `PARROT_SDD_AGY_UNATTENDED=1`, refuse to start without a current, runnable hook **in the attempt checkout**
  (`parrot sdd install --host google`), and refuse the community snap.

---

## Implementation Blueprint

### Steps (in order)
1. Read TASK-6063's Completion Note (`sdd/tasks/completed/TASK-6063-*.md`) for the `agy models` output.
2. Edit the YAML, the doc, the catalog tuple; add the test assertion.

### `examples/sdd-coder-mcp.yaml` (MODIFY)
```yaml
# NOTE ON CREDENTIALS — append two bullets after the `codex` bullet:
#     - `google_antigravity` (Antigravity managed agent, remote sandbox): GEMINI_API_KEY or
#       GOOGLE_API_KEY (navconfig env/.env).
#     - `google_coding` (agy CLI): the official agy login; the probe refuses the community snap and
#       every attempt refuses to start without the managed hook in its checkout.
# effort comment (occurrences: 1 — grep -c 'google_coding (low|medium|high)' examples/sdd-coder-mcp.yaml):
#   replace `google_coding (low|medium|high)` with `google_coding (low|medium|high|xhigh|max), google_antigravity
#   (thinking level, validated per model)`
# roster — append:
        - {label: antigravity, kind: mcp,    backend: google_antigravity, model: gemini-4-neon}
        - {label: agy,         kind: mcp,    backend: google_coding,      model: FILL-IN-agy-neon-id}
# complexity.strong_models — append:
          - {canonical_model: gemini-4-neon, backend: google_antigravity, model: gemini-4-neon}
          - {canonical_model: gemini-4-neon, backend: google_coding, model: FILL-IN-agy-neon-id}
```
(`FILL-IN-agy-neon-id` = the id from `agy models`; both occurrences identical.)

### `docs/sdd/AGY.md` (MODIFY)
```markdown
<!-- AFTER the last bullet of `### 4. Approval semantics` (AGY.md:51 section) -->
#### Guarded `google_coding` sdd-coder attempts

<!-- FILL IN: 4–6 lines per "Key Constraints"; name `parrot sdd install --host google` as the remedy and
     `PARROT_SDD_AGY_UNATTENDED=1` as the mode; link to wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md -->
```

### `packages/ai-parrot/tests/flows/dev_loop/test_catalog.py` (MODIFY — append)
```python
def test_google_coding_models_refreshed() -> None:
    from parrot.flows.dev_loop import catalog

    backend = catalog.get_backend("google_coding")
    assert backend is not None and backend.models[0] == "auto"
    # FILL IN: assert the agy Neon id used in the example is in backend.models
```

### FILL IN checklist
- [ ] agy ids from TASK-6063's note (catalog tuple, example ×2, test)
- [ ] AGY.md subsection text

---

## Acceptance Criteria

- [ ] AC-16: the example shows both seats in the roster and in `complexity.strong_models`, and the corrected
      `google_coding` effort range; AGY.md documents guarded `google_coding` attempts under the hook preflight
- [ ] Every `agy` id written appears in the recorded `agy models` output
- [ ] The example still parses as YAML (`python -c "import yaml,sys;yaml.safe_load(open(sys.argv[1]))" examples/sdd-coder-mcp.yaml`)
- [ ] `python scripts/sdd/check_asset_sync.py` (check mode) still passes. `docs/sdd/AGY.md` is listed in
      `PACKAGED_ONLY` (`scripts/sdd/check_asset_sync.py:61`): its packaged twin
      `packages/ai-parrot/src/parrot/sdd/_assets/sdd/AGY.md` is hand-maintained and is NOT in this task's file list —
      do not edit it; if it should carry the same subsection, record that as a follow-up in the Completion Note

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_catalog.py -q`

---

## Test Specification

`test_google_coding_models_refreshed`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Confirm TASK-6063 and TASK-6068 are `done`.
3. Implement from the blueprint, complete every `# FILL IN:`.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`; commit only the listed files.
5. Close with `parrot sdd task close TASK-6069 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6069
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: 345738ea0bc54a1acd3334a90e3ad65e8c7588ce
- Closed at (UTC): 2026-12-05T01:26:11+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 250.8s · Tokens: n/a |
