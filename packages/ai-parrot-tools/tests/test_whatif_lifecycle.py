"""Behavioral acceptance for the scoped scenario lifecycle (FEAT-1021 M5).

Covers revisions/CAS/clone/compatible comparison, scope + retention + catalog
publication, and curated-transform discovery/authorization/identity. Oracles
are independent of the implementation: hand-computed totals, controlled
clocks, real A2UI registries and real ``DatasetManager``-shaped catalogs.
"""

from __future__ import annotations

import json
import os
import re

import pandas as pd
import pytest
from pydantic import BaseModel, ConfigDict

from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry
from parrot_tools.whatif import CuratedTransformRegistration, DerivedMetric, WhatIfAction, WhatIfObjective
from parrot_tools.whatif_models import ExecutionLimits, ScenarioDefinition
from parrot_tools.whatif_toolkit import (
    RetentionPolicy,
    WhatIfToolkit,
    WhatIfToolkitError,
    integrate_whatif_toolkit,
)

EBITDA = DerivedMetric(name="ebitda", formula="revenue - payroll - expenses")


def _bump(pct: float) -> WhatIfAction:
    """Move expenses by ``pct`` percent for every customer."""
    return WhatIfAction(
        type="adjust_metric",
        target="expenses",
        parameters={"min_pct": pct, "max_pct": pct, "group_by": "customer"},
    )


@pytest.fixture
def clients_df() -> pd.DataFrame:
    """Two clients with revenue/payroll/expenses."""
    return pd.DataFrame(
        {
            "customer": ["Acme", "Umbrella"],
            "revenue": [1_200_000.0, 2_100_000.0],
            "payroll": [400_000.0, 700_000.0],
            "expenses": [350_000.0, 640_000.0],
        }
    )


class Manager:
    """Catalog stub shaped like DatasetManager (sync add/remove)."""

    def __init__(self, frames: dict) -> None:
        self.stored = dict(frames)
        self.fail = False
        self.removed: list = []

    def get_active_dataframes(self) -> dict:
        """Catalog contents."""
        return self.stored

    def _resolve_name(self, identifier: str) -> str:
        """Names only."""
        return identifier

    def add_dataframe(self, name=None, df=None, description=None) -> str:
        """Store a dataset unless told to fail."""
        if self.fail:
            raise RuntimeError("catalog unavailable")
        self.stored[name] = df
        return name

    def remove(self, name: str) -> str:
        """Remove a dataset."""
        self.removed.append(name)
        self.stored.pop(name, None)
        return name


def _results(manager: Manager) -> list:
    return sorted(name for name in manager.stored if name.startswith("whatif_"))


async def _new(toolkit: WhatIfToolkit, description: str = "s", pct: float = 15, df: str = "clients") -> str:
    """Create a scenario with one expenses action and return its id."""
    created = await toolkit.describe_scenario(df, description, [EBITDA], output_format="structured")
    sid = created["scenario_id"]
    added = await toolkit.add_actions(sid, [_bump(pct)], output_format="structured")
    assert added["status"] == "ok", added
    return sid


# ── revisions, clone, CAS, compatible comparison ─────────────────────────


