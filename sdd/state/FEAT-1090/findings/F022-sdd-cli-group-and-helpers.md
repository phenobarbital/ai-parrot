---
id: F022
query_id: Q046
type: read
intent: "SDD CLI group and how it reaches scripts."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-117]
---

# F022 — parrot sdd CLI: imports the installer and launcher eagerly, dispatches helpers by module name

## Summary

`sdd/cli.py` (512 lines) defines the click group `sdd` (the attribute `parrot.cli` looks up). At import it pulls `InstallTargetError`, `install_root`, `require_primary_checkout` from core `parrot.launcher` and five names from `parrot.sdd.installer`. Helper verbs are dispatched by name: `_HELPER_PACKAGE = "parrot.sdd.scripts"` and `importlib.import_module(f"{_HELPER_PACKAGE}.{module}").main`. It also reaches core lazily (`parrot.mcp.toolkit_stale`) and imports `parrot.sdd.launch_cli` at the bottom of the module.

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 11-22
  symbol: `imports and _HELPER_PACKAGE`
  excerpt: |
    from parrot.launcher import InstallTargetError, install_root, require_primary_checkout
    from parrot.sdd.installer import (
        SUPPORTED_HOSTS,
        install_sdd_integration,
        remove_stale_sdd_files,
        sdd_status,
        uninstall_sdd_integration,
    )
    
    _HELPER_PACKAGE = "parrot.sdd.scripts"

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 49-58
  symbol: `_root`
  excerpt: |
        resolved = install_root(Path.cwd(), explicit=path_)
        try:
            return (require_primary_checkout(resolved) if write else resolved).root
        except InstallTargetError as exc:
            raise click.ClickException(str(exc)) from exc

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 71-73
  symbol: `sdd group`
  excerpt: |
    @click.group(name="sdd")
    def sdd() -> None:
        """Spec-Driven Development flow: install / uninstall / status, <noun> <verb>."""

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 169
  symbol: `deny rules import`
  excerpt: |
        from parrot.sdd.deny_rules import narrow_deny_rules, scan_deny_rules

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 250
  symbol: `toolkit_stale import`
  excerpt: |
            from parrot.mcp.toolkit_stale import remove_stale_mcp_entries

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 373
  symbol: `helper table row`
  excerpt: |
            **{v: ("sdd_meta", (v,), f"Document flow metadata: {v}") for v in ("parse", "taxonomy", "resolve-flow")},

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 456
  symbol: `helper dispatch`
  excerpt: |
            main = importlib.import_module(f"{_HELPER_PACKAGE}.{module}").main

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 479
  symbol: `lazy attr`
  excerpt: |
                self._real = getattr(importlib.import_module(module), attr)

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 499
  symbol: `launch_cli import`
  excerpt: |
    from parrot.sdd.launch_cli import launch as _launch  # noqa: E402  light: click only; parrot.flows loads inside

## Notes

- SDD -> core imports seen in this file: `parrot.launcher` (module level), `parrot.mcp.toolkit_stale` (lazy). These are the legitimate direction for the planned split.
- Lines 121-512 were seen only as grep hits (169, 244, 250, 295, 373, 456, 479, 499); the helper table structure around line 373 and the class around line 479 were not read in full.
- The helper table names script modules as bare strings (e.g. `"sdd_meta"`), resolved under `parrot.sdd.scripts`; the dotted prefix stays valid as long as the import name is unchanged.
