"""Provenance-blind verdict from Fable (FEAT-964). agy and Gemini never judge."""

from __future__ import annotations

import ast
import asyncio
import json
import os
import random
import re
import tempfile
from typing import Mapping, Sequence

from benchmarks.coder_seat_compare.models import Score, Verdict
from benchmarks.coder_seat_compare.task import TARGET_FUNCTIONS, _TASK_TEXT

JUDGE_MODEL = "claude-fable-5-2"
_LABELS = ("A", "B", "C", "D")
_JUDGE_TIMEOUT_S = 600.0
# Captured before `import parrot` loads project env files into os.environ.
_BASE_ENV = dict(os.environ)
_HEADER = re.compile(r"^### Candidate ([A-D])$", re.MULTILINE)


def _target_source(code: str) -> str:
    """Return normalized source for the target functions, or marked raw invalid source."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return "# does not parse\n" + code
    functions = {
        node.name: node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in TARGET_FUNCTIONS
    }
    return "\n\n".join(ast.unparse(functions[name]) for name in TARGET_FUNCTIONS if name in functions)


def build_packet(candidates: Mapping[str, str], scores: Sequence[Score], seed: int) -> tuple[str, dict[str, str]]:
    """Build a seeded, provenance-blind judge prompt and return its private label map."""
    if len(candidates) != len(_LABELS):
        raise ValueError(f"expected {len(_LABELS)} candidates, got {len(candidates)}")
    arms = sorted(candidates)
    random.Random(seed).shuffle(arms)
    label_map = dict(zip(_LABELS, arms, strict=True))
    by_arm = {score.arm: score for score in scores}
    missing_scores = sorted(set(arms) - set(by_arm))
    if missing_scores:
        raise ValueError(f"missing scores for {len(missing_scores)} candidates")

    sections = [
        "Evaluate four implementations of this task. Candidate provenance has been removed.",
        "",
        _TASK_TEXT.strip(),
    ]
    for label, arm in label_map.items():
        score = by_arm[arm]
        sections.extend(
            [
                "",
                f"### Candidate {label}",
                (
                    f"Executed checks: tests {score.tests_passed}/{score.tests_total}; "
                    f"lint clean: {'yes' if score.lint_clean else 'no'}; changed lines: {score.changed_lines}."
                ),
                "```python",
                _target_source(candidates[arm]),
                "```",
            ]
        )
    sections.extend(
        [
            "",
            "Judge correctness first, then clarity and efficiency of the code.",
            (
                'Answer with ONLY a JSON object: {"ranking": ["labels best first"], '
                '"notes": {"label": "one-paragraph rationale"}}.'
            ),
        ]
    )
    return "\n".join(sections) + "\n", label_map


def _parse_verdict(stdout: str, labels: Sequence[str]) -> Verdict:
    """Parse and validate a ``claude --output-format json`` verdict."""
    try:
        envelope = json.loads(stdout)
        text = envelope["result"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError("judge output is not a claude JSON result") from exc
    if not isinstance(text, str):
        raise ValueError("judge result is not text")

    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) < 3 or not lines[-1].strip().startswith("```"):
            raise ValueError("judge result has an unterminated code fence")
        stripped = "\n".join(lines[1:-1]).strip()
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ValueError("judge result is not JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("judge result must be an object")

    ranking = payload.get("ranking")
    notes = payload.get("notes", {})
    expected = list(labels)
    if not isinstance(ranking, list) or any(not isinstance(label, str) for label in ranking):
        raise ValueError("judge ranking must be a list of labels")
    if len(ranking) != len(expected) or set(ranking) != set(expected):
        raise ValueError("judge ranking must be a permutation of the candidate labels")
    if not isinstance(notes, dict) or any(not isinstance(label, str) for label in notes):
        raise ValueError("judge notes must be keyed by labels")
    unknown_notes = set(notes) - set(expected)
    if unknown_notes:
        raise ValueError(f"judge notes contain unknown labels: {sorted(unknown_notes)}")
    if any(not isinstance(note, str) for note in notes.values()):
        raise ValueError("judge notes must contain text")
    return Verdict(ranking=ranking, notes=notes)


async def judge(packet: str) -> Verdict:
    """Run Fable in an empty directory and parse its provenance-blind verdict."""
    labels = _HEADER.findall(packet)
    with tempfile.TemporaryDirectory(prefix="coder-seat-judge-") as temp_dir:
        try:
            process = await asyncio.create_subprocess_exec(
                "claude",
                "-p",
                packet,
                "--model",
                JUDGE_MODEL,
                "--output-format",
                "json",
                "--tools",
                "",
                cwd=temp_dir,
                env=_BASE_ENV,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise ValueError(f"judge failed to launch: {exc}") from exc
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=_JUDGE_TIMEOUT_S)
        except TimeoutError as exc:
            process.kill()
            await process.communicate()
            raise ValueError(f"judge timed out after {_JUDGE_TIMEOUT_S:g} seconds") from exc
    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip()[:300]
        raise ValueError(f"judge exited with code {process.returncode}: {detail}")
    return _parse_verdict(stdout.decode("utf-8", errors="replace"), labels)