@pytest.mark.asyncio
async def test_revisions_clone_cas_and_compatible_comparison(clients_df) -> None:
    """Edits bump revisions and invalidate; CAS rejects stale writers; clones keep the base."""
    manager = Manager({"clients": clients_df})
    toolkit = WhatIfToolkit(dataset_manager=manager)

    created = await toolkit.describe_scenario("clients", "base", [EBITDA], output_format="structured")
    sid = created["scenario_id"]
    assert re.fullmatch(r"sc_[0-9a-f]{12}", sid)
    assert created["definition_revision"] == 1
    assert len(created["base_fingerprint"]) == 64

    # Same dataset + same definition => same fingerprints, different IDs.
    twin = await toolkit.describe_scenario("clients", "twin", [EBITDA], output_format="structured")
    assert twin["scenario_id"] != sid
    assert twin["base_fingerprint"] == created["base_fingerprint"]
    assert twin["definition_fingerprint"] == created["definition_fingerprint"]

    # CAS: first writer wins, second sees STALE_REVISION and nothing changes.
    first = await toolkit.add_actions(sid, [_bump(15)], expected_revision=1, output_format="structured")
    assert first["definition_revision"] == 2
    stale = await toolkit.add_actions(sid, [_bump(30)], expected_revision=1, output_format="structured")
    assert stale["status"] == "error" and stale["error"]["code"] == "STALE_REVISION"
    assert stale["error"]["field"] == "expected_revision"
    assert (await toolkit.get_scenario(sid))["definition"]["actions"].__len__() == 1

    # A partially invalid batch is rejected whole; the scenario is not mutated.
    bad = await toolkit.add_actions(
        sid,
        [_bump(5), WhatIfAction(type="adjust_metric", target="ghost", parameters={})],
        output_format="structured",
    )
    assert bad["error"]["code"] == "INVALID_ACTION"
    after_bad = await toolkit.get_scenario(sid)
    assert after_bad["definition_revision"] == 2 and len(after_bad["definition"]["actions"]) == 1

    # Dict and model inputs normalize identically.
    as_dict = await toolkit.add_actions(
        twin["scenario_id"], [_bump(15).model_dump(mode="json")], output_format="structured"
    )
    assert as_dict["definition_revision"] == 2
    assert as_dict["definition_fingerprint"] == first["definition_fingerprint"]

    # Runs are never overwritten: two runs, two distinct datasets.
    run1 = await toolkit.simulate(sid, max_actions=1, output_format="structured")
    run2 = await toolkit.simulate(sid, max_actions=1, output_format="structured")
    assert run1["run_id"] != run2["run_id"]
    names = _results(manager)
    assert names == sorted([run1["result_dataset"], run2["result_dataset"]])
    assert all(re.fullmatch(rf"whatif_{sid}_r2_[0-9a-f]{{12}}_result", n) for n in names)
    assert run1["summary"]["baseline_fingerprint"] == created["base_fingerprint"]

    # Editing invalidates the CURRENT solution but keeps history readable.
    await toolkit.set_constraints(
        sid, [WhatIfObjective(type="minimize", metric="expenses")], output_format="structured"
    )
    current = await toolkit.get_scenario(sid)
    assert current["definition_revision"] == 3 and current["solved"] is False
    history = await toolkit.get_scenario(sid, revision=2)
    assert [r["run_id"] for r in history["runs"]] == [run1["run_id"], run2["run_id"]]
    assert (await toolkit.get_scenario(sid, revision=99))["error"]["code"] == "REVISION_NOT_FOUND"
    with pytest.raises(WhatIfToolkitError, match="not been simulated"):
        await toolkit.compare_scenarios([sid, twin["scenario_id"]])

    # Clone: new ID, same base, revision 1, unsolved, independent afterwards.
    cloned = await toolkit.clone_scenario(sid, "variant")
    assert cloned["scenario_id"] not in (sid, twin["scenario_id"])
    assert cloned["base_fingerprint"] == created["base_fingerprint"]
    assert cloned["definition_revision"] == 1 and cloned["solved"] is False
    await toolkit.add_actions(cloned["scenario_id"], [_bump(10)], output_format="structured")
    assert len((await toolkit.get_scenario(sid))["definition"]["actions"]) == 1

    # Compatible comparison: identical definitions tie, nobody is crowned.
    await toolkit.simulate(sid, max_actions=1)
    await toolkit.simulate(twin["scenario_id"], max_actions=1)
    objective = [WhatIfObjective(type="minimize", metric="expenses")]
    up = await _new(toolkit, "up", 15)
    down = await _new(toolkit, "down", -10)
    for scenario in (up, down):
        await toolkit.set_constraints(scenario, objective, output_format="structured")
        await toolkit.simulate(scenario, max_actions=1)
    twin_up = await _new(toolkit, "up again", 15)
    await toolkit.set_constraints(twin_up, objective, output_format="structured")
    await toolkit.simulate(twin_up, max_actions=1)
    tie = await toolkit.compare_scenarios([up, twin_up], output_format="structured")
    assert tie["metrics"]["expenses"]["winners"] == []
    assert tie["metrics"]["expenses"]["tied"] is True
    ranked = await toolkit.compare_scenarios([up, down], output_format="structured")
    assert ranked["metrics"]["expenses"]["winners"] == [down]  # lower expenses wins (minimize)
    values = ranked["metrics"]["expenses"]["values"]
    assert values[down] < values[up]

    # A metric present in only one scenario is n/a, never zero.
    plain = await toolkit.describe_scenario("clients", "no ebitda", output_format="structured")
    await toolkit.add_actions(plain["scenario_id"], [_bump(15)], output_format="structured")
    await toolkit.simulate(plain["scenario_id"], max_actions=1)
    text = await toolkit.compare_scenarios([up, plain["scenario_id"]])
    ebitda_row = next(line for line in text.splitlines() if line.startswith("| ebitda"))
    cells = [cell.strip() for cell in ebitda_row.strip("|").split("|")]
    assert "n/a" in cells[1:3] and "0.00" not in cells

    # Different base => incompatible, with a stable code.
    other = Manager({"clients": clients_df, "other": clients_df.assign(revenue=1.0)})
    toolkit._dm = other
    foreign_base = await _new(toolkit, "other base", df="other")
    await toolkit.simulate(foreign_base, max_actions=1)
    incompatible = await toolkit.compare_scenarios([up, foreign_base], output_format="structured")
    assert incompatible["error"]["code"] == "INCOMPATIBLE_SCENARIOS"


