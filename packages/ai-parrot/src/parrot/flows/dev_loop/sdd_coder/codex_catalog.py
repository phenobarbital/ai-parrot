"""Read Codex model IDs without bootstrapping the sdd-coder engine."""

from __future__ import annotations

import json

from parrot.flows.dev_loop.procs import TIMEOUT_RC, run_bounded


async def load_codex_catalog(*, cwd: str | None = None) -> dict[str, str]:
    """Return CLI model slugs and their visibility, without sending a prompt.

    Args:
        cwd: Target repository for project-specific Codex configuration.

    Raises:
        RuntimeError: The CLI failed or returned an unusable catalog.
    """
    rc, stdout, _ = await run_bounded(["codex", "debug", "models"], cwd=cwd, timeout_s=4.0)
    if rc:
        reason = "timed out" if rc == TIMEOUT_RC else f"exited with status {rc}"
        raise RuntimeError(f"codex debug models {reason}")
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError:
        raise RuntimeError("codex debug models returned invalid JSON") from None

    entries = payload.get("models") if isinstance(payload, dict) else None
    models: dict[str, str] = {}
    if isinstance(entries, list):
        for entry in entries:
            slug = entry.get("slug") if isinstance(entry, dict) else None
            if isinstance(slug, str) and slug.strip():
                models[slug] = entry.get("visibility", "list")
            else:
                raise RuntimeError("codex debug models returned invalid entries with no model slugs")
    if not models:
        raise RuntimeError("codex debug models returned no model slugs")
    return models
