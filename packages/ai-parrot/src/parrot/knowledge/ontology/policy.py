"""Authorized policy catalog for governed ontology agents (FEAT-1007 M3)."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from typing import TYPE_CHECKING

from parrot.knowledge.ontology.contracts import GraphDocumentStore
from parrot.knowledge.ontology.federated_store import PlaneUnavailableError
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import AuthorizationSpec, TenantContext

if TYPE_CHECKING:
    from parrot.knowledge.ontology.pages import PlanePageResolver

logger = logging.getLogger(__name__)

_SUPPORTED_RULES = frozenset({"has_role", "always", "target_is_self"})


class PolicyGraphError(ValueError):
    """The policy graph is missing or inconsistent with the YAML contract."""


class GraphPolicy(BaseModel):
    """Persisted policy document (instance state only; the contract lives in the YAML)."""

    policy_id: str
    operation_id: str
    revision: int = Field(ge=1)
    enabled: bool
    knowledge_ids: list[str]
    authorization: AuthorizationSpec
    scope: dict[str, list[str]] = Field(default_factory=dict)
    max_rows: int = Field(ge=1, le=1000)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _strip_backend_metadata(cls, data: Any) -> Any:
        """Drop backend-owned ``_``-prefixed keys; reject the obsolete ``skill_names`` explicitly."""
        if isinstance(data, dict):
            data = {key: value for key, value in data.items() if not (isinstance(key, str) and key.startswith("_"))}
            if "skill_names" in data:
                raise ValueError("skill_names is obsolete; OperationDef.skill selects the skill")
        return data

    @field_validator("policy_id", "operation_id")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        """Reject blank identifiers."""
        if not value.strip():
            raise ValueError("policy identifiers must be non-empty")
        return value

    @field_validator("authorization")
    @classmethod
    def _supported_rules_only(cls, value: AuthorizationSpec) -> AuthorizationSpec:
        """Allow only has_role, always and target_is_self (catalog-decidable rules)."""
        for rule in value.rules:
            if rule.rule not in _SUPPORTED_RULES:
                raise ValueError(
                    f"authorization rule {rule.rule!r} is not decidable by the policy catalog; "
                    f"supported rules: {sorted(_SUPPORTED_RULES)}"
                )
        return value


class PolicyCatalog:
    """Reads policies, knowledge and group titles of one tenant graph."""

    def __init__(
        self,
        documents: GraphDocumentStore,
        tenant_ctx: TenantContext,
        *,
        pages: PlanePageResolver | None = None,
    ) -> None:
        """Bind the store and tenant.

        Args:
            documents: The graph document store.
            tenant_ctx: The tenant context.
            pages: Optional resolver for plane_ref knowledge (FEAT-1008); None keeps FEAT-1007 behaviour.

        Raises:
            PolicyGraphError: When the merged ontology has no governance section.
        """
        governance = tenant_ctx.ontology.governance
        if governance is None:
            raise PolicyGraphError("Ontology has no governance section")
        self._documents = documents
        self._tenant_ctx = tenant_ctx
        self._governance = governance
        self._pages = pages

    def _collection(self, entity_name: str) -> str:
        """Collection of a declared entity; PolicyGraphError when undeclared or without one."""
        entity = self._tenant_ctx.ontology.entities.get(entity_name)
        if entity is None or entity.collection is None:
            raise PolicyGraphError(f"governance entity {entity_name!r} is not declared with a collection")
        return entity.collection

    async def authorized(self, principal: Principal) -> dict[str, GraphPolicy]:
        """Policies the principal may use, keyed by ``operation_id``.

        Raises:
            PolicyGraphError: On an invalid policy document or a duplicate ``operation_id``
                among the kept policies.
        """
        rows = await self._documents.get_all_nodes(self._tenant_ctx, self._collection(self._governance.policy_entity))
        operations = self._tenant_ctx.ontology.operations
        kept: dict[str, GraphPolicy] = {}
        for row in rows:
            try:
                policy = GraphPolicy.model_validate(row)
            except ValidationError as exc:
                policy_id = row.get("policy_id") if isinstance(row, dict) else None
                logger.warning(
                    "policy %r failed GraphPolicy validation (%s)",
                    policy_id,
                    type(exc).__name__,
                )
                raise PolicyGraphError(f"policy {policy_id!r} is inconsistent with the YAML contract") from exc
            if not policy.enabled:
                continue
            if policy.authorization.default_deny is not True:
                continue
            if policy.operation_id not in operations:
                continue
            if not any(self._rule_matches(rule, principal) for rule in policy.authorization.rules):
                continue
            if policy.operation_id in kept:
                raise PolicyGraphError(
                    f"duplicate authorized policy for operation {policy.operation_id!r} "
                    f"(policies {kept[policy.operation_id].policy_id!r} and {policy.policy_id!r})"
                )
            kept[policy.operation_id] = policy
        return kept

    @staticmethod
    def _rule_matches(rule: Any, principal: Principal) -> bool:
        """Whether one catalog-decidable rule authorizes the principal (OR semantics)."""
        if rule.rule == "always":
            return True
        if rule.rule == "has_role":
            return rule.role is not None and rule.role in principal.roles
        if rule.rule == "target_is_self":
            return principal.entity_key is not None
        return False

    def role_authorized(self, policy: GraphPolicy, principal: Principal) -> bool:
        """True when a ``has_role`` or ``always`` rule — not ``target_is_self`` — authorizes the principal."""
        for rule in policy.authorization.rules:
            if rule.rule == "always":
                return True
            if rule.rule == "has_role" and rule.role is not None and rule.role in principal.roles:
                return True
        return False

    async def knowledge(self, policies: Iterable[GraphPolicy]) -> dict[str, dict[str, Any]]:
        """Knowledge documents referenced by the policies, keyed by ``_key``.

        Each is reduced to ``id``, ``title``, ``body``, ``source``. A referenced id with no document
        is omitted. No read when no policy references knowledge.
        """
        wanted: set[str] = set()
        for policy in policies:
            wanted.update(policy.knowledge_ids)
        if not wanted:
            return {}
        entity = self._tenant_ctx.ontology.entities.get(self._governance.knowledge_entity)
        key_field = (entity.key_field if entity is not None else None) or "_key"
        rows = await self._documents.get_all_nodes(
            self._tenant_ctx, self._collection(self._governance.knowledge_entity)
        )
        docs: list[dict[str, Any]] = [
            row for row in rows if row.get(key_field) is not None and str(row.get(key_field)) in wanted
        ]
        if self._pages is not None and docs:
            try:
                result = await self._pages.hydrate(docs)
            except PlaneUnavailableError as exc:
                raise PolicyGraphError("knowledge page unavailable for a governed operation") from exc
            if result.degraded or any(row.get("page_unavailable") for row in result.rows):
                raise PolicyGraphError("knowledge page unavailable for a governed operation")
            docs = result.rows
        documents: dict[str, dict[str, Any]] = {}
        for row in docs:
            key = row.get(key_field)
            if key is None:
                continue
            documents[str(key)] = {
                "id": row.get("id"),
                "title": row.get("title"),
                "body": row.get("body"),
                "source": row.get("source"),
            }
        return documents

    async def groups(self) -> dict[str, dict[str, Any]]:
        """Group-title rows keyed by group id, restricted to ``governance.groups``.

        With ``governance.group_entity`` set, read exactly its declared collection via
        ``get_all_nodes`` and key rows by its ``key_field``. Otherwise return ``{}`` without a read.
        Titles never affect authorization.
        """
        if self._governance.group_entity is None:
            return {}
        entity = self._tenant_ctx.ontology.entities.get(self._governance.group_entity)
        key_field = (entity.key_field if entity is not None else None) or "_key"
        rows = await self._documents.get_all_nodes(self._tenant_ctx, self._collection(self._governance.group_entity))
        declared = set(self._governance.groups)
        title_field = self._governance.group_title_field
        groups: dict[str, dict[str, Any]] = {}
        for row in rows:
            key = row.get(key_field)
            if key is None or str(key) not in declared:
                continue
            title = row.get(title_field)
            groups[str(key)] = {"title": title if isinstance(title, str) and title.strip() else str(key)}
        return groups
