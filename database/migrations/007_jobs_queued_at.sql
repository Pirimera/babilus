-- Historical jobs may have been requeued. Their last enqueue time is unknown.
ALTER TABLE jobs ADD COLUMN queued_at TIMESTAMPTZ;
ALTER TABLE jobs ALTER COLUMN queued_at SET DEFAULT now();
