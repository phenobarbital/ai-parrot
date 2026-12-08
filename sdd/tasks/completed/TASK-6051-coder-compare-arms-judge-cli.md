# TASK-6051: Comparison harness — arms, blind judge, report and CLI

**Feature**: FEAT-964 — Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat
**Spec**: `sdd/specs/amazon-ergo-code-seat.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6049, TASK-6048
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4, second half. Three model arms get the workspace TASK-6049 materializes:
**Ergo** through the production `nova` seat loop (`NovaCodeDispatcher.dispatch`), **codex**
`gpt-5.6-luna`, and **agy** `gemini-4-hydrogen`. The repository's code is the fourth (reference)
candidate. Every candidate is scored by `score_candidate`; then **Fable** (`claude-fable-5-2` through
the `claude` CLI) ranks the four with labels shuffled and provenance removed. agy and Gemini never judge.

Offline (no `--live`) the CLI only materializes and scores the reference — no network, no cost.

---

## Scope

**Ladder**: R7 · reuses `LLMCodeDispatcher.dispatch` (dispatchers/llm.py:167), `CostCalculator.cost_usd` (observability/cost/calculator.py:235), the agy flags of `GoogleCodingDispatcher` (google_coding.py:525) · est. 210 LOC of the module's 380

- Create `arms.py`, `judge.py`, `report.py`, `__main__.py` in `benchmarks/coder_seat_compare/`.
- Append the tests below to `tests/benchmarks/test_coder_seat_compare.py`.

**NOT in scope**: running `--live` (TASK-6052); committed results; any change to the dispatcher or to
TASK-6049's modules.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `benchmarks/coder_seat_compare/arms.py` | CREATE | argv builders, CLI arm runner, Ergo arm |
| `benchmarks/coder_seat_compare/judge.py` | CREATE | blind packet + Fable verdict |
| `benchmarks/coder_seat_compare/report.py` | CREATE | results.json + report.md |
| `benchmarks/coder_seat_compare/__main__.py` | CREATE | CLI |
| `tests/benchmarks/test_coder_seat_compare.py` | MODIFY | append tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from benchmarks.coder_seat_compare.models import ArmRun, CompareReport, Score, Verdict   # TASK-6049
from benchmarks.coder_seat_compare.task import SOURCE_FILE, TARGET_FUNCTIONS, materialize, _TASK_TEXT  # TASK-6049
from benchmarks.coder_seat_compare.score import score_candidate                          # TASK-6049
# lazy, inside run_ergo_arm only:
from parrot.flows.dev_loop.dispatchers import NovaCodeDispatcher   # verified: test_nova_dispatcher.py:4
from parrot.flows.dev_loop.models import NovaCodeDispatchProfile   # verified: test_nova_dispatcher.py:7
from parrot import conf                                            # verified: dispatchers/nova.py:39
# lazy, inside the cost helper only:
from parrot.observability.cost.calculator import CostCalculator   # verified: tests/sdd_scripts/test_price_coverage.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py
async def dispatch(self, *, brief: BaseModel, profile: LLMCodeDispatchProfile, output_model: Type[T],
                   run_id: str, node_id: str, cwd: str, session_host=None, labels=None) -> T:   # line 167
#   calls self._enforce_cwd_under_worktree_base(cwd) first (line 2393): raises DispatchExecutionError
#   when cwd is not under conf.WORKTREE_BASE_PATH.
#   prompt = "Input brief:\n" + brief.model_dump_json() + final_output instructions (line 2623)
#   Redis is best-effort: an unreachable server only logs a WARNING (line 2668-2680).
# NovaCodeDispatcher.__init__(*, max_concurrent: int, redis_url: str, stream_ttl_seconds: int)  # dispatchers/nova.py:79
# NovaCodeDispatchProfile fields: model, llm, max_tokens (4096, le=32768), timeout_seconds (1800, 60..7200),
#   max_turns (40), temperature (0.0), allowed_commands (includes "python", "pytest", "ruff")

# packages/ai-parrot/src/parrot/conf.py:974
WORKTREE_BASE_PATH = str(_worktree_root(BASE_DIR, override=config.get("WORKTREE_BASE_PATH", fallback=None)))
#   parrot.sdd.config.worktree_root_setting accepts an absolute override (sdd/config.py:148);
#   navconfig reads the environment, so exporting WORKTREE_BASE_PATH BEFORE `import parrot` moves it.

# CostCalculator().cost_usd(*, provider, model, input_tokens, output_tokens, ...) -> Optional[float]  # calculator.py:235
#   providers: "aws.bedrock", "openai", "gemini". Priced today: openai/gpt-5.6-luna (openai.json:158),
#   gemini/gemini-4-hydrogen (google.json:245). NOT priced: aws.bedrock/global.amazon.ergo-1.0 (added by TASK-6053).

# CLIs (on the host, ~/.local/bin):
#   codex exec: -m, -s/--sandbox, -C/--cd, --skip-git-repo-check, --ephemeral, --ignore-user-config, --json
#   agy: --print, --output-format (text|json|stream-json), --model, --dangerously-skip-permissions, --print-timeout
#   claude: -p/--print, --model, --output-format, --tools ("" disables built-in tools)
```

