"""Registry properties and independent unregister regressions."""

from __future__ import annotations
from pathlib import Path
from tempfile import mkdtemp
from types import ModuleType
from typing import Any, ClassVar, Final
import pytest
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from parrot.registry.registry import AgentRegistry
from parrot.bots.abstract import AbstractBot
from parrot.roost.directory import RoostAgentConfig

AGENT_NAMES: Final = ("a", "b", "c", "d")
ROOST_CAPABILITY: Final = "hr.people.read"
PRODUCTION_ISSUE: Final = "issue:6f13e42a0e90"


class PlainBotA(AbstractBot):
    """First factory identity."""


class PlainBotB(AbstractBot):
    """Second factory identity."""


class PolicyBot(AbstractBot):
    """Declare one policy source."""

    policy_rules: ClassVar[list[dict[str, Any]]] = [{"action": "agent:resolve", "groups": ["security"]}]


def make_agent_registry_machine(tmp_root: Path) -> type[RuleBasedStateMachine]:
    """Build a registry lifecycle machine."""

    class Machine(RuleBasedStateMachine):
        """Track name to bot class."""

        def __init__(self) -> None:
            """Isolate all files for one example."""
            super().__init__()
            self.registry = AgentRegistry(agents_dir=Path(mkdtemp(dir=tmp_root)))
            self.model: dict[str, type[AbstractBot]] = {m.name: m.factory for m in self.registry.list_agents()}

        @rule(name=st.sampled_from(AGENT_NAMES), factory=st.sampled_from((PlainBotA, PlainBotB)), replace=st.booleans())
        def register(self, name: str, factory: type[AbstractBot], replace: bool) -> None:
            """Apply conditional replacement."""
            # The registry keeps the existing entry unless replace is set.
            expected_update = replace or name not in self.model
            self.registry.register(name, factory, replace=replace)
            if expected_update:
                self.model[name] = factory

        @rule(name=st.sampled_from(AGENT_NAMES))
        def unregister(self, name: str) -> None:
            """Check presence then discard."""
            present = name in self.model
            assert self.registry.unregister(name) is present
            self.model.pop(name, None)

        @invariant()
        def check_model(self) -> None:
            """Compare sorted listing, has and metadata factory identity."""
            listed = self.registry.list_agents()
            assert [m.name for m in listed] == sorted(self.model)
            assert {m.name: m.factory for m in listed} == self.model
            for name in AGENT_NAMES:
                assert self.registry.has(name) is (name in self.model)
                metadata = self.registry.get_metadata(name)
                if name in self.model:
                    assert metadata is not None
                    assert metadata.factory is self.model[name]
                else:
                    assert metadata is None

    return Machine


def _fresh_registry(tmp_path: Path) -> AgentRegistry:
    """Build a registry that writes only into its own private directory."""
    return AgentRegistry(agents_dir=Path(mkdtemp(dir=tmp_path)))


def test_agent_registry_machine(stateful_support: ModuleType, tmp_path: Path) -> None:
    """Run the ordinary lifecycle machine."""
    run_state_machine_as_test(make_agent_registry_machine(tmp_path), settings=stateful_support.machine_settings())


class _StaleRoostEntry(AssertionError):
    """The removed name persists in the capability index."""


class _StalePolicyFailure(AssertionError):
    """A policy failure persists after removal."""


@pytest.mark.xfail(
    strict=True,
    raises=_StaleRoostEntry,
    reason=f"{PRODUCTION_ISSUE}: unregister leaves the removed agent's roost capability entry",
)
def test_unregister_removes_roost_entry(tmp_path: Path) -> None:
    """Detect only a retained capability for the removed agent."""
    registry = _fresh_registry(tmp_path)
    name = "a"
    registry.register(name, PlainBotA, roost=RoostAgentConfig(capabilities=[ROOST_CAPABILITY], categories=["hr"]))
    assert registry.has(name)
    before = [
        e for e in registry.capability_registry.find_exact(ROOST_CAPABILITY) if e.metadata.get("agent_name") == name
    ]
    assert before, "precondition: the roost capability is indexed for the agent"

    assert registry.unregister(name) is True
    assert not registry.has(name)
    after = [
        e for e in registry.capability_registry.find_exact(ROOST_CAPABILITY) if e.metadata.get("agent_name") == name
    ]
    if after:
        raise _StaleRoostEntry(f"{name!r} still indexes {ROOST_CAPABILITY!r} after unregister")


@pytest.mark.xfail(
    strict=True,
    raises=_StalePolicyFailure,
    reason=f"{PRODUCTION_ISSUE}: unregister leaves the removed agent's policy failure in place",
)
def test_unregister_clears_policy_failure(tmp_path: Path) -> None:
    """Detect only a retained policy failure."""
    registry = _fresh_registry(tmp_path)
    name = "policy"
    assert registry.agent_policy_ready(name) is True, "precondition: no declaration yet"
    registry.register(name, PolicyBot)
    assert registry.agent_policy_ready(name) is False, "precondition: no evaluator, so the policy is outstanding"

    assert registry.unregister(name) is True
    assert not registry.has(name)
    if not registry.agent_policy_ready(name):
        raise _StalePolicyFailure(f"{name!r} is still not policy-ready after unregister")
