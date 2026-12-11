"""Pydantic v2 models for ontology YAML validation and runtime representation.

These models define the complete schema for the composable ontology YAML system:
base → domain → client layers, merged into a single MergedOntology at runtime.
"""

from __future__ import annotations

import re
import string
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ── YAML Definition Models ──


class PropertyDef(BaseModel):
    """Single property definition for an entity.

    Args:
        type: Data type of the property. 'plane_ref' holds a str '<plane>::<reference>' naming a
            page of a wiki or schema plane (FEAT-1008).
        required: Whether the property is required.
        unique: Whether values must be unique.
        default: Default value when not provided.
        enum: Allowed values (optional constraint).
        description: Human-readable description.
    """

    type: Literal["string", "int", "float", "boolean", "date", "list", "dict", "plane_ref"]
    required: bool = False
    unique: bool = False
    default: Any = None
    enum: list[str] | None = None
    description: str | None = None

    model_config = ConfigDict(extra="forbid")


class EntityDef(BaseModel):
    """Definition of a vertex collection (entity) in the ontology.

    When ``extend`` is True, this entity definition is merged with a parent
    layer's definition of the same entity. Properties and vectorize fields
    are concatenated; source is overridden.

    Args:
        collection: ArangoDB collection name.
        source: Data source identifier (workday, jira, csv, etc.).
        key_field: Primary key field name.
        properties: List of property definitions (each dict maps name → PropertyDef).
        vectorize: Fields to embed in PgVector.
        extend: If True, merge with parent layer's definition.
    """

    collection: str | None = None
    source: str | None = None
    key_field: str | None = None
    properties: list[dict[str, PropertyDef]] = Field(default_factory=list)
    vectorize: list[str] = Field(default_factory=list)
    extend: bool = False

    model_config = ConfigDict(extra="forbid")

    @field_validator("key_field")
    @classmethod
    def _validate_key_field(cls, v: str | None) -> str | None:
        if v is not None and not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", v):
            raise ValueError(f"key_field must be a valid identifier (letters, digits, underscore only), got {v!r}")
        return v

    def get_property_names(self) -> set[str]:
        """Return the set of all property names defined on this entity."""
        names: set[str] = set()
        for prop_dict in self.properties:
            names.update(prop_dict.keys())
        return names


class DiscoveryRule(BaseModel):
    """Rule for discovering relationships between entities in source data.

    Args:
        source_field: Field on the source entity (e.g. "Employee.project_code").
        target_field: Field on the target entity (e.g. "Project.project_id").
        match_type: Matching strategy to use.
        threshold: Confidence threshold for fuzzy/AI matching.
        description: Human-readable description of the rule.
    """

    source_field: str
    target_field: str
    match_type: Literal["exact", "fuzzy", "ai_assisted", "composite"] = "exact"
    threshold: float = 0.85
    description: str | None = None

    model_config = ConfigDict(extra="forbid")


class DiscoveryConfig(BaseModel):
    """Configuration for how relations are discovered in source data.

    Args:
        strategy: Overall discovery strategy.
        rules: List of discovery rules to apply.
    """

    strategy: Literal["field_match", "ai_assisted", "composite"] = "field_match"
    rules: list[DiscoveryRule] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


class RelationDef(BaseModel):
    """Definition of an edge collection (relation) in the ontology.

    Uses ``from`` and ``to`` as YAML keys via aliases.

    Args:
        from_entity: Source entity name.
        to_entity: Target entity name.
        edge_collection: ArangoDB edge collection name.
        properties: Edge properties.
        discovery: How to discover this relation in source data.
    """

    from_entity: str = Field(alias="from")
    to_entity: str = Field(alias="to")
    edge_collection: str
    properties: list[dict[str, PropertyDef]] = Field(default_factory=list)
    discovery: DiscoveryConfig = Field(default_factory=DiscoveryConfig)

    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
    )


# ── FEAT-158: Entity Extraction, Authorization, and Tool-Call Dispatch Models ──


