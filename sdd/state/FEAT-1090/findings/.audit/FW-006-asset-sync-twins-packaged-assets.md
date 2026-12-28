---
id: FW-006
query_id: Q006
type: wiki_query
intent: "Orient: asset sync between .claude twins and packaged _assets."
executed_at: 2026-12-27T13:52:35Z
duration_ms: 1842
parent_id: null
depth: 0
---

# FW-006 — Asset sync between repo twins and packaged `_assets`

## Summary

`scripts/sdd/check_asset_sync.py` (repo-root script, "Stdlib only — never import parrot") keeps `parrot/sdd/_assets/` byte-identical to its git-tracked repo sources. It hardcodes `ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")` and `WHEEL_PREFIX = "parrot/sdd/_assets/"`; `--write` regenerates assets plus `manifest.json`, `--check` reports divergence, `--wheel <whl>` verifies a built wheel carries every manifest entry. Sources are discovered through `git ls-files`; four `PACKAGED_ONLY` assets are never written by `--write` and are compared with their repo twins (FEAT-992). PR CI runs the check as the step "Check packaged SDD assets are in sync (FEAT-633)" in `.github/workflows/ci.yml`, and a second PR job runs `packages/ai-parrot/tests/sdd/test_installer.py`. Neither wiki/ nor docs/ has a page on asset sync (0 grep hits for `check_asset_sync|_assets/`); the record lives in the graph (symbol pages, task, spec, experience pitfalls).

## Citations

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

- Experience pitfalls recorded for the tool (all `candidate` status): `experience::pit-9241d6e61f6d` (score=1.00) — after `--write` the asset still differed because the source was untracked or the script ran outside the repo root (discovery is `git ls-files`); `experience::pit-f35c2df4c646` (score=1.00/0.71) — `--write` regenerates all assets and can overwrite manual changes, run `--check` first; `experience::pit-cd4f343775b6` (score=0.60) — a `diverged:` report for the three twins of one command (`agent/workflows/sdd-spec.md`, `agents/skills/sdd-spec/SKILL.md`, `claude/commands/sdd-spec.md` under `_assets`).
- User memory index (not wiki) adds: each task runs `check_asset_sync.py --write`; "stale side may be `.claude`; diff first".
- Constraints recorded that are path-coupled to the current location: `ASSETS_DIR` and `WHEEL_PREFIX` constants; `monorepo_path_problems` (C16/C22) rejects shipped lines that name a monorepo source path; the FEAT-992 spec text and the CI step name the `packages/ai-parrot/src/parrot/sdd/_assets/` path; `check_wheel` is run against a wheel whose distribution is not named in the indexed excerpt.
- The graph also shows 26 repo-root `scripts/sdd/*.py` files referencing `parrot/sdd/scripts/__init__.py` — compatibility shims (e.g. "`scripts/sdd/sdd_meta.py` — Compatibility shim — the SDD frontmatter parser now ships in `ai-parrot`"); see FW-007.
- [cross-lane: type=grep, intent=every place that passes a wheel to "check_asset_sync.py --wheel" (ci.yml / release.yml / tests) and which wheel file it names]
- [cross-lane: type=grep, intent=MONOREPO_PATH_RE in scripts/sdd/check_asset_sync.py and parrot/sdd/audit.py — literal "packages/ai-parrot" patterns that a new package directory would not match]
- [cross-lane: type=read, intent=.github/workflows/ci.yml steps "Check packaged SDD assets are in sync (FEAT-633)" and job sdd-installer-tests, plus the select-checks path filters that trigger them]
