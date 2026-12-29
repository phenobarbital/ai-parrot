# FEAT-950 TASK-5979 — AC18 first-shot evidence and waiver

AC18 asks for a first-shot report on a real client, with attempt-1 validity of interaction surfaces of at least 70 %,
before the `cross-filter` gate opens. The evidence below misses that threshold. This file records the evidence and the
waiver that lets the gate open anyway.

## Evidence (5 Dec 2026)
Command: `scripts/a2ui/measure_first_shot.py --features cross-filter,filterbar-v2`, on ai-parrot dev `c5adeb84` (gate
candidate) with the staging Gemini credential. For the 3.6-flash run, the script includes the truncation guard from
branch `fix/9fafd8af28a2-measure-first-shot-truncation` (`4ffca08cb7`). Prompt set hash: see the reports.

| Model | Interaction attempt-1 | Interaction within-3 | Overall attempt-1 | Truncated |
|---|---|---|---|---|
| `gemini-flash-latest` (client default; report-builder default `RB_ASSIST_MODEL=google`) | 2/10 (20 %) | 6/10 (60 %) | 26.7 % | n/a (no guard yet) |
| `gemini-3.6-flash` (the `pokemon_finance` agent's model) | 3/10 (30 %) | 6/10 (60 %) | 20 % | 0 |

The non-interaction control (`nested_grouped_table`) also scores low (0–2/5 attempt-1), so the shortfall is general
authoring quality of these models, not something specific to interactions.

Reports: fieldsync `artifacts/workers/first-shot-cross-filter-2026-12-05.json` and
`first-shot-cross-filter-gemini-3.6-flash-2026-12-05.json`.

## Why the gate opens anyway
- The renderer is ready: navigator-svelte FEAT-1075 is merged (TASK-5994 readiness, PR #2477). Interaction e2e passed
  13/13 in 3 consecutive runs.
- An invalid envelope is never shown: the catalog validator rejects it, the producer repairs it up to 3 attempts,
  and otherwise degrades to text.
- The goal is that hand- and Claude-authored reports (rebuilding the legacy dashboards) can use cross-filter now. The
  cheaper models' authoring quality is followed up separately: the guide revision (proposal pending) and
  `issue:9fafd8af28a2` (the producer does not retry a truncation).

## Sign-off
Signed off: the maintainers Rodriguez, 2026-12-05 — AC18 waived: cross-filter opens below the 70 % first-shot threshold (gemini-flash-latest 20 %, gemini-3.6-flash 30 %); authoring quality followed up separately (guide revision, issue:9fafd8af28a2)
