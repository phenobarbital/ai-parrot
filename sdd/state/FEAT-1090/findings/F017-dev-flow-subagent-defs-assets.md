---
id: F017
query_id: Q037
type: read
intent: "Same, dev_flow."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-108]
---

# F017 — dev_flow prompt loader reads sdd-ideation from parrot.sdd package data

## Summary

`flows/dev_flow/_subagent_defs.py` has its own `load_subagent_definition(name)` with a single valid name, `sdd-ideation`, read from `files("parrot.sdd") / "_assets" / "claude" / "agents" / "sdd-ideation.md"`. There is no core-local fallback copy and no guard for a missing `parrot.sdd`.

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_flow/_subagent_defs.py`
  lines: 18-23
  symbol: `module docstring`
  excerpt: |
    :func:`load_subagent_definition` reads the packaged SDD asset at
    ``parrot/sdd/_assets/claude/agents/<name>.md`` (FEAT-633 C2), generated
    from ``.claude/agents/sdd-ideation.md`` by
    ``scripts/sdd/check_asset_sync.py --write``. It is the only copy of the
    prompt and keeps working when ``ai-parrot`` is installed as a wheel
    outside the repo.

- path: `packages/ai-parrot/src/parrot/flows/dev_flow/_subagent_defs.py`
  lines: 28-30
  symbol: `_VALID_NAMES`
  excerpt: |
    from importlib.resources import files
    
    _VALID_NAMES: frozenset[str] = frozenset({"sdd-ideation"})

- path: `packages/ai-parrot/src/parrot/flows/dev_flow/_subagent_defs.py`
  lines: 64-87
  symbol: `load_subagent_definition`
  excerpt: |
        target = files("parrot.sdd") / "_assets" / "claude" / "agents" / f"{name}.md"
        text = target.read_text(encoding="utf-8")
        return _strip_frontmatter(text)

## Notes

- Lines 31-54 (a second copy of `_strip_frontmatter`) were not read.
- The docstring states that everything downstream of ideation is loaded by `dev_loop`'s loader (FC-107).