### Does NOT Exist
- ~~`codex exec` in a non-git directory without `--skip-git-repo-check`~~ — it refuses; the workdirs are outside any repository.
- ~~a usage/token return value from `dispatch()`~~ — it returns only `output_model`; Ergo token counts stay `None` unless captured otherwise (AC11).
- ~~public `render_markdown` / `write_report` in the spec skeleton~~ — **spec gap filled here**: `report.py` is a declared file whose functions the spec did not name; these two are the minimum the CLI needs.
- ~~an Ergo price row~~ — absent until TASK-6053; Ergo `cost_usd` is `None` in the TASK-6052 run (report states it, with tokens when known).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "benchmarks/coder_seat_compare/arms.py", "action": "CREATE"},
    {"path": "benchmarks/coder_seat_compare/judge.py", "action": "CREATE"},
    {"path": "benchmarks/coder_seat_compare/report.py", "action": "CREATE"},
    {"path": "benchmarks/coder_seat_compare/__main__.py", "action": "CREATE"},
    {"path": "tests/benchmarks/test_coder_seat_compare.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher.dispatch",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py#NovaCodeDispatcher",
    "sym:packages/ai-parrot/src/parrot/observability/cost/calculator.py#CostCalculator.cost_usd"
  ]
}
```

---

## Implementation Notes

### Decided at task time (bounded by the spec)
- **WORKTREE_BASE_PATH**: with `--live`, `__main__` creates the run's work root with
  `tempfile.mkdtemp(prefix="coder-seat-compare-")` (outside the repository) and exports
  `WORKTREE_BASE_PATH=<work root>` **before anything imports `parrot`** — because `dispatch()` refuses a
  cwd outside it. `run_ergo_arm` re-checks `conf.WORKTREE_BASE_PATH` contains the workdir and records a
  `failure_reason` instead of dispatching when it does not.
- **codex** gets `--skip-git-repo-check` and `--json` (usage events); **agy** gets
  `--dangerously-skip-permissions` (print mode otherwise blocks on tool approval). Both are listed
  in the report's Limits.
- **Judge packet** carries, per candidate, `ast.unparse` of the four target functions only — comments
  and formatting are normalized away so the reference cannot be recognized by its repository comments
  (AC10). A candidate that does not parse is shown raw, marked "does not parse".
- Arms run **sequentially** (ergo → codex → agy) so wall times are not contended.
- Every arm gets the same prompt: `_ARM_PROMPT = "Read TASK.md in the current directory and do what it says."`

### Key Constraints
- argv is never shell-interpolated; stdin is `/dev/null` for every CLI.
- No module imports `parrot` at module scope.

---

## Implementation Blueprint

### Steps (in order)
1. `arms.py` — *why*: `__main__` and the tests import its builders and runners.
2. `judge.py` — *why*: blind packet and verdict parsing are testable offline.
3. `report.py`, then `__main__.py`.
4. Append the tests; run them.

### `benchmarks/coder_seat_compare/arms.py` (CREATE)
```python
"""The three model arms of the coder-seat comparison (FEAT-964)."""

from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

from benchmarks.coder_seat_compare.models import ArmRun