class EntityExtractionRule(BaseModel):
    """Rule describing how to extract and resolve a named entity from a query.

    Args:
        type: Ontology entity type (e.g., ``"Employee"``).
        resolver: Resolution strategy to use.
        scope: Scope of the search: ``same_tenant``, ``same_department``, or
            ``anywhere``.
        ambiguity_strategy: What to do when multiple candidates match.
        required: If True, failure to resolve raises ``EntityNotFoundError``.
        description: Human-readable description of this rule.
    """

    type: str
    resolver: Literal[
        "exact_id_match",
        "fuzzy_name_match",
        "ai_assisted",
        "hybrid_concept_match",
    ]
    scope: Literal["same_tenant", "same_department", "anywhere"] = "same_tenant"
    ambiguity_strategy: Literal[
        "ask_user",
        "pick_first",
        "use_context",
        "fail",
        "rerank_by_authority",
    ] = "ask_user"
    required: bool = True
    description: str | None = None

    model_config = ConfigDict(extra="forbid")


class AuthorizationRule(BaseModel):
    """Single declarative authorization rule for an intent pattern.

    Args:
        rule: Which rule to evaluate.
        role: Required when ``rule == "has_role"``; the role name to check.
        description: Human-readable description.
    """

    rule: Literal[
        "target_is_self",
        "target_in_management_chain",
        "has_role",
        "same_department",
        "always",
    ]
    role: str | None = None
    description: str | None = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _require_role_for_has_role(self) -> "AuthorizationRule":
        """Validate that has_role rule includes a role field.

        Returns:
            Self after validation.

        Raises:
            ValueError: If rule is ``has_role`` but ``role`` is not set.
        """
        if self.rule == "has_role" and not self.role:
            raise ValueError("rule='has_role' requires a non-empty 'role' field")
        return self


class AuthorizationSpec(BaseModel):
    """Declarative authorization specification for a traversal pattern.

    Rules are evaluated with OR semantics: the first matching rule allows access.
    If no rule matches and ``default_deny=True``, access is denied.

    Args:
        rules: List of authorization rules to evaluate in order.
        default_deny: Whether to deny when no rule matches (default True).
    """

    rules: list[AuthorizationRule] = Field(default_factory=list)
    default_deny: bool = True

    model_config = ConfigDict(extra="forbid")


class ToolCallSpec(BaseModel):
    """Specification for a tool invocation after graph traversal.

    Args:
        toolkit: Toolkit class name (e.g., ``"JiraToolkit"``).
        method: Method name on the toolkit (e.g., ``"jira_search_issues"``).
        credential_mode: How credentials are resolved for the call.
        parameters: Jinja2-templated parameters rendered with
            ``(graph, ctx, extras)`` namespaces.
        result_binding: Key under which the result is stored in
            ``ContextEnvelope.tool_result``.
        empty_team_behavior: What to do when the graph result is empty.
    """

    toolkit: str
    method: str
    credential_mode: Literal[
        "requesting_user",
        "service_account",
        "agent_owner",
    ] = "requesting_user"
    parameters: dict[str, Any] = Field(default_factory=dict)
    result_binding: str
    empty_team_behavior: Literal[
        "short_circuit",
        "call_anyway",
        "fail",
    ] = "short_circuit"

    model_config = ConfigDict(extra="forbid")


class ToolGrant(BaseModel):
    """One tool an operation grants, with its declarative guards.

    Args:
        toolkit: Name of a toolkit factory registered on the agent.
        method: Toolkit method name (matched on the tool's ``_method_name``).
        allowed_from: Argument name -> key of ``GraphPolicy.scope`` whose values bound it.
        principal_argument: Argument that must equal the caller's entity key (self-service).
        max_rows_argument: Argument bounded by ``GraphPolicy.max_rows``.
        guards: Named guards registered by the agent, run after the declarative ones.

    Raises:
        ValueError: When one argument appears in more than one of ``allowed_from``,
            ``principal_argument`` and ``max_rows_argument``.
    """

    toolkit: str
    method: str
    allowed_from: dict[str, str] = Field(default_factory=dict)
    principal_argument: str | None = None
    max_rows_argument: str | None = None
    guards: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _one_guard_per_argument(self) -> "ToolGrant":
        """Reject an argument governed by two declarative guards.

        Returns:
            Self after validation.

        Raises:
            ValueError: When the same argument name appears in more than one
                of ``allowed_from``, ``principal_argument`` and
                ``max_rows_argument``.
        """
        guarded: dict[str, str] = {}
        for argument in self.allowed_from:
            guarded[argument] = "allowed_from"
        for kind, argument in (
            ("principal_argument", self.principal_argument),
            ("max_rows_argument", self.max_rows_argument),
        ):
            if argument is None:
                continue
            if argument in guarded:
                raise ValueError(
                    f"Argument '{argument}' is governed by more than one declarative guard "
                    f"('{guarded[argument]}' and '{kind}'); each argument may have only one."
                )
            guarded[argument] = kind
        return self


