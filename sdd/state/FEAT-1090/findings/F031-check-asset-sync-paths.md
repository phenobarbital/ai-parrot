---
id: F031
query_id: Q057
type: read
intent: "Asset-sync checker paths."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-128, FW-006]
---

# F031 — check_asset_sync.py hard-codes the core source path and the wheel prefix of the assets

## Summary

`scripts/sdd/check_asset_sync.py` (376 lines) keeps `parrot/sdd/_assets/` byte-identical to its repo sources. Two constants fix where SDD lives: `ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")` (source tree) and `WHEEL_PREFIX = "parrot/sdd/_assets/"` (inside a wheel). `ASSET_SOURCES` maps repo globs under `.claude/`, `.agents/`, `.agent/` to hosts; `check_wheel(wheel)` opens one wheel file and verifies the manifest and every listed entry are in it.

`scripts/sdd/check_asset_sync.py` (repo-root script, "Stdlib only — never import parrot") keeps `parrot/sdd/_assets/` byte-identical to its git-tracked repo sources. It hardcodes `ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")` and `WHEEL_PREFIX = "parrot/sdd/_assets/"`; `--write` regenerates assets plus `manifest.json`, `--check` reports divergence, `--wheel <whl>` verifies a built wheel carries every manifest entry. Sources are discovered through `git ls-files`; four `PACKAGED_ONLY` assets are never written by `--write` and are compared with their repo twins (FEAT-992). PR CI runs the check as the step "Check packaged SDD assets are in sync (FEAT-633)" in `.github/workflows/ci.yml`, and a second PR job runs `packages/ai-parrot/tests/sdd/test_installer.py`. Neither wiki/ nor docs/ has a page on asset sync (0 grep hits for `check_asset_sync|_assets/`); the record lives in the graph (symbol pages, task, spec, experience pitfalls).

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

- path: `scripts/sdd/check_asset_sync.py`
  lines: 1-12
  symbol: module docstring (wiki id `file:scripts/sdd/check_asset_sync.py`)
  excerpt: |
    """Keep ``parrot/sdd/_assets/`` byte-identical to its repo sources (FEAT-633 M6).

    Modes: ``--write`` regenerate _assets/ + manifest.json; ``--check`` (default) exit 1 on divergence;
    ``--wheel <whl>`` verify a built wheel carries every manifest entry. ``--check`` and ``--wheel`` also
    report any shipped line naming a monorepo source path (C16) or other monorepo-specific text (C22), and any
    guard-hook line baked to one machine's venv. ...
    Stdlib only — never import parrot.
    """

- path: `scripts/sdd/check_asset_sync.py`
  lines: 27-62
  symbol: `ASSETS_DIR`, `WHEEL_PREFIX`, `ASSET_SOURCES`, `PACKAGED_ONLY`
  excerpt: |
    ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")
    WHEEL_PREFIX = "parrot/sdd/_assets/"
    #: NEVER list `codebase-conventions.md` here (C10: ai-parrot's rulebook does not ship).
    ASSET_SOURCES: tuple[tuple[str, tuple[str, ...]], ...] = (
        (".claude/commands/sdd-*.md", HOST_ORDER),  # codex/google skills point at the command bodies
    PACKAGED_ONLY = (
        (".claude/agents/code-reviewer.md", "claude/agents/code-reviewer.md", ("claude",)),
        (".claude/agents/qa-runner.md", "claude/agents/qa-runner.md", ("claude",)),
        ("docs/sdd/CODEX.md", "sdd/CODEX.md", ("codex", "google")),
        ("docs/sdd/AGY.md", "sdd/AGY.md", ("codex", "google")),

- path: `scripts/sdd/check_asset_sync.py`
  lines: 153-179
  symbol: `expected_entries` (wiki id `sym:scripts/sdd/check_asset_sync.py#expected_entries`, score=0.69)
  excerpt: |
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], check=True, capture_output=True).stdout.decode(
    ...
    ] + [
        AssetEntry(source=source, target=target, hosts=hosts)
        for target, source, hosts in PACKAGED_ONLY
        if (root / ASSETS_DIR).is_dir()  # only a repo that already ships the wheel assets (not a bare fixture)
    ]

