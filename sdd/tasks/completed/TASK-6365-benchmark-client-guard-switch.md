# TASK-6365: `--client-guard {on,off}` switch for the cross-provider benchmark

**Feature**: FEAT-1013 — Client Tool-Loop Spiral Guards (core) & GoogleGenAIClient Streaming Parity
**Spec**: `sdd/specs/google-tool-loop-guards.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6362
**Assigned-to**: unassigned

---

## Context

Spec Goal G7, §3 Module 4, acceptance criterion 9. The feature is accepted only with a live cross-provider run
that compares the core guard on and off. `benchmarks/tool_surface_xclient` builds one client per cell with
`LLMFactory.create(spec)`; this task threads a `--client-guard {on,off}` flag down to that call as
`tool_loop_guard=ToolLoopGuardConfig(enabled=...)`, so the `atomic` variant measures the core guard on each provider.
The existing `atomic_guarded` variant (the tool-level prototype) stays unchanged as the reference.

---

## Scope

**Ladder**: R6 · reuses `run_cell` / `LLMFactory.create(spec)` (`benchmarks/tool_surface_xclient/runner.py:113-120`), `LLMFactory.create(..., **kwargs)` forwarding (`packages/ai-parrot/src/parrot/clients/factory.py:257-339`) · est. ~20 LOC

- Add `--client-guard` (choices `on` / `off`, default `on`) to `__main__.py` and pass it to `run_matrix`.
- Add a keyword-only `client_guard: bool = True` to `run_matrix` and `run_cell`; build each client with
  `LLMFactory.create(spec, tool_loop_guard=ToolLoopGuardConfig(enabled=client_guard))`.
- Append `test_llm_factory_forwards_tool_loop_guard` to `test_tool_loop_guard_wiring.py` (created by TASK-6362).

**NOT in scope**:
- Running the live benchmark (spec AC 9) — needs live provider keys and runs on the host, not in a worker sandbox
  (spec Worktree Strategy). It is a host step before `/sdd-done`.
- Counting core-guard refusals in `CallLog` or the report (see Implementation Notes).
- Any change to `kb.py`, `toolkits.py`, the variants or the report renderer.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `benchmarks/tool_surface_xclient/__main__.py` | MODIFY | `--client-guard` flag, forwarded to `run_matrix` |
| `benchmarks/tool_surface_xclient/runner.py` | MODIFY | `client_guard` keyword threaded to `LLMFactory.create` |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py` | MODIFY | Append a test that `LLMFactory.create(..., tool_loop_guard=...)` reaches each benchmark provider |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
from parrot.clients.factory import LLMFactory  # verified: benchmarks/tool_surface_xclient/runner.py:18
from parrot.clients.tool_loop_guard import ToolLoopGuardConfig  # created by TASK-6360; accepted by AbstractClient.__init__ after TASK-6362
```

### Existing Signatures to Use
```python
# benchmarks/tool_surface_xclient/__main__.py
def _parse_args() -> argparse.Namespace:  # line 16
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)  # line 27 (count 1)
    return parser.parse_args()
async def _async_main(args: argparse.Namespace) -> str:  # line 31 — calls run_matrix(..., out_dir=args.out,)  (count 1)

# benchmarks/tool_surface_xclient/runner.py
async def run_cell(
    provider: str, tier: str, spec: str, scenario: Strictness, variant: Variant, rep: int, *, cap: int, timeout: float
) -> Cell:  # line 113-115 (signature line count 1)
    client = LLMFactory.create(spec)  # line 120 (count 1)
async def run_matrix(*, models, scenarios, variants, reps: int, happy_reps: int, cap: int, timeout: float,
                     per_provider: int, out_dir: Path) -> List[Cell]:  # lines 189-200
    cell = await run_cell(provider, tier, spec, scenario, variant, rep, cap=cap, timeout=timeout)  # line 208 (count 1)

