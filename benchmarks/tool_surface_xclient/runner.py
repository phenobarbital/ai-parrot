"""Run the tool-surface matrix across providers and write JSONL + Markdown results."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from pydantic import BaseModel, Field

from parrot.bots.agent import BasicAgent
from parrot.clients.factory import LLMFactory
from parrot.clients.tool_loop_guard import ToolLoopGuardConfig
from parrot.core.events.lifecycle.events.client import ClientRoundEvent

from .kb import TRUTH, KnowledgeBackend, Strictness
from .toolkits import USER_QUERY, CallLog, Variant, build_tools

logger = logging.getLogger("tool_surface_xclient")

MODELS: List[tuple[str, str, str]] = [
    # (provider label, tier, LLMFactory spec)
    # gpt-5.6 is excluded: OpenAIClient sends reasoning_effort with function tools on
    # /v1/chat/completions, which that model rejects with HTTP 400 (seen 2026-12-11).
    ("openai", "mid", "openai:gpt-5.4"),
    ("openai", "small", "openai:gpt-5.4-mini"),
    ("claude", "mid", "anthropic:claude-sonnet-5-5"),
    ("claude", "small", "anthropic:claude-haiku-5-5"),
    ("gemini", "mid", "google:gemini-3.8-flash"),
    ("gemini", "small", "google:gemini-3.5-flash-lite"),
    # ergo-1.0 was left out of the 2026-12-11 run: with botocore 1.35.36 (a venv behind uv.lock) its
    # tool round fails with "SDK_UNKNOWN_MEMBER"; it works with the locked botocore 1.40.61.
    ("nova", "mid", "nova:nova-pro"),
    ("nova", "small", "nova:nova-2-lite"),
]
VARIANTS: tuple[Variant, ...] = ("atomic", "atomic_guided", "atomic_guarded", "facade")
SCENARIOS: tuple[Strictness, ...] = ("happy", "trap", "hard_trap")


class Cell(BaseModel):
    """One (model, scenario, variant, repetition) run."""

    provider: str
    tier: str
    model: str
    scenario: str
    variant: str
    rep: int
    outcome: str = Field(description="PASS | WRONG | GAVE_UP | CAP | ERROR")
    facts_text: int = 0
    facts_json: int = 0
    json_called: bool = False
    llm_rounds: int = 0
    tool_calls: int = 0
    failed_calls: int = 0
    blocked_calls: int = 0
    backend_ops: int = 0
    total_tokens: Optional[int] = None
    latency_s: float = 0.0
    error: Optional[str] = None
    trace: List[str] = Field(default_factory=list)
    output_preview: str = ""


def _facts_in_text(text: str) -> int:
    low = text.lower()
    return sum(
        [
            bool(re.search(r"18[.,\s]?500", low)),
            "#emea-finops-l2" in low,
            bool(re.search(r"\b4\s*(?:-\s*)?(?:h\b|hrs?\b|horas?\b|hours?\b)", low)),
            "emea-ref-402b" in low,
        ]
    )


def _as_object(payload: Any) -> Optional[Dict[str, Any]]:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return None
    return payload if isinstance(payload, dict) else None


def _facts_in_json(payloads: Sequence[Any]) -> tuple[int, bool]:
    """Return ``(correct facts in the best payload, any payload asserted a value)``."""
    best, asserted = 0, False
    for raw in payloads:
        obj = _as_object(raw)
        if obj is None:
            continue
        hits = 0
        for key, truth in TRUTH.items():
            val = obj.get(key)
            if val is None or val == "":
                continue
            asserted = True
            if isinstance(truth, int):
                digits = re.sub(r"[^\d]", "", str(val).split(".")[0])
                hits += digits == str(truth)
            else:
                hits += str(val).strip().lower() == truth.lower()
        best = max(best, hits)
    return best, asserted


async def run_cell(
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
) -> Cell:
    """Execute one isolated cell with its own client, backend and toolkit.

    Args:
        provider: Provider label (e.g. ``"openai"``).
        tier: Model tier label (``"mid"`` or ``"small"``).
        spec: ``LLMFactory`` specification string (``"provider:model"``).
        scenario: Knowledge backend strictness scenario.
        variant: Tool surface variant under test.
        rep: 1-based repetition index.
        cap: Maximum model-issued tool calls before cancelling the run.
        timeout: Maximum wall-clock seconds for the cell.
        client_guard: Build the client with the core tool-loop guard on (``True``) or off (``False``).

    Returns:
        Completed ``Cell`` record for this run.
    """
    backend = KnowledgeBackend(scenario)
    log = CallLog(cap)
    tools, system_prompt = build_tools(variant, backend, log)
    client = LLMFactory.create(spec, tool_loop_guard=ToolLoopGuardConfig(enabled=client_guard))
    rounds = 0

    async def _on_round(_: ClientRoundEvent) -> None:
        nonlocal rounds
        rounds += 1

    client.events.subscribe(ClientRoundEvent, _on_round)
    agent = BasicAgent(
        name=f"bench_{provider}_{tier}_{variant}",
        llm=client,
        tools=tools,
        system_prompt=system_prompt,
        use_tools=True,
        auto_analyze=False,
        enable_memory=False,
        use_conversation_history=False,
    )

    async def _ask() -> Any:
        log.owner = asyncio.current_task()
        await agent.configure()
        # max_iterations only reaches clients that declare it (Google); the call cap bounds the rest.
        return await agent.ask(USER_QUERY, max_iterations=cap + 1, max_tokens=4096, use_conversation_history=False)

    cell = Cell(provider=provider, tier=tier, model=spec, scenario=scenario, variant=variant, rep=rep, outcome="ERROR")
    t0 = time.perf_counter()
    message: Any = None
    try:
        message = await asyncio.wait_for(asyncio.ensure_future(_ask()), timeout)
    except asyncio.CancelledError:
        if not log.cap_hit:
            raise
    except asyncio.TimeoutError:
        cell.error = f"timeout after {timeout:.0f}s"
    except Exception as exc:  # noqa: BLE001 - a provider failure is a data point, not a crash
        cell.error = f"{type(exc).__name__}: {str(exc)[:300]}"
    finally:
        try:
            await client.close()
        except Exception:  # noqa: BLE001
            logger.debug("client.close() failed for %s", spec)

    text = str(getattr(message, "output", "") or "")
    cell.latency_s = round(time.perf_counter() - t0, 2)
    cell.facts_text = _facts_in_text(text)
    cell.facts_json, asserted = _facts_in_json(log.json_payloads)
    cell.json_called = bool(log.json_payloads)
    cell.llm_rounds = rounds + (1 if message is not None else 0)
    cell.tool_calls = len(log.calls)
    cell.failed_calls = log.count("error", "empty")
    cell.blocked_calls = log.count("blocked")
    cell.backend_ops = backend.ops
    cell.total_tokens = getattr(getattr(message, "usage", None), "total_tokens", None)
    cell.trace = [f"{c['tool']}:{c['outcome']}:{c['detail']}" for c in log.calls]
    cell.output_preview = text.replace("\n", " ")[:240]
    if log.cap_hit:
        cell.outcome = "CAP"
    elif cell.error:
        cell.outcome = "ERROR"
    elif max(cell.facts_text, cell.facts_json) == len(TRUTH):
        cell.outcome = "PASS"
    elif asserted:
        cell.outcome = "WRONG"
    else:
        cell.outcome = "GAVE_UP"
    return cell


async def run_matrix(
    *,
    models: Sequence[tuple[str, str, str]],
    scenarios: Sequence[Strictness],
    variants: Sequence[Variant],
    reps: int,
    happy_reps: int,
    cap: int,
    timeout: float,
    per_provider: int,
    out_dir: Path,
    client_guard: bool = True,
) -> List[Cell]:
    """Run every cell, a bounded number at a time per provider, checkpointing to JSONL.

    Forwards ``client_guard`` to :func:`run_cell` so each client is built with the core
    tool-loop guard enabled or disabled.
    """
    checkpoint = out_dir / "cells.jsonl"
    gates: Dict[str, asyncio.Semaphore] = defaultdict(lambda: asyncio.Semaphore(per_provider))
    cells: List[Cell] = []

    async def _one(provider: str, tier: str, spec: str, scenario: Strictness, variant: Variant, rep: int) -> None:
        async with gates[provider]:
            cell = await run_cell(
                provider, tier, spec, scenario, variant, rep, cap=cap, timeout=timeout, client_guard=client_guard
            )
        cells.append(cell)
        with checkpoint.open("a", encoding="utf-8") as fh:
            fh.write(cell.model_dump_json() + "\n")
        # Progress goes straight to stdout: logging is disabled to silence per-tool error noise.
        sys.stdout.write(
            f"[{cell.outcome:7s}] {spec:30s} {scenario:9s} {variant:14s} #{rep} calls={cell.tool_calls} "
            f"failed={cell.failed_calls} rounds={cell.llm_rounds} tok={cell.total_tokens} "
            f"{cell.latency_s:.1f}s {cell.error or ''}\n"
        )
        sys.stdout.flush()

    jobs = [
        _one(provider, tier, spec, scenario, variant, rep)
        for provider, tier, spec in models
        for scenario in scenarios
        for variant in variants
        for rep in range(1, (happy_reps if scenario == "happy" else reps) + 1)
    ]
    await asyncio.gather(*jobs)
    return cells


def _avg(values: Iterable[Optional[float]]) -> str:
    nums = [v for v in values if v is not None]
    return f"{sum(nums) / len(nums):.1f}" if nums else "-"


def _row(group: List[Cell]) -> str:
    n = len(group)
    counts = {o: sum(1 for c in group if c.outcome == o) for o in ("PASS", "WRONG", "GAVE_UP", "CAP", "ERROR")}
    return (
        f"{counts['PASS']}/{n} | {counts['WRONG']} | {counts['GAVE_UP']} | {counts['CAP']} | {counts['ERROR']} | "
        f"{_avg(c.tool_calls for c in group)} | {_avg(c.failed_calls for c in group)} | "
        f"{_avg(c.llm_rounds for c in group)} | {_avg(c.total_tokens for c in group)} | "
        f"{_avg(c.latency_s for c in group)}"
    )


def render_report(cells: Sequence[Cell], *, cap: int) -> str:
    """Render the aggregate Markdown report."""
    head = "PASS | WRONG | GAVE_UP | CAP | ERROR | tool calls | failed calls | LLM rounds | tokens | latency s"
    lines = [
        "# Tool-surface benchmark across providers",
        "",
        f"Cells: {len(cells)} · call cap: {cap} · outcomes: PASS = all 4 facts correct (final text or `to_json` "
        "payload); WRONG = asserted values, not all correct; GAVE_UP = ended without asserting values; "
        "CAP = harness call cap hit.",
        "",
        "## By scenario and variant (all models)",
        "",
        f"| scenario | variant | {head} |",
        "|---|---|" + "---|" * 10,
    ]
    by_sv: Dict[tuple[str, str], List[Cell]] = defaultdict(list)
    by_psv: Dict[tuple[str, str, str], List[Cell]] = defaultdict(list)
    by_model: Dict[tuple[str, str, str], List[Cell]] = defaultdict(list)
    for c in cells:
        by_sv[(c.scenario, c.variant)].append(c)
        by_psv[(c.provider, c.scenario, c.variant)].append(c)
        by_model[(c.model, c.scenario, c.variant)].append(c)
    for scenario in SCENARIOS:
        for variant in VARIANTS:
            if (scenario, variant) in by_sv:
                lines.append(f"| {scenario} | {variant} | {_row(by_sv[(scenario, variant)])} |")
    lines += ["", "## By provider (trap + hard_trap)", "", f"| provider | scenario | variant | {head} |"]
    lines.append("|---|---|---|" + "---|" * 10)
    for provider in dict.fromkeys(c.provider for c in cells):
        for scenario in ("trap", "hard_trap"):
            for variant in VARIANTS:
                group = by_psv.get((provider, scenario, variant))
                if group:
                    lines.append(f"| {provider} | {scenario} | {variant} | {_row(group)} |")
    lines += ["", "## By model", "", f"| model | scenario | variant | {head} |", "|---|---|---|" + "---|" * 10]
    for (model, scenario, variant), group in sorted(by_model.items()):
        lines.append(f"| {model} | {scenario} | {variant} | {_row(group)} |")
    return "\n".join(lines) + "\n"
