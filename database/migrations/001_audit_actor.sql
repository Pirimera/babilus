-- Add actor attribution to audit_log (Faz B)
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS actor TEXT;
