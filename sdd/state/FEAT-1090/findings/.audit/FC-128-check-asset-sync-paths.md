---
id: FC-128
query_id: Q057
type: read
intent: "Asset-sync checker paths."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-128 — check_asset_sync.py hard-codes the core source path and the wheel prefix of the assets

## Summary

`scripts/sdd/check_asset_sync.py` (376 lines) keeps `parrot/sdd/_assets/` byte-identical to its repo sources. Two constants fix where SDD lives: `ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")` (source tree) and `WHEEL_PREFIX = "parrot/sdd/_assets/"` (inside a wheel). `ASSET_SOURCES` maps repo globs under `.claude/`, `.agents/`, `.agent/` to hosts; `check_wheel(wheel)` opens one wheel file and verifies the manifest and every listed entry are in it.

## Citations

- path: `scripts/sdd/check_asset_sync.py`
  lines: 1-7
  symbol: `module docstring`
  excerpt: |
    """Keep ``parrot/sdd/_assets/`` byte-identical to its repo sources (FEAT-633 M6).

- path: `scripts/sdd/check_asset_sync.py`
  lines: 27-31
  symbol: `path constants`
  excerpt: |
    ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")
    MANIFEST_NAME = "manifest.json"
    SCHEMA_VERSION = 1
    WHEEL_PREFIX = "parrot/sdd/_assets/"
    HOST_ORDER: tuple[str, ...] = ("claude", "codex", "google")

- path: `scripts/sdd/check_asset_sync.py`
  lines: 35-49
  symbol: `ASSET_SOURCES`
  excerpt: |
        (".claude/commands/sdd-*.md", HOST_ORDER),  # codex/google skills point at the command bodies
        (".claude/agents/sdd-*.md", ("claude",)),
        (".claude/hooks/sdd-worker-format.sh", ("claude",)),
        (".claude/rules/worktree-management.md", ("claude",)),
        (".agents/skills/sdd-*/SKILL.md", ("codex", "google")),
        (".agent/workflows/sdd-*.md", ("google",)),
        (".agents/agents/sdd-*/agent.md", ("google",)),

- path: `scripts/sdd/check_asset_sync.py`
  lines: 58-62
  symbol: `PACKAGED_ONLY`
  excerpt: |
        (".claude/agents/code-reviewer.md", "claude/agents/code-reviewer.md", ("claude",)),
        (".claude/agents/qa-runner.md", "claude/agents/qa-runner.md", ("claude",)),
        ("docs/sdd/AGY.md", "sdd/AGY.md", ("codex", "google")),  # FEAT-847 — linked by the shared .agents/skills

- path: `scripts/sdd/check_asset_sync.py`
  lines: 91-96
  symbol: `monorepo path guards`
  excerpt: |
    MONOREPO_PATH_RE = re.compile(r"(?<![\w./-])(?:packages|scripts)/|\$\{?CLAUDE_PROJECT_DIR\b[^/\s]*/")
    MONOREPO_TEXT_RE = re.compile(r"tests/sdd_scripts/|\bfrom navconfig\b|PYTHONPATH=|reference/sdd-insight/")

- path: `scripts/sdd/check_asset_sync.py`
  lines: 108-111
  symbol: `GUARD_HOOK_LINE`
  excerpt: |
    #: The guard-hook line exactly as it ships (same text as ``parrot.sdd.installer.GUARD_HOOK_LINE``). ``parrot sdd
    GUARD_HOOK_LINE = "parrot sdd worktree guard --hook || exit 2"

- path: `scripts/sdd/check_asset_sync.py`
  lines: 114-117
  symbol: `PREFIX_MAP`
  excerpt: |
    PREFIX_MAP: tuple[tuple[str, str], ...] = (
        (".claude/", "claude/"),
        (".agents/", "agents/"),
        (".agent/", "agent/"),

- path: `scripts/sdd/check_asset_sync.py`
  lines: 305-333
  symbol: `check_wheel`
  excerpt: |
        manifest_name = WHEEL_PREFIX + MANIFEST_NAME
        with zipfile.ZipFile(wheel) as zf:
            names = set(zf.namelist())
            if manifest_name not in names:
                return [f"missing in wheel: {manifest_name}"]
            assets = json.loads(zf.read(manifest_name).decode("utf-8")).get("assets", [])

- path: `scripts/sdd/check_asset_sync.py`
  lines: 336-353
  symbol: `main`
  excerpt: |
        mode.add_argument("--write", action="store_true", help="regenerate _assets/ and manifest.json")
            entries = write_assets(root, assets_dir)

## Notes

- `ASSETS_DIR` is the one line that names the core distribution directory; `WHEEL_PREFIX` stays valid for any wheel that ships `parrot/sdd/_assets/`, but `check_wheel` must be pointed at the wheel that actually contains it.
- `GUARD_HOOK_LINE` is duplicated by value between this script and `parrot.sdd.installer` (FC-118).
- The core pyproject comment says `test_check_asset_sync` asserts the package-data patterns cover every manifest entry (FC-119); that test was not opened, so which pyproject path it reads is unverified.
- Only grep hits plus lines 303-336 were read; `expected_entries`, `find_problems` and `write_assets` bodies (153-302) were not.
- [cross-lane: type=grep, intent=callers of scripts/sdd/check_asset_sync.py in .github/workflows and tests, and the wheel path each passes to --wheel / check_wheel]