class OperationDef(BaseModel):
    """Contract of one governed operation (YAML ``operations.<id>``).

    Args:
        group: Operation group id; must be a key of ``GovernanceDef.groups``.
        description: Human-readable description of the operation.
        skill: Optional skill name loaded for this operation.
        tools: Tool grants of this operation; empty means a knowledge-only
            operation.

    Raises:
        ValueError: On a duplicate ``(toolkit, method)`` pair in ``tools``.
    """

    group: str
    description: str
    skill: str | None = None
    tools: list[ToolGrant] = Field(default_factory=list)  # empty = knowledge-only operation

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _unique_grants(self) -> "OperationDef":
        """Reject the same toolkit method granted twice by one operation.

        Returns:
            Self after validation.

        Raises:
            ValueError: On a repeated ``(toolkit, method)`` pair in ``tools``.
        """
        seen: set[tuple[str, str]] = set()
        for grant in self.tools:
            pair = (grant.toolkit, grant.method)
            if pair in seen:
                raise ValueError(
                    f"Duplicate tool grant '{grant.toolkit}.{grant.method}' in one operation; "
                    "each (toolkit, method) pair may be granted only once."
                )
            seen.add(pair)
        return self


class PrincipalDef(BaseModel):
    """Which entity represents the authenticated caller and how to find it.

    Args:
        entity: Name of the ontology entity representing the caller.
        user_field: Property of that entity holding the authenticated user id.
        display_fields: Properties loaded into ``Principal.record`` for display.
    """

    entity: str
    user_field: str = "user_id"
    display_fields: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


class GovernanceDef(BaseModel):
    """Entities for policies, knowledge and optional group titles, plus operation groups.

    ``group_entity=None`` means titles fall back to the YAML group id. When set, its entity's
    ``key_field`` stores that id and ``group_title_field`` names the declared title property.

    Args:
        policy_entity: Entity whose documents hold the operation policies.
        knowledge_entity: Entity whose documents hold the knowledge items.
        group_entity: Optional entity whose documents hold group titles.
        group_title_field: Declared title property of ``group_entity``.
        principal: Which entity represents the authenticated caller.
        groups: Operation group id -> description.
    """

    policy_entity: str
    knowledge_entity: str
    group_entity: str | None = None
    group_title_field: str = "title"
    principal: PrincipalDef | None = None
    groups: dict[str, str] = Field(default_factory=dict)  # group id -> description

    model_config = ConfigDict(extra="forbid")


class TraversalPattern(BaseModel):
    """Predefined graph traversal pattern for a known query type.

    Traversal patterns are the "fast path" — when the user's query matches
    a trigger_intent keyword, the system skips LLM intent detection and
    executes the AQL template directly.

    New optional sections (FEAT-158):
    - ``entity_extraction``: Named entity rules keyed by rule name.
    - ``authorization``: Declarative access rules for this pattern.
    - ``tool_call``: Tool invocation spec run after graph traversal.

    Patterns without new sections load unchanged (backwards compatible).

    Args:
        description: Human-readable description of what this pattern does.
        trigger_intents: Keywords for fast-path matching.
        query_template: AQL with bind variables.
        query_templates: Per-dialect query templates keyed by dialect name.
        post_action: What happens after graph traversal.
        post_query: Field name to use as vector query (for vector_search).
        entity_extraction: Named entity extraction rules (FEAT-158).
        authorization: Declarative authorization spec (FEAT-158).
        tool_call: Tool invocation spec (FEAT-158).
        plane: Graph plane this pattern runs in; None lets the federated store choose by precedence.
    """

    description: str
    trigger_intents: list[str] = Field(default_factory=list)
    query_template: str
    query_templates: dict[str, str] = Field(default_factory=dict)
    post_action: Literal["vector_search", "tool_call", "none"] = "none"
    post_query: str | None = None
    entity_extraction: dict[str, EntityExtractionRule] = Field(default_factory=dict)
    authorization: AuthorizationSpec | None = None
    tool_call: ToolCallSpec | None = None
    plane: str | None = None

    model_config = ConfigDict(extra="forbid")


