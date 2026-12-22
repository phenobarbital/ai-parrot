SELECT
    EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'navigator'
          AND table_name = 'service_scheduler'
          AND column_name = 'owner'
          AND data_type = 'character varying'
          AND is_nullable = 'YES'
    )
    AND EXISTS (
        SELECT 1 FROM pg_catalog.pg_indexes
        WHERE schemaname = 'navigator'
          AND tablename = 'service_scheduler'
          AND indexname = 'idx_service_scheduler_owner'
    );
