-- PRECONDITION: every server that reads navigator.service_scheduler must already tolerate undeclared columns.
-- An older release loads no database schedule once this column exists. Upgrade all of them before applying.
-- No default and no backfill: existing rows stay unowned (NULL) until an operator assigns them.
ALTER TABLE navigator.service_scheduler ADD COLUMN IF NOT EXISTS owner VARCHAR;
CREATE INDEX IF NOT EXISTS idx_service_scheduler_owner ON navigator.service_scheduler(owner);
