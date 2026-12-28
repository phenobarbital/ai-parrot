---
id: F008
query_id: Q019
type: grep
intent: "CI workflows and release tooling that name SDD paths, tests or the smoke job."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
lane_ids: [FC-010]
---

# F008 — CI workflows and release tooling that name SDD

## Summary

46 case-insensitive `sdd` lines in `.github/workflows`; `scripts/release.py` has none. `ci.yml` carries five SDD checks in its main job (ID collisions, task state, asset sync, asset audit with the literal `packages/ai-parrot/src/parrot/sdd/_assets` path, ledger snapshot) plus two dedicated jobs: `sdd-assets-wheel` (asserts the built `dist/ai_parrot-*.whl` carries the asset tree) and `sdd-installer-tests` (runs `packages/ai-parrot/tests/sdd/test_installer.py`). `release.yml` has a `smoke-sdd-foreign` job that runs `parrot sdd --help` and `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` from a wheel-only venv and is a `needs` of the publish job alongside `build-core`/`smoke-core`; that `needs` list has no build job for an SDD distribution. `techwiki.yml` runs `uv run parrot sdd techwiki bundle`; `nightly-tests.yml` runs `scripts/sdd/nightly_red_set.py`.

## Citations

- path: `.github/workflows/ci.yml`
  lines: 145-158
  symbol: root-script checks
  excerpt: |
      - name: Check SDD TASK-ID collisions (FEAT-387)
          uv run python -m scripts.sdd.check_id_collisions \
            --baseline scripts/sdd/.collision_baseline.json
      - name: Check stalled SDD task files
          uv run python -m scripts.sdd.check_task_state \
            --baseline scripts/sdd/.task_state_baseline.json

- path: `.github/workflows/ci.yml`
  lines: 160-178
  symbol: asset sync and audit steps
  excerpt: |
      # FEAT-633: parrot/sdd/_assets/ is a generated copy of the SDD sources (.claude/, .agents/,
      # .agent/, .codex/, sdd/); fail on any byte divergence. Fix: python scripts/sdd/check_asset_sync.py --write
      - name: Check packaged SDD assets are in sync (FEAT-633)
        run: python scripts/sdd/check_asset_sync.py --check
      - name: Scan packaged SDD assets for publication-unsafe content (FEAT-633)
          uv run --no-sync python -m parrot.sdd.audit
          packages/ai-parrot/src/parrot/sdd/_assets
          --root packages/ai-parrot/src/parrot/sdd/_assets

- path: `.github/workflows/ci.yml`
  lines: 193-197
  symbol: ledger snapshot check
  excerpt: |
      - name: Check SDD ledger snapshot removals (FEAT-712)
          uv run python -m scripts.sdd.check_ledger_snapshot \

- path: `.github/workflows/ci.yml`
  lines: 200-225
  symbol: job `sdd-assets-wheel`
  excerpt: |
    # FEAT-633 (codex S8): prove the BUILT wheel carries the SDD asset tree. `uv build` builds the
    sdd-assets-wheel:
      name: SDD assets ship in the ai-parrot wheel
          run: python scripts/sdd/check_asset_sync.py --wheel dist/ai_parrot-*.whl

- path: `.github/workflows/ci.yml`
  lines: 301-326
  symbol: job `sdd-installer-tests`
  excerpt: |
    # FEAT-992: the installer contract tests are the only check of what `parrot sdd install` writes into a
    # foreign repository (twin equality, `parrot sdd <noun> <verb>` resolution, autopilot agents). test-core
    sdd-installer-tests:
      name: SDD installer contract tests
        - name: SDD installer contract tests (FEAT-992)
          run: uv run pytest packages/ai-parrot/tests/sdd/test_installer.py -q

- path: `.github/workflows/release.yml`
  lines: 83-114
  symbol: job `smoke-sdd-foreign`
  excerpt: |
    # The RELEASED wheel drives the SDD flow in a foreign repo. `parrot sdd` ships in this release, so a failing
    smoke-sdd-foreign:
        - name: Probe for parrot sdd + the wheel-only test
            "$RUNNER_TEMP/wheelvenv/bin/parrot" sdd --help >/dev/null
            test -f packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py
        - name: Run the SDD flow from the wheel in a foreign repo
              "$RUNNER_TEMP/wheelvenv/bin/python" -m pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q --noconftest

- path: `.github/workflows/release.yml`
  lines: 588
  symbol: publish job `needs`
  excerpt: |
    needs: [build-core, smoke-core, smoke-sdd-foreign, build-tools, build-loaders, build-embeddings, build-pipelines, build-visualizations, build-integrations, build-formdesigner, build-server, build-advisors, build-semantic, build-navrules, build-parrot-codec, build-clients]

- path: `.github/workflows/techwiki.yml`
  lines: 14, 56
  symbol: techwiki bundle
  excerpt: |
          - 'sdd/config.json'
              uv run parrot sdd techwiki bundle \

- path: `.github/workflows/nightly-tests.yml`
  lines: 183
  symbol: nightly red set
  excerpt: |
    python scripts/sdd/nightly_red_set.py junit/ --out red-set.json $ARGS | tee -a "$GITHUB_STEP_SUMMARY"

- path: `.github/workflows/e2e.yml`
  lines: 107, 175
  symbol: artifact paths only
  excerpt: |
    sdd/state/FEAT-581/e2e/

- path: `scripts/release.py`
  lines: n/a
  symbol: no match for `sdd` (case-insensitive)

## Notes

- Hard-coded in CI and affected by a move: the wheel glob `dist/ai_parrot-*.whl` (ci.yml:225), the asset path (ci.yml:177-178), the test paths `packages/ai-parrot/tests/sdd/test_installer.py` (ci.yml:326) and `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` (release.yml:107, 114), and the job name "SDD assets ship in the ai-parrot wheel" (ci.yml:206).
- `scripts/release.py` not naming `sdd` means the version-bump tool has no SDD-specific entry; how it enumerates workspace packages (and whether a new `packages/parrot-sdd` would be picked up automatically) was not read.
- How `smoke-sdd-foreign` builds its wheel venv (which wheels it installs) lies between lines 85-104 and was not read; tests pinning these jobs exist in the root tree (`tests/sdd_scripts/test_sdd_installer_ci_job.py`, `test_nightly_tests_workflow.py`, `test_ci_run_policy.py`, `test_techwiki_workflow_contract.py` — FC-012).
- [cross-lane: type=wiki, intent=release-smoke-sdd-foreign scenarios and how the wheel-only venv is assembled]