class SearchViewField(BaseModel):
    """One indexed field within a ``SearchViewLink`` (FEAT-449 R15).

    Args:
        path: Field path within the linked entity's stored document.
            Supports at most one nesting level: a bare field name
            (``"titulo"``) or an array-expansion path
            (``"versions[*].text"``).
        analyzers: ArangoSearch analyzer names to apply to this field.
    """

    path: str
    analyzers: list[str] = Field(default_factory=lambda: ["text_es"])

    model_config = ConfigDict(extra="forbid")


class SearchViewLink(BaseModel):
    """One entity link within a ``SearchViewDef`` (FEAT-449 R15).

    Args:
        entity: Entity NAME (not collection) — the merger resolves this
            to ``EntityDef.collection`` and fails the merge if the name
            is unknown.
        fields: Fields of the linked entity to index.
    """

    entity: str
    fields: list[SearchViewField] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


class SearchViewDef(BaseModel):
    """Declarative ArangoSearch view definition (FEAT-449 R15).

    The view NAME is the dict key under ``search_views:`` in the ontology
    YAML — there is no ``name`` field here, so there is no risk of the
    key and an internal name field drifting apart.

    Args:
        links: Entity links (collections) this view indexes.
    """

    links: list[SearchViewLink] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


def merge_link_field(fields: dict[str, Any], path: str) -> None:
    """Expand one ``SearchViewField.path`` into an ArangoSearch link ``fields`` dict.

    Pure, schema-level grammar for ``SearchViewField.path`` (FEAT-449
    R15) — lives alongside the models it operates on so both
    ``merger.py`` (merge-time validation) and ``graph_store.py``
    (provisioning) share one source of truth without either importing a
    "private" helper from the other.

    Supports exactly ONE nesting level:
        - ``"titulo"`` -> ``fields["titulo"] = {}``
        - ``"versions[*].text"`` -> ``fields["versions"] = {"fields": {"text": {}}}``

    ArangoSearch auto-expands array elements under a nested link — no
    ``trackListPositions`` in v1 (view match positions are never used for
    spans; spans always slice the stored payload).

    Args:
        fields: The ``fields`` sub-dict of a view link's properties,
            mutated in place.
        path: The field path from ``SearchViewField.path``.

    Raises:
        ValueError: If ``path`` uses more than one nesting level (e.g.
            ``"a[*].b[*].c"``) or is otherwise malformed.
    """
    if "[*]." not in path:
        if "[" in path or "]" in path or "." in path:
            raise ValueError(
                f"SearchViewField path {path!r} is malformed — expected a bare "
                "field name or exactly one 'name[*].sub' nesting level."
            )
        fields[path] = {}
        return

    head, _, tail = path.partition("[*].")
    if not head or not tail or "[*]." in tail or "[" in tail or "]" in tail:
        raise ValueError(
            f"SearchViewField path {path!r} exceeds the supported one-level "
            "nesting grammar ('name' or 'name[*].sub')."
        )
    fields[head] = {"fields": {tail: {}}}


def view_properties_match(existing: dict[str, Any], properties: dict[str, Any]) -> bool:
    """Whether a live ArangoSearch view's declared ``links`` match ``properties``.

    Compares only the ``links`` sub-dict we declare (``analyzers`` as sets,
    ``fields`` structurally) — extra server-added keys (e.g.
    ``includeAllFields``, ``storeValues``) are tolerated.

    Args:
        existing: The view description returned by ``connection.view(name)``.
        properties: The properties this store would provision.

    Returns:
        ``True`` when every declared link's analyzers and fields already
        match the live view.
    """
    existing_links = existing.get("links") or {}
    wanted_links = properties.get("links") or {}
    if set(existing_links) != set(wanted_links):
        return False
    for collection, wanted_link in wanted_links.items():
        live_link = existing_links.get(collection) or {}
        if set(live_link.get("analyzers") or []) != set(wanted_link.get("analyzers") or []):
            return False
        if (live_link.get("fields") or {}) != (wanted_link.get("fields") or {}):
            return False
    return True


