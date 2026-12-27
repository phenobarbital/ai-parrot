---
id: FC-007
query_id: Q016
type: grep
intent: "importlib.resources consumers of SDD assets and techwiki templates."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
---

# FC-007 — importlib.resources and path consumers of SDD assets and techwiki templates

## Summary

59 lines match in `packages/ai-parrot/src/parrot` (excluding the `_assets` tree itself); most are unrelated `_assets_dir` bot attributes. SDD-asset consumers are: inside SDD, `installer._assets_root()` (`resources.files("parrot.sdd") / "_assets"`) and three techwiki template loads via `importlib.resources.files("parrot.sdd.techwiki")`; in core, three `files("parrot.sdd") / "_assets" / ...` reads in the two `_subagent_defs.py` modules. Two SDD modules bypass importlib.resources: `scripts/procedure.py` derives the commands dir from `__file__`, and `stale.py` hard-codes the monorepo path of `manifest.json`. Wheel inclusion is declared in core's `pyproject.toml` under `[tool.setuptools.package-data]` key `"parrot.sdd"` (18 patterns) plus `MANIFEST.in`.

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 1, 211-224, 1104, 1751
  symbol: `_assets_root`
  excerpt: |
    """Deploy the packaged SDD flow (``parrot/sdd/_assets/``) into a repository (FEAT-633 M6, rev 0.2).
    def _assets_root() -> Traversable:
        return resources.files("parrot.sdd") / "_assets"
        path = _assets_root() / "manifest.json"
            raise RuntimeError("parrot/sdd/_assets/manifest.json is missing — broken ai-parrot install")
        payload = (_assets_root() / entry["source"]).read_bytes()
                seed = (_assets_root() / "sdd" / "CONVENTIONS.md").read_text(encoding="utf-8")

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/api.py`
  lines: 586, 677
  symbol: template loads
  excerpt: |
            template_path = importlib.resources.files("parrot.sdd.techwiki").joinpath("templates/package.md.j2")
        template_path = importlib.resources.files("parrot.sdd.techwiki").joinpath("templates/module.md.j2")

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/bundle.py`
  lines: 360
  symbol: template load
  excerpt: |
        path = importlib.resources.files("parrot.sdd.techwiki").joinpath(f"templates/{name}")

- path: `packages/ai-parrot/src/parrot/sdd/scripts/procedure.py`
  lines: 24
  symbol: `COMMANDS_DIR`
  excerpt: |
    COMMANDS_DIR = Path(__file__).resolve().parent.parent / "_assets" / "claude" / "commands"

- path: `packages/ai-parrot/src/parrot/sdd/stale.py`
  lines: 68
  symbol: `SOURCE_CHECKOUT_MARKER`
  excerpt: |
    SOURCE_CHECKOUT_MARKER = Path("packages/ai-parrot/src/parrot/sdd/_assets/manifest.json")

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py`
  lines: 25, 100, 115, 123
  symbol: core consumer of packaged agent definitions
  excerpt: |
    ``parrot/sdd/_assets/claude/agents/<name>.md`` (FEAT-633 C2) — the ONLY
            target = files("parrot.sdd") / "_assets" / "agents" / "agents" / name / "agent.md"
            target = files("parrot.sdd") / "_assets" / "claude" / "agents" / f"{name}.md"

- path: `packages/ai-parrot/src/parrot/flows/dev_flow/_subagent_defs.py`
  lines: 19, 85
  symbol: core consumer of packaged agent definitions
  excerpt: |
    ``parrot/sdd/_assets/claude/agents/<name>.md`` (FEAT-633 C2), generated
        target = files("parrot.sdd") / "_assets" / "claude" / "agents" / f"{name}.md"

- path: `packages/ai-parrot/pyproject.toml`
  lines: 1035-1058
  symbol: `[tool.setuptools.package-data]` → `"parrot.sdd"`
  excerpt: |
    # FEAT-633: packaged SDD flow assets deployed by `parrot sdd install`, read via importlib.resources.
    # Explicit per-subdir patterns (one per _assets/ subtree); test_check_asset_sync asserts they cover
    # every manifest entry, so a new subtree fails CI instead of silently missing from the wheel.
    "parrot.sdd" = [
        "_assets/manifest.json",
        "_assets/claude/commands/*.md",
        ...
        "techwiki/templates/*.j2",
        "techwiki/templates/*.md.j2",
    ]

- path: `packages/ai-parrot/MANIFEST.in`
  lines: 3
  symbol: sdist graft
  excerpt: |
    graft src/parrot/sdd/_assets

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 407, 609
  symbol: `_check_sdd_assets`
  excerpt: |
        checks.extend(_check_sdd_assets(root, status))
    def _check_sdd_assets(root: Path, status: dict[str, Any] | None) -> list[DoctorCheck]:

## Notes

- `files("parrot.sdd")` resolves by import name, so those calls are indifferent to which distribution ships the package; `resources.files` on a PEP 420 namespace portion is not at issue because `parrot.sdd` itself would remain a regular package (whether `parrot/sdd/__init__.py` exists today was not checked in this lane).
- `installer.py:224`'s error text says "broken ai-parrot install"; `_subagent_defs.py` in core reading SDD assets is a core → SDD data dependency in addition to the code imports in FC-001.
- The package-data comment says `test_check_asset_sync` asserts the patterns cover every manifest entry (`tests/sdd_scripts/test_check_asset_sync.py`, also in FC-003/FC-004 lists), so it reads core's pyproject.
- `"parrot.flows.dev_loop" = ["_subagent_data/*.md"]` (pyproject line 1058) is a separate core asset set, unaffected.
