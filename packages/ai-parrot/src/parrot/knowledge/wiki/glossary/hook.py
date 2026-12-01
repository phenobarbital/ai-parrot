"""Prompt-time glossary injection for coding hosts (FEAT-917).

This module intentionally uses only the standard library and the glossary's
standard-library modules because it runs for every submitted prompt.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence, TextIO

from parrot.knowledge.wiki.glossary.bank import find_repo_plane_dir, load_bank
from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher
from parrot.knowledge.wiki.glossary.render import render_glossary_block

logger = logging.getLogger(__name__)
HOSTS = ("claude", "codex", "agy")
HOOK_SUBCOMMAND = "glossary-hook"
TIME_BUDGET_SECONDS = 1.5
TOOL_HINT = "glossary_define"
_PROMPT_KEYS = {"claude": "prompt", "codex": "prompt", "agy": "lastUserInput"}


def host_from_argv(argv: Sequence[str]) -> Optional[str]:
    """Parse ``--host X`` or ``--host=X`` and return a known host.

    Args:
        argv: Arguments following the ``glossary-hook`` subcommand.

    Returns:
        The requested host, or ``None`` for a missing, malformed, or unknown
        host option.
    """
    for index, argument in enumerate(argv):
        if argument.startswith("--host="):
            host = argument.partition("=")[2]
            return host if host in HOSTS else None
        if argument == "--host":
            if index + 1 >= len(argv):
                return None
            host = argv[index + 1]
            return host if host in HOSTS else None
    return None


def extract_prompt(host: str, payload: Mapping[str, Any]) -> Optional[str]:
    """Return the submitted prompt for ``host`` when this event should inject.

    Args:
        host: Coding host that submitted the event.
        payload: JSON payload received from the host hook.

    Returns:
        The prompt text, or ``None`` when the payload is not applicable. Agy
        invokes this hook before every model invocation, so only invocation
        number zero is eligible.
    """
    if host not in HOSTS:
        return None
    if host == "agy":
        invocation_num = payload.get("invocationNum")
        is_first_invocation = (isinstance(invocation_num, str) and invocation_num == "0") or (
            isinstance(invocation_num, int) and not isinstance(invocation_num, bool) and invocation_num == 0
        )
        if not is_first_invocation:
            return None
    prompt = payload.get(_PROMPT_KEYS[host])
    return prompt if isinstance(prompt, str) else None


def build_envelope(host: str, block: str) -> dict[str, Any]:
    """Build the JSON object ``host`` expects for additional model context.

    Args:
        host: Coding host receiving the glossary block.
        block: Rendered glossary XML block.

    Returns:
        The host-specific hook response.

    Raises:
        ValueError: If ``host`` is not one of the supported coding hosts.
    """
    if host in ("claude", "codex"):
        return {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": block,
            }
        }
    if host == "agy":
        return {"injectSteps": [{"systemMessage": {"systemMessage": block}}]}
    raise ValueError(f"Unsupported coding host: {host}")


def run_prompt_hook(host: Optional[str], stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> int:
    """Read a host payload, emit glossary context when matched, and always return zero.

    Args:
        host: Coding host selected from the command line.
        stdin: Optional input stream override for tests.
        stdout: Optional output stream override for tests.

    Returns:
        Always ``0`` so glossary failures cannot interrupt a coding session.
    """
    started = time.monotonic()
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    try:
        if host not in HOSTS:
            return 0
        payload = json.load(stdin)
        if not isinstance(payload, dict):
            return 0
        prompt = extract_prompt(host, payload)
        if not prompt:
            return 0
        plane_dir = find_repo_plane_dir(Path(payload.get("cwd") or os.getcwd()))
        bank = load_bank(plane_dir) if plane_dir is not None else None
        if not bank:
            return 0
        matches = GlossaryMatcher(bank).match(prompt)
        block = render_glossary_block(matches, bank, tool_hint=TOOL_HINT)
        if not block or time.monotonic() - started > TIME_BUDGET_SECONDS:
            return 0
        json.dump(build_envelope(host, block), stdout)
        stdout.write("\n")
    except Exception:  # noqa: BLE001 — a hook must never break the session
        return 0
    return 0
