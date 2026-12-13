-- Opt-in is disabled for every existing row and new bot unless explicitly enabled.
ALTER TABLE {schema}.{bots_table}
    ADD COLUMN IF NOT EXISTS allow_custom_llm BOOLEAN NOT NULL DEFAULT FALSE;
