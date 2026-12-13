---
type: feature
base_branch: dev
projects: [sdd-tooling, ci]
tags: [sdd-install, packaged-assets, asset-sync, ci, autopilot, ledger-fix]
docs:
  policy: none
  pages: []
---

# Feature Specification: SDD installer asset gates in PR CI

**Feature ID**: FEAT-992
**Date**: 2026-12-08
**Author**: Claude (`/sdd-fix issue:0faa53a0bf7b`, `agent:sdd-fix:895676cf`)
**Status**: approved
**Target version**: next dev release

---

## 1. Motivation & Business Requirements

### Problem Statement

The plan-fix group `fixgroup:42aa1f3940f6` holds three `minor` ledger issues. All three concern how the packaged
SDD assets (`packages/ai-parrot/src/parrot/sdd/_assets/`, installed into foreign repositories by
`parrot sdd install`) are checked:

1. **`issue:0faa53a0bf7b`** (`tech_debt`) — PR CI never compares the `PACKAGED_ONLY` twins.
   `find_problems()` in `scripts/sdd/check_asset_sync.py` is the only SDD asset gate on pull requests
   (`.github/workflows/ci.yml`, step "Check packaged SDD assets are in sync (FEAT-633)"). For a
   `PACKAGED_ONLY` entry (`docs/sdd/AGY.md`, `docs/sdd/CODEX.md`, `.claude/agents/code-reviewer.md`,
   `.claude/agents/qa-runner.md`) it only checks that the packaged copy exists and carries no monorepo path or
   baked hook. It never compares that copy with the repo-side twin. The only equality check,
   `packages/ai-parrot/tests/sdd/test_installer.py::test_agy_contract_repo_copy_matches_package`, covers
   `AGY.md` alone. No PR workflow runs `packages/ai-parrot/tests/sdd/`: `test-core` runs the root `tests/`
   tree, and only the scheduled `nightly-tests.yml` runs the ai-parrot suite. So FEAT-966 changed
   `docs/sdd/AGY.md` without the packaged copy, the drift reached `origin/dev`, and foreign repos installed the
   stale contract (`issue:4e7d92a4b05e`, fixed by PR #2318).
2. **`issue:b7e1ccac4844`** (`bug`) — `test_installer.py::test_sdd_flow_in_foreign_repo[hosts0..2]` fails on
   `origin/dev` with `assert 'triage' in {}`. The packaged `/sdd-spec` and `/sdd-proposal` twins tell the agent
   to run `parrot sdd experts consult|triage|promote`. `experts` is mounted on the `sdd` click group as a
   `_LazyProxyGroup` (`packages/ai-parrot/src/parrot/sdd/cli.py`), not as a row of `VERBS`, so the test's
   `VERBS.get(noun, {})` lookup finds nothing.
3. **`issue:dc01a1e828f3`** (`feature_gap`) — shipped SDD assets reference `/remove-worktree` and `/pr-review`,
   which the issue says `parrot sdd install` does not ship.

Verified on `origin/dev` (2026-12-08, `85f319e551`):

- The four `PACKAGED_ONLY` twins are byte-identical to their packaged copies today, and
  `python scripts/sdd/check_asset_sync.py --check` exits 0. Enforcing equality therefore starts green.
- `/remove-worktree` **is** shipped now. FEAT-795 added `.claude/commands/remove-worktree.md`,
  `.agents/skills/remove-worktree/SKILL.md` and `.agent/workflows/remove-worktree.md` to `ASSET_SOURCES`, and
  all three are in `_assets/manifest.json`. That half of `issue:dc01a1e828f3` is already resolved. However
  `parrot.sdd.audit`'s `unshipped-command` rule still treats `/remove-worktree` as unshipped, and
  `packages/ai-parrot/tests/sdd/test_audit.py` pins that wrong verdict.
- `/pr-review` is **not** shipped on any host. `.claude/commands/pr-review.md` exists only in this repository
  and carries organisation data (its Jira host). There is no agy `.agent/workflows/pr-review.md` even here.
  The shipped autopilots run it unconditionally as Stage 5:
  `claude -p "/pr-review $PR_URL $JIRA_KEY --auto-draft"` (`.claude/agents/sdd-autopilot.md`) and
  `agy --dangerously-skip-permissions -p "/pr-review …"` (`.agents/agents/sdd-autopilot/agent.md`).
  `/sdd-tojira` (`.claude/commands/sdd-tojira.md` and the agy twin `.agent/workflows/sdd-tojira.md`) lists
  `/pr-review` under "Reverse Linking" as if it existed.
- `uv run pytest packages/ai-parrot/tests/sdd/test_installer.py` takes about 20 s locally (29 passed, 3 failed:
  the three `test_sdd_flow_in_foreign_repo` cases above). The whole `packages/ai-parrot/tests/sdd/` directory
  takes about 4 min and has two more unrelated failures
  (`test_installer_dangerous_guard.py::test_existing_blocker_makes_it_skip_with_note`,
  `test_worker_notification_protocol.py::test_worker_notification_protocol_order`).

### Goals

- G1: `check_asset_sync.py --check` fails when a `PACKAGED_ONLY` packaged copy and its repo-side twin differ,
  with an explicit opt-out for a twin that must differ. Pull-request CI therefore catches the FEAT-966 kind of
  drift.
- G2: `test_installer.py` is green on `dev`, and a pull-request CI job runs it, so the installer contract
  tests (twin equality, foreign-repo verb resolution, autopilot agent resolution) gate every PR.
- G3: No shipped asset sends a foreign repository to a command it does not have. The autopilot `/pr-review`
  stage runs only when the host's `pr-review` command file exists, and the `/sdd-tojira` text says the command
  is optional. The audit stops reporting the shipped `/remove-worktree` as unshipped.

### Non-Goals (explicitly out of scope)

- Shipping a repo-neutral `/pr-review` command. Its current body carries organisation data, and a neutral rewrite
  is a feature of its own.
- Running the whole `packages/ai-parrot/tests/sdd/` directory in PR CI. It takes about 4 min and has two unrelated
  red tests on `origin/dev` (above), which this feature does not fix.
- Adding `unshipped-command` to the CI audit's `--fail-on` list. After this feature the optional `/pr-review`
  mentions remain, and the rule would flag them.
- Any change to `parrot sdd install`, `_assets/manifest.json`, `ASSET_SOURCES` or `PACKAGED_ONLY` membership.
- The `/remove-worktree` mentions in `/sdd-fix`, `/sdd-status` and `.claude/rules/worktree-management.md`. They are
  correct now that the command ships.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:0dba189f04c3465bb5136b7163b2662143f7fc499e485b364e05b45daf3f8d5f evaluation_digest=sha256:87e39a1bc983fa1d2c2e45c27b37ef0aafa32518bb5ed1049de8dbc23ff7df7b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Four small changes at existing sites.

**D1 — twin comparison in `find_problems()`.** For a `PACKAGED_ONLY` entry whose packaged copy exists, also read
the repo-side twin `root / entry.target` **when that file exists**. A bare fixture or a foreign tree has no twin,
and nothing is reported then. Report the twin's baked guard hook as `baked-source` (as for every other tracked
source). Then compare `packaged_bytes(twin)` with the packaged bytes, and report a difference as:

```text
packaged-twin-diverged: <entry.source> differs from <entry.target>
```

A new module constant `PACKAGED_TWIN_EXEMPT: frozenset[str] = frozenset()` lists install targets whose repo twin
may legitimately differ. It starts empty, because all four twins are byte-identical today. `--write` stays
unchanged: it never writes a `PACKAGED_ONLY` asset, because the packaged copy is the source of truth. So
`main()` must not tell the user to "run --write" for this kind. When any `packaged-twin-diverged` problem exists
it prints one hint line instead:

```text
Packaged-only twin diverged: make the repo copy and its _assets/ copy byte-identical (--write never touches packaged-only assets)
```

The existing `--write` hint prints only when some problem is neither `baked-source` nor `packaged-twin-diverged`.
The `PACKAGED_ONLY` comment, the `find_problems()` docstring (problem kinds) and the module docstring name the new
kind.

Rejected alternative: make `--write` copy the packaged copy over the repo twin. That would silently revert a repo
edit, and the right direction is not knowable mechanically.

**D2 — `experts` verbs in the foreign-repo test.** `test_sdd_flow_in_foreign_repo` resolves `experts` pairs against
the real `experts` click group without importing it. Importing `parrot.sdd.experts_cli` pulls in
`parrot.experts → parrot.bots → navconfig`, and `cli.py` keeps it lazy for that reason. The test reads the source
file located by `importlib.util.find_spec("parrot.sdd.experts_cli").origin` and collects the names with
`re.findall(r'@experts\.command\(name="([a-z0-9-]+)"\)', text)`. It asserts that the set is non-empty and that it
contains `consult`, `triage` and `promote`. For `noun == "experts"` the loop then asserts `verb in` that set,
instead of `VERBS`. Every other noun keeps the `VERBS` check, and the existing skip set stays as it is.