class PlaneDef(BaseModel):
    """One knowledge plane declared by an ontology layer (FEAT-1008).

    kind 'graph': an ontology graph store (a registered backend name); several graph planes
    form owner layers ordered by `precedence`. kind 'wiki': a built wikitoolkit page plane,
    read-only, addressed like a WikiNamespaceConfig. kind 'schema': a schema plane directory.

    Args:
        kind: Plane kind — 'graph', 'wiki' or 'schema'.
        owner: Team or tenant that maintains the plane; appears in warnings.
        required: Whether a read fails when this plane is unavailable.
        backend: Backend name for ``create_ontology_graph_store`` (graph planes).
        options: Backend kwargs; never secrets (graph planes).
        options_env: Option -> NAME of the environment variable holding its value (graph planes).
        tenant: Tenant id this plane is queried with; ``{tenant}`` is the only allowed
            placeholder (graph planes).
        precedence: Higher precedence shadows lower ones (graph planes).
        collections: Collections this plane owns; None means all (graph planes).
        writable: Whether the plane accepts writes (graph planes).
        wiki: WikiNamespaceConfig-shaped mapping, validated when the plane is opened
            (wiki planes).
        path: Directory of the schema plane, containing schema.db (schema planes).

    Raises:
        ValueError: a field of another kind differs from its default; kind 'wiki' without
            `wiki`; kind 'schema' without `path`; `tenant` with a placeholder other than
            {tenant}; a key present in both `options` and `options_env`.
    """

    kind: Literal["graph", "wiki", "schema"]
    owner: str
    required: bool = True
    # kind == "graph"
    backend: str = "sqlite"
    options: dict[str, Any] = Field(default_factory=dict)
    options_env: dict[str, str] = Field(default_factory=dict)
    tenant: str = "{tenant}"
    precedence: int = 0
    collections: list[str] | None = None
    writable: bool = False
    # kind == "wiki"
    wiki: dict[str, Any] | None = None
    # kind == "schema"
    path: str | None = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _check_kind_fields(self) -> "PlaneDef":
        """Enforce the per-kind field rules of the class docstring."""
        graph_fields = ("backend", "options", "options_env", "tenant", "precedence", "collections", "writable")
        defaults = {
            "backend": "sqlite",
            "options": {},
            "options_env": {},
            "tenant": "{tenant}",
            "precedence": 0,
            "collections": None,
            "writable": False,
            "wiki": None,
            "path": None,
        }
        if self.kind == "graph":
            foreign = ("wiki", "path")
        elif self.kind == "wiki":
            foreign = graph_fields + ("path",)
            if self.wiki is None:
                raise ValueError("kind 'wiki' requires the `wiki` mapping")
        else:  # schema
            foreign = graph_fields + ("wiki",)
            if self.path is None:
                raise ValueError("kind 'schema' requires `path`")
        for name in foreign:
            if getattr(self, name) != defaults[name]:
                raise ValueError(f"field {name!r} is only valid for its own plane kind, not for kind {self.kind!r}")
        placeholders = {name for _, name, _, _ in string.Formatter().parse(self.tenant) if name is not None}
        if placeholders - {"tenant"}:
            raise ValueError(f"tenant template {self.tenant!r} allows only the {{tenant}} placeholder")
        overlap = set(self.options) & set(self.options_env)
        if overlap:
            raise ValueError(f"keys present in both `options` and `options_env`: {sorted(overlap)}")
        return self


class OntologyDefinition(BaseModel):
    """Root model for a single ontology YAML layer.

    Each YAML file is parsed into this model. Multiple OntologyDefinition
    instances are then merged by OntologyMerger to produce a MergedOntology.

    Args:
        name: Ontology layer name.
        version: Schema version.
        extends: Parent ontology name (for documentation).
        description: Human-readable description.
        entities: Entity definitions keyed by name.
        relations: Relation definitions keyed by name.
        traversal_patterns: Traversal pattern definitions keyed by name.
        search_views: Declarative ArangoSearch view definitions keyed by
            view name (FEAT-449 R15).
        planes: Knowledge planes keyed by name (FEAT-1008).
        operations: Governed operation contracts keyed by operation id
            (FEAT-1007 M1).
        governance: Governance section — policy/knowledge/group entities,
            principal and operation groups (FEAT-1007 M1).
    """

    name: str
    version: str = "1.0"
    extends: str | None = None
    description: str | None = None
    entities: dict[str, EntityDef] = Field(default_factory=dict)
    relations: dict[str, RelationDef] = Field(default_factory=dict)
    traversal_patterns: dict[str, TraversalPattern] = Field(default_factory=dict)
    search_views: dict[str, SearchViewDef] = Field(default_factory=dict)
    planes: dict[str, PlaneDef] = Field(default_factory=dict)
    operations: dict[str, OperationDef] = Field(default_factory=dict)
    governance: GovernanceDef | None = None

    model_config = ConfigDict(extra="forbid")


