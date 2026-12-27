---
id: FW-004
query_id: Q004
type: wiki_query
intent: "Orient: release pipeline, per-package versions and the foreign-repo SDD smoke."
executed_at: 2026-12-27T13:52:35Z
duration_ms: 2404
parent_id: null
depth: 0
---

# FW-004 — Release pipeline and the `smoke-sdd-foreign` job

## Summary

`.github/workflows/release.yml` has one build job per distribution (`build-core` with a cibuildwheel matrix, then `build-tools`, `build-loaders`, `build-embeddings`, `build-pipelines`, `build-visualizations`, `build-integrations`, `build-formdesigner`, `build-server`, `build-advisors`, `build-semantic`, `build-navrules`, `build-parrot-codec`). `smoke-sdd-foreign` needs only `build-core`: it installs the single artifact `dist/ai_parrot-*-cp312-*.whl` plus pytest into a fresh venv, probes `parrot sdd --help`, and runs `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` with `--noconftest` and a scrubbed environment. A contract test (`test_release_matrix.py`) pins this: deploy needs the job, the job needs `build-core`, installs with `pip install dist/` (never `-e`), and has no conditional step. The smoke test imports `parrot.sdd.cli` and requires a `SCENARIOS` entry for every documented helper. No per-package version table was found in the wiki; versions are `dynamic` attributes (see FW-005 for the satellite form).

## Citations

- path: `.github/workflows/release.yml`
  lines: 76-115
  symbol: jobs `smoke-core`, `smoke-sdd-foreign` (wiki id `file:.github/workflows/release.yml`; page content truncated)
  excerpt: |
    smoke-sdd-foreign:
      needs: [build-core]
      ...
          name: core-dist-linux-x86_64
      ...
          "$RUNNER_TEMP/wheelvenv/bin/python" -m pip install dist/ai_parrot-*-cp312-*.whl pytest
          WHEEL=$(ls "$PWD"/dist/ai_parrot-*-cp312-*.whl | head -1)
          echo "PARROT_WHEEL_PATH=$WHEEL" >> "$GITHUB_ENV"
      ...
          "$RUNNER_TEMP/wheelvenv/bin/parrot" sdd --help >/dev/null

- path: `.github/workflows/release.yml`
  lines: 108-115
  symbol: smoke run step
  excerpt: |
    # --noconftest: the repo's conftest.py files put the checkout's sources on sys.path and import navconfig,
    # which needs an env/<env>/.env the wheel venv does not have. This test brings its own fixtures and must
    # exercise the wheel alone.
    - name: Run the SDD flow from the wheel in a foreign repo
      run: |
        env -u PYTHONPATH -u PYTHONHOME -u VIRTUAL_ENV -u PARROT_VENV -u PARROT_PROJECT -u CLAUDE_PROJECT_DIR \
          "$RUNNER_TEMP/wheelvenv/bin/python" -m pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q --noconftest

- path: `.github/workflows/release.yml`
  lines: 76-81
  symbol: `smoke-core`
  excerpt: |
    smoke-core:
      needs: [build-core, build-tools]
      uses: ./.github/workflows/install-matrix.yml
      with:
        # download-artifact `pattern:` is a minimatch glob: braces match core-dist-* and dist-tools.
        wheel-artifact-pattern: "{core-dist-*,dist-tools}"

- path: `packages/ai-parrot/tests/docs/test_release_matrix.py`
  lines: 74-83
  symbol: `test_deploy_needs_sdd_foreign_smoke` (wiki id `sym:packages/ai-parrot/tests/docs/test_release_matrix.py#test_deploy_needs_sdd_foreign_smoke`, score=0.95; file page score=1.00)
  excerpt: |
    job = jobs["smoke-sdd-foreign"]
    assert "smoke-sdd-foreign" in jobs["deploy"]["needs"] and "build-core" in job["needs"]
    runs = "\n".join(step.get("run", "") for step in job["steps"])
    assert "pip install dist/" in runs and " -e " not in runs and "pip install ." not in runs
    assert "test_wheel_only_foreign_repo.py" in runs and "-u PYTHONPATH" in runs and "-u CLAUDE_PROJECT_DIR" in runs
    # `parrot sdd` ships: a failing probe must fail the job, never downgrade it to a skipped `::notice::`.
    assert not any("if" in step for step in job["steps"]) and "::notice::" not in runs

- path: `packages/ai-parrot/tests/docs/test_release_matrix.py`
  lines: 55-61
  symbol: `test_deploy_needs_smoke_gate`
  excerpt: |
    assert "smoke-core" in jobs["deploy"]["needs"]
    assert jobs["smoke-core"]["uses"].endswith("install-matrix.yml")
    assert "build-core" in jobs["smoke-core"]["needs"]
    assert "build-tools" in jobs["smoke-core"]["needs"]   # rev 0.5 C20: ai-parrot-tools wheel installed alongside core