Rejected alternative: add `experts` to the skip set. That would stop checking that the verbs the assets name
exist.

**D3 — PR CI job.** A new job `sdd-installer-tests` in `.github/workflows/ci.yml`, modelled on `install-guide`:
`needs: select-checks`, the same `if:` gate as `install-guide`, `ubuntu-latest`, `actions/checkout@v6`,
`actions/setup-python@v6` with `"3.12"`, `astral-sh/setup-uv@v10.2.0` with `version: "latest"`, the
`Scaffold NavConfig environment` step (`mkdir -p env/dev && touch env/dev/.env`), then a step named
`SDD installer contract tests (FEAT-992)` running `uv run pytest packages/ai-parrot/tests/sdd/test_installer.py -q`.
A short comment above the job says why: these tests are the only check of installed-asset behaviour, and
`test-core` does not collect `packages/ai-parrot/tests/`. The comment block above the existing
"Check packaged SDD assets are in sync (FEAT-633)" step also names the new `packaged-twin-diverged` kind.

**D4 — optional `/pr-review`, shipped `/remove-worktree`.**

| File | Change |
|---|---|
| `.claude/agents/sdd-autopilot.md` Stage 5 | Run `claude -p "/pr-review …"` only `if [[ -n "$JIRA_KEY" && -f .claude/commands/pr-review.md ]]`. Otherwise set `PR_REVIEW="skipped (/pr-review not installed)"` (or `skipped (no Jira key)`) and echo it. Stage 6's `Jira review:` line prints `$PR_REVIEW`. `JIRA_KEY` keeps its value, because the later Jira-comment section uses it. |
| `.agents/agents/sdd-autopilot/agent.md` Stage 5 | The same guard with `-f .agent/workflows/pr-review.md` around the `agy --dangerously-skip-permissions -p "/pr-review …"` call. |
| both autopilots, other `/pr-review` mentions | The manual-usage line `/pr-review <PR_URL> PROJ-123` gets a trailing `# optional: only where the repository provides /pr-review`. The Files table row's last cell becomes `optional — not shipped by \`parrot sdd install\``. The pipeline diagram and the description keep their wording. |
| `.claude/commands/sdd-tojira.md`, `.agent/workflows/sdd-tojira.md` | Reverse Linking bullet → ``- `/pr-review` (optional; `parrot sdd install` does not ship it) to auto-detect the Jira key from the spec`` |
| `packages/ai-parrot/src/parrot/sdd/audit.py` | New constant `SHIPPED_COMMANDS: tuple[str, ...] = ("remove-worktree",)`, joined into `UNSHIPPED_COMMAND_RE`'s exclusion next to `HOST_COMMANDS`, plus a comment: FEAT-795 ships `/remove-worktree` on every host. |

