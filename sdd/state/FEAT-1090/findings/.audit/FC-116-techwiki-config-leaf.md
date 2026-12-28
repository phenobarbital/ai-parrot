---
id: FC-116
query_id: Q045
type: read
intent: "Techwiki settings embedded in SddConfig."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-116 — techwiki/config.py is a pydantic-only leaf that SddConfig embeds as a field type

## Summary

`sdd/techwiki/config.py` (57 lines) defines `TechwikiPackage`, `TechwikiConfig` (both `extra="forbid"`) and `load_techwiki_config(root)`. Its imports are stdlib plus pydantic; it imports nothing from `parrot`. `SddConfig.techwiki: TechwikiConfig | None` makes `parrot.sdd.config` import this module at load time, so any place that hosts `SddConfig` needs `TechwikiConfig` (or the field's type) importable.

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/config.py`
  lines: 3-11
  symbol: `imports`
  excerpt: |
    from __future__ import annotations
    
    import json
    import logging
    from pathlib import Path
    
    from pydantic import BaseModel, ConfigDict
    
    logger = logging.getLogger(__name__)

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/config.py`
  lines: 14-21
  symbol: `TechwikiPackage`
  excerpt: |
    class TechwikiPackage(BaseModel):
        model_config = ConfigDict(extra="forbid")
    
        dist: str
        src: str
        roots: list[str]

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/config.py`
  lines: 24-37
  symbol: `TechwikiConfig`
  excerpt: |
        source_dir: str = "wiki"
        index_file: str = "wiki/_index.yaml"
        packages: list[TechwikiPackage] = []
        include_adrs: list[str] = ["docs/decisions/**/*.md"]
        adr_section: str = "Decisions"
        reference_section: str = "API Reference"
        site_url: str | None = None
        source_url: str | None = None
        exclude: list[str] = []

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/config.py`
  lines: 40-57
  symbol: `load_techwiki_config`
  excerpt: |
        config_path = root / "sdd" / "config.json"
        if not config_path.exists():
            return TechwikiConfig()
        data = json.loads(config_path.read_text(encoding="utf-8"))
        raw = data.get("techwiki")

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 16
  symbol: `TechwikiConfig import`
  excerpt: |
    from parrot.sdd.techwiki.config import TechwikiConfig

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 120
  symbol: `SddConfig.techwiki`
  excerpt: |
        techwiki: TechwikiConfig | None = None

## Notes

- `load_techwiki_config` re-reads `sdd/config.json` on its own (hard-coded path), independently of `load_sdd_config`.
- Importing `parrot.sdd.techwiki.config` executes `parrot/sdd/techwiki/__init__.py` first; that file was not read, so what it pulls in is unverified.
- The core wheel ships `techwiki/templates/*.j2` as `parrot.sdd` package data (FC-119).