@pytest.mark.asyncio
async def test_full_tie_and_partial_tie_have_no_arbitrary_winner() -> None:
    """Equal best values keep every tied winner; a full tie crowns nobody."""
    best = WhatIfToolkit._best_scenarios
    assert best({"a": 1.0, "b": 1.0, "c": 3.0}, ("minimize", None)) == ["a", "b"]
    assert best({"a": 1.0, "b": 1.0}, ("minimize", None)) == []
    assert best({"a": 900.0, "b": 1100.0, "c": 5000.0}, ("target", 1000.0)) == ["a", "b"]  # equal distance
    assert best({"a": None, "b": 2.0}, ("maximize", None)) == ["b"]
    assert WhatIfToolkit._best_scenario({"a": 1.0, "b": 1.0, "c": 3.0}, ("minimize", None)) is None


# ── scope, catalog, retention, registration failures ─────────────────────


@pytest.mark.asyncio
async def test_scoped_catalog_retention_and_registration_failures(clients_df, monkeypatch) -> None:
    """Foreign scopes are invisible; quotas/TTL clean only owned datasets; failures never claim success."""
    scope = {"value": ("t", "m", "alice", "s1")}
    clock = {"now": 0.0}
    manager = Manager({"clients": clients_df})
    toolkit = WhatIfToolkit(
        dataset_manager=manager,
        scope_provider=lambda: scope["value"],
        clock=lambda: clock["now"],
        retention=RetentionPolicy(max_scenarios=3, max_runs_per_scenario=2, ttl_s=100),
    )

    mine = await _new(toolkit)
    run = await toolkit.simulate(mine, max_actions=1, output_format="structured")
    owned = run["result_dataset"]
    assert owned in manager.stored

    # Another user's scope sees nothing of ours, and the error leaks no foreign ID.
    scope["value"] = ("t", "m", "bob", "s2")
    assert (await toolkit.get_scenario(mine))["error"]["code"] == "SCENARIO_NOT_FOUND"
    with pytest.raises(WhatIfToolkitError) as foreign:
        await toolkit.simulate(mine)
    assert foreign.value.code == "SCENARIO_NOT_FOUND" and mine not in foreign.value.message.split("Available:")[1]
    assert (await toolkit.clone_scenario(mine, "steal"))["error"]["code"] == "SCENARIO_NOT_FOUND"
    theirs = await _new(toolkit, "bob's")
    with pytest.raises(WhatIfToolkitError):
        await toolkit.compare_scenarios([theirs, mine])
    scope["value"] = ("t", "m", "alice", "s1")

    # Quotas reject growth (no eviction): runs per scenario, then scenarios.
    await toolkit.simulate(mine, max_actions=1)
    capped = await toolkit.simulate(mine, max_actions=1, output_format="structured")
    assert capped["error"]["code"] == "RESOURCE_LIMIT"
    assert len((await toolkit.get_scenario(mine))["runs"]) == 2
    await _new(toolkit, "second")
    await _new(toolkit, "third")
    full = await toolkit.describe_scenario("clients", "fourth", output_format="structured")
    assert full["error"]["code"] == "RESOURCE_LIMIT"

    # Snapshots are deduplicated and reference counted.
    alice = [snap for (snap_scope, _), snap in toolkit._snapshots.items() if snap_scope == ("t", "m", "alice", "s1")]
    assert len(alice) == 1 and alice[0].refs == 3  # three scenarios, one retained base frame

    # TTL: never evicts a run in flight; afterwards removes ONLY datasets it registered.
    manager.stored["user_table"] = clients_df
    evicted_during_run: list = []
    toolkit_inflight = WhatIfToolkit(
        dataset_manager=manager,
        scope_provider=lambda: ("t", "m", "carol", "s3"),
        clock=lambda: clock["now"],
        retention=RetentionPolicy(ttl_s=100),
    )
    cid = await _new(toolkit_inflight, "carol")
    original = toolkit_inflight._dispatch_solve

    async def gate(*args, **kwargs):
        result = await original(*args, **kwargs)
        clock["now"] += 500
        evicted_during_run.append(await toolkit_inflight._expire_idle())
        return result

    monkeypatch.setattr(toolkit_inflight, "_dispatch_solve", gate)
    survived = await toolkit_inflight.simulate(cid, max_actions=1, output_format="structured")
    assert evicted_during_run == [0] and survived["status"] == "ok"
    monkeypatch.undo()

    clock["now"] += 500
    assert await toolkit._expire_idle() >= 1
    assert owned in manager.removed and owned not in manager.stored
    assert "user_table" in manager.stored and "clients" in manager.stored
    assert toolkit._snapshots == {} or all(s.refs > 0 for s in toolkit._snapshots.values())
    with pytest.raises(WhatIfToolkitError) as gone:
        await toolkit.simulate(mine)
    assert gone.value.code == "SCENARIO_NOT_FOUND"


