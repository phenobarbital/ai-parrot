---
id: FC-124
query_id: Q053
type: read
intent: "Release workflow: smoke-sdd-foreign and a satellite build job."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-124 — release.yml: per-package build jobs, a deploy needs list, and an SDD smoke bound to the core wheel

## Summary

Each pure-Python distribution has its own job in `.github/workflows/release.yml`: checkout, setup-uv, setup-python 3.12, `cd packages/<dist> && uv build --out-dir ../../dist`, upload artifact `dist-<short name>`. The `deploy` job lists every build and smoke job by name in `needs` and publishes with `skip-existing: true`. `smoke-sdd-foreign` needs only `build-core`: it downloads artifact `core-dist-linux-x86_64`, pip-installs `dist/ai_parrot-*-cp312-*.whl` plus pytest into a fresh venv, runs `parrot sdd --help`, and runs `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` with `--noconftest`. It assumes `parrot sdd` and its assets are inside the core wheel.

## Citations

- path: `.github/workflows/release.yml`
  lines: 76-81
  symbol: `smoke-core`
  excerpt: |
      smoke-core:
        needs: [build-core, build-tools]
        uses: ./.github/workflows/install-matrix.yml
        with:
          wheel-artifact-pattern: "{core-dist-*,dist-tools}"

- path: `.github/workflows/release.yml`
  lines: 83-87
  symbol: `smoke-sdd-foreign header`
  excerpt: |
      # The RELEASED wheel drives the SDD flow in a foreign repo. `parrot sdd` ships in this release, so a failing
      # probe fails the job instead of skipping it.
      smoke-sdd-foreign:
        needs: [build-core]
        runs-on: ubuntu-latest

- path: `.github/workflows/release.yml`
  lines: 94-103
  symbol: `artifact and install`
  excerpt: |
          - uses: actions/download-artifact@v8
            with:
              name: core-dist-linux-x86_64
              path: dist
          - name: Install the released wheel with its runtime dependencies into a fresh venv
            run: |
              python -m venv "$RUNNER_TEMP/wheelvenv"
              "$RUNNER_TEMP/wheelvenv/bin/python" -m pip install dist/ai_parrot-*-cp312-*.whl pytest
              WHEEL=$(ls "$PWD"/dist/ai_parrot-*-cp312-*.whl | head -1)
              echo "PARROT_WHEEL_PATH=$WHEEL" >> "$GITHUB_ENV"

- path: `.github/workflows/release.yml`
  lines: 104-114
  symbol: `probe and test`
  excerpt: |
          - name: Probe for parrot sdd + the wheel-only test
            run: |
              "$RUNNER_TEMP/wheelvenv/bin/parrot" sdd --help >/dev/null
              test -f packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py
          - name: Run the SDD flow from the wheel in a foreign repo
            run: |
              env -u PYTHONPATH -u PYTHONHOME -u VIRTUAL_ENV -u PARROT_VENV -u PARROT_PROJECT -u CLAUDE_PROJECT_DIR \
                "$RUNNER_TEMP/wheelvenv/bin/python" -m pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q --noconftest

- path: `.github/workflows/release.yml`
  lines: 168-192
  symbol: `build-embeddings`
  excerpt: |
      build-embeddings:
        runs-on: ubuntu-latest
          - name: Build package
            run: |
              cd packages/ai-parrot-embeddings
              uv build --out-dir ../../dist
              name: dist-embeddings
              path: dist/*

- path: `.github/workflows/release.yml`
  lines: 272-296
  symbol: `build-formdesigner`
  excerpt: |
      build-formdesigner:
              cd packages/parrot-formdesigner
              uv build --out-dir ../../dist
              name: dist-formdesigner

- path: `.github/workflows/release.yml`
  lines: 587-594
  symbol: `deploy`
  excerpt: |
      deploy:
        needs: [build-core, smoke-core, smoke-sdd-foreign, build-tools, build-loaders, build-embeddings, build-pipelines, build-visualizations, build-integrations, build-formdesigner, build-server, build-advisors, build-semantic, build-navrules, build-parrot-codec, build-clients]
        runs-on: ubuntu-latest
        if: github.event_name == 'release'
        environment:
          name: release
        permissions:
          id-token: write

- path: `.github/workflows/release.yml`
  lines: 609-620
  symbol: `publish`
  excerpt: |
          - name: Publish to PyPI
            uses: pypa/gh-action-pypi-publish@release/v1
            with:
              packages-dir: dist/
              # Every release builds ALL 28 packages, but only the ones whose
              # version moved since the last release can be uploaded — PyPI
              skip-existing: true

## Notes

- What `smoke-sdd-foreign` assumes about where SDD lives: (a) the wheel filename pattern `ai_parrot-*-cp312-*.whl`; (b) only the core artifact is downloaded, so no second wheel is available in `dist/`; (c) pip resolves the wheel's runtime dependencies from PyPI, so anything the core wheel does not depend on is not installed; (d) the test path is under `packages/ai-parrot/tests/sdd/`; (e) the env var `PARROT_WHEEL_PATH` carries a single wheel path to the test.
- Job name list seen (grep of job headers): build-core, smoke-core, smoke-sdd-foreign, build-tools, build-loaders, build-embeddings, build-pipelines, build-visualizations, build-integrations, build-formdesigner, build-server, build-advisors, build-semantic, build-navrules, build-parrot-codec, build-clients, deploy.
- The publish step moves every `*.whl` / `*.tar.gz` from all downloaded artifacts into `dist/` (lines 596-604), so any uploaded artifact is published; a job missing from `needs` would not block the deploy.
- The comment at 613 says "ALL 28 packages".
- The excerpts for build-embeddings / build-formdesigner join non-adjacent lines from the cited ranges. Lines 1-69, 116-165, 195-269, 298-583 were not read; `test_wheel_only_foreign_repo.py` itself was not opened.
- [cross-lane: type=read, intent=packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py — how it uses PARROT_WHEEL_PATH and whether it installs the wheel alone into the foreign repo]
