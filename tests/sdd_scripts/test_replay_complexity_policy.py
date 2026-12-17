"""Bounds test for scripts/replay_complexity_policy.py (FEAT-1040)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    ComplexityContract,
    ComplexityEvidence,
    ComplexityPolicy,
    ComplexityTarget,
    MetricEvidence,
)

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "replay_complexity_policy.py"
PATH = "pkg/mod.py"


def _load():
    spec = importlib.util.spec_from_file_location("replay_complexity_policy", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _assessment() -> dict:
    policy = ComplexityPolicy()
    metrics = {name: MetricEvidence(state="ok", value=0, reason="t", source="t") for name in policy.bands}
    metrics["blast_symbols"] = MetricEvidence(state="ok", value=35, reason="t", source="t")
    evidence = ComplexityEvidence(
        task_id="TASK-1",
        contract=ComplexityContract(
            targets=(ComplexityTarget(path=PATH, action="MODIFY"),),
            contract_symbols=(f"sym:{PATH}#a", f"sym:{PATH}#b", "sym:other/ref.py#c"),
        ),
        metrics=metrics,
        head_sha="h",
        task_sha256="t",
        index_sha256="i",
        policy_sha256="p",
        target_hashes={},
        wiki_evidence_hashes={},
        collector_versions={},
        details={
            "blast_details": [
                {"symbol": f"sym:{PATH}#a", "impacted_count": 20, "file_count": 1, "truncated": False},
                {"symbol": f"sym:{PATH}#b", "impacted_count": 20, "file_count": 1, "truncated": False},
                {"symbol": "sym:other/ref.py#c", "impacted_count": 300, "file_count": 1, "truncated": False},
            ]
        },
    )
    return {"classification": "complex", "evidence": evidence.model_dump(mode="json")}


def test_replay_bounds() -> None:
    module = _load()
    assessment = _assessment()
    assert module.replay(assessment, "low") == "standard"
    assert module.replay(assessment, "high") == "complex"