The packaged copies of the four text files are regenerated with `python scripts/sdd/check_asset_sync.py --write`.

### Component Diagram

```text
repo twin (docs/sdd/AGY.md …) ──packaged_bytes──┐
                                                ├─ D1 compare ─▶ packaged-twin-diverged ─▶ CI "Check packaged SDD assets are in sync"
_assets/<source> (source of truth) ─────────────┘
test_installer.py ─(D2 experts verbs)─▶ green ─(D3)─▶ CI job sdd-installer-tests
autopilot / tojira twins ─(D4 guards)─▶ check_asset_sync --write ─▶ _assets copies
```

### Integration Points

| Existing component | Integration type | Notes |
|---|---|---|
| `scripts/sdd/check_asset_sync.py::find_problems` | modified | D1. `main()` hint lines. |
| `parrot.sdd.experts_cli.experts` | read (source text) | D2. `@experts.command(name="consult"|"triage"|"promote")`. |
| `.github/workflows/ci.yml` | new job | D3. |
| `parrot.sdd.audit.UNSHIPPED_COMMAND_RE` | modified | D4. |

### Data Models

None.

### New Public Interfaces

```python
# scripts/sdd/check_asset_sync.py
PACKAGED_TWIN_EXEMPT: frozenset[str]   # install targets whose repo twin may differ from the packaged copy

# packages/ai-parrot/src/parrot/sdd/audit.py
SHIPPED_COMMANDS: tuple[str, ...]      # non-`sdd-*` slash commands parrot sdd install ships
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: twin comparison | R6 | `find_problems`, `packaged_bytes`, `baked_hook_problems` — verified: `scripts/sdd/check_asset_sync.py:227`, `:184`, `:194` | G1, AC1–AC3 | one branch + one constant + hint | ~20 |
| M2: experts verbs | R6 | `test_sdd_flow_in_foreign_repo` — verified: `packages/ai-parrot/tests/sdd/test_installer.py:495` | G2, AC4 | test-only | ~10 |
| M3: PR CI job | R6 | `install-guide` job — verified: `.github/workflows/ci.yml:230` | G2, AC5 | one YAML job | ~25 (YAML) |
| M4: optional `/pr-review` + audit | R6 | `UNSHIPPED_COMMAND_RE` — verified: `packages/ai-parrot/src/parrot/sdd/audit.py:139`; Stage 5 — verified: `.claude/agents/sdd-autopilot.md:439` | G3, AC6–AC8 | text edits + one tuple | ~5 (code) |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 0 · deferred 0 · est. new LOC ~35

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | D1: problem string, constant, hint text fixed | — |
| M2 | yes | D2: regex and assertion fixed | — |
| M3 | yes | D3: job name, steps, command fixed | — |
| M4 | no | D4 is fixed, but `.claude/agents/` is on the native sandbox write-deny list and `.claude/commands/` writes fail in every worker seat | applied from a host session |

### Module 1: twin comparison (D1)

- **Files**: `scripts/sdd/check_asset_sync.py`, `tests/sdd_scripts/test_check_asset_sync.py`.
- **Tests** (in `test_check_asset_sync.py`). Use a fixture that creates `<tmp>/packages/ai-parrot/src/parrot/sdd/_assets`
  (`cas.ASSETS_DIR`), so `expected_entries()` includes `PACKAGED_ONLY`. It writes all four packaged copies plus
  identical repo twins, `git add -A`, and calls `cas.main([... "--root", repo, "--assets-dir", repo / cas.ASSETS_DIR])`
  after a `--write`:
  - `test_packaged_twin_divergence_is_reported`: change `docs/sdd/AGY.md` → exit 1. Stderr has
    `packaged-twin-diverged: sdd/AGY.md differs from docs/sdd/AGY.md` and the D1 hint, and no `run: python scripts/sdd/check_asset_sync.py --write` hint.
  - `test_identical_packaged_twins_pass`: unchanged → exit 0.
  - `test_missing_repo_twin_is_not_compared`: delete one repo twin (and `git rm --cached` it) → no `packaged-twin-diverged`.
  - `test_exempt_packaged_twin_is_not_compared`: `monkeypatch.setattr(cas, "PACKAGED_TWIN_EXEMPT", frozenset({"docs/sdd/AGY.md"}))`
    plus a changed twin → no `packaged-twin-diverged`.
  - `test_baked_packaged_twin_reports_baked_source_only`: give the repo twin `.claude/agents/qa-runner.md` a baked
    guard-hook line whose bare form equals the packaged copy → `baked-source` reported, no `packaged-twin-diverged`.
- **Depends on**: none.

### Module 2: experts verbs (D2)

- **Files**: `packages/ai-parrot/tests/sdd/test_installer.py`.
- **Tests**: `test_sdd_flow_in_foreign_repo[*]` passes. A new `test_experts_verbs_parsed_from_source` asserts that
  the parsed set contains `{"consult", "triage", "promote"}`.
- **Depends on**: none.

### Module 3: PR CI job (D3)

- **Files**: `.github/workflows/ci.yml`, `tests/sdd_scripts/test_sdd_installer_ci_job.py` (new).
- **Tests** (`yaml.safe_load` the workflow, resolved from `__file__` as `test_check_ledger_snapshot.py::TestCiWiring` does):
  - `test_job_runs_installer_tests`: `jobs["sdd-installer-tests"]` has a step whose `run` contains
    `pytest packages/ai-parrot/tests/sdd/test_installer.py`.
  - `test_job_is_gated_like_install_guide`: `needs == "select-checks"` and `if` equals `jobs["install-guide"]["if"]`.
  - `test_job_scaffolds_navconfig_env_before_pytest`: the `mkdir -p env/dev` step comes before the pytest step.
- **Depends on**: Module 2. The job would be red until `test_installer.py` is green.

### Module 4: optional `/pr-review` + shipped `/remove-worktree` (D4)

- **Files**: `.claude/agents/sdd-autopilot.md`, `.agents/agents/sdd-autopilot/agent.md`, `.claude/commands/sdd-tojira.md`,
  `.agent/workflows/sdd-tojira.md`, their packaged copies
  `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-autopilot.md`,
  `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-autopilot/agent.md`,
  `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-tojira.md`,
  `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-tojira.md`,
  `packages/ai-parrot/src/parrot/sdd/audit.py`, `packages/ai-parrot/tests/sdd/test_audit.py`,
  `packages/ai-parrot/tests/sdd/test_optional_command_refs.py` (new).
- **Tests**:
  - `test_optional_command_refs.py`: for each shipped autopilot (packaged copy), every line that runs
    `-p "/<cmd>` names either a shipped command (a manifest target `.claude/commands/<cmd>.md` /
    `.agent/workflows/<cmd>.md`) or one guarded by `-f .claude/commands/<cmd>.md` / `-f .agent/workflows/<cmd>.md`
    within the 3 preceding lines. Both packaged `sdd-tojira` twins contain `parrot sdd install` does not ship it.
    The Stage 6 `Jira review:` line uses `$PR_REVIEW`.
  - `test_audit.py`: the `/remove-worktree` row moves from the `unshipped-command` positive list to the skip list.
    A new positive row keeps `/pr-review` flagged.
