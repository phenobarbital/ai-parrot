---
id: F003
query_id: Q009, Q001
type: read + wiki_query
intent: "Read the roster module: backend vocabulary, credential probe per backend, validation of seat entries."
executed_at: 2026-12-04T11:42:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-003, FW-001]
---

# F003 — Roster seat contract: pure config, closed backend Literal, free model string, static probe

## Summary

**[FC-003]** `RosterSeat` requires `backend` for `kind: mcp` and forbids it for `kind: native`; `backend` is typed
`DevAgentBackend`, a closed `Literal` that already contains `nova` and `google_coding`; `model` is an
unvalidated `str`. `RosterProbe` decides availability statically: `nova` needs one of
`BEDROCK_MANTLE_API_KEY` / `AWS_NOVA_API_KEY`, `google_coding` needs the `agy` binary on PATH, `codex`
needs `codex`; an optional smoke call can then exercise `seat.model` and `fallback_model`. So adding an
Ergo seat on an existing backend is a YAML-only change — no Python change is needed for the roster to
accept it. An `agy` seat (`backend: google_coding`) is likewise already expressible.

**[FW-001]** A seat is a `RosterSeat` entry in `kwargs.roster`; `RosterProbe` decides availability statically
per backend: `nova` needs one of `BEDROCK_MANTLE_API_KEY` / `AWS_NOVA_API_KEY`, `google-compat`
a Gemini key, `codex` and `google_coding` only need their CLI (`codex`, `agy`) on PATH. Native
seats are always available. A new seat on the existing `nova` backend needs NO probe change;
only a new backend name would. An optional `smoke` function can reject a seat's model and switch
to `fallback_model`. (Covers Q001 + Q002; wiki page gives no line numbers — anchors below were
taken with one grep on the file.)

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`
  lines: 158-186
  symbol: `RosterSeat`
  excerpt: |
    165     label: str = Field(..., min_length=1, max_length=32)
    166     kind: SeatKind = "mcp"
    167     backend: Optional[DevAgentBackend] = None
    168     model: str = ""
    169     fallback_model: str = ""
    170     effort: Optional[SeatEffort] = None
    181         if self.kind == "mcp" and not self.backend:
    182             raise ValueError(f"RosterSeat {self.label!r}: backend is required when kind='mcp'")
  cited_by: FC-003

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py`
  lines: 430-432
  symbol: `DevAgentBackend`
  excerpt: |
    430 DevAgentBackend = Literal[
    431     "claude-code", "codex", "gemini", "nvidia", "grok", "zai", "moonshot", "google_coding", "nova", "google-compat"
    432 ]
  cited_by: FC-003

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`
  lines: 20-24
  symbol: `_KEY_RULES`
  excerpt: |
    20 _KEY_RULES: Dict[str, tuple[str, ...]] = {
    21     "nova": ("BEDROCK_MANTLE_API_KEY", "AWS_NOVA_API_KEY"),  # verified: mantle.py:110
    22     "google-compat": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    23 }
    24 _CLI_RULES: Dict[str, str] = {"codex": "codex", "google_coding": "agy"}
  cited_by: FC-003, FW-001

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`
  lines: 75-125
  symbol: `RosterProbe._probe_one`
  excerpt: |
    92         if backend in _KEY_RULES:
    93             keys = _KEY_RULES[backend]
    94             if not any(self._get(key) for key in keys):
    95                 static_available = False
    96                 reason = f"none of {', '.join(keys)} is configured"
    97         elif backend in _CLI_RULES:
    98             binary = _CLI_RULES[backend]
    99             if self._which(binary) is None:
  cited_by: FC-003

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/effort.py`
  lines: 13-19
  symbol: `EFFORT_FIELD_BY_BACKEND`
  excerpt: |
    13 EFFORT_FIELD_BY_BACKEND: Dict[str, str] = {
    14     "zai": "reasoning_effort",
    15     "moonshot": "reasoning_effort",
    16     "google-compat": "reasoning_effort",
    17     "google_coding": "effort",
    18     "codex": "reasoning_effort",
  cited_by: FC-003

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`
  lines: 27-100
  symbol: `RosterProbe`
  excerpt: |
    class RosterProbe:
        """Decides which configured seats are usable right now. Never raises."""
        def __init__(self, *, config_getter=conf.config.get, which=shutil.which,
                     smoke: Optional[SmokeFn] = None, smoke_timeout_s: int = 60) -> None:
  cited_by: FW-001

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`
  lines: 241-323
  symbol: `eligible_seats`
  excerpt: |
    def eligible_seats(assessment, seats, policy): Filter `seats` to those permitted for
    `assessment`'s classification (spec §2).
    class ChunkAssigner: Distinct-seat chunking with a rotating start index (spec G2).
        def retry_seat(self, failed_label, exclude): Next MCP seat after `failed_label` ...
  cited_by: FW-001

- path: `sdd/tasks/completed/TASK-3116-sdd-coder-roster.md`
  lines: n/a (wiki stub only)
  symbol: `TASK-3116`
  wiki: `file:sdd/tasks/completed/TASK-3116-sdd-coder-roster.md` (score 0.86)
  excerpt: |
    TASK-3116: Roster probe and distinct-seat chunk assigner
  cited_by: FW-001

## Notes

<!-- from FC-003 -->
- `nova` is absent from `EFFORT_FIELD_BY_BACKEND`: a seat `effort` on a nova seat is ignored with a
  WARNING. Consistent with the Ergo card ("fixed reasoning effort", no toggle) — nothing to add.
- Retry ladder skips `kind: native`; complex/unknown tasks only run on seats whose exact
  `(backend, model)` is in `complexity.strong_models` (FC-004). Whether Ergo should be a *strong* seat is a
  policy decision the code does not answer.

<!-- from FW-001 -->
- `google_coding` (agy) is already a recognised roster backend in `_CLI_RULES` — an agy seat with
  `model: gemini-4-hydrogen` is declarable as config.
- [cross-lane: type=read, intent=confirm in models.py whether RosterSeat.backend is a closed Literal and which backends it admits (nova, mantle, google_coding)]