@pytest.mark.asyncio
async def test_registration_failure_retry_and_stale_publication(clients_df, monkeypatch) -> None:
    """A failed registration is not announced and can be retried; a concurrent edit is STALE_REVISION."""
    manager = Manager({"clients": clients_df})
    toolkit = WhatIfToolkit(dataset_manager=manager)
    sid = await _new(toolkit)

    manager.fail = True
    failed = await toolkit.simulate(sid, max_actions=1, output_format="structured")
    assert failed["status"] == "ok" and failed["result_dataset"] is None
    text = await toolkit.simulate(sid, max_actions=1)
    assert "Result DataFrame registered as" not in text and _results(manager) == []

    manager.fail = False
    retried = await toolkit.simulate(sid, max_actions=1, output_format="structured")
    assert retried["result_dataset"] in manager.stored

    # Concurrent edit between solve and publication: nothing is registered or marked current.
    before = _results(manager)
    original = toolkit._dispatch_solve

    async def edit_during_run(*args, **kwargs):
        result = await original(*args, **kwargs)
        await toolkit.add_actions(sid, [_bump(7)], output_format="structured")
        return result

    monkeypatch.setattr(toolkit, "_dispatch_solve", edit_during_run)
    raced = await toolkit.simulate(sid, max_actions=1, output_format="structured")
    assert raced["error"]["code"] == "STALE_REVISION"
    assert _results(manager) == before
    state = toolkit._scenarios[sid]
    assert state.is_solved is False and state.active_runs == 0
    monkeypatch.undo()

    # Quick impact creates a queryable scenario and reports both IDs.
    quick = await toolkit.quick_impact(
        "clients",
        "Acme expenses +15%",
        "scale_entity",
        "customer",
        {
            "entity_column": "customer",
            "entities": ["Acme"],
            "target_columns": ["expenses"],
            "min_pct": 15,
            "max_pct": 15,
        },
        output_format="structured",
    )
    assert quick["scenario_id"].startswith("sc_") and quick["run_id"]
    assert (await toolkit.get_scenario(quick["scenario_id"]))["solved"] is True
    # Hostile payload keys never reach the engine as options.
    unknown = await toolkit.quick_impact(
        "clients", "x", "run_code", "customer", {"code": "import os"}, output_format="structured"
    )
    assert unknown["error"]["code"] == "INVALID_ACTION"
    with pytest.raises(WhatIfToolkitError, match="INVALID_OUTPUT_FORMAT"):
        await toolkit.describe_scenario("clients", "x", output_format="bogus")


