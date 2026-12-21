-- Accumulate only observed provider usage until the run reaches its terminal outcome.
ALTER TABLE jobs ADD COLUMN retry_cloud_tokens BIGINT NOT NULL DEFAULT 0
  CHECK (retry_cloud_tokens >= 0);
ALTER TABLE usage_daily ALTER COLUMN cloud_tokens TYPE BIGINT;
