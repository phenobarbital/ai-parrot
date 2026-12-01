"""Unit tests for the ``agents/contracts_agent.py`` deployment wiring.

The module lives in ``AGENTS_DIR`` (repo ``agents/``), outside any
distribution, so it is loaded by path. Nothing here needs Postgres, ArangoDB
or a model: the tests cover settings/roles, the SQLite projection wiring, and
the rendering of released outcomes into the ``AIMessage`` AgentTalk expects.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.knowledge.contracts.models import Citation, ContractAnswer, HandoffBrief
from parrot_tools.contracts.retrieval import Clarification
from parrot_tools.contracts.service import AnswerOutcome

AGENT_MODULE = Path(__file__).resolve().parents[4] / "agents" / "contracts_agent.py"
pytestmark = pytest.mark.skipif(not AGENT_MODULE.exists(), reason="agents/contracts_agent.py not present")


@pytest.fixture(scope="module")
def wiring():
    spec = importlib.util.spec_from_file_location("contracts_agent_under_test", AGENT_MODULE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def citation(contract_id: str = "acme-msa", quote: str = "Vendor shall maintain SOC 2 Type II") -> Citation:
    return Citation(
        contract_id=contract_id,
        title="ACME MSA",
        node_id="n-5-2",
        quote=quote,
        page=3,
        verification="extracted",
        version_n=1,
        source_sha256="a" * 64,
    )


# -- settings and roles ----------------------------------------------------------


def test_roles_come_from_configuration_never_from_the_request(wiring):
    settings = wiring.ContractsSettings(default_roles=("contract_reader",), owners=("bob@demo",))
    assert settings.roles_for(None) == ()
    assert settings.roles_for("alice@demo") == ("contract_reader",)
    assert settings.roles_for("bob@demo") == ("contract_reader", "contract_owner")

    context = settings.request_context("alice@demo")
    assert context.authenticated and context.tenant_id == settings.tenant_id
    assert context.confirmed is False
    assert not settings.request_context(None).authenticated


def test_from_env_reads_contracts_variables(wiring, monkeypatch):
    monkeypatch.setenv("CONTRACTS_TENANT", "acme")
    monkeypatch.setenv("CONTRACTS_PG_DSN", "postgresql://u:p@h:5432/db")
    monkeypatch.setenv("CONTRACTS_GRAPH_ENABLED", "false")
    monkeypatch.setenv("CONTRACTS_GRAPH_PATH", "/tmp/contracts-test.sqlite")
    monkeypatch.setenv("CONTRACTS_OWNERS", "bob@acme, carol@acme")
    monkeypatch.setenv("CONTRACTS_TODAY", "2026-09-09")
    settings = wiring.ContractsSettings.from_env()
    assert settings.tenant_id == "acme" and settings.pg_schema == "contracts_acme"
    assert settings.pg_dsn.endswith("/db")
    assert settings.graph_enabled is False
    assert settings.owners == ("bob@acme", "carol@acme")
    assert settings.today_clock()().isoformat() == "2026-09-09"
    assert settings.graph_path == Path("/tmp/contracts-test.sqlite")


# -- SQLite deployment -------------------------------------------------------------


@pytest.mark.asyncio
async def test_default_services_open_sqlite_without_arango(wiring, monkeypatch, tmp_path):
    from unittest.mock import AsyncMock

    import asyncdb

    def reject_arango(*args, **kwargs):
        raise AssertionError("the contracts graph must not construct AsyncDB")

    monkeypatch.setattr(asyncdb, "AsyncDB", reject_arango)
    settings = wiring.ContractsSettings(pg_dsn="postgresql://unused", graph_path=tmp_path / "graph.sqlite")
    services = wiring.build_contract_services(settings, adapter=SimpleNamespace(client=None))
    assert isinstance(services.graph_store, wiring.SQLiteContractGraphStore)
    monkeypatch.setattr(services.catalog, "setup", AsyncMock())
    monkeypatch.setattr(services.catalog, "close", AsyncMock())
    await services.open()
    assert settings.graph_path.is_file()
    assert services.retrieval.tenant_context is services.tenant_context
    assert services.retrieval.ontology is services.tenant_context.ontology
    await services.close()
    assert not services.opened


def test_graph_can_be_disabled_explicitly(wiring, tmp_path):
    settings = wiring.ContractsSettings(
        pg_dsn="postgresql://unused", graph_path=tmp_path / "graph.sqlite", graph_enabled=False
    )
    services = wiring.build_contract_services(settings, adapter=SimpleNamespace(client=None))
    assert services.graph_store is None and services.graph_loader is None
    assert not settings.graph_path.exists()


# -- rendering the released outcome ------------------------------------------------


def test_lookup_renders_answer_and_sources(wiring):
    answer = ContractAnswer(answer_kind="lookup", answer="ACME must hold SOC 2.", citations=[citation()])
    text = wiring.render_outcome(AnswerOutcome(answer=answer, answer_id="ans-1"))
    assert text.startswith("ACME must hold SOC 2.")
    assert "Sources:" in text and "acme-msa · n-5-2 · p.3" in text


def test_interpretation_renders_the_handoff_not_a_judgment(wiring):
    brief = HandoffBrief(
        question="Should we terminate?",
        why_judgment="termination is a business decision",
        located_clauses=[citation()],
        related_contracts=["acme-sow-1"],
        suggested_owner="bob@demo",
    )
    answer = ContractAnswer(answer_kind="interpretation_required", handoff=brief)
    text = wiring.render_outcome(AnswerOutcome(answer=answer, answer_id="ans-2"))
    assert "human judgment" in text and "termination is a business decision" in text
    assert "acme-sow-1" in text and "bob@demo" in text


def test_not_found_denied_and_clarification_render_no_evidence(wiring):
    not_found = ContractAnswer(answer_kind="not_found", reason="no citation survived")
    denied = ContractAnswer(answer_kind="denied", reason="missing role")
    assert "could not find" in wiring.render_outcome(AnswerOutcome(answer=not_found, answer_id="a"))
    assert "not authorized" in wiring.render_outcome(AnswerOutcome(answer=denied, answer_id="b"))
    text = wiring.render_outcome(Clarification(reason="which ACME contract?", candidates=["acme-msa", "acme-nda"]))
    assert "clarification" in text and "- acme-nda" in text


def test_to_message_wraps_the_released_answer_as_an_aimessage(wiring):
    settings = wiring.ContractsSettings(agent_llm="google:gemini-3.1-flash-lite")
    fake_agent = SimpleNamespace(settings=settings)
    answer = ContractAnswer(answer_kind="lookup", answer="Net 45.", citations=[citation(quote="net 45")])
    outcome = AnswerOutcome(answer=answer, answer_id="ans-9", dropped_claims=["invented"])
    message = wiring.ContractsDemoAgent.to_message(fake_agent, "payment terms?", outcome, user_id="u", session_id="s")
    assert message.output.startswith("Net 45.")
    assert message.provider == "google" and message.model == "gemini-3.1-flash-lite"
    assert message.data["kind"] == "lookup" and message.data["answer_id"] == "ans-9"
    assert message.data["dropped_claims"] == ["invented"]
    assert message.user_id == "u" and message.session_id == "s"


def test_the_gated_entrypoints_are_overridden(wiring):
    """The demo agent must route ask/ask_stream through the gate, not refuse them."""
    cls = wiring.ContractsDemoAgent
    assert "ask" in vars(cls) and "ask_stream" in vars(cls)
    assert "invoke" not in vars(cls), "invoke() keeps the base refusal"