# ── Runtime Models ──


class MergedOntology(BaseModel):
    """Fully resolved ontology after merging all YAML layers.

    This is the runtime representation used by the intent resolver,
    graph store, and mixin.

    Args:
        name: Name of the last merged layer.
        version: Schema version.
        entities: All entity definitions.
        relations: All relation definitions.
        traversal_patterns: All traversal patterns.
        search_views: All declarative ArangoSearch view definitions,
            keyed by view name (FEAT-449 R15). Union-by-name across
            layers — a later layer's same-named view replaces an
            earlier one wholesale.
        planes: Knowledge planes keyed by name (FEAT-1008).
        operations: All governed operation contracts, keyed by operation id
            (FEAT-1007 M1). A later layer's same-named operation replaces
            an earlier one wholesale.
        governance: Governance section of the last layer that declared one
            (FEAT-1007 M1); ``None`` when no layer declared governance.
        layers: List of YAML file paths that were merged.
        merge_timestamp: When the merge was performed.
    """

    name: str
    version: str
    entities: dict[str, EntityDef]
    relations: dict[str, RelationDef]
    traversal_patterns: dict[str, TraversalPattern]
    search_views: dict[str, SearchViewDef] = Field(default_factory=dict)
    planes: dict[str, PlaneDef] = Field(default_factory=dict)
    operations: dict[str, OperationDef] = Field(default_factory=dict)
    governance: GovernanceDef | None = None
    layers: list[str]
    merge_timestamp: datetime

    def get_entity_collections(self) -> list[str]:
        """Return all vertex collection names."""
        return [e.collection for e in self.entities.values() if e.collection]

    def get_edge_collections(self) -> list[str]:
        """Return all edge collection names."""
        return [r.edge_collection for r in self.relations.values()]

    def get_vectorizable_fields(self, entity_name: str) -> list[str]:
        """Return fields that should be embedded in PgVector for an entity.

        Args:
            entity_name: Name of the entity.

        Returns:
            List of field names to vectorize.
        """
        entity = self.entities.get(entity_name)
        return entity.vectorize if entity else []

    def build_schema_prompt(self) -> str:
        """Generate a natural language description of the ontology for the LLM.

        This is injected into the system prompt so the LLM understands what
        entities and relations are available for graph queries.

        Returns:
            Formatted string describing the ontology schema.
        """
        lines = ["Available ontology:"]
        lines.append("\nEntities:")
        for name, entity in self.entities.items():
            props = list(entity.get_property_names())
            lines.append(f"  - {name}: {', '.join(sorted(props))}")

        lines.append("\nRelations:")
        for name, rel in self.relations.items():
            lines.append(f"  - {rel.from_entity} --[{name}]--> {rel.to_entity}")

        lines.append("\nKnown traversal patterns:")
        for name, pattern in self.traversal_patterns.items():
            lines.append(f"  - {name}: {pattern.description}")
            if pattern.trigger_intents:
                lines.append(f"    triggers: {', '.join(pattern.trigger_intents)}")

        return "\n".join(lines)


class TenantContext(BaseModel):
    """Runtime context for a specific tenant.

    Created by TenantOntologyManager and passed through the entire pipeline.

    Args:
        tenant_id: Unique tenant identifier.
        arango_db: ArangoDB database name for this tenant.
        pgvector_schema: PgVector schema name for this tenant.
        ontology: The fully merged ontology for this tenant.
    """

    tenant_id: str
    arango_db: str
    pgvector_schema: str
    ontology: MergedOntology