# packages/ai-parrot/src/parrot/clients/factory.py:257
def create(llm: str, model_args: Optional[Dict[str, Any]] = None, tool_manager: Optional[Any] = None, **kwargs) -> AbstractClient:
    # merges **kwargs into the client constructor (line 335: init_params.update(kwargs))
# Every provider in MODELS forwards **kwargs to AbstractClient.__init__:
#   openai_base.py:144, anthropic/client.py:264, google/client.py:226, amazon/bedrock.py:370
```

### Does NOT Exist
- ~~`run_cell(..., guard=...)` / `run_matrix(..., guard=...)`~~ — the new keyword is `client_guard`.
- ~~`benchmarks/tool_surface_xclient/tests/`~~ — there is no benchmark test package; do not create one (spec §6 declares no benchmark test file).
- ~~`LLMFactory.create(spec, tool_loop_guard=...)` before TASK-6362~~ — the keyword only takes effect once `AbstractClient.__init__` accepts it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "benchmarks/tool_surface_xclient/__main__.py",
      "action": "MODIFY"
    },
    {
      "path": "benchmarks/tool_surface_xclient/runner.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:benchmarks/tool_surface_xclient/runner.py#run_cell",
    "sym:benchmarks/tool_surface_xclient/runner.py#run_matrix",
    "sym:packages/ai-parrot/src/parrot/clients/factory.py#LLMFactory.create"
  ]
}
```

---

## Implementation Notes

- **Refusals are invisible to `CallLog`.** A call the core guard refuses never reaches the benchmark's tool
  functions, so `CallLog` neither counts it nor applies the `--cap` to it. On OpenAI, Anthropic and Nova (no spiral
  halt, spec Non-Goals) a model that keeps calling an exhausted tool loops until `--timeout` and the cell ends as
  `ERROR` ("timeout after …s"). Do not change the counting in this task; when the host runs AC 9, compare `ERROR`
  cells and `llm_rounds` between the `off` and `on` runs as well as `tool_calls`, and report timeouts per provider.
- Keep `default="on"`: it matches the client default (`ToolLoopGuardConfig()` is enabled).
- Recommended evidence layout for the host run (AC 9):
  `python -m benchmarks.tool_surface_xclient --variants atomic --scenarios trap hard_trap --reps 3 --client-guard off --out artifacts/logs/FEAT-1013/client-guard-off`
  and the same with `--client-guard on --out artifacts/logs/FEAT-1013/client-guard-on`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the CLI flag and forward it — *why*: G7, the run must be switchable without editing code.
2. Thread `client_guard` through `run_matrix` → `run_cell` → `LLMFactory.create` — *why*: each cell builds its own client.
3. Run the wiring kill-switch test, `ruff check` both files, and `python -m benchmarks.tool_surface_xclient --help`.

### `benchmarks/tool_surface_xclient/__main__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'parser.add_argument("--out", type=Path, default=RESULTS_DIR)' __main__.py) — line 27
# AFTER — insert below it:
    parser.add_argument(
        "--client-guard",
        choices=("on", "off"),
        default="on",
        help="Build every client with the core FEAT-1013 tool-loop guard enabled (on) or disabled (off).",
    )

# occurrences: 1 (verified: grep -c 'out_dir=args.out,' __main__.py) — inside _async_main's run_matrix(...) call
# AFTER — insert below it:
        client_guard=args.client_guard == "on",
```

### `benchmarks/tool_surface_xclient/runner.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from parrot.clients.factory import LLMFactory' runner.py) — line 18
# AFTER — insert below it:
from parrot.clients.tool_loop_guard import ToolLoopGuardConfig

# occurrences: 1 (verified: grep -c 'provider: str, tier: str, spec: str, scenario: Strictness, variant: Variant, rep: int, \*, cap: int, timeout: float' runner.py)
# REPLACE that signature line with:
    provider: str,
    tier: str,
    spec: str,
    scenario: Strictness,
    variant: Variant,
    rep: int,
    *,
    cap: int,
    timeout: float,
    client_guard: bool = True,
