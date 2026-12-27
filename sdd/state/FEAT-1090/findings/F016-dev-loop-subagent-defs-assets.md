---
id: F016
query_id: Q036
type: read
intent: "Agent prompt loading from SDD assets."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-107]
---

# F016 — dev_loop prompt loader reads parrot.sdd package data by importlib.resources

## Summary

`load_subagent_definition(name, *, host="claude")` returns an agent prompt body with frontmatter stripped. For seven of the eight names it reads `files("parrot.sdd") / "_assets" / "claude" / "agents" / "<name>.md"`; for `host="google"` it reads `files("parrot.sdd") / "_assets" / "agents" / "agents" / <name> / "agent.md"`. Only `sdd-codereview` is read from core's own `parrot.flows.dev_loop/_subagent_data/`. There is no fallback: `files("parrot.sdd")` raises ModuleNotFoundError when the package is absent, and the docstring classes a missing file as a packaging error.

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py`
  lines: 24-31
  symbol: `module docstring`
  excerpt: |
    ``load_subagent_definition`` reads the packaged SDD asset at
    ``parrot/sdd/_assets/claude/agents/<name>.md`` (FEAT-633 C2) — the ONLY
    copy of every prompt that Claude Code also loads from ``.claude/agents/``.
    That asset is generated from ``.claude/agents/`` by
    ``scripts/sdd/check_asset_sync.py --write`` and gated in CI, so it keeps
    working when ``ai-parrot`` is installed as a wheel outside the repo.

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py`
  lines: 41-48
  symbol: `imports`
  excerpt: |
    from importlib.resources import files
    from typing import Literal
    
    from parrot.flows.conventions import (  # FEAT-553 re-export; the loader lives in a stdlib-only leaf module
        CODER_RULE_NAMES,
        CONVENTIONS_PREAMBLE,
        load_project_conventions,
    )

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py`
  lines: 50-64
  symbol: `_VALID_NAMES / _CORE_ONLY`
  excerpt: |
    #: No ``.claude/agents/`` twin — stays in ``_subagent_data/`` (FEAT-633 C2).
    _CORE_ONLY: frozenset[str] = frozenset({"sdd-codereview"})

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py`
  lines: 112-125
  symbol: `load_subagent_definition`
  excerpt: |
        if host == "google":
            target = files("parrot.sdd") / "_assets" / "agents" / "agents" / name / "agent.md"
            if not target.is_file():
                raise FileNotFoundError(f"no Antigravity prompt is packaged for subagent {name!r}")
            return _strip_frontmatter(target.read_text(encoding="utf-8"))
        if name in _CORE_ONLY:
            target = files("parrot.flows.dev_loop") / "_subagent_data" / f"{name}.md"
        else:
            target = files("parrot.sdd") / "_assets" / "claude" / "agents" / f"{name}.md"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py`
  lines: 128
  symbol: `__all__`
  excerpt: |
    __all__ = ["load_subagent_definition", "load_project_conventions", "CODER_RULE_NAMES", "CONVENTIONS_PREAMBLE"]

## Notes

- Names served from SDD assets: `sdd-research`, `sdd-worker`, `sdd-qa`, `sdd-secondopinion`, `sdd-planner`, `sdd-feedback`, `sdd-coder`.
- The dependency is on package data, not on a Python symbol: core needs the path layout `_assets/claude/agents/*.md` and `_assets/agents/agents/*/agent.md` to exist inside whatever distribution provides `parrot.sdd`.
- The core wheel declares `"parrot.flows.dev_loop" = ["_subagent_data/*.md"]` for the one core-only prompt (FC-119).
- The docstring calls the SDD asset "the ONLY copy" of each prompt.