CODEX_MODEL = "gpt-5.6-luna"
AGY_MODEL = "gemini-4-hydrogen"
ERGO_MODEL = "global.amazon.ergo-1.0"
ARM_TIMEOUT_S = 900.0

_ARM_PROMPT = "Read TASK.md in the current directory and do what it says."
_PROVIDERS = {"ergo": ("aws.bedrock", ERGO_MODEL), "codex": ("openai", CODEX_MODEL), "agy": ("gemini", AGY_MODEL)}


class _ErgoBrief(BaseModel):
    task: str


class _ErgoOutput(BaseModel):
    summary: str


def codex_argv(workdir: Path, prompt: str) -> list[str]:
    """codex exec in workspace-write mode inside *workdir*; the caller redirects stdin from /dev/null."""
    return ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "workspace-write",
            "--cd", str(workdir), "-m", CODEX_MODEL, "--ignore-user-config", "--json", prompt]


def agy_argv(prompt: str) -> list[str]:
    """agy print mode with the GoogleCodingDispatcher flags (google_coding.py:525)."""
    return ["agy", "--print", prompt, "--output-format", "stream-json", "--model", AGY_MODEL,
            "--dangerously-skip-permissions"]


def _cost(arm: str, input_tokens: Optional[int], output_tokens: Optional[int]) -> Optional[float]:
    """USD cost, or None when tokens or the price row are unknown — never 0.0 (AC11)."""
    if input_tokens is None or output_tokens is None or arm not in _PROVIDERS:
        return None
    from parrot.observability.cost.calculator import CostCalculator

    provider, model = _PROVIDERS[arm]
    return CostCalculator().cost_usd(provider=provider, model=model, input_tokens=input_tokens, output_tokens=output_tokens)


async def run_cli_arm(arm: str, argv: list[str], workdir: Path) -> ArmRun:
    """Launch *argv* with cwd=*workdir* (never through a shell), enforce ARM_TIMEOUT_S and record
    launch failure, non-zero exit or timeout as failure_reason. Raw stdout/stderr are written next to
    (never inside) *workdir* as ``<arm>.stdout.log`` / ``<arm>.stderr.log``."""
    started = time.monotonic()
    # FILL IN: asyncio.create_subprocess_exec(*argv, cwd=str(workdir), stdin=DEVNULL, stdout=PIPE,
    #   stderr=PIPE); wait_for(communicate(), ARM_TIMEOUT_S) — on timeout kill + wait and set
    #   failure_reason; OSError → launched=False with the message. Parse usage from the JSON lines:
    #   codex --json reports token usage on its turn-completion events, agy stream-json may report it;
    #   sum input/output tokens and count turns when present, else leave None (AC11, never 0).
    #   Return ArmRun(arm=arm, model=_PROVIDERS[arm][1], launched=..., failure_reason=...,
    #   elapsed_ms=int((time.monotonic() - started) * 1000), turns=..., input_tokens=..., output_tokens=...,
    #   cost_usd=_cost(arm, ...)).
    raise NotImplementedError


async def run_ergo_arm(workdir: Path, prompt: str) -> ArmRun:
    """Run the task through NovaCodeDispatcher.dispatch (dispatchers/llm.py:167) with
    NovaCodeDispatchProfile(model=ERGO_MODEL, max_tokens=8192, timeout_seconds=int(ARM_TIMEOUT_S))
    and cwd=*workdir*. Any exception becomes failure_reason; the arm never raises."""
    from parrot import conf
    from parrot.flows.dev_loop.dispatchers import NovaCodeDispatcher
    from parrot.flows.dev_loop.models import NovaCodeDispatchProfile

    started = time.monotonic()
    base = Path(conf.WORKTREE_BASE_PATH).resolve()
    if not workdir.resolve().is_relative_to(base):
        return ArmRun(arm="ergo", model=ERGO_MODEL, launched=False,
                      failure_reason=f"workdir {workdir} is not under WORKTREE_BASE_PATH={base}; export it before importing parrot")
    dispatcher = NovaCodeDispatcher(max_concurrent=1, redis_url="redis://localhost:6379/15", stream_ttl_seconds=600)
    profile = NovaCodeDispatchProfile(model=ERGO_MODEL, max_tokens=8192, timeout_seconds=int(ARM_TIMEOUT_S))
    # FILL IN: await dispatcher.dispatch(brief=_ErgoBrief(task=prompt), profile=profile,
    #   output_model=_ErgoOutput, run_id=f"coder-compare-{uuid.uuid4().hex[:8]}", node_id="ergo",
    #   cwd=str(workdir)); catch Exception → failure_reason (type + first 300 chars). Tokens/turns stay
    #   None unless the dispatcher exposes them without new production code (AC11).
    raise NotImplementedError