# and document `client_guard` in the run_cell docstring ("build the client with the core tool-loop guard on/off").

# occurrences: 1 (verified: grep -c 'client = LLMFactory.create(spec)' runner.py) — line 120
# REPLACE with:
    client = LLMFactory.create(spec, tool_loop_guard=ToolLoopGuardConfig(enabled=client_guard))

# run_matrix signature (lines 189-200): add `client_guard: bool = True,` after `out_dir: Path,`
# occurrences: 1 (verified: grep -c 'cell = await run_cell(provider, tier, spec, scenario, variant, rep, cap=cap, timeout=timeout)' runner.py)
# REPLACE with:
            cell = await run_cell(
                provider, tier, spec, scenario, variant, rep, cap=cap, timeout=timeout, client_guard=client_guard
            )
```
**Why**: one CLI flag and one constructor keyword (spec §3 delegation table). `LLMFactory.create` merges `**kwargs`
into the constructor, and every provider in `MODELS` forwards them to `AbstractClient.__init__`.

### `packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py` (MODIFY — append)
```python
# AFTER — append at end of file (TASK-6362 created it); add `from parrot.clients.factory import LLMFactory` to the imports
@pytest.mark.parametrize(
    "spec",
    ["openai:gpt-5.4", "anthropic:claude-sonnet-5-5", "google:gemini-3.8-flash"],
)
def test_llm_factory_forwards_tool_loop_guard(spec: str) -> None:
    """The benchmark's --client-guard path: LLMFactory.create(..., tool_loop_guard=...) reaches AbstractClient."""
    # FILL IN: pytest.importorskip the provider's satellite package when absent; build the client with
    #   LLMFactory.create(spec, api_key="test-key", tool_loop_guard=ToolLoopGuardConfig(enabled=False)) and assert
    #   client._tool_loop_guard_config.enabled is False; then without the keyword assert it is enabled (default)
```
**Why**: the benchmark package has no tests and spec §6 declares none, so the switch's mechanism — the factory
forwarding the keyword to the providers the benchmark runs — is tested where the keyword is defined. Nova is not in
the list because its Bedrock-based client may touch AWS configuration when constructed; add it only if it builds
offline. If one of the three needs credentials at construction, skip it with a reason rather than mocking them.

### FILL IN checklist
- [ ] `test_tool_loop_guard_wiring.py::test_llm_factory_forwards_tool_loop_guard` — body; bounded by AC 8 ("on every provider")
- [ ] confirm `--help` lists `--client-guard` and that `ruff check` passes

---

## Acceptance Criteria

- [ ] `python -m benchmarks.tool_surface_xclient --help` lists `--client-guard {on,off}`.
- [ ] Each cell's client is built with `tool_loop_guard=ToolLoopGuardConfig(enabled=<flag>)`.
- [ ] `ruff check benchmarks/tool_surface_xclient/__main__.py benchmarks/tool_surface_xclient/runner.py packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py` exits 0.
- [ ] `test_llm_factory_forwards_tool_loop_guard` passes for every provider it does not skip.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard_wiring.py -q`

---

## Test Specification

No new test file: spec §6 declares none for the benchmark. This task appends
`test_llm_factory_forwards_tool_loop_guard` to TASK-6362's `test_tool_loop_guard_wiring.py` (see the Blueprint);
`test_kill_switch_restores_legacy_behaviour` (TASK-6362) covers what the disabled config does once it arrives.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug google-tool-loop-guards --feature-id FEAT-1013`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/google-tool-loop-guards.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/google-tool-loop-guards.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src`; run the `--help` check from the worktree root
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6365 google-tool-loop-guards verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6365
- Feature: google-tool-loop-guards
- Implementation SHA: f1d0e5c44db561c7349c09c20db08786030848a5
- Closed at (UTC): 2026-12-11T20:07:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 131.1s · Tokens: 91739/8047 |
