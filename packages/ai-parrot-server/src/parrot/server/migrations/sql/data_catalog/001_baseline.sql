-- Provenance: FEAT-988 data catalog (sdd/specs/data-catalog.spec.md)
CREATE SCHEMA IF NOT EXISTS navigator;
CREATE TABLE IF NOT EXISTS navigator.data_catalog (
    entry_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(63) NOT NULL,
    tenant VARCHAR(63) NULL,
    category VARCHAR(63) NOT NULL,
    data_type VARCHAR(63) NULL,
    product VARCHAR(63) NULL,
    confidentiality SMALLINT NOT NULL DEFAULT 1,
    kind VARCHAR(32) NOT NULL,
    description TEXT NULL,
    payload JSONB NOT NULL,
    connection_env VARCHAR(127) NULL,
    tenant_key VARCHAR(63) NULL,
    source_tenant VARCHAR(63) NULL,
    metadata JSONB NULL,
    refreshed_at TIMESTAMPTZ NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    version INTEGER NOT NULL DEFAULT 1,
    owner VARCHAR NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant, name),
    CHECK (confidentiality BETWEEN 0 AND 3)
);

-- Required columns without safe values may be adopted only while an existing
-- table is empty.  Populated incompatible tables fail without rewriting rows.
DO $$
DECLARE
    required_column RECORD;
BEGIN
    FOR required_column IN
        SELECT *
        FROM (VALUES
            ('name', 'VARCHAR(63)'),
            ('category', 'VARCHAR(63)'),
            ('kind', 'VARCHAR(32)'),
            ('payload', 'JSONB')
        ) AS columns(column_name, type_name)
    LOOP
        IF NOT EXISTS (
            SELECT 1
            FROM pg_catalog.pg_attribute attribute
            WHERE attribute.attrelid = 'navigator.data_catalog'::regclass
              AND attribute.attname = required_column.column_name
              AND NOT attribute.attisdropped
        ) THEN
            IF EXISTS (SELECT 1 FROM navigator.data_catalog) THEN
                RAISE EXCEPTION USING
                    ERRCODE = '42804',
                    MESSAGE = 'navigator.data_catalog is missing required columns';
            END IF;
            EXECUTE format(
                'ALTER TABLE navigator.data_catalog ADD COLUMN %I %s NOT NULL',
                required_column.column_name,
                required_column.type_name
            );
        END IF;
    END LOOP;
END $$;

ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS entry_id UUID DEFAULT gen_random_uuid();
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS tenant VARCHAR(63) NULL;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS data_type VARCHAR(63) NULL;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS product VARCHAR(63) NULL;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS confidentiality SMALLINT NOT NULL DEFAULT 1;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS description TEXT NULL;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS connection_env VARCHAR(127) NULL;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS tenant_key VARCHAR(63) NULL;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS source_tenant VARCHAR(63) NULL;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS metadata JSONB NULL;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS refreshed_at TIMESTAMPTZ NULL;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS owner VARCHAR NULL;
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE navigator.data_catalog ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM (VALUES
            ('entry_id', 'uuid', true),
            ('name', 'character varying(63)', true),
            ('tenant', 'character varying(63)', false),
            ('category', 'character varying(63)', true),
            ('data_type', 'character varying(63)', false),
            ('product', 'character varying(63)', false),
            ('confidentiality', 'smallint', true),
            ('kind', 'character varying(32)', true),
            ('description', 'text', false),
            ('payload', 'jsonb', true),
            ('connection_env', 'character varying(127)', false),
            ('tenant_key', 'character varying(63)', false),
            ('source_tenant', 'character varying(63)', false),
            ('metadata', 'jsonb', false),
            ('refreshed_at', 'timestamp with time zone', false),
            ('is_active', 'boolean', true),
            ('version', 'integer', true),
            ('owner', 'character varying', false),
            ('created_at', 'timestamp with time zone', true),
            ('updated_at', 'timestamp with time zone', true)
        ) AS required(column_name, type_name, not_null)
        LEFT JOIN pg_catalog.pg_attribute attribute
          ON attribute.attrelid = 'navigator.data_catalog'::regclass
         AND attribute.attname = required.column_name
         AND NOT attribute.attisdropped
        WHERE attribute.attnum IS NULL
           OR pg_catalog.format_type(attribute.atttypid, attribute.atttypmod) <> required.type_name
           OR attribute.attnotnull <> required.not_null
    ) THEN
        RAISE EXCEPTION USING
            ERRCODE = '42804',
            MESSAGE = 'navigator.data_catalog has incompatible columns';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_constraint constraint_definition
        WHERE constraint_definition.conrelid = 'navigator.data_catalog'::regclass
          AND constraint_definition.contype = 'u'
          AND pg_catalog.pg_get_constraintdef(constraint_definition.oid) = 'UNIQUE (tenant, name)'
    ) THEN
        ALTER TABLE navigator.data_catalog
            ADD CONSTRAINT data_catalog_tenant_name_uq UNIQUE (tenant, name);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_constraint constraint_definition
        WHERE constraint_definition.conrelid = 'navigator.data_catalog'::regclass
          AND constraint_definition.contype = 'c'
          AND pg_catalog.pg_get_constraintdef(constraint_definition.oid)
              LIKE '%confidentiality >= 0%confidentiality <= 3%'
    ) THEN
        ALTER TABLE navigator.data_catalog
            ADD CONSTRAINT data_catalog_confidentiality_ck
            CHECK (confidentiality BETWEEN 0 AND 3);
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS data_catalog_global_uq
    ON navigator.data_catalog (name) WHERE tenant IS NULL;
CREATE INDEX IF NOT EXISTS data_catalog_filter_idx
    ON navigator.data_catalog (tenant, category, data_type, product);
