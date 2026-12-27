---
id: F042
query_id: Q001
type: wiki_query
intent: "Orient: the SDD installer and its packaged assets."
executed_at: 2026-12-27T13:52:35Z
duration_ms: 2522
parent_id: null
depth: 0
lane_ids: [FW-001]
---

# F042 — SDD installer and packaged assets as recorded in the wiki

## Summary

The graph records `parrot/sdd/installer.py` as the module that deploys the packaged tree `parrot/sdd/_assets/` into a repository; it locates the tree with `importlib.resources.files("parrot.sdd") / "_assets"` and fails with a message that names "broken ai-parrot install" when `manifest.json` is absent. The installer stamps its receipt (`sdd/.sdd-installed.json`) "with the running ai-parrot version" (`_package_version`), and imports `parrot.launcher` and `parrot.mcp.portability` at module level. The user docs state that the SDD flow "is not a component: it ships with the base runtime", that the managed runtime is `ai-parrot` plus `ai-parrot-tools` at the same version, and that helpers run as `parrot sdd <noun> <verb>`, never `python -m`. `parrot/sdd/__init__.py` is recorded as docstring-only ("Intentionally import-free").

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 211-228
  symbol: `_assets_root`, `load_manifest` (wiki id `sym:packages/ai-parrot/src/parrot/sdd/installer.py#load_manifest`, score=1.00)
  excerpt: |
    def _assets_root() -> Traversable:
        return resources.files("parrot.sdd") / "_assets"
    ...
    path = _assets_root() / "manifest.json"
    if not path.is_file():
        raise RuntimeError("parrot/sdd/_assets/manifest.json is missing — broken ai-parrot install")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        raise RuntimeError(f"unsupported SDD asset manifest schema_version ...")

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 26-45
  symbol: module imports (wiki id `file:packages/ai-parrot/src/parrot/sdd/installer.py`, followed from the Q001 hit)
  excerpt: |
    from importlib import metadata, resources
    from pydantic import BaseModel
    from parrot.launcher import managed_launcher_on_path, script_path
    from parrot.mcp.portability import project_venv_active
    from parrot.sdd.audit import EXTERNAL_TOOL_RE, missing_tools, scan_paths  # TASK-4070
    MANIFEST_SCHEMA_VERSION = 1

- path: `packages/ai-parrot/src/parrot/sdd/__init__.py`
  lines: 1-5
  symbol: module docstring (wiki id `file:packages/ai-parrot/src/parrot/sdd/__init__.py`)
  excerpt: |
    """SDD (Spec-Driven Development) flow support shipped inside ai-parrot (FEAT-633).

    Subpackages/modules: ``audit`` (asset assumption scanner), ``scripts`` (helpers invocable as
    ``python -m parrot.sdd.scripts.<name>``). Intentionally import-free: keep this file docstring-only.
    """

- path: `wiki/operations/install/global-runtime.md`
  lines: 190-198
  symbol: "Components and toolkits"
  excerpt: |
    | `bounded-source`, `lsp`, `targeted-writer` | `ai-parrot-tools`, already part of the base runtime: nothing to add |
    | `database-query`, `memory`, `sdd-coder` | nothing: they run on the core package |

    The SDD flow is not a component: it ships with the base runtime and is enabled per repository with
    `parrot sdd install` (next sections).

- path: `wiki/operations/install/global-runtime.md`
  lines: 272-280
  symbol: "The SDD flow in any repository"
  excerpt: |
    - Helpers run as `parrot sdd <noun> <verb>`, never `python -m ...`: in a global-only install the repo's `python`
      cannot import parrot.
    - `sdd/.sdd-installed.json` records every file parrot wrote with its hash. `parrot sdd status` reports each
      asset as `missing | current | outdated | edited | foreign`, and seeds as `seed-present | missing`.
    - Upgrade rule: every SDD file the package ships is replaced with the packaged copy — untouched (`outdated`),
      `edited`, and `foreign` (present but not in the receipt) alike.

- path: `wiki/operations/install/global-runtime.md`
  lines: 9-12
  symbol: managed runtime contents
  excerpt: |
    `--global` installs AI-Parrot once per machine under `~/.parrot` (or `$PARROT_HOME`): a `uv` to manage it
    ..., a uv-managed Python 3.12, `~/.parrot/venv` (`ai-parrot` plus `ai-parrot-tools` at the same version, which
    `wikitoolkit mcp` needs) and `parrot` / `wikitoolkit` / `bookstore` on PATH.

- path: `wiki/operations/install/global-runtime.md`
  lines: 154-166
  symbol: `parrot self doctor` / `parrot self update`
  excerpt: |
    target that venv: entry points, `parrot_tools.wiki` and the version lockstep are probed there, ...
    - `self update` upgrades `ai-parrot` and `ai-parrot-tools` together in the managed venv; `--version` pins an
      exact release.

- path: `docs/getting-started.md`
  lines: 418-442
  symbol: "Use the SDD flow in your repo"
  excerpt: |
    parrot sdd install --host claude --dry-run   # preview: write / skip / upgrade per file; changes nothing
    parrot sdd install --host claude             # deploy commands, skills, helpers and seeds
    parrot self doctor --sdd                     # origin, base branch, ledger, worktrees ignore, gh, jq, python3, host CLIs
    parrot sdd status                            # missing | current | outdated | edited | foreign

## Notes

- The installer outline (wiki page) also lists `_package_version` / `_save_receipt` ("stamped with the running ai-parrot version"), `guard_hook_command`, `dangerous_hook_command`, `coder_gate_hook_commands`, `_install_experience_hooks`: the hook commands the installer writes are `parrot sdd ...` console-script lines (bare or baked to a venv).
- Documented constraints that touch a move: (1) error text and receipt name the distribution `ai-parrot`; (2) docs say the SDD flow ships with the base runtime, which the installer builds from `ai-parrot` + `ai-parrot-tools` only, version-locked, and `self update` upgrades exactly those two; (3) `<!-- verify: cli-verb=sdd ... -->` markers in `wiki/operations/install/global-runtime.md` (245-256) and `docs/getting-started.md` (420-427) tie the docs to the CLI surface.
- Docs also record that `sdd-coder` "run[s] on the core package" (global-runtime.md:195).
- [cross-lane: type=grep, intent=every literal "ai-parrot" distribution name inside parrot/sdd (installer._package_version, error messages, receipt stamp) and in parrot/self_ install/update/doctor lockstep code]
- [cross-lane: type=read, intent=how packages/ai-parrot/pyproject.toml declares package-data for parrot/sdd/_assets (the wiki page of pyproject shows no _assets/package-data line in its indexed excerpt)]