- path: `scripts/sdd/check_asset_sync.py`
  lines: 231-280
  symbol: `find_problems` (wiki id `sym:scripts/sdd/check_asset_sync.py#find_problems`, score=0.37)
  excerpt: |
    Problem kinds: ``missing`` (expected asset absent), ``diverged`` (bytes differ from the repo
    source), ``extra`` (file under ``assets_dir`` not in the expected set), ``manifest`` (committed
    ``manifest.json`` differs from ``build_manifest``), ``monorepo-path`` (C16/C22, a shipped source line
    names a monorepo source path or other monorepo-specific text), ``baked-hook`` ..., ``baked-source`` ...,
    ``packaged-twin-diverged`` (a repo twin of a packaged-only asset differs).

- path: `scripts/sdd/check_asset_sync.py`
  lines: 305-305
  symbol: `check_wheel`
  excerpt: |
    def check_wheel(wheel: Path) -> list[str]:
    # outline: Verify ``wheel`` contains ``parrot/sdd/_assets/manifest.json`` and every entry it lists,

- path: `sdd/tasks/completed/TASK-6250-packaged-twin-divergence-check.md`
  lines: 14-40
  symbol: FEAT-992 task (wiki id `file:sdd/tasks/completed/TASK-6250-packaged-twin-divergence-check.md`, score=1.00)
  excerpt: |
    For a `PACKAGED_ONLY` entry, `find_problems()` only checks that the packaged copy
    exists and is clean. It never compares the copy with the repo-side twin, so FEAT-966 changed `docs/sdd/AGY.md`
    without the packaged copy and CI stayed green.
    ...
    - ~~a `--write` path for `PACKAGED_ONLY`~~: `write_assets()` skips them by design. Never make it copy either way.
    - Stdlib only; never import `parrot` in the script.
    - `test_repo_assets_in_sync` must stay green on the real tree (twins are identical today).