- path: `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`
  lines: 1-24
  symbol: module (wiki id `file:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`)
  excerpt: |
    C3 (FEAT-633 rev 0.2/0.3): prove the SDD flow from the BUILT WHEEL in a clean foreign repo.
    ``PARROT_WHEEL_PATH`` (TASK-4094): when set, that wheel is installed instead of building one.
    from parrot.sdd.cli import VERBS, sdd
    # outline:
    def managed_home(wheel, tmp_path_factory): ~/.parrot-like tree whose venv has ONLY the wheel + its declared runtime deps (non-editable).
    def _python_for(wheel): The interpreter the wheel was built for (``cp311`` → 3.11); pure-Python wheels get 3.12.
    def test_install_then_every_documented_helper_invocation(managed_home, tools_dir, foreign_repo, tmp_path)
    def test_installed_hook_project_venv_only(wheel, tools_dir, foreign_repo, tmp_path): C25: ai-parrot lives ONLY in ``<repo>/.venv`` ...
    def test_wheel_only_procedure(managed_home, tools_dir, foreign_repo): FEAT-891: the wheel installs and runs the procedure graph in a foreign repository.

- path: `sdd/tasks/completed/TASK-4094-core-wheel-matrix.md`
  lines: 48-60
  symbol: C3 scope (wiki score=0.92)
  excerpt: |
    - **C3 — wheel-only foreign-repo SDD smoke in the release.** Besides `smoke-core` ..., `release.yml` gains a
      Linux-only `smoke-sdd-foreign` job that proves the RELEASED core wheel can drive the SDD flow in a repo that
      is not ai-parrot: it installs the linux x86_64 wheel **with its declared runtime dependencies** (no editable
      install) into a fresh venv, then runs ... `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`

- path: `sdd/tasks/completed/TASK-5651-procedure-smoke-and-pilot-e2e.md`
  lines: 63-94
  symbol: smoke contract notes (wiki score=0.84)
  excerpt: |
    SCENARIOS: dict[str, Scenario] = {                                # :363 — keyed by the helper MODULE name
    def wheel(tmp_path_factory) -> Path: ...                          # :477 fixture — uses $PARROT_WHEEL_PATH or runs `uv build --wheel`
    def test_install_then_every_documented_helper_invocation(...): ...     # :601 — every documented helper needs a SCENARIOS entry
    - ~~A fast path for the wheel smoke~~ — it builds a wheel (`uv build`) unless `PARROT_WHEEL_PATH`

- path: `wiki/operations/install/global-runtime.md`
  lines: 17-22
  symbol: supported platforms
  excerpt: |
    > **Supported platforms.** The global install is officially supported on **Linux x86_64** only. Linux aarch64 (ARM
    > servers) is not supported: no wheel is published for it and the installer refuses it.

- path: `sdd/tasks/completed/TASK-412-release-deploy-job.md`
  lines: n/a (wiki hit only, score=0.94; not opened)
  symbol: "TASK-412: Add Deploy Job — Publish All Packages to PyPI"
  excerpt: |
    TASK-412: Add Deploy Job — Publish All Packages to PyPI

- path: `.github/workflows/install-matrix.yml`
  lines: n/a (named by release.yml line 78 and by test_release_matrix.py)
  symbol: reusable clean-install smoke workflow used by `smoke-core`
  excerpt: |
    uses: ./.github/workflows/install-matrix.yml

## Notes

- Recorded shape that a new distribution meets: the smoke venv is built from ONE wheel file matched by the glob `ai_parrot-*-cp312-*.whl` out of the `core-dist-linux-x86_64` artifact; "its declared runtime dependencies" come from PyPI at install time. `smoke-core` already takes two artifacts (`{core-dist-*,dist-tools}`), which is the recorded precedent for a second wheel in a smoke job (rev 0.5 C20).
- The contract test asserts literal strings in the job (`pip install dist/`, no ` -e `, no `if:` step); the wheel fixture names the wheel by `PARROT_WHEEL_PATH` and `_python_for(wheel)` reads the cp tag ("pure-Python wheels get 3.12").
- Experience pitfall `experience::pit-0c3021245011` (score=1.00) records a `CalledProcessError` from `_install_all_hosts` (test line 777) running `parrot sdd install --host ...`; it carries no root cause.
- The deploy job itself is outside the indexed (truncated) part of the release.yml page; the wiki also lists `sdd/tasks/completed/TASK-412-release-deploy-job.md` ("Add Deploy Job — Publish All Packages to PyPI", score=0.94), not opened here.
- No wiki/ or docs/ page mentions `smoke-sdd-foreign` by name; one grep hit for "wheel-only|foreign repo" in wiki/ (`wiki/operations/install/global-runtime.md`, 1 line).
- [cross-lane: type=read, intent=.github/workflows/release.yml deploy job: its needs list, which dist-* artifacts it downloads/publishes, and how a new build-<pkg> job is wired in]
- [cross-lane: type=read, intent=.github/workflows/install-matrix.yml and scripts/install/smoke_install.py — whether the clean-install smoke calls any parrot sdd command]
- [cross-lane: type=grep, intent=version lockstep sources (parrot/version.py, per-package version modules, the /release skill bump list) to see where a new distribution's version must be added]
