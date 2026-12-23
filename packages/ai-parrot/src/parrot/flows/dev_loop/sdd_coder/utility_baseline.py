"""Measured worker usage that funds paid log condensation (FEAT-1048 M2).

The file is `<main checkout>/.parrot/utility-baselines/<feature_id>.json`. It authorizes spend, so it
lives outside every path a worker sandbox may write: the host operator produces it with
`python scripts/sdd/token_audit.py baseline`.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from parrot.flows.dev_loop.sdd_coder.telemetry import resolve_main_checkout


class UtilityUsageRow(BaseModel):
    """Measured token categories of one provider/model; `None` marks an incomplete measurement.

    For ``anthropic`` rows `input_tokens` is the uncached input as that API reports it; every other
    provider reports an input that already includes cache reads.
    """

    model_config = ConfigDict(extra="forbid")

    role: Literal["worker", "coder_subagent"]
    provider: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=160)
    input_tokens: Optional[int] = Field(default=None, ge=0)
    output_tokens: Optional[int] = Field(default=None, ge=0)
    cache_read_tokens: Optional[int] = Field(default=None, ge=0)
    cache_creation_tokens: Optional[int] = Field(default=None, ge=0)


class UtilityBaseline(BaseModel):
    """Measured usage that funds paid condensation for one feature.

    `baseline` is the local worker usage that delegation avoids, `overhead` the worst-case worker usage
    of delegating one action and `fallback` the full local work when the call fails. Only ``worker`` rows
    count. Stored costs are not accepted: every row is repriced.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    feature: str
    comparable: bool = Field(strict=True)
    baseline: List[UtilityUsageRow]
    overhead: List[UtilityUsageRow]
    fallback: List[UtilityUsageRow]


def resolve_utility_baseline_dir(worktree_base_path: str) -> Optional[Path]:
    """Return the baseline folder of the main checkout, or `None` when it cannot be trusted.

    A folder under the worktree base path is refused: every worker may write there.
    """
    try:
        folder = (resolve_main_checkout(worktree_base_path) / ".parrot" / "utility-baselines").resolve()
    except ValueError:
        return None
    if Path(worktree_base_path).resolve() in folder.parents:
        return None
    return folder
