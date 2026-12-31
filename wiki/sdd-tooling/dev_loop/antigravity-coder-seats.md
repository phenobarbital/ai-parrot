---
title: Antigravity coder seats
summary: Running Google Antigravity as an sdd-coder seat, through the managed-agent API or the agy CLI, with cost provenance.
---

# Antigravity coder seats

## Purpose

Two `parrot-sdd-coder` roster backends run Google Antigravity as a task coder (FEAT-966):

| backend | transport | dispatcher | credentials |
|---|---|---|---|
| `google_antigravity` | API: the `antigravity-preview-09-2026` managed agent | `GoogleAntigravityDispatcher` | `GEMINI_API_KEY` or `GOOGLE_API_KEY` |
| `google_coding` | CLI: `agy` | `GoogleCodingDispatcher` | the official `agy` login |

Both are development-only: Antigravity is barred from reviewer roles (`JudgeBackend`, `CLAUDE.md`).

The live end-to-end runs are an operator step. On 2026-12-05 the Tier 1 live suite passed for both seats and for a
two-seat roster, and the Tier 2 script merged both backends.

## Public API

- [`GoogleAntigravityDispatcher`](ref:parrot.flows.dev_loop.dispatchers.google_antigravity) — the API seat
- [`build_baseline`](ref:parrot.flows.dev_loop.dispatchers.antigravity_remote) — hash the files uploaded to the sandbox
- [`diff_manifests`](ref:parrot.flows.dev_loop.dispatchers.antigravity_remote) — compare the remote tree with the baseline
- [`validate_remote_diff`](ref:parrot.flows.dev_loop.dispatchers.antigravity_remote) — return the paths safe to apply, or raise
- [`AgyUsageCodec`](ref:parrot.flows.dev_loop.dispatchers.agy_usage) — decode `agy` stream-json usage

## Configuration & Parameters

| setting | meaning | default |
|---|---|---|
| `DEV_LOOP_GOOGLE_ANTIGRAVITY_MODEL` | model of the API seat when the seat names none | `gemini-4-carbon` |
| `DEV_LOOP_GOOGLE_ANTIGRAVITY_BRIDGE` | `local_tools` or `remote_sync` | the profile default, `local_tools` |
| `max_remote_files` / `max_remote_bytes` | `remote_sync` limits (profile) | 2000 / 20,000,000 |
| roster `effort` | `thinking_level` of the API seat; rejected by the API, see Gotchas | unset |

### `google_coding` preflight

An attempt starts no `agy` process unless the managed permission hook is present, current and runnable in that
attempt's checkout (`parrot sdd install --host google`), and the binary is not the community snap. The roster probe
reports a snap `agy` seat as unavailable. The child process carries `PARROT_SDD_AGY_UNATTENDED=1`.

### Bridge modes of `google_antigravity`

The API refuses a managed agent without an environment, so both modes create a remote sandbox and delete it on
every exit path. The seat accepts task-scoped briefs only.

- **`local_tools`** (default): the agent calls cwd-confined function tools that run in the local sub-worktree.
  Nothing is synced from the sandbox; the agent is told that changes made there are lost.
- **`remote_sync`**: upload the declared files under `project/`, run the agent, take a strict (complete) listing,
  check the file and byte limits, download, diff against the baseline and apply only declared additions and
  modifications. It fails closed on an incomplete listing, a link, a protected path, a read-only change, an
  undeclared change or any deletion. Only files under `project/` and `scratch/` enter the manifest.

### Cost provenance and coverage

Each attempt records `total_cost_usd`, `cost_source` and `cost_coverage`.

| seat | cost | `cost_source` | `cost_coverage` |
|---|---|---|---|
| `google_antigravity`, cost computed | pricing-table estimate | `pricing_table_estimate` | `model_tokens_only` |
| `google_antigravity`, no usage or no price | unknown | `unavailable` | `unknown` |
| `google_coding`, stream reports a cost | provider value | `provider` | `unknown` |
| `google_coding`, no cost (as `agy` 1.5.24) | unknown | `quota/unavailable` | `unknown` |

A token-priced cost is an estimate covering model tokens only; Google also bills tool usage.

Per seat, over all attempts (retries and failures included): the cost is the sum of the known ones, or empty when
none is known; differing sources read `mixed`; coverage is `partial` when some attempts have a cost and others do
not, or their coverage differs. A `partial` seat total is not the billed total.

## Usage Examples

Roster seats (see `examples/sdd-coder-mcp.yaml`):

```yaml
- {label: antigravity, kind: mcp, backend: google_antigravity, model: gemini-4-neon}
- {label: agy,         kind: mcp, backend: google_coding,      model: gemini-4-neon-high}
```

Take `google_coding` model ids from `agy models`.

Run the live tests on a host with credentials, from the checkout under test.
Set `PROBE_DIR` to an absolute path for this run. Use a fresh directory under
`artifacts/private/<run-id>/` in the current checkout for a disposable verdict.
For a verdict needed after the worktree is removed, use a run directory under
`.parrot/research/FEAT-966/` in the primary checkout.

```bash
WT="$(pwd)"
PARROT_TEST_LIVE_ANTIGRAVITY=1 \
PARROT_LIVE_ANTIGRAVITY_REPORT="${PROBE_DIR:?Set PROBE_DIR to the absolute private run directory}/probe-verdict.json" \
PYTHONPATH="$WT/packages/ai-parrot/src:$WT/packages/ai-parrot-client-google/src" \
  pytest "$WT/packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py" -v
```

`-k probe` runs the capability probes only. The lifecycle tests run each backend, and both in one roster, through a
real merge. Models are overridden with `PARROT_LIVE_ANTIGRAVITY_API_MODEL` and `PARROT_LIVE_AGY_MODEL`.

The Tier 2 script drives a real `parrot mcp-local sdd-coder` server over stdio in a disposable repository:

```bash
PYTHONPATH="$WT/packages/ai-parrot/src:$WT/packages/ai-parrot-client-google/src" \
  python "$WT/scripts/sdd/verify_antigravity_coder_live.py" --backend both --out "$WT/artifacts/logs"
```

Exit 0 means every requested backend merged and its test passed, 1 a failure, 2 a missing prerequisite.

## Gotchas

- The API seat forwards a configured `thinking_level`, and the managed agent rejects it (observed 2026-12-05:
  `400 Unknown parameter 'thinking_level' at 'agent_config'`). Leave `effort` unset on `google_antigravity` seats and
  their `strong_models` entries, or each dispatch fails.
- A real remote listing carries directory entries, sizes as strings and `__pycache__` files. `remote_sync` passed the
  capability probe, but no live lifecycle run uses it (the default is `local_tools`).
- `--native-agy` of the Tier 2 script is not implemented and exits 2 (`issue:eccdc19fee8e`).
- A cancelled sdd-coder attempt leaves no attempt record (`issue:41f79fb1ad56`).
- In the `agy` probe, a command writing outside the checkout was blocked by the sandbox; no hook denial was seen.

## Related

- [sdd-worker as orchestrator](sdd-coder-orchestrator.md) — the roster, the loop and telemetry
- [Nova backend](nova-backend.md) — a sibling coder backend
