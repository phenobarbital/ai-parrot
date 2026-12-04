---
id: FW-001
query_id: Q001
type: wiki_query
intent: "Orient: how a roster seat is declared, probed and admitted in sdd-coder."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-001 — Roster seat contract: pure config, probed by backend key/CLI rules

## Summary

A seat is a `RosterSeat` entry in `kwargs.roster`; `RosterProbe` decides availability statically
per backend: `nova` needs one of `BEDROCK_MANTLE_API_KEY` / `AWS_NOVA_API_KEY`, `google-compat`
a Gemini key, `codex` and `google_coding` only need their CLI (`codex`, `agy`) on PATH. Native
seats are always available. A new seat on the existing `nova` backend needs NO probe change;
only a new backend name would. An optional `smoke` function can reject a seat's model and switch
to `fallback_model`. (Covers Q001 + Q002; wiki page gives no line numbers — anchors below were
taken with one grep on the file.)

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`
  lines: 20-24
  symbol: `_KEY_RULES`
  wiki: `file:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` (page; Q001 hit TASK-3116 score 0.86)
  excerpt: |
    _KEY_RULES: Dict[str, tuple[str, ...]] = {
        "nova": ("BEDROCK_MANTLE_API_KEY", "AWS_NOVA_API_KEY"),  # verified: mantle.py:110
        "google-compat": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    }
    _CLI_RULES: Dict[str, str] = {"codex": "codex", "google_coding": "agy"}

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`
  lines: 27-100
  symbol: `RosterProbe`
  excerpt: |
    class RosterProbe:
        """Decides which configured seats are usable right now. Never raises."""
        def __init__(self, *, config_getter=conf.config.get, which=shutil.which,
                     smoke: Optional[SmokeFn] = None, smoke_timeout_s: int = 60) -> None:

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`
  lines: 241-323
  symbol: `eligible_seats`
  excerpt: |
    def eligible_seats(assessment, seats, policy): Filter `seats` to those permitted for
    `assessment`'s classification (spec §2).
    class ChunkAssigner: Distinct-seat chunking with a rotating start index (spec G2).
        def retry_seat(self, failed_label, exclude): Next MCP seat after `failed_label` ...

- path: `sdd/tasks/completed/TASK-3116-sdd-coder-roster.md`
  lines: n/a (wiki stub only)
  symbol: `TASK-3116`
  wiki: `file:sdd/tasks/completed/TASK-3116-sdd-coder-roster.md` (score 0.86)
  excerpt: |
    TASK-3116: Roster probe and distinct-seat chunk assigner

## Notes

- `google_coding` (agy) is already a recognised roster backend in `_CLI_RULES` — an agy seat with
  `model: gemini-4-hydrogen` is declarable as config.
- [cross-lane: type=read, intent=confirm in models.py whether RosterSeat.backend is a closed Literal and which backends it admits (nova, mantle, google_coding)]
