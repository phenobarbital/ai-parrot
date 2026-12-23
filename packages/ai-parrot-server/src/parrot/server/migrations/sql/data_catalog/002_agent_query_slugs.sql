-- Provenance: FEAT-1082 agent-scoped QuerySource catalog associations (sdd/specs/agenttalk-catalog-query-slugs.spec.md)
-- Additive, agent-private relation. Each row maps one case-sensitive slug of one canonical agent in one
-- destination tenant to exactly one payload: a shared navigator.data_catalog entry or a private JSONB descriptor.
CREATE TABLE IF NOT EXISTS navigator.agent_catalog_query_slugs (
    tenant VARCHAR(63) NOT NULL,
    agent_id VARCHAR(255) NOT NULL,
    origin_kind VARCHAR(32) NOT NULL,
    origin_store VARCHAR(255) NOT NULL,
    slug VARCHAR(255) NOT NULL,
    dataset_name VARCHAR(255) NOT NULL,
    association_id UUID NOT NULL DEFAULT gen_random_uuid(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    actor TEXT NOT NULL,
    shared_entry_id UUID NULL REFERENCES navigator.data_catalog (entry_id) ON DELETE CASCADE,
    private_descriptor JSONB NULL,
    PRIMARY KEY (tenant, agent_id, origin_kind, origin_store, slug),
    UNIQUE (tenant, agent_id, dataset_name),
    UNIQUE (association_id),
    CHECK ((shared_entry_id IS NULL) <> (private_descriptor IS NULL))
);