- **Depends on**: none. It is applied from a host session (see Delegation table).

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_packaged_twin_divergence_is_reported` | M1 | changed twin → `packaged-twin-diverged` + twin hint |
| `test_identical_packaged_twins_pass` | M1 | identical twins → exit 0 |
| `test_missing_repo_twin_is_not_compared` | M1 | no repo twin → no comparison |
| `test_exempt_packaged_twin_is_not_compared` | M1 | `PACKAGED_TWIN_EXEMPT` opt-out |
| `test_baked_packaged_twin_reports_baked_source_only` | M1 | baked twin compared in packaged form |
| `test_sdd_flow_in_foreign_repo[*]` (fixed) | M2 | `experts` verbs resolve |
| `test_experts_verbs_parsed_from_source` | M2 | parsed set ⊇ consult/triage/promote |
| `test_job_runs_installer_tests` / `test_job_is_gated_like_install_guide` / `test_job_scaffolds_navconfig_env_before_pytest` | M3 | CI wiring |
| `test_optional_command_refs.py::*` | M4 | `/pr-review` guarded; tojira wording; `$PR_REVIEW` |
| `test_audit.py::test_scan_text_c29_kinds` / `test_c29_kinds_skip_valid_forms` (updated) | M4 | `/remove-worktree` shipped, `/pr-review` not |

### Integration Tests

| Test | Description |
|---|---|
| `tests/sdd_scripts/test_check_asset_sync.py::test_repo_assets_in_sync` (existing) | real tree passes D1 (twins identical) |
| `packages/ai-parrot/tests/sdd/test_installer.py` (existing) | whole installer contract green |
| `packages/ai-parrot/tests/sdd/test_agy_agents.py` (existing) | Google autopilot stays `agy`-only and unattended |

### Validation Contract

tests:
- tests/sdd_scripts/test_check_asset_sync.py
- tests/sdd_scripts/test_sdd_installer_ci_job.py
- tests/sdd_scripts/test_command_contracts.py
- packages/ai-parrot/tests/sdd/test_installer.py
- packages/ai-parrot/tests/sdd/test_optional_command_refs.py
- packages/ai-parrot/tests/sdd/test_audit.py
- packages/ai-parrot/tests/sdd/test_agy_agents.py
- packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py
markers: none

### Validation Notes

> Run from the feature worktree with `PYTHONPATH` set to every `packages/*/src` of the worktree (the shared venv is
> editable-installed against the main checkout). `test_installer.py` stays red until Module 2 lands; Module 1 and
> Module 4 validate with their own test files and `test_check_asset_sync.py::test_repo_assets_in_sync`.

### Test Data / Fixtures

`tmp_path` git repositories only (`git init` + `git add -A`; no commit, so no git identity is needed). Repo paths
resolve from `__file__`, never the process CWD.

---

## 5. Acceptance Criteria

- [ ] AC1: `check_asset_sync.py --check` reports `packaged-twin-diverged: <source> differs from <target>` and exits 1
      when a `PACKAGED_ONLY` repo twin exists and differs, in `packaged_bytes` form, from its packaged copy.
- [ ] AC2: No comparison runs for a missing repo twin or for a target in `PACKAGED_TWIN_EXEMPT`. A baked twin is
      reported as `baked-source`, not as `packaged-twin-diverged`.
- [ ] AC3: For a twin divergence, `main()` prints the D1 hint and not the `--write` hint. `--write` still never writes
      a `PACKAGED_ONLY` asset.
- [ ] AC4: `packages/ai-parrot/tests/sdd/test_installer.py` passes in full.
- [ ] AC5: `.github/workflows/ci.yml` has a job `sdd-installer-tests`, gated like `install-guide`, that scaffolds
      `env/dev` and runs `uv run pytest packages/ai-parrot/tests/sdd/test_installer.py -q`.
- [ ] AC6: Both shipped autopilots run `/pr-review` only behind a `-f <host pr-review command>` guard. Stage 6 reports
      `$PR_REVIEW`, and `JIRA_KEY` is not cleared.
- [ ] AC7: Both `/sdd-tojira` twins call `/pr-review` optional and not shipped by `parrot sdd install`.
- [ ] AC8: `parrot.sdd.audit` no longer reports `/remove-worktree` as `unshipped-command`, and still reports `/pr-review`.
- [ ] AC9: `python scripts/sdd/check_asset_sync.py --check` exits 0 on the feature branch, and
      `_assets/manifest.json` is unchanged.
- [ ] AC10: Every test in the Validation Contract passes.

---

## 6. Codebase Contract

### Verified Imports

```python
from scripts.sdd import check_asset_sync as cas          # tests/sdd_scripts/test_check_asset_sync.py:13
from parrot.sdd.cli import VERBS                          # packages/ai-parrot/tests/sdd/test_installer.py:19
from parrot.sdd.audit import scan_text                    # packages/ai-parrot/tests/sdd/test_audit.py (existing use)
import importlib.util                                     # stdlib
```

### Existing Class Signatures

```python
# scripts/sdd/check_asset_sync.py
ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")                 # :26
PACKAGED_ONLY: tuple[tuple[str, str, tuple[str, ...]], ...]                     # :57 (target, source, hosts)
PACKAGED_SOURCES: frozenset[str]                                                # :63
def expected_entries(root: Path) -> list[AssetEntry]: ...                       # :149 (PACKAGED_ONLY only if root/ASSETS_DIR is a dir)
def packaged_bytes(data: bytes) -> bytes: ...                                   # :184
def baked_hook_problems(target: str, data: bytes, kind: str = "baked-hook") -> list[str]: ...  # :194
def find_problems(root: Path, assets_dir: Path) -> list[str]: ...               # :227
def write_assets(root: Path, assets_dir: Path) -> list[AssetEntry]: ...         # :271 (skips PACKAGED_SOURCES)
def main(argv: list[str] | None = None) -> int: ...                             # :324

# packages/ai-parrot/src/parrot/sdd/cli.py
VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]]                   # :247
sdd.add_command(_LazyProxyGroup("experts", "parrot.sdd.experts_cli:experts", ...))  # :420

# packages/ai-parrot/src/parrot/sdd/experts_cli.py
@click.group(name="experts", ...)                                               # :252
@experts.command(name="consult") / (name="triage") / (name="promote")           # :257 / :303 / :332

# packages/ai-parrot/src/parrot/sdd/audit.py
HOST_COMMANDS: tuple[str, ...]                                                  # :104
UNSHIPPED_COMMAND_RE = re.compile(...)                                          # :139

# packages/ai-parrot/tests/sdd/test_installer.py
def empty_repo(tmp_path: Path) -> Path: ...                                     # :33 fixture
def test_sdd_flow_in_foreign_repo(empty_repo: Path, hosts: tuple[str, ...]) -> None: ...  # :495
```

### Integration Points

| New code | Connects to | Via | Verified at |
|---|---|---|---|
| twin compare | `PACKAGED_ONLY` targets | `root / entry.target` | `scripts/sdd/check_asset_sync.py:57` |
| experts verb set | `experts_cli.py` source | `importlib.util.find_spec(...).origin` | `packages/ai-parrot/src/parrot/sdd/experts_cli.py:257` |
| CI job | `install-guide` gate | `jobs.install-guide.if` | `.github/workflows/ci.yml:230` |
| autopilot guard | host command files | `-f .claude/commands/pr-review.md` / `-f .agent/workflows/pr-review.md` | `.claude/agents/sdd-autopilot.md:439` |

### Does NOT Exist (Anti-Hallucination)

- ~~`.agent/workflows/pr-review.md`~~, ~~`.agents/skills/pr-review/`~~: there is no agy or codex `/pr-review` anywhere.
- ~~`VERBS["experts"]`~~: `experts` is a lazy proxy group, not a `VERBS` row.
- ~~a `--write` path for `PACKAGED_ONLY`~~: `write_assets()` skips `PACKAGED_SOURCES` by design.
- ~~a CI job that runs `packages/ai-parrot/tests/sdd/`~~ on pull requests (`test-core` runs root `tests/` only).

### Edit Sites (Blueprint Anchors)

| File | Anchor | Change |
|---|---|---|
| `scripts/sdd/check_asset_sync.py` | `if entry.source in PACKAGED_SOURCES:` in `find_problems` | D1 twin branch |
| `scripts/sdd/check_asset_sync.py` | `if any(not problem.startswith("baked-source:") for problem in problems):` in `main` | D1 hint split |
| `packages/ai-parrot/tests/sdd/test_installer.py` | `assert verb in VERBS.get(noun, {}), (noun, verb)` | D2 |
| `.github/workflows/ci.yml` | `  test-core:` (insert the new job before it) | D3 |
| `.claude/agents/sdd-autopilot.md` / `.agents/agents/sdd-autopilot/agent.md` | `# Stage 5: PR REVIEW against Jira AC (pr-review)` … `║  Jira review:` | D4 guard + `$PR_REVIEW` |
| `.claude/commands/sdd-tojira.md` / `.agent/workflows/sdd-tojira.md` | ``- `/pr-review` to auto-detect the Jira key from the spec`` | D4 wording |
| `packages/ai-parrot/src/parrot/sdd/audit.py` | `UNSHIPPED_COMMAND_RE = re.compile(` | D4 `SHIPPED_COMMANDS` |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- `check_asset_sync.py` stays stdlib-only and never imports `parrot`.
- Each task that edits a shipped twin runs `python scripts/sdd/check_asset_sync.py --write` and declares its exact
  `_assets/...` paths.
- CI wiring tests follow `tests/sdd_scripts/test_check_ledger_snapshot.py::TestCiWiring` (paths from `__file__`).

### Known Risks / Gotchas

- **Worker sandbox.** `.claude/agents/` is on the native worker's write-deny list
  (`parrot/sdd/scripts/native_claude_sandbox.py::_denied_write_paths`), and `.claude/commands/*` edits fail in every
  worker seat. Module 4 is therefore applied from a host session before the worker starts.
- **CI runner deps.** `uv run` from the workspace root installs the root project (which depends on `ai-parrot`) plus
  the `dev` group. That is how `install-guide` runs `packages/ai-parrot/tests/docs/`. If the new job hits a missing
  import on the runner, sync the package explicitly (`uv sync --package ai-parrot`) in that job. Do not widen to
  `--all-packages`.
- **Worktree imports.** Run tests with `PYTHONPATH` set to the worktree's `packages/*/src`.

### External Dependencies

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:0dba189f04c3465bb5136b7163b2662143f7fc499e485b364e05b45daf3f8d5f evaluation_digest=sha256:87e39a1bc983fa1d2c2e45c27b37ef0aafa32518bb5ed1049de8dbc23ff7df7b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/586016938951/scratchpad/dev-clone/sdd/specs/sdd-test-installer-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: sdd-tooling
- Unmapped tags: asset-sync, autopilot, ci, ledger-fix, packaged-assets, sdd-install
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "sdd-tooling"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "asset-sync",
      "autopilot",
      "ci",
      "ledger-fix",
      "packaged-assets",
      "sdd-install"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/586016938951/scratchpad/dev-clone/sdd/specs/sdd-test-installer-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:87e39a1bc983fa1d2c2e45c27b37ef0aafa32518bb5ed1049de8dbc23ff7df7b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:0dba189f04c3465bb5136b7163b2662143f7fc499e485b364e05b45daf3f8d5f",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Ship a neutral `/pr-review`, or guard the references? — *Resolved*: guard (D4). The body carries organisation
      data; a neutral command is a separate feature.
- [x] Fix the `experts` lookup by importing the click group, or by parsing its source? — *Resolved*: parse (D2).
      The import pulls in navconfig, and `cli.py` keeps it lazy for exactly that reason.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored from ledger group
> `fixgroup:42aa1f3940f6` by `/sdd-fix`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none` (internal CI/test tooling; the behaviour is documented in the script docstring and the ci.yml
  comments)
- **Pages**: none
- **API modules**: none

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-08 | Claude (`/sdd-fix`) | Initial spec from `issue:0faa53a0bf7b`, `issue:b7e1ccac4844`, `issue:dc01a1e828f3` |