```
**Why**: the Ergo arm runs the exact seat loop that would ship (G4 asks whether Ergo works *as a
seat*); the CLI arms run their native harnesses, which the report must state.

### `benchmarks/coder_seat_compare/judge.py` (CREATE)
```python
"""Provenance-blind verdict from Fable (FEAT-964). agy and Gemini never judge."""

from __future__ import annotations

import ast
import asyncio
import json
import random
import re
import tempfile
from typing import Mapping, Sequence

from benchmarks.coder_seat_compare.models import Score, Verdict
from benchmarks.coder_seat_compare.task import TARGET_FUNCTIONS, _TASK_TEXT

JUDGE_MODEL = "claude-fable-5-2"
_LABELS = ("A", "B", "C", "D")
_JUDGE_TIMEOUT_S = 600.0
_HEADER = re.compile(r"^### Candidate ([A-D])$", re.MULTILINE)


def _target_source(code: str) -> str:
    """ast.unparse of the TARGET_FUNCTIONS in *code*; raw text marked 'does not parse' on SyntaxError."""
    # FILL IN: parse, keep top-level FunctionDef nodes named in TARGET_FUNCTIONS in that order,
    #   join their ast.unparse with blank lines; on SyntaxError return "# does not parse\n" + code.
    raise NotImplementedError


def build_packet(candidates: Mapping[str, str], scores: Sequence[Score], seed: int) -> tuple[str, dict[str, str]]:
    """Return (prompt, label_map). Candidates are shuffled with *seed* and labelled A–D; the prompt
    carries the task text, each candidate's target functions and its executed-check results, and no
    arm name, model id or path (AC10)."""
    arms = sorted(candidates)
    random.Random(seed).shuffle(arms)
    label_map = dict(zip(_LABELS, arms))
    by_arm = {s.arm: s for s in scores}
    # FILL IN: assemble the prompt: _TASK_TEXT; for each label a "### Candidate <L>" header, the
    #   check line (tests passed/total, lint clean, changed lines from by_arm[arm]) and a fenced
    #   python block with _target_source(candidates[arm]); then the instruction to answer with ONLY
    #   a JSON object {"ranking": [labels best first], "notes": {label: one-paragraph rationale}},
    #   judging correctness first, then clarity and efficiency of the code.
    raise NotImplementedError


def _parse_verdict(stdout: str, labels: Sequence[str]) -> Verdict:
    """Parse `claude --output-format json` stdout into a Verdict (label_map left empty).

    Raises:
        ValueError: When the output is not the expected JSON, or the ranking is not a permutation of
            *labels*, or a note names a label not in *labels*.
    """
    # FILL IN: json.loads(stdout)["result"] is the model text; strip an optional ``` fence; json.loads
    #   it; validate as documented — bounded by test_judge_rejects_unknown_label.
    raise NotImplementedError


async def judge(packet: str) -> Verdict:
    """Run `claude -p <packet> --model claude-fable-5-2 --output-format json --tools ""` in an empty
    temporary directory and parse the verdict. Labels are taken from the packet's
    "### Candidate <L>" headers.

    Raises:
        ValueError: On a non-zero exit, a timeout or an unparsable verdict.
    """
    labels = _HEADER.findall(packet)
    # FILL IN: create_subprocess_exec with cwd=tempfile.mkdtemp(), stdin DEVNULL, timeout
    #   _JUDGE_TIMEOUT_S; non-zero exit or timeout → ValueError; return _parse_verdict(stdout, labels).
    raise NotImplementedError
```

### `benchmarks/coder_seat_compare/report.py` (CREATE)
```python
"""results.json + report.md for the coder-seat comparison (FEAT-964)."""

from __future__ import annotations

from pathlib import Path

