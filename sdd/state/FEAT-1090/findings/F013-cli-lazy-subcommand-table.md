---
id: F013
query_id: Q032
type: read
intent: "Subcommand table and lazy dispatch."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-103]
---

# F013 — parrot CLI: static dict of lazy subcommands, sdd is one hard-coded row

## Summary

`parrot.cli.cli` is a `LazyGroup` whose subcommands come from a module-level dict literal `cli._lazy_commands` (name -> dotted module path) and a second dict `cli._lazy_extras` (name -> install hint). `"sdd": "parrot.sdd.cli"` is one row of that literal; it has no `_lazy_extras` entry. There is no entry-point or registration API: other distributions' commands (`formdesigner`, `manuals`, `jiratoolkit`, `e2e`, `serve`, `finance`) are also named here in core. A missing target module is already handled: `get_command` raises a `ClickException`, and `--help`/completion list the command as "(unavailable)".

## Citations

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 19-35
  symbol: `LazyGroup.__init__`
  excerpt: |
            self._lazy_commands: dict[str, str] = {}
            self._lazy_extras: dict[str, str] = {}

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 48-69
  symbol: `LazyGroup._is_missing_target`
  excerpt: |
            failed = getattr(exc, "name", None)
            if not failed:
                return False
            return failed == module_path or module_path.startswith(f"{failed}.")

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 71-100
  symbol: `LazyGroup.get_command`
  excerpt: |
            module_path = self._lazy_commands[cmd_name]
            try:
                mod = importlib.import_module(module_path)
            except ImportError as exc:
                hint = self._lazy_extras.get(cmd_name)
                if hint and self._is_missing_target(module_path, exc):
                    message = f"'parrot {cmd_name}' requires {hint}"

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 99-100
  symbol: `attribute lookup`
  excerpt: |
            attr_name = cmd_name.replace("-", "_")
            return getattr(mod, attr_name, None) or getattr(mod, cmd_name, None)

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 132-161
  symbol: `LazyGroup.format_commands`
  excerpt: |
                except click.ClickException as exc:
                    rows.append((name, None, f"(unavailable) {exc.format_message()}"))
                    continue

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 170-219
  symbol: `cli._lazy_commands`
  excerpt: |
        # FEAT-633 — SDD flow installer (parrot sdd install|uninstall|status|run).
        "sdd": "parrot.sdd.cli",
        # FEAT-601 — Procedure Graph manuals CLI, ships in ai-parrot-tools.
        "manuals": "parrot_tools.procedures.cli",

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 183-184
  symbol: `formdesigner row`
  excerpt: |
        # FEAT-650 — FormDesigner dialect tools, ships in parrot-formdesigner.
        "formdesigner": "parrot_formdesigner.cli",

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 221-236
  symbol: `cli._lazy_extras`
  excerpt: |
    _E2E_INSTALL_HINT = "ai-parrot-server: pip install ai-parrot-server"
        "formdesigner": "parrot-formdesigner: pip install parrot-formdesigner[ai-parrot]",

## Notes

- Line 194 is the only `parrot.sdd` reference in this file.
- The resolved module must expose an attribute named after the command (`sdd`); `parrot/sdd/cli.py` defines `sdd` at line 71 (FC-117).
- Without a `_lazy_extras` row, a missing `parrot.sdd.cli` produces the generic message "'parrot sdd' is unavailable: could not import ..." (lines 94-97).
- The existing precedent for a command shipped by another distribution is a core-side row plus a hint row, not registration by the satellite.
