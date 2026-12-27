---
id: F019
query_id: Q041
type: read
intent: "Ledger sdd_meta module-level import."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-112]
---

# F019 — ledger/sdd_meta.py (flow frontmatter parser) hard-imports four names from parrot.sdd.config

## Summary

`knowledge/wiki/ledger/sdd_meta.py` — described in its own docstring as "the single source of truth" for SDD flow-type frontmatter — lives in core's wiki ledger package and imports `SddConfig`, `find_repo_root`, `load_sdd_config`, `worktree_root_setting` from `parrot.sdd.config` at module level, with no guard. It also carries SDD policy constants (`KNOWN_BRANCHES`, `DEFAULT_FEATURE_BASE`, `DEFAULT_HOTFIX_BASE`, `WORK_KIND_FLOW`, `KNOWN_PROJECTS`).

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: 1-11
  symbol: `module docstring`
  excerpt: |
    """SDD flow-type frontmatter parser shared across SDD commands and agents.
    
    This module is the single source of truth for reading and emitting the
    YAML frontmatter block that brainstorm/proposal/spec documents carry to
    declare their SDD flow type and base branch.

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: 20-23
  symbol: `imports`
  excerpt: |
    import yaml
    from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator
    
    from parrot.sdd.config import SddConfig, find_repo_root, load_sdd_config, worktree_root_setting

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: 32-46
  symbol: `KNOWN_BRANCHES / WORK_KIND_FLOW`
  excerpt: |
    KNOWN_BRANCHES: frozenset[str] = frozenset({"main", "staging", "dev"})
    DEFAULT_FEATURE_BASE: str = "dev"
    DEFAULT_HOTFIX_BASE: str = "main"

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: 52-60
  symbol: `KNOWN_PROJECTS`
  excerpt: |
    KNOWN_PROJECTS: frozenset[str] = frozenset(
        {
            "ai-parrot",
            "ai-parrot-advisors",
            "ai-parrot-client-amazon",

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: 125-129
  symbol: `_config_for`
  excerpt: |
    def _config_for(doc_path: Path | None, config: SddConfig | None) -> SddConfig:
        return load_sdd_config(find_repo_root(doc_path.parent) if doc_path is not None else None)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: 169
  symbol: `parse`
  excerpt: |
    def parse(doc_path: Path, *, config: SddConfig | None = None) -> FlowMeta:

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: 296
  symbol: `parse_taxonomy`
  excerpt: |
    def parse_taxonomy(doc_path: Path, *, config: SddConfig | None = None) -> DocTaxonomy:

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py`
  lines: 448
  symbol: `worktree path`
  excerpt: |
        path = f"{worktree_root_setting()}/{name}"

## Notes

- `KNOWN_PROJECTS` is a hand-kept set of `packages/<dist>` directory names ("Soft vocabulary", line 51); lines 61 onward of the set were not read, so whether it would need a `parrot-sdd` entry was not verified beyond the comment that every `packages/<dist>` name belongs in it.
- The SDD CLI reaches this file as helper `sdd_meta` under `_HELPER_PACKAGE = "parrot.sdd.scripts"` (`parrot/sdd/cli.py` line 373, FC-117), and the worktree rule cites `parrot.sdd.scripts.sdd_meta.plan_worktree`; the relationship between that script and this ledger module was not read.
- Lines 113, 169, 296, 325 and 448 were seen as grep hits only.
- [cross-lane: type=git_log, intent=why the SDD flow-metadata parser lives under parrot/knowledge/wiki/ledger/ and whether parrot/sdd/scripts/sdd_meta.py is a shim over it]
