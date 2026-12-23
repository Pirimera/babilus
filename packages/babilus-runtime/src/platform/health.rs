//! Admin health for the active profile. Only service mode may inspect host mounts.
mod host;
use super::{read_consumer, read_maintenance};
use crate::{Error, Gateway, jobs::lane};
use axum::{
    Json,
    extract::State,
    http::{HeaderMap, StatusCode},
};
use serde_json::{Value, json};
use std::time::Duration;

// All job aggregates use a single database snapshot. Keep the projections explicit
// so that callback destinations, payloads and results cannot appear in this view.
const JOBS: &str = r#"
WITH counts AS (
    SELECT status,count(*) AS total FROM jobs GROUP BY status
), recent AS (
    SELECT id AS job_id,tenant_id,job_type,status,priority FROM jobs
    ORDER BY created_at DESC LIMIT 15
), failed AS (
    SELECT id AS job_id,tenant_id,job_type,error_message AS error,
           replace(to_char(completed_at AT TIME ZONE 'UTC',
                'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"'), '.000000+', '+') AS completed_at
    FROM jobs WHERE status='failed'
    ORDER BY jobs.completed_at DESC NULLS LAST,created_at DESC LIMIT 15
), samples AS (
    SELECT EXTRACT(EPOCH FROM started_at-queued_at) AS wait_seconds FROM jobs
    WHERE isfinite(started_at) AND isfinite(queued_at) AND queued_at<=started_at
      AND started_at>=now()-interval '24 hours'
), latency AS (
    SELECT count(*) AS sample_count,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY wait_seconds) AS p50_seconds,
        percentile_cont(0.95) WITHIN GROUP (ORDER BY wait_seconds) AS p95_seconds,
        (SELECT avg(EXTRACT(EPOCH FROM now()-queued_at)) FROM jobs
         WHERE status='queued' AND isfinite(queued_at) AND queued_at<=now()) AS queued_avg_seconds,
        24 AS window_hours
    FROM samples
)
SELECT jsonb_build_object(
    'job_counts', '{"queued":0,"processing":0,"completed":0,"failed":0,"cancelled":0}'::jsonb
        || coalesce((SELECT jsonb_object_agg(status,total) FROM counts),'{}'::jsonb),
    'recent_jobs', coalesce((SELECT jsonb_agg(recent) FROM recent),'[]'::jsonb),
    'failed_jobs', coalesce((SELECT jsonb_agg(failed) FROM failed),'[]'::jsonb),
    'queue_latency', (SELECT to_jsonb(latency) FROM latency)
)"#;

async fn jobs(app: &Gateway) -> Result<Value, Error> {
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    let mut result: Value = db
        .query_one(JOBS, &[])
        .await
        .and_then(|row| row.try_get(0))
        .map_err(|_| Error::backend())?;
    for field in ["p50_seconds", "p95_seconds", "queued_avg_seconds"] {
        let slot = &mut result["queue_latency"][field];
        if let Some(seconds) = slot.as_f64() {
            // Match Python round(x,2), including binary floating-point ties.
            *slot = json!(
                format!("{seconds:.2}")
                    .parse::<f64>()
                    .map_err(|_| Error::backend())?
            );
        }
    }
    Ok(result)
}

async fn depth(app: &Gateway) -> Result<u64, Error> {
    let mut pipe = redis::pipe();
    pipe.atomic();
    for priority in ["critical", "high", "normal", "low"] {
        pipe.cmd("ZCARD").arg(lane(priority));
    }
    let counts: Vec<u64> = pipe
        .query_async(&mut app.stores.redis.clone())
        .await
        .map_err(|_| Error::backend())?;
    Ok(counts.into_iter().sum())
}

async fn workers(app: &Gateway) -> Value {
    if app.config.cpu_only() {
        return json!({});
    }
    let checks = crate::runtime::WORKERS
        .iter()
        .map(|&(service, _, _)| async move {
            // Direct text does not use the worker, so report the engine instead.
            let (target, path) = app
                .direct_text
                .filter(|_| service == "llm-service")
                .map_or((service, "/health"), |mode| mode.health());
            let address = app.workers.url(target).expect("validated worker");
            let response = app
                .http
                .get(format!("{address}{path}"))
                .timeout(Duration::from_secs(3))
                .send()
                .await;
            let status = if response.is_ok_and(|r| r.status() == StatusCode::OK) {
                "ok"
            } else {
                "down"
            };
            (
                service.trim_end_matches("-service").to_owned(),
                json!(status),
            )
        });
    Value::Object(
        futures_util::future::join_all(checks)
            .await
            .into_iter()
            .collect(),
    )
}