- path: `sdd/specs/sdd-test-installer-fixes.spec.md`
  lines: 26-150
  symbol: FEAT-992 spec (wiki score=0.51)
  excerpt: |
    SDD assets (`packages/ai-parrot/src/parrot/sdd/_assets/`, installed into foreign repositories by ...
    `find_problems()` in `scripts/sdd/check_asset_sync.py` is the only SDD asset gate on pull requests
    (`.github/workflows/ci.yml`, step "Check packaged SDD assets are in sync (FEAT-633)").
    **D3 — PR CI job.** A new job `sdd-installer-tests` in `.github/workflows/ci.yml`, modelled on `install-guide`:
    ... running `uv run pytest packages/ai-parrot/tests/sdd/test_installer.py -q`.
    - Running the whole `packages/ai-parrot/tests/sdd/` directory in PR CI. It takes about 4 min ... (non-goal)

- path: `tests/sdd_scripts/test_check_asset_sync.py`
  lines: 13-19
  symbol: `packaged_repo`, `test_packaged_twin_divergence_is_reported` (wiki ids `sym:tests/sdd_scripts/test_check_asset_sync.py#packaged_repo` score=0.76, `#test_packaged_twin_divergence_is_reported` score=0.52; line numbers from the TASK-6250 contract)
  excerpt: |
    from scripts.sdd import check_asset_sync as cas     # tests/sdd_scripts/test_check_asset_sync.py:13
    def mini_repo(tmp_path: Path) -> Path: ...    # :19 fixture (5 ASSET_SOURCES files, git add -A, no commit)
    # packaged_repo: mini_repo plus the real ASSETS_DIR, every PACKAGED_ONLY asset and an identical repo twin, then --write.

- path: `.github/workflows/ci.yml`
  lines: n/a (named by the FEAT-992 spec; not indexed line-accurately)
  symbol: step "Check packaged SDD assets are in sync (FEAT-633)", job `sdd-installer-tests`
  excerpt: |
    (`.github/workflows/ci.yml`, step "Check packaged SDD assets are in sync (FEAT-633)")

- path: `packages/ai-parrot/tests/sdd/test_installer.py`
  lines: n/a (named by the FEAT-992 spec)
  symbol: `test_agy_contract_repo_copy_matches_package`, `test_sdd_flow_in_foreign_repo`
  excerpt: |
    `packages/ai-parrot/tests/sdd/test_installer.py::test_agy_contract_repo_copy_matches_package`, covers ...

- path: `docs/sdd/AGY.md`
  lines: n/a
  symbol: repo twin of packaged-only asset `sdd/AGY.md`
  excerpt: |
    ("docs/sdd/AGY.md", "sdd/AGY.md", ("codex", "google")),

- path: `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json`
  lines: n/a
  symbol: committed manifest written by `--write`, read by the installer (FW-001)
  excerpt: |
    ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")
    MANIFEST_NAME = "manifest.json"

## Notes

- `ASSETS_DIR` is the one line that names the core distribution directory; `WHEEL_PREFIX` stays valid for any wheel that ships `parrot/sdd/_assets/`, but `check_wheel` must be pointed at the wheel that actually contains it.
- `GUARD_HOOK_LINE` is duplicated by value between this script and `parrot.sdd.installer` (FC-118).
- The core pyproject comment says `test_check_asset_sync` asserts the package-data patterns cover every manifest entry (FC-119); that test was not opened, so which pyproject path it reads is unverified.
- Only grep hits plus lines 303-336 were read; `expected_entries`, `find_problems` and `write_assets` bodies (153-302) were not.
- [cross-lane: type=grep, intent=callers of scripts/sdd/check_asset_sync.py in .github/workflows and tests, and the wheel path each passes to --wheel / check_wheel]

- Experience pitfalls recorded for the tool (all `candidate` status): `experience::pit-9241d6e61f6d` (score=1.00) — after `--write` the asset still differed because the source was untracked or the script ran outside the repo root (discovery is `git ls-files`); `experience::pit-f35c2df4c646` (score=1.00/0.71) — `--write` regenerates all assets and can overwrite manual changes, run `--check` first; `experience::pit-cd4f343775b6` (score=0.60) — a `diverged:` report for the three twins of one command (`agent/workflows/sdd-spec.md`, `agents/skills/sdd-spec/SKILL.md`, `claude/commands/sdd-spec.md` under `_assets`).
- User memory index (not wiki) adds: each task runs `check_asset_sync.py --write`; "stale side may be `.claude`; diff first".
- Constraints recorded that are path-coupled to the current location: `ASSETS_DIR` and `WHEEL_PREFIX` constants; `monorepo_path_problems` (C16/C22) rejects shipped lines that name a monorepo source path; the FEAT-992 spec text and the CI step name the `packages/ai-parrot/src/parrot/sdd/_assets/` path; `check_wheel` is run against a wheel whose distribution is not named in the indexed excerpt.
- The graph also shows 26 repo-root `scripts/sdd/*.py` files referencing `parrot/sdd/scripts/__init__.py` — compatibility shims (e.g. "`scripts/sdd/sdd_meta.py` — Compatibility shim — the SDD frontmatter parser now ships in `ai-parrot`"); see FW-007.
- [cross-lane: type=grep, intent=every place that passes a wheel to "check_asset_sync.py --wheel" (ci.yml / release.yml / tests) and which wheel file it names]
- [cross-lane: type=grep, intent=MONOREPO_PATH_RE in scripts/sdd/check_asset_sync.py and parrot/sdd/audit.py — literal "packages/ai-parrot" patterns that a new package directory would not match]
- [cross-lane: type=read, intent=.github/workflows/ci.yml steps "Check packaged SDD assets are in sync (FEAT-633)" and job sdd-installer-tests, plus the select-checks path filters that trigger them]
