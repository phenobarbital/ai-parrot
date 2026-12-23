-- FEAT-1082 postcondition: agent query-slug association relation, its column types and nullability, defaults,
-- ordered primary and unique keys, the shared-entry foreign key with cascading removal, and the exclusive descriptor check.
WITH relation AS (
    SELECT to_regclass('navigator.agent_catalog_query_slugs') AS oid
),
constraint_shape AS (
    SELECT
        constraint_definition.contype,
        constraint_definition.confrelid,
        constraint_definition.confdeltype,
        ARRAY(
            SELECT key_attribute.attname::text
            FROM unnest(constraint_definition.conkey) WITH ORDINALITY AS key_column(attnum, ord)
            JOIN pg_catalog.pg_attribute key_attribute
              ON key_attribute.attrelid = constraint_definition.conrelid
             AND key_attribute.attnum = key_column.attnum
            ORDER BY key_column.ord
        ) AS key_columns,
        ARRAY(
            SELECT referenced_attribute.attname::text
            FROM unnest(constraint_definition.confkey) WITH ORDINALITY AS referenced_column(attnum, ord)
            JOIN pg_catalog.pg_attribute referenced_attribute
              ON referenced_attribute.attrelid = constraint_definition.confrelid
             AND referenced_attribute.attnum = referenced_column.attnum
            ORDER BY referenced_column.ord
        ) AS referenced_columns,
        pg_catalog.pg_get_constraintdef(constraint_definition.oid) AS definition
    FROM pg_catalog.pg_constraint constraint_definition
    JOIN relation ON constraint_definition.conrelid = relation.oid
)
SELECT
    (SELECT oid FROM relation) IS NOT NULL
    AND EXISTS (
        SELECT 1
        FROM pg_catalog.pg_class table_definition
        JOIN relation ON table_definition.oid = relation.oid
        WHERE table_definition.relkind = 'r'
    )
    AND NOT EXISTS (
        SELECT 1
        FROM (VALUES
            ('tenant', 'character varying(63)', true),
            ('agent_id', 'character varying(255)', true),
            ('origin_kind', 'character varying(32)', true),
            ('origin_store', 'character varying(255)', true),
            ('slug', 'character varying(255)', true),
            ('dataset_name', 'character varying(255)', true),
            ('association_id', 'uuid', true),
            ('created_at', 'timestamp with time zone', true),
            ('actor', 'text', true),
            ('shared_entry_id', 'uuid', false),
            ('private_descriptor', 'jsonb', false)
        ) AS required(column_name, type_name, not_null)
        LEFT JOIN pg_catalog.pg_attribute attribute
          ON attribute.attrelid = (SELECT oid FROM relation)
         AND attribute.attname = required.column_name
         AND NOT attribute.attisdropped
        WHERE attribute.attnum IS NULL
           OR pg_catalog.format_type(attribute.atttypid, attribute.atttypmod) <> required.type_name
           OR attribute.attnotnull <> required.not_null
    )
    AND (
        SELECT pg_catalog.pg_get_expr(default_value.adbin, default_value.adrelid)
        FROM pg_catalog.pg_attrdef default_value
        JOIN pg_catalog.pg_attribute attribute
          ON attribute.attrelid = default_value.adrelid AND attribute.attnum = default_value.adnum
        WHERE default_value.adrelid = (SELECT oid FROM relation)
          AND attribute.attname = 'association_id'
    ) ~ '(^|\.)((gen_random_uuid)|(uuid_generate_v4))\(\)$'
    AND (
        SELECT pg_catalog.pg_get_expr(default_value.adbin, default_value.adrelid)
        FROM pg_catalog.pg_attrdef default_value
        JOIN pg_catalog.pg_attribute attribute
          ON attribute.attrelid = default_value.adrelid AND attribute.attnum = default_value.adnum
        WHERE default_value.adrelid = (SELECT oid FROM relation)
          AND attribute.attname = 'created_at'
    ) ILIKE '%now()%'
    AND EXISTS (
        SELECT 1
        FROM constraint_shape
        WHERE contype = 'p'
          AND key_columns = ARRAY['tenant', 'agent_id', 'origin_kind', 'origin_store', 'slug']
    )
    AND EXISTS (
        SELECT 1
        FROM constraint_shape
        WHERE contype = 'u'
          AND key_columns = ARRAY['tenant', 'agent_id', 'dataset_name']
    )
    AND EXISTS (
        SELECT 1
        FROM constraint_shape
        WHERE contype = 'u'
          AND key_columns = ARRAY['association_id']
    )
    AND EXISTS (
        SELECT 1
        FROM constraint_shape
        WHERE contype = 'f'
          AND key_columns = ARRAY['shared_entry_id']
          AND referenced_columns = ARRAY['entry_id']
          AND confrelid = to_regclass('navigator.data_catalog')
          AND confdeltype = 'c'
    )
    AND EXISTS (
        SELECT 1
        FROM constraint_shape
        WHERE contype = 'c'
          AND definition LIKE '%shared_entry_id IS NULL%'
          AND definition LIKE '%private_descriptor IS NULL%'
          AND definition LIKE '%<>%'
    );
