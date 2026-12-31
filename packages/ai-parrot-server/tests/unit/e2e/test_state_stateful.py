"""State-store lifecycle on disposable worktrees."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import mkdtemp
from types import ModuleType
from typing import Final

from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test

from parrot.e2e import state
from parrot.e2e.errors import E2EConfigError
from parrot.e2e.models import ProcessIdentity, RunState


RUN_IDS: Final = ("a", "A", "a.b", "r-1", "r_2")


def build_run_state(worktree: Path, run_id: str, owner_id: str) -> RunState:
    """Build a valid record rooted in the resolved temporary worktree."""
    resolved_worktree = worktree.resolve()
    identity: ProcessIdentity = state.capture_process_identity(os.getpid(), owned=True)
    now = datetime.now(timezone.utc)
    return RunState(
        feature_id="FEAT-1103",
        run_id=run_id,
        worktree=str(resolved_worktree),
        owner_id=owner_id,
        controller_identity=identity,
        supervisor_identity=identity,
        process_identity=identity,
        target_id="target-1",
        status="starting",
        endpoint=None,
        control_socket=str(resolved_worktree / "sdd" / "state" / "e2e" / run_id / "control.sock"),
        started_at=now,
        deadline=now + timedelta(minutes=10),
        log_path=str(resolved_worktree / "artifacts" / "logs" / "e2e" / run_id / "run.log"),
    )


def make_state_store_machine(tmp_root: Path) -> type[RuleBasedStateMachine]:
    """Build the file-backed machine."""

    class Machine(RuleBasedStateMachine):
        """Compare persisted records with complete expected RunState values."""

        def __init__(self) -> None:
            """Start with an isolated empty worktree."""
            super().__init__()
            self.worktree = Path(mkdtemp(dir=tmp_root)).resolve()
            self.model: dict[str, RunState] = {}
            assert state.list_run_ids(worktree=self.worktree) == []

        @rule(run_id=st.sampled_from(RUN_IDS), owner=st.sampled_from(("owner-1", "owner-2")))
        def write(self, run_id: str, owner: str) -> None:
            """Persist a new or replacement record."""
            expected = build_run_state(self.worktree, run_id, owner)
            state.write_state(expected, worktree=self.worktree)
            self.model[run_id] = expected

        @rule(run_id=st.sampled_from(RUN_IDS))
        def read(self, run_id: str) -> None:
            """Distinguish absent IDs from broken records."""
            try:
                actual = state.read_state(run_id, worktree=self.worktree)
            except E2EConfigError as exc:
                if run_id not in self.model and exc.reason_code == "state_missing":
                    return
                raise
            assert run_id in self.model
            assert actual == self.model[run_id]

        @rule(run_id=st.sampled_from(RUN_IDS))
        def delete(self, run_id: str) -> None:
            """Delete even when absent."""
            state.delete_state(run_id, worktree=self.worktree)
            self.model.pop(run_id, None)

        @invariant()
        def check_listing(self) -> None:
            """Compare ordered IDs after every step."""
            assert state.list_run_ids(worktree=self.worktree) == sorted(self.model)

    return Machine


def test_state_store_machine(stateful_support: ModuleType, tmp_path: Path) -> None:
    """Exercise run persistence without a supervised target."""
    run_state_machine_as_test(make_state_store_machine(tmp_path), settings=stateful_support.machine_settings())