class ResolvedIntent(BaseModel):
    """Result of intent resolution.

    New optional fields (FEAT-158):
    - ``resolved_entities``: Mapping from rule name to resolved ``_id``.
    - ``tool_call``: Tool invocation spec from the matched pattern.
    - ``denial_reason``: Human-readable reason for authorization denial.

    Args:
        action: Whether the query needs graph traversal or vector-only.
        pattern: Name of the matched traversal pattern (if any).
        query: Query text to execute (if graph_query).
        dialect: Query dialect of ``query`` (default ``aql``).
        params: Bind variables for the query.
        collection_binds: @@collection resolutions.
        post_action: What to do after graph traversal.
        post_query: Field to use as vector search query.
        source: How the intent was resolved.
        resolved_entities: Rule name → resolved graph ``_id`` (FEAT-158).
        tool_call: Tool invocation spec linked to this intent (FEAT-158).
        denial_reason: Reason for authorization denial, if applicable (FEAT-158).
    """

    action: Literal["graph_query", "vector_only"]
    pattern: str | None = None
    query: str | None = None
    dialect: str = "aql"
    params: dict[str, Any] = Field(default_factory=dict)
    collection_binds: dict[str, str] = Field(default_factory=dict)
    post_action: str = "none"
    post_query: str | None = None
    source: str = "none"
    resolved_entities: dict[str, str] = Field(default_factory=dict)
    tool_call: ToolCallSpec | None = None
    denial_reason: str | None = None


class EnrichedContext(BaseModel):
    """Enriched context returned by the ontology pipeline.

    Contains structural (graph) and semantic (vector) information that
    the agent uses to augment its LLM prompt.

    Args:
        source: How the context was produced.
        graph_context: Results from graph traversal.
        vector_context: Results from vector search.
        tool_hint: Hint for tool execution from graph context.
        intent: The resolved intent that produced this context.
        metadata: Additional metadata.
    """

    source: str = "none"
    graph_context: list[dict[str, Any]] | None = None
    vector_context: list[dict[str, Any]] | None = None
    tool_hint: str | None = None
    intent: ResolvedIntent | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_cache(self) -> str:
        """Serialize to JSON string for Redis caching.

        Returns:
            JSON string representation.
        """
        return self.model_dump_json()

    @classmethod
    def from_cache(cls, cached: str) -> EnrichedContext:
        """Deserialize from cached JSON string.

        Args:
            cached: JSON string from Redis.

        Returns:
            EnrichedContext instance.
        """
        return cls.model_validate_json(cached)


class ContextEnvelope(BaseModel):
    """Wraps EnrichedContext with state-specific fields for non-happy paths.

    Introduced by FEAT-158 to widen the return type of
    ``OntologyRAGMixin.ontology_process`` so all code paths — happy, ambiguous,
    denied, auth-required, render-error, tool-failed — share a single return
    type.

    Callers previously reading ``result.graph_context`` directly must migrate
    to ``result.context.graph_context`` (``context`` is ``None`` for non-``ok``
    states).

    States:
    - ``ok``: Pipeline completed successfully; ``context`` is populated.
    - ``ambiguous``: EntityResolver found multiple candidates for a required
      rule; ``clarification`` carries ``rule``, ``mention``, and
      ``candidates``.
    - ``entity_not_found``: EntityResolver found no candidates for a required
      rule; ``error`` carries the rule name.
    - ``denied``: AuthorizationChecker denied access; ``denial_reason`` is set.
    - ``auth_required``: Tool raised ``AuthorizationRequired``; ``auth_prompt``
      carries ``auth_url``, ``provider``, and ``scopes``.
    - ``render_error``: Jinja2 template rendering failed (``StrictUndefined``);
      ``error`` carries the template field name and message.
    - ``tool_failed``: Tool invocation raised an unexpected exception;
      ``error`` carries the message.

    Args:
        state: Current pipeline state.
        context: Populated ``EnrichedContext`` on ``state="ok"``; ``None``
            otherwise.
        clarification: On ``state="ambiguous"``: mapping with keys
            ``rule``, ``mention``, ``candidates``.
        denial_reason: On ``state="denied"``: human-readable denial reason.
        auth_prompt: On ``state="auth_required"``: mapping with keys
            ``auth_url``, ``provider``, ``scopes``.
        tool_result: On ``state="ok"`` with a tool_call post-action: the
            result dict keyed by ``ToolCallSpec.result_binding``.
        error: On error states: description of what went wrong.
    """

    state: Literal[
        "ok",
        "disabled",
        "not_configured",
        "ambiguous",
        "entity_not_found",
        "denied",
        "auth_required",
        "render_error",
        "tool_failed",
    ]
    context: EnrichedContext | None = None
    clarification: dict[str, Any] | None = None
    denial_reason: str | None = None
    auth_prompt: dict[str, Any] | None = None
    tool_result: dict[str, Any] | None = None
    error: str | None = None

    model_config = ConfigDict(extra="forbid")
