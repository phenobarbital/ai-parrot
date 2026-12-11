"""Company ontology example: governed tools declared in company.ontology.yaml (FEAT-1007)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from parrot.bots.ontology import OntologyAgent
from parrot.knowledge.ontology.contracts import GraphDocumentStore
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import TenantContext
from parrot.registry import register_agent

# agents/ is on sys.path when the example is loaded
from ontology_agent_support.bootstrap import _resolve_demo_principal, bootstrap_company_graph
from ontology_agent_support.models import CompanyAgentConfig
from ontology_agent_support.tools import company_guard_factories, company_toolkit_factories

_ASSETS_DIR = Path(__file__).resolve().parent / "ontology_agent"


@register_agent(name="ontology-agent")
class CompanyOntologyAgent(OntologyAgent):
    """Company example: identity in identity/*.md, operations in company.ontology.yaml."""

    agent_id: str = "ontology_agent"
    enable_identity: bool = True
    ontology_file: str = "company.ontology.yaml"
    seed_file: str | None = "company.seed.json"

    def __init__(self, company_config: CompanyAgentConfig | None = None, **kwargs: Any) -> None:
        config = company_config or CompanyAgentConfig(
            graph_root=Path(os.environ.get("COMPANY_ONTOLOGY_ROOT", "artifacts/ontology-agent")),
            tenant_id=os.environ.get("COMPANY_ONTOLOGY_TENANT", "demo-company"),
            mode=os.environ.get("COMPANY_AGENT_MODE", "demo"),
            llm=os.environ.get("COMPANY_AGENT_LLM", "google:gemini-4-hydrogen"),
            demo_principals=os.environ.get("COMPANY_DEMO_PRINCIPALS"),
        )
        kwargs.setdefault("llm", config.llm)
        kwargs.setdefault("name", "Company Ontology Agent")
        super().__init__(
            tenant_id=config.tenant_id,
            graph_options={"root": config.graph_root},
            toolkit_factories=company_toolkit_factories(config, _ASSETS_DIR),
            guard_factories=company_guard_factories(),
            **kwargs,
        )
        self._company_config = config

    async def seed_graph(self, store: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
        """Seed through the loader; a stale demo database is recreated."""
        await bootstrap_company_graph(
            store, tenant_ctx, self.assets_dir, recreate_stale=self._company_config.mode == "demo"
        )

    def context_extra(self) -> dict[str, Any]:
        """Include the runtime mode in ``graph_context[0]``."""
        return {"mode": self._company_config.mode}

    async def _resolve_principal(self, projection: Mapping[str, Any]) -> Principal | None:
        """Demo HTTP aliases only in demo mode; otherwise the core resolver."""
        if self._principal_resolver is None or self._ontology_tenant_ctx is None:
            return None
        return await _resolve_demo_principal(
            self._company_config,
            self._principal_resolver,
            self._ont_graph_store,
            self._ontology_tenant_ctx,
            projection,
        )
