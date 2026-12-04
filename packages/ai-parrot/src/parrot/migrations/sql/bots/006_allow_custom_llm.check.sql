SELECT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = trim(BOTH '"' FROM '{schema}')
      AND table_name = trim(BOTH '"' FROM '{bots_table}')
      AND column_name = 'allow_custom_llm'
      AND data_type = 'boolean'
      AND is_nullable = 'NO'
      AND column_default = 'false'
);
