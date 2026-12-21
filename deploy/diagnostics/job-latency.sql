-- One read-only snapshot for either runtime on schema 010.
-- Terminal samples cover the preceding 24 hours. Pending age has no time cutoff.
-- Requeues replace a job's timestamps. Delivery history is per run.
WITH cutoff AS (
    SELECT statement_timestamp() AS observed_at,
           statement_timestamp() - interval '24 hours' AS window_start
), finished AS (
    SELECT extract(epoch FROM started_at - queued_at)::double precision * 1000 AS wait_ms,
           extract(epoch FROM completed_at - started_at)::double precision * 1000 AS work_ms
    FROM jobs CROSS JOIN cutoff
    WHERE status = 'completed' AND completed_at BETWEEN window_start AND observed_at
      AND isfinite(queued_at) AND queued_at <= started_at AND started_at <= completed_at
), sent AS (
    SELECT extract(epoch FROM finished_at - created_at)::double precision * 1000 AS delivery_ms
    FROM job_deliveries CROSS JOIN cutoff
    WHERE state = 'delivered' AND finished_at BETWEEN window_start AND observed_at
      AND isfinite(created_at) AND created_at <= finished_at
), waiting AS (
    SELECT count(*) AS queued_jobs, min(queued_at) FILTER (WHERE isfinite(queued_at)) AS queued_since
    FROM jobs WHERE status = 'queued'
), pending AS (
    SELECT count(*) AS pending_deliveries, min(created_at) FILTER (WHERE isfinite(created_at)) AS pending_since
    FROM job_deliveries WHERE state = 'pending'
)
SELECT observed_at, window_start, completed_samples, wait_p95_ms, work_p95_ms,
       delivered_samples, delivery_p95_ms, queued_jobs, pending_deliveries,
       extract(epoch FROM observed_at - queued_since) AS oldest_queued_seconds,
       extract(epoch FROM observed_at - pending_since) AS oldest_pending_delivery_seconds
FROM cutoff CROSS JOIN waiting CROSS JOIN pending
CROSS JOIN (
    SELECT count(*) AS completed_samples,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY wait_ms) AS wait_p95_ms,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY work_ms) AS work_p95_ms
    FROM finished
) AS processing
CROSS JOIN (
    SELECT count(*) AS delivered_samples,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY delivery_ms) AS delivery_p95_ms
    FROM sent
) AS delivery;