from benchmarks.coder_seat_compare.models import CompareReport


def render_markdown(report: CompareReport) -> str:
    """Per-arm table (tests, lint, changed lines, time, turns, tokens, cost — '—' for None), the
    blind ranking with its label map, and a "## Limits" section listing report.limits."""
    # FILL IN: build the markdown; None renders as "—", never 0 — bounded by AC11/AC12.
    raise NotImplementedError


def write_report(report: CompareReport, output_dir: Path) -> tuple[Path, Path]:
    """Write results.json (report.model_dump_json(indent=2)) and report.md into *output_dir*."""
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = output_dir / "results.json", output_dir / "report.md"
    json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path
```

### `benchmarks/coder_seat_compare/__main__.py` (CREATE)
```python
"""CLI: python -m benchmarks.coder_seat_compare [--live] [--output-dir DIR] [--seed N] (FEAT-964)."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import tempfile
from pathlib import Path

from benchmarks.coder_seat_compare.models import ArmRun, CompareReport
from benchmarks.coder_seat_compare.score import score_candidate
from benchmarks.coder_seat_compare.task import SOURCE_FILE, materialize

_REPO_ROOT = Path(__file__).resolve().parents[2]  # resolved before anything imports parrot (navconfig chdir)
_DEFAULT_OUTPUT = _REPO_ROOT / "benchmarks" / "coder_seat_compare" / "results"
_FIXED_LIMITS = [
    "One task, one repetition: a go/no-go for a plain seat, not a ranking of models.",
    "Ergo runs the parrot nova seat loop; codex (gpt-5.6-luna, a strong model) and agy run their own harnesses.",
    "Arms are isolated by directory only; a CLI arm could read files outside its workdir.",
    "agy runs with --dangerously-skip-permissions; codex with --skip-git-repo-check.",
]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m benchmarks.coder_seat_compare")
    parser.add_argument("--live", action="store_true", help="run the three model arms and the judge (costs money)")
    parser.add_argument("--output-dir", type=Path, default=_DEFAULT_OUTPUT)
    parser.add_argument("--seed", type=int, default=964)
    return parser


async def _amain(args: argparse.Namespace) -> CompareReport:
    work_root = Path(tempfile.mkdtemp(prefix="coder-seat-compare-"))
    if args.live:
        os.environ["WORKTREE_BASE_PATH"] = str(work_root)  # before any parrot import — dispatch() cwd guard
    pristine = work_root / "pristine"
    task_sha = materialize(_REPO_ROOT, pristine)
    runs = [ArmRun(arm="reference", launched=True)]
    scores = [await asyncio.to_thread(score_candidate, "reference", _REPO_ROOT / SOURCE_FILE, pristine)]
    limits = list(_FIXED_LIMITS)
    verdict = None
    if args.live:
        # FILL IN: import arms/judge here; for arm in ("ergo", "codex", "agy"): wd = work_root / arm;
        #   materialize(_REPO_ROOT, wd); run run_ergo_arm(wd, _ARM_PROMPT) / run_cli_arm("codex",
        #   codex_argv(wd, _ARM_PROMPT), wd) / run_cli_arm("agy", agy_argv(_ARM_PROMPT), wd); append the
        #   run and score_candidate(arm, wd / "models.py", pristine); a not-launched arm adds a limit.
        #   Then packet, label_map = build_packet({arm: code of each scored candidate}, scores, args.seed);
        #   verdict = await judge(packet); verdict.label_map = label_map. A judge failure leaves verdict
        #   None and adds a limit — bounded by AC10/AC12.
        pass
    return CompareReport(task_sha256=task_sha, seed=args.seed, runs=runs, scores=scores, verdict=verdict, limits=limits)


def main(argv: list[str] | None = None) -> int:
    """Run the comparison and write the report. Exit 0 when the report was written, 1 otherwise."""
    args = _build_parser().parse_args(argv)
    try:
        report = asyncio.run(_amain(args))
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"coder_seat_compare: {exc}", file=sys.stderr)
        return 1
    from benchmarks.coder_seat_compare.report import write_report

    json_path, md_path = write_report(report, args.output_dir)
    print(f"wrote {json_path} and {md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```
**Why**: offline runs touch nothing outside a temp dir and the output dir (AC8); `print` is allowed
only at this CLI boundary, as in `benchmarks/sdd_lsp/__main__.py`. Replace the `pass` with the live block.

### `tests/benchmarks/test_coder_seat_compare.py` (MODIFY — append at end of file)
```python
def test_packet_hides_provenance():
    # FILL IN: build_packet with candidates {"reference","ergo","codex","agy"} (any small valid
    #   python defining the four functions) and matching Score objects; assert none of
    #   "reference", "ergo", "codex", "agy", "gpt-5.6", "gemini", "global.amazon", "/" + "packages"
    #   appears in the prompt, and label_map is a permutation fixed by the seed (same seed → same map,
    #   another seed may differ) — AC10.
    ...


async def test_missing_usage_is_none_not_zero(tmp_path):
    import sys

    from benchmarks.coder_seat_compare.arms import run_cli_arm

    workdir = tmp_path / "codex"
    workdir.mkdir()
    run = await run_cli_arm("codex", [sys.executable, "-c", "pass"], workdir)
    assert run.launched and run.failure_reason is None
    assert run.input_tokens is None and run.output_tokens is None and run.cost_usd is None


def test_offline_run_makes_no_subprocess_for_model_arms(tmp_path, monkeypatch):
    # FILL IN: monkeypatch arms.run_cli_arm, arms.run_ergo_arm and judge.judge to raise if called;
    #   main(["--output-dir", str(tmp_path)]) == 0; results.json has one run (reference) whose score
    #   is deterministic_pass and verdict is null; WORKTREE_BASE_PATH was not exported — AC8.
    ...


def test_judge_rejects_unknown_label():
    # FILL IN: _parse_verdict on (a) non-JSON, (b) a ranking with "E", (c) a note for "E" each raises
    #   ValueError; a valid {"ranking": ["B","A"], "notes": {"A": "x"}} wrapped as {"result": "..."}
    #   parses with labels ("A","B").
    ...


def test_codex_argv_shape(tmp_path):
    from benchmarks.coder_seat_compare.arms import CODEX_MODEL, codex_argv

    argv = codex_argv(tmp_path, "do it")
    assert argv[:2] == ["codex", "exec"] and "--skip-git-repo-check" in argv
    assert argv[argv.index("-m") + 1] == CODEX_MODEL and argv[-1] == "do it"
```

### FILL IN checklist
- [ ] `arms.run_cli_arm` subprocess + usage parsing — AC11.
- [ ] `arms.run_ergo_arm` dispatch call — AC11, never raises.
- [ ] `judge._target_source`, `build_packet` prompt, `_parse_verdict`, `judge` subprocess — AC10.
- [ ] `report.render_markdown` — AC11/AC12.
- [ ] `__main__._amain` live block — AC10/AC12.
- [ ] the three test bodies marked FILL IN.

---

## Acceptance Criteria

- [ ] AC8: without `--live` no network call and no model CLI; the reference scores a full pass.
- [ ] AC10: the packet has no arm name, model id or path; label map attached after the verdict; judge is `claude-fable-5-2`.
- [ ] AC11: unknown usage is `None`, never zero.
- [ ] `ruff check` clean on the new files; all tests in the test file pass.

---

## Validation Commands

- `pytest tests/benchmarks/test_coder_seat_compare.py -q`

---

## Test Specification

See the appended tests in the blueprint.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6049 and TASK-6048 are `done`.
2. Verify the contract; implement; complete every FILL IN. Never launch `codex`, `agy` or `claude` here.
3. Run the Validation Command with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-amazon/src`.
4. Commit only the five files; close the task; fill the Completion Note.

---

## Completion Note


- Task: TASK-6051
- Feature: amazon-ergo-code-seat
- Implementation SHA: cbf734c70f6d88337554f591a1c6c4547382bd13
- Closed at (UTC): 2026-12-04T20:57:24+00:00
- Fix commits: cbf734c70f6d88337554f591a1c6c4547382bd13

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| notes | Review fixes cbf734c70f: process-group kill on timeout (blueprint prescribed a plain kill), unreadable models.py scores zero (coder-feedback:ea26c0dff972e73027ba4984), --output-dir resolved early. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 489.352s · Tokens: n/a |