@pytest.mark.asyncio
async def test_catalog_of_origin_and_live_agent_resolution(clients_df) -> None:
    """Results go to the catalog captured at creation; integration resolves the agent's live catalog."""
    first, second = Manager({"clients": clients_df}), Manager({"clients": clients_df})
    live = {"dm": first}
    toolkit = WhatIfToolkit(dataset_manager_provider=lambda: live["dm"])
    sid = await _new(toolkit)
    live["dm"] = second  # session catalog swapped under us
    run = await toolkit.simulate(sid, max_actions=1, output_format="structured")
    assert run["result_dataset"] in first.stored and _results(second) == []

    class ToolManager:
        def __init__(self) -> None:
            self.registered: list = []

        def register(self, tool) -> None:
            self.registered.append(tool)

    class Agent:
        def __init__(self) -> None:
            self.tool_manager = ToolManager()
            self.system_prompt_template = "BASE"
            self._dataset_manager = None

    agent = Agent()
    integrated = integrate_whatif_toolkit(agent)
    count = len(agent.tool_manager.registered)
    assert integrate_whatif_toolkit(agent) is integrated and len(agent.tool_manager.registered) == count
    assert agent.system_prompt_template.count("What-If Scenario Analysis Toolkit") == 1
    agent._dataset_manager = Manager({"clients": clients_df})  # agent's CURRENT catalog, set after integration
    sid = await _new(integrated)
    run = await integrated.simulate(sid, max_actions=1, output_format="structured")
    assert run["result_dataset"] in agent._dataset_manager.stored


@pytest.mark.asyncio
async def test_base_fingerprint_rejects_nested_objects_and_tracks_values(clients_df) -> None:
    """Fingerprints follow values/dtypes/metadata and nested mutable cells are rejected."""
    fingerprint = WhatIfToolkit._frame_fingerprint
    assert fingerprint(clients_df, {}) == fingerprint(clients_df.copy(), {})
    assert fingerprint(clients_df, {}) != fingerprint(clients_df.assign(revenue=0.0), {})
    assert fingerprint(clients_df, {}) != fingerprint(clients_df.astype({"revenue": "float32"}), {})
    assert fingerprint(clients_df, {"granularity": "month"}) != fingerprint(clients_df, {})
    with pytest.raises(WhatIfToolkitError) as nested:
        fingerprint(clients_df.assign(tags=[["a"], ["b"]]), {})
    assert nested.value.code == "INVALID_BASE"


# ── curated transform discovery, authorization and identity ──────────────

CONFIG = {"version": "1", "digest": "a" * 64}
ALLOWED: set = set()
CALLS = {"transform": 0, "factory": 0}
CONFIG_ENV = "WHATIF_TEST_CURATED_"  # a spawned child re-imports this module: only the environment reaches it


def _set_config(monkeypatch, **values: str) -> None:
    """Change the host catalog identity for the parent AND for every child spawned afterwards."""
    CONFIG.update(values)
    for key, value in values.items():
        monkeypatch.setenv(CONFIG_ENV + key.upper(), value)


class RaiseParams(BaseModel):
    """Strict host params model."""

    model_config = ConfigDict(extra="forbid")

    factor: float


def _raise_salaries(inputs, params):
    """Synthetic deterministic curated function: scale every salary."""
    CALLS["transform"] += 1
    frame = inputs["payroll"].copy()
    frame["salary"] = frame["salary"] * params["factor"]
    return {"result": frame}


def curated_catalog():
    """Importable zero-argument host factory (module level, spawn-safe)."""
    CALLS["factory"] += 1
    registry = TransformerRegistry()
    registered = registry.register(
        "payroll.raise",
        _raise_salaries,
        requires_columns={"payroll": ["employee_id", "salary"]},
        description="Scale salaries",
    )
    return {
        "payroll.raise": CuratedTransformRegistration(
            registered=registered,
            version=os.environ.get(CONFIG_ENV + "VERSION", CONFIG["version"]),
            code_digest=os.environ.get(CONFIG_ENV + "DIGEST", CONFIG["digest"]),
            params_model=RaiseParams,
            writes_columns=frozenset({"salary"}),
            output_dtypes={},
            changes_rows=False,
        ),
        "payroll.other": CuratedTransformRegistration(
            registered=registry.register(
                "payroll.other", _raise_salaries, requires_columns={"payroll": ["salary"]}, description="Other"
            ),
            version="1",
            code_digest="c" * 64,
            params_model=RaiseParams,
            writes_columns=frozenset({"salary"}),
        ),
    }


def _raise_action(factor: float = 1.1, version: str = "1", name: str = "payroll.raise") -> dict:
    return {
        "id": "raise",
        "operation": "python_transform",
        "python": {
            "transformer": name,
            "version": version,
            "input_alias": "payroll",
            "output": "result",
            "params": {"factor": factor},
        },
    }


