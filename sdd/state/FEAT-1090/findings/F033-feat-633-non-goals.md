---
id: F033
query_id: Q059
type: read
intent: "FEAT-633 Non-Goals to supersede."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-130]
---

# F033 — FEAT-633 spec: a satellite SDD package is an explicit Non-Goal and a "Does NOT Exist" contract entry

## Summary

`sdd/specs/parrot-installer.spec.md` (FEAT-633) rules out the planned shape in two places. The Non-Goals section says "No `ai-parrot-sdd` satellite package, no `sdd` console binary, no manifest/symlink machinery — FEAT-583's design is rejected (owner, 2026-10-05)". The "Does NOT Exist (Anti-Hallucination)" list says `packages/ai-parrot-sdd/`, `parrot_sdd` and an `sdd` console script were never implemented, are rejected, and "never create these".

## Citations

- path: `sdd/specs/parrot-installer.spec.md`
  lines: 148-153
  symbol: `Non-Goals`
  excerpt: |
    ### Non-Goals (explicitly out of scope)
    
    - No `ai-parrot-sdd` satellite package, no `sdd` console binary, no manifest/symlink
      machinery — FEAT-583's design is rejected (owner, 2026-10-05). *[rev 0.2 C4]*
      "manifest machinery" means FEAT-583's packaging manifest and symlinks; the committed
      install receipt `sdd/.sdd-installed.json` (M6) is a different mechanism and is in scope.

- path: `sdd/specs/parrot-installer.spec.md`
  lines: 138-140
  symbol: `helpers goal`
  excerpt: |
      helpers migrate to `parrot.sdd.scripts`, invoked as `parrot sdd run <name>` so they run
      in the venv the launcher resolved, never in whatever `python` is first on PATH [rev 0.2 Q1];
      `.claude/` stays authoritative with a CI byte-equality sync check.

- path: `sdd/specs/parrot-installer.spec.md`
  lines: 154-161
  symbol: `other Non-Goals`
  excerpt: |
    - No generated `sdd/CONFIG.md`: the per-repo configuration is the single committed
      `sdd/config.json`, read directly by the shipped commands *[rev 0.2 C6]*.
    - No shipped code rulebook *[rev 0.2 C10]*: `codebase-conventions.md` is ai-parrot's and
      stays a repo file; adopters get a `sdd/CONVENTIONS.md` seed they own.

- path: `sdd/specs/parrot-installer.spec.md`
  lines: 1591
  symbol: `Does NOT Exist entry`
  excerpt: |
    - ~~`packages/ai-parrot-sdd/`, `parrot_sdd`, an `sdd` console script~~ — FEAT-583 was never implemented AND is rejected; never create these.

- path: `sdd/specs/parrot-installer.spec.md`
  lines: 1594-1596
  symbol: `Does NOT Exist (new in M6)`
  excerpt: |
    - ~~`parrot.sdd` package or `scripts/sdd/check_asset_sync.py`~~ — new in M6.
    - ~~`parrot/sdd/config.py`, `sdd/config.json`, `sdd/.sdd-installed.json`, `sdd/CONVENTIONS.md`,

## Notes

- The rejected names are `ai-parrot-sdd` (distribution), `parrot_sdd` (top-level import name) and an `sdd` console binary. The run's goal uses a different distribution name (`parrot-sdd`), keeps the import name `parrot.sdd`, and this lane saw no plan for a separate console script; the Non-Goal text still says "no ... satellite package" in general terms.
- The rejection is attributed to the owner and dated 2026-10-05, tagged rev 0.2 C4.
- Only lines 138-162 and 1583-1597 of the 1,826-line spec were read.
- [cross-lane: type=git_log, intent=FEAT-583 history and the rev 0.2 C4 decision record — the reasons given for rejecting a satellite SDD package]
