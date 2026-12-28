---
id: F028
query_id: Q054
type: read
intent: "Install matrix workflow."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-125]
---

# F028 — install-matrix.yml: smokes the core and tools wheels only; no SDD mention

## Summary

`.github/workflows/install-matrix.yml` (70 lines) is a reusable workflow that runs `scripts/install/smoke_install.py` on ubuntu, macOS and Windows (only ubuntu is blocking). Its default spec is `"ai-parrot ai-parrot-tools"`. When called with a wheel artifact pattern it selects exactly two wheels, `dist/ai_parrot-*.whl` (matched by Python tag and platform) and `dist/ai_parrot_tools-*.whl`, and fails if either is missing. The file contains no reference to SDD.

## Citations

- path: `.github/workflows/install-matrix.yml`
  lines: 3-11
  symbol: `inputs`
  excerpt: |
      workflow_dispatch:
        inputs:
          spec: {description: "pip requirements to install (whitespace-separated)", default: "ai-parrot ai-parrot-tools", type: string}
      workflow_call:
        inputs:
          spec: {type: string, default: "ai-parrot ai-parrot-tools", required: false}
          wheel-artifact-pattern: {type: string, default: "", required: false}

- path: `.github/workflows/install-matrix.yml`
  lines: 18-26
  symbol: `matrix`
  excerpt: |
            os: [ubuntu-latest, macos-latest, windows-latest]   # Linux aarch64 dropped (owner decision 2026-10-29)
            include:
              - os: ubuntu-latest
                official: true
        continue-on-error: ${{ matrix.official != true }}

- path: `.github/workflows/install-matrix.yml`
  lines: 52-64
  symbol: `wheel selection`
  excerpt: |
              for w in sorted(glob.glob("dist/ai_parrot-*.whl")):
                TOOLS=$(ls dist/ai_parrot_tools-*.whl 2>/dev/null | head -1 || true)
                # A pattern means "smoke THESE wheels": never fall back to the published PyPI release.
                ARGS=(--wheel "$CORE" --wheel "$TOOLS")

- path: `.github/workflows/install-matrix.yml`
  lines: 66-67
  symbol: `smoke call`
  excerpt: |
              uv run --no-project --python "$IN_PYTHON" scripts/install/smoke_install.py \
                "${ARGS[@]}" --python "$IN_PYTHON" --json-out "smoke-$IN_OS.json"

## Notes

- With `--wheel` arguments the smoke installs only those two local wheels; any further distribution would come from PyPI through dependency resolution, if one of the two wheels depended on it.
- What `scripts/install/smoke_install.py` checks after installing (for example whether it runs `parrot sdd` or `parrot self doctor`) was not read.
- [cross-lane: type=grep, intent=scripts/install/smoke_install.py and the SCENARIOS table mentioned in project memory — which parrot sdd commands the install smoke runs]