@pytest.fixture
def payroll_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "employee_id": [f"e{i}" for i in range(4)],
            "team": ["A"] * 4,
            "salary": [1000.0, 2000.0, 3000.0, 4000.0],
        }
    )


@pytest.fixture(autouse=True)
def _reset_curated_state(monkeypatch):
    CONFIG.update(version="1", digest="a" * 64)
    for suffix in ("VERSION", "DIGEST"):
        monkeypatch.delenv(CONFIG_ENV + suffix, raising=False)
    ALLOWED.clear()
    ALLOWED.add("payroll.raise")
    CALLS.update(transform=0, factory=0)
    yield


def _curated_toolkit(manager: Manager, **kwargs) -> WhatIfToolkit:
    return WhatIfToolkit(
        dataset_manager=manager,
        transform_catalog_factory=curated_catalog,
        allowed_transformers_provider=lambda: frozenset(ALLOWED),
        **kwargs,
    )


async def _payroll_scenario(toolkit: WhatIfToolkit) -> str:
    definition = ScenarioDefinition(entity_key=["employee_id"])
    created = await toolkit.describe_scenario("payroll", "raise", definition=definition, output_format="structured")
    return created["scenario_id"]


@pytest.mark.asyncio
async def test_curated_discovery_revocation_and_version_identity(payroll_df, monkeypatch) -> None:
    """Default deny, no enumeration, revocation before publish, digest/version identity, readable history."""
    manager = Manager({"payroll": payroll_df})

    # Host configuration must be reconstructible in a spawned child.
    with pytest.raises(WhatIfToolkitError) as lam:
        WhatIfToolkit(transform_catalog_factory=lambda: dict(unused=None))
    assert lam.value.code == "INVALID_TRANSFORM_CONFIG"

    def closure():
        return {}

    with pytest.raises(WhatIfToolkitError):
        WhatIfToolkit(transform_catalog_factory=closure)

    # Default deny: no provider means nothing is discoverable or usable.
    denied = WhatIfToolkit(dataset_manager=manager, transform_catalog_factory=curated_catalog)
    assert await denied.list_transformers() == []
    assert CALLS["factory"] == 0

    toolkit = _curated_toolkit(manager)
    listing = await toolkit.list_transformers()
    assert [item["name"] for item in listing] == ["payroll.raise"]  # payroll.other is granted to nobody
    entry = listing[0]
    assert entry["version"] == "1" and entry["digest"] == "a" * 64 and entry["aliases"] == ["payroll"]
    assert entry["writes_columns"] == ["salary"] and entry["changes_rows"] is False
    assert "factor" in entry["params_schema"]["properties"]
    json.dumps(entry)  # JSON only: no callables, models or paths
    assert not any(callable(v) for v in entry.values())
    assert CALLS["transform"] == 0

    sid = await _payroll_scenario(toolkit)

    # Unknown and unauthorized names are indistinguishable.
    unknown = await toolkit.add_actions(sid, [_raise_action(name="payroll.nope")], output_format="structured")
    forbidden = await toolkit.add_actions(sid, [_raise_action(name="payroll.other")], output_format="structured")
    assert unknown["error"]["code"] == forbidden["error"]["code"] == "TRANSFORM_NOT_AVAILABLE"
    assert unknown["error"]["message"].replace("payroll.nope", "X") == forbidden["error"]["message"].replace(
        "payroll.other", "X"
    )

    # The client cannot choose a digest, import code or smuggle options.
    hostile = _raise_action()
    hostile["python"]["code_digest"] = "f" * 64
    assert (await toolkit.add_actions(sid, [hostile], output_format="structured"))["error"]["code"] == "INVALID_ACTION"
    hostile = _raise_action()
    hostile["python"]["params"]["source"] = "import os"
    assert (await toolkit.add_actions(sid, [hostile], output_format="structured"))["error"]["code"] == "INVALID_ACTION"
    bad_params = _raise_action(factor="high")
    assert (await toolkit.add_actions(sid, [bad_params], output_format="structured"))["error"][
        "code"
    ] == "TRANSFORM_INVALID_PARAMS"
    assert (await toolkit.get_scenario(sid))["definition_revision"] == 1 and CALLS["transform"] == 0

    # Authorized reference: pinned by the host, executed once per run, oracle = 1.1 * 10 000.
    added = await toolkit.add_actions(sid, [_raise_action(1.1)], output_format="structured")
    assert added["definition_revision"] == 2
    factory_calls = CALLS["factory"]
    run1 = await toolkit.simulate(sid, output_format="structured")
    assert run1["status"] == "ok", run1
    assert CALLS["factory"] - factory_calls == 1  # loaded once per job, never per candidate
    (pin,) = run1["summary"]["transforms"]
    assert (pin["transformer"], pin["version"], pin["code_digest"]) == ("payroll.raise", "1", "a" * 64)
    assert pin["params"] == {"factor": 1.1} and pin["environment_versions"]["pandas"] == pd.__version__
    assert manager.stored[run1["result_dataset"]]["salary"].sum() == pytest.approx(11_000.0)
    assert payroll_df["salary"].sum() == 10_000.0  # baseline untouched

    # Revocation after solving but before publishing: nothing is published or marked current.
    original = toolkit._dispatch_solve

    async def revoke_midrun(*args, **kwargs):
        result = await original(*args, **kwargs)
        ALLOWED.clear()
        return result

    published = _results(manager)
    monkeypatch.setattr(toolkit, "_dispatch_solve", revoke_midrun)
    revoked = await toolkit.simulate(sid, output_format="structured")
    assert revoked["error"]["code"] == "TRANSFORM_NOT_AVAILABLE"
    assert _results(manager) == published and toolkit._scenarios[sid].is_solved is True  # old run still current
    monkeypatch.undo()
    assert await toolkit.list_transformers() == []
    with pytest.raises(WhatIfToolkitError) as after_revoke:
        await toolkit.simulate(sid)
    assert after_revoke.value.code == "TRANSFORM_NOT_AVAILABLE"
    assert (await toolkit.clone_scenario(sid, "c"))["error"]["code"] == "TRANSFORM_NOT_AVAILABLE"
    ALLOWED.add("payroll.raise")

    # Same version, different digest: refuse, invalidate the solution, keep history readable.
    calls_before = CALLS["transform"]
    _set_config(monkeypatch, digest="b" * 64)
    with pytest.raises(WhatIfToolkitError) as drift:
        await toolkit.simulate(sid)
    assert drift.value.code == "TRANSFORM_VERSION_MISMATCH"
    view = await toolkit.get_scenario(sid)
    assert view["solved"] is False and view["warnings"][0]["code"] == "TRANSFORM_VERSION_MISMATCH"
    old = await toolkit.get_scenario(sid, revision=2)
    assert [r["run_id"] for r in old["runs"]] == [run1["run_id"]]
    assert old["runs"][0]["summary"]["transforms"][0]["code_digest"] == "a" * 64
    assert CALLS["transform"] == calls_before  # history is read without re-running code

    # A retired version never falls back to another one.
    _set_config(monkeypatch, version="2")
    retired = await toolkit.add_actions(sid, [_raise_action(version="1")], output_format="structured")
    assert retired["error"]["code"] == "TRANSFORM_VERSION_MISMATCH"

    # Explicit edit to the new version re-pins, bumps the revision and runs with the new code.
    upgraded = await toolkit.add_actions(sid, [_raise_action(1.2, version="2")], output_format="structured")
    assert upgraded["definition_revision"] == 3 and upgraded["total_actions"] == 1
    run2 = await toolkit.simulate(sid, output_format="structured")
    assert run2["summary"]["transforms"][0]["code_digest"] == "b" * 64
    assert manager.stored[run2["result_dataset"]]["salary"].sum() == pytest.approx(12_000.0)
    assert (await toolkit.get_scenario(sid, revision=2))["runs"][0]["summary"]["transforms"][0]["version"] == "1"
    fingerprints = set()
    for revision in (2, 3):
        fingerprints.add((await toolkit.get_scenario(sid, revision=revision))["definition"]["definition_fingerprint"])
    assert len(fingerprints) == 2  # version/digest are part of the definition identity


@pytest.mark.asyncio
async def test_execution_limits_are_host_only(clients_df) -> None:
    """Host limits are constructor-only; tool payloads cannot raise them."""
    limits = ExecutionLimits(max_rows=1)
    toolkit = WhatIfToolkit(dataset_manager=Manager({"clients": clients_df}), execution_limits=limits)
    sid = await _new(toolkit)
    refused = await toolkit.simulate(sid, output_format="structured")
    assert refused["error"]["code"] == "RESOURCE_LIMIT"
    assert "execution_limits" not in WhatIfToolkit.simulate.__code__.co_varnames