fn memory(info: &str) -> Result<Value, Error> {
    let bytes = |name: &str| {
        info.lines()
            .find_map(|line| line.strip_prefix(name))?
            .split_whitespace()
            .next()?
            .parse::<u64>()
            .ok()?
            .checked_mul(1024)
    };
    let total = bytes("MemTotal:")
        .filter(|value| *value > 0)
        .ok_or_else(Error::backend)?;
    let free = bytes("MemFree:").unwrap_or_default();
    let available = bytes("MemAvailable:").unwrap_or(free);
    let used = total.saturating_sub(available);
    let percent = (1000.0 * total.saturating_sub(available) as f64 / total as f64).round() / 10.0;
    Ok(json!({"total_bytes":total,"used_bytes":used,"available_bytes":available,"percent":percent}))
}

async fn container_stats() -> Result<Value, Error> {
    let (info, uptime) = tokio::try_join!(
        tokio::fs::read_to_string("/proc/meminfo"),
        tokio::fs::read_to_string("/proc/uptime")
    )
    .map_err(|_| Error::backend())?;
    let seconds = uptime
        .split_whitespace()
        .next()
        .and_then(|s| s.parse::<f64>().ok())
        .ok_or_else(Error::backend)?;
    Ok(json!({
        "source":"container","uptime_seconds":(seconds*10.0).round()/10.0,
        "memory":memory(&info)?, "disks":[], "gpu_vram":null
    }))
}

/// Device facts for local model admission. Isolated runs supply synthetic ones.
pub(crate) async fn host_report(app: &Gateway) -> Result<Value, Error> {
    if app.bind.is_none()
        && let Ok(raw) = std::env::var("BABILUS_TEST_HARDWARE")
    {
        return serde_json::from_str(&raw).map_err(|_| Error::backend());
    }
    Ok(host::read(app.bind.is_some()).await?.0)
}

pub(super) async fn detail(
    State(app): State<Gateway>,
    headers: HeaderMap,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let (profiles, jobs, queue_depth, maintenance, consumer, host, workers) = tokio::join!(
        app.config.yaml("device-profiles.yaml"),
        jobs(&app),
        depth(&app),
        read_maintenance(&app),
        read_consumer(&app),
        host::read(app.bind.is_some()),
        workers(&app)
    );
    let profiles = profiles?;
    let profile = &profiles["profiles"][&app.config.device_profile];
    let mut gpu = json!({});
    for key in [
        "vendor",
        "count",
        "memory_gb",
        "memory_type",
        "bandwidth_gbps",
    ] {
        if !profile["gpu"][key].is_null() {
            gpu[key] = profile["gpu"][key].clone();
        }
    }
    let device = json!({
        "id":app.config.device_profile,"label":profile["label"],"deploy_target":profile["deploy_target"],
        "arch":profile["arch"],"serving":profile["serving"],"gpu":gpu,
        "gpu_mutex_mode":profile["gpu_mutex"]["mode"],
    });
    // The actual queries above prove dependency health before reporting "ok".
    let mut response = jobs?;
    response["gateway"] = json!({"status":"ok"});
    response["redis"] = json!({"status":"ok"});
    response["postgres"] = json!({"status":"ok"});
    response["queue_depth"] = json!(queue_depth?);
    response["maintenance_mode"] = json!(maintenance?);
    response["job_consumer"] = consumer?.0;
    response["workers"] = workers;
    response["device_profile"] = json!(app.config.device_profile);
    response["deploy_target"] = profile["deploy_target"].clone();
    response["device"] = device;
    response["gpu_mutex"] = crate::gpu::active(&app).await;
    let (host, tunnel) = host?;
    response["host"] = host;
    response["tunnel"] = tunnel;
    Ok(Json(response))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn container_stats_convert_kib_and_report_reclaimable_memory() {
        let info = "MemTotal: 100 kB\nMemFree: 30 kB\nCached: 5 kB\nBuffers: 2 kB\nSReclaimable: 1 kB\nMemAvailable: 42 kB";
        let result = memory(info).ok().unwrap();
        assert_eq!(result["used_bytes"], 58 * 1024);
        assert_eq!(result["available_bytes"], 42 * 1024);
        assert_eq!(result["percent"], 58.0);
        assert!(memory("").is_err());
    }
}
