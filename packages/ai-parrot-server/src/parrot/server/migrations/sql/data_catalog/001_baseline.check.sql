-- FEAT-988 postcondition: data catalog rows, tenant/global uniqueness, confidentiality bounds, defaults, and indexes.
SELECT
    to_regclass('navigator.data_catalog') IS NOT NULL
    AND NOT EXISTS (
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
    )
    AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_constraint constraint_definition
        WHERE constraint_definition.conrelid = 'navigator.data_catalog'::regclass
          AND constraint_definition.contype = 'u'
          AND pg_catalog.pg_get_constraintdef(constraint_definition.oid) = 'UNIQUE (tenant, name)'
    )
    AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_constraint constraint_definition
        WHERE constraint_definition.conrelid = 'navigator.data_catalog'::regclass
          AND constraint_definition.contype = 'c'
          AND pg_catalog.pg_get_constraintdef(constraint_definition.oid)
              LIKE '%confidentiality >= 0%confidentiality <= 3%'
    )
    AND (
        SELECT pg_catalog.pg_get_expr(default_value.adbin, default_value.adrelid)
        FROM pg_catalog.pg_attrdef default_value
        JOIN pg_catalog.pg_attribute attribute
          ON attribute.attrelid = default_value.adrelid AND attribute.attnum = default_value.adnum
        WHERE default_value.adrelid = 'navigator.data_catalog'::regclass
          AND attribute.attname = 'entry_id'
    ) ~ '(^|\.)((gen_random_uuid)|(uuid_generate_v4))\(\)$'
    AND (
        SELECT pg_catalog.pg_get_expr(default_value.adbin, default_value.adrelid)
        FROM pg_catalog.pg_attrdef default_value
        JOIN pg_catalog.pg_attribute attribute
          ON attribute.attrelid = default_value.adrelid AND attribute.attnum = default_value.adnum
        WHERE default_value.adrelid = 'navigator.data_catalog'::regclass
          AND attribute.attname = 'confidentiality'
    ) = '1'
    AND (
        SELECT pg_catalog.pg_get_expr(default_value.adbin, default_value.adrelid)
        FROM pg_catalog.pg_attrdef default_value
        JOIN pg_catalog.pg_attribute attribute
          ON attribute.attrelid = default_value.adrelid AND attribute.attnum = default_value.adnum
        WHERE default_value.adrelid = 'navigator.data_catalog'::regclass
          AND attribute.attname = 'is_active'
    ) = 'true'
    AND (
        SELECT pg_catalog.pg_get_expr(default_value.adbin, default_value.adrelid)
        FROM pg_catalog.pg_attrdef default_value
        JOIN pg_catalog.pg_attribute attribute
          ON attribute.attrelid = default_value.adrelid AND attribute.attnum = default_value.adnum
        WHERE default_value.adrelid = 'navigator.data_catalog'::regclass
          AND attribute.attname = 'version'
    ) = '1'
    AND NOT EXISTS (
        SELECT 1
        FROM (VALUES
            ('created_at', '%now()%'),
            ('updated_at', '%now()%')
        ) AS required(column_name, expected_pattern)
        LEFT JOIN (
            SELECT
                attribute.attname AS column_name,
                pg_catalog.pg_get_expr(default_value.adbin, default_value.adrelid) AS default_expression
            FROM pg_catalog.pg_attrdef default_value
            JOIN pg_catalog.pg_attribute attribute
              ON attribute.attrelid = default_value.adrelid AND attribute.attnum = default_value.adnum
            WHERE default_value.adrelid = 'navigator.data_catalog'::regclass
        ) AS actual USING (column_name)
        WHERE actual.default_expression IS NULL
           OR actual.default_expression NOT LIKE required.expected_pattern
    )
    AND (
        SELECT count(*)
        FROM pg_catalog.pg_index index_definition
        JOIN pg_catalog.pg_class index_relation ON index_relation.oid = index_definition.indexrelid
        WHERE index_definition.indrelid = 'navigator.data_catalog'::regclass
          AND index_relation.relname IN (
              'data_catalog_global_uq',
              'data_catalog_filter_idx'
          )
    ) = 2
    AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_indexes
        WHERE schemaname = 'navigator'
          AND tablename = 'data_catalog'
          AND indexname = 'data_catalog_global_uq'
          AND indexdef LIKE '%UNIQUE%WHERE (tenant IS NULL)%'
    )
    AND EXISTS (
        SELECT 1 FROM pg_catalog.pg_indexes
        WHERE schemaname = 'navigator'
          AND tablename = 'data_catalog'
          AND indexname = 'data_catalog_filter_idx'
          AND indexdef LIKE '%(tenant, category, data_type, product)%'
    );
