//! Administrative controls shared with the Python job consumer and gateway.
pub(crate) mod catalog;
pub(crate) mod health;
mod history;

use crate::{Error, Gateway};
use axum::{
    Json, Router,
    extract::{
        Query, State,
        rejection::{JsonRejection, QueryRejection},
    },
    http::{HeaderMap, StatusCode},
    routing::{get, post},
};
use redis::AsyncCommands;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{collections::HashMap, time::Duration};
use tokio::time::{Instant, sleep};
use uuid::Uuid;

const FLAG: &str = "platform:maintenance_mode";
const CONCURRENCY: &str = "platform:job_consumer_concurrency";
const MIN: i64 = 1;
const MAX: i64 = 16;
const DRAIN_TIMEOUT: Duration = Duration::from_secs(30);

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route(
            "/v1/admin/job-consumer",
            get(get_consumer).put(update_consumer),
        )
        .route("/v1/admin/maintenance/enable", post(set_maintenance))
        .route("/v1/admin/maintenance/drain", post(drain))
        .route("/v1/admin/models", get(catalog::models))
        .route(
            "/v1/admin/models/{model_id}/promote",
            post(catalog::promote),
        )
        .route("/v1/admin/providers", get(catalog::providers))
        .route("/v1/admin/health/detail", get(health::detail))
        .route("/v1/admin/audit", get(history::list))
        .route("/v1/admin/audit/export", get(history::export))
}

// Use only an identity or a single client address. Never store the full header set.
pub(crate) fn actor(headers: &HeaderMap) -> String {
    if let Some(user) = crate::console::actor() {
        return user;
    }
    let value = |key: &str| {
        headers
            .get(key)
            .and_then(|v| v.to_str().ok())
            .unwrap_or("")
            .trim()
    };
    for key in ["tailscale-user-login", "tailscale-user-name"] {
        let name = value(key);
        // Only a console session may be recorded as a console user.
        if !name.is_empty() && !name.starts_with("user:") {
            return name.to_owned();
        }
    }
    for key in ["x-ops-client-addr", "x-real-ip", "x-forwarded-for"] {
        let address = value(key).split(',').next().unwrap_or("").trim();
        if !address.is_empty() {
            return format!("client:{address}");
        }
    }
    "platform-admin".into()
}

pub(crate) async fn audit(
    app: &Gateway,
    headers: &HeaderMap,
    action: &str,
    tenant: Option<&str>,
    details: Value,
) -> Result<(), Error> {
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    audit_on(&db, headers, action, tenant, details).await
}

pub(crate) async fn audit_on(
    db: &impl deadpool_postgres::GenericClient,
    headers: &HeaderMap,
    action: &str,
    tenant: Option<&str>,
    details: Value,
) -> Result<(), Error> {
    audit_as(db, &actor(headers), action, tenant, details).await
}

/// Record a change the platform made without an administrator request.
pub(crate) async fn audit_as(
    db: &impl deadpool_postgres::GenericClient,
    actor: &str,
    action: &str,
    tenant: Option<&str>,
    details: Value,
) -> Result<(), Error> {
    let id = format!("aud_{:.12}", Uuid::new_v4().simple().to_string());
    db.execute(
        "INSERT INTO audit_log (id, tenant_id, action, actor, details_json) VALUES ($1,$2,$3,$4,$5)",
        &[&id, &tenant, &action, &actor, &details],
    ).await.map_err(|_| Error::backend())?;
    Ok(())
}

async fn read_setting(app: &Gateway, key: &str) -> Result<Option<String>, Error> {
    app.stores
        .redis
        .clone()
        .get(key)
        .await
        .map_err(|_| Error::backend())
}

async fn write_setting(app: &Gateway, key: &str, value: &str) -> Result<(), Error> {
    app.stores
        .redis
        .clone()
        .set(key, value)
        .await
        .map_err(|_| Error::backend())
}

fn consumer_settings(raw: Option<&str>, default: i64) -> Json<Value> {
    let default = default.clamp(MIN, MAX);
    let current = raw
        .and_then(|v| v.trim().parse::<i64>().ok())
        .unwrap_or(default)
        .clamp(MIN, MAX);
    Json(json!({
        "concurrency": current,
        "default_concurrency": default,
        "min_concurrency": MIN,
        "max_concurrency": MAX,
        "source": if raw.is_some() { "redis" } else { "env" },
    }))
}

async fn get_consumer(
    State(app): State<Gateway>,
    headers: HeaderMap,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    read_consumer(&app).await
}

pub(crate) async fn read_consumer(app: &Gateway) -> Result<Json<Value>, Error> {
    let raw = read_setting(app, CONCURRENCY).await?;
    Ok(consumer_settings(
        raw.as_deref(),
        app.config.job_consumer_concurrency,
    ))
}

#[derive(Deserialize)]
struct ConsumerUpdate {
    concurrency: i64,
}

async fn update_consumer(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<ConsumerUpdate>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let limit = body.map_err(|_| Error::invalid())?.concurrency;
    if !(MIN..=MAX).contains(&limit) {
        return Err(Error::new(
            StatusCode::BAD_REQUEST,
            "INVALID_CONCURRENCY",
            "Invalid concurrency",
        ));
    }
    write_setting(&app, CONCURRENCY, &limit.to_string()).await?;
    let settings = read_consumer(&app).await?;
    audit(
        &app,
        &headers,
        "job_consumer.concurrency.update",
        Some("__platform__"),
        json!({"concurrency":settings["concurrency"]}),
    )
    .await?;
    Ok(settings)
}

#[derive(Deserialize)]
struct MaintenanceUpdate {
    enabled: bool,
}

async fn write_maintenance(app: &Gateway, enabled: bool) -> Result<(), Error> {
    write_setting(app, FLAG, if enabled { "true" } else { "false" }).await
}

async fn read_maintenance(app: &Gateway) -> Result<bool, Error> {
    Ok(read_setting(app, FLAG)
        .await?
        .is_some_and(|v| matches!(v.to_ascii_lowercase().as_str(), "true" | "yes" | "1")))
}

async fn set_maintenance(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<MaintenanceUpdate>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let enabled = body.map_err(|_| Error::invalid())?.enabled;
    write_maintenance(&app, enabled).await?;
    let action = if enabled {
        "maintenance.enable"
    } else {
        "maintenance.disable"
    };
    let result = json!({"enabled":enabled});
    audit(&app, &headers, action, None, result.clone()).await?;
    Ok(Json(result))
}

async fn outstanding_jobs(app: &Gateway) -> Result<i64, Error> {
    // A worker may already have claimed the last job. Pending deliveries still count.
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    db.query_one(
        "SELECT (SELECT count(*) FROM jobs WHERE status IN ('queued','processing'))
              + (SELECT count(*) FROM job_deliveries WHERE state='pending')",
        &[],
    )
    .await
    .and_then(|row| row.try_get(0))
    .map_err(|_| Error::backend())
}

pub(crate) fn parse_bool(raw: &str) -> Option<bool> {
    match raw.to_ascii_lowercase().as_str() {
        "true" | "yes" | "1" | "on" | "y" | "t" => Some(true),
        "false" | "no" | "0" | "off" | "n" | "f" => Some(false),
        _ => None,
    }
}

fn leave_maintenance(raw: Option<&str>) -> Result<bool, Error> {
    parse_bool(raw.unwrap_or("false")).ok_or_else(Error::invalid)
}

async fn drain(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Result<Query<HashMap<String, String>>, QueryRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let query = query.map_err(|_| Error::invalid())?;
    let leave_on = leave_maintenance(query.get("leave_maintenance_on").map(String::as_str))?;
    let previous = read_maintenance(&app).await?;
    write_maintenance(&app, true).await?;
    let deadline = Instant::now() + DRAIN_TIMEOUT;
    let depth = loop {
        let count = outstanding_jobs(&app).await?;
        if count == 0 {
            if !leave_on {
                write_maintenance(&app, previous).await?;
            }
            break 0;
        }
        sleep(Duration::from_secs(1)).await;
        if Instant::now() >= deadline {
            break count;
        }
    };
    let mut details = json!({"queue_depth":depth,"timeout_seconds":DRAIN_TIMEOUT.as_secs()});
    let (status, action) = if depth == 0 {
        details["maintenance_restored"] = json!(!leave_on);
        ("drained", "maintenance.drain_complete")
    } else {
        ("draining", "maintenance.drain_timeout")
    };
    audit(&app, &headers, action, None, details).await?;
    Ok(Json(json!({
        "status":status, "queue_depth":depth, "maintenance_mode":read_maintenance(&app).await?,
    })))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn actor_precedence_and_address_chain() {
        let mut headers = HeaderMap::new();
        assert_eq!(actor(&headers), "platform-admin");
        headers.insert("x-forwarded-for", "192.0.2.7, 192.0.2.11".parse().unwrap());
        assert_eq!(actor(&headers), "client:192.0.2.7");
        headers.insert("x-ops-client-addr", "192.0.2.5".parse().unwrap());
        assert_eq!(actor(&headers), "client:192.0.2.5");
        headers.insert("tailscale-user-name", "Alice".parse().unwrap());
        headers.insert(
            "tailscale-user-login",
            " user@example.test ".parse().unwrap(),
        );
        assert_eq!(actor(&headers), "user@example.test");
        headers.insert("tailscale-user-login", "user:ada".parse().unwrap());
        assert_eq!(actor(&headers), "Alice");
    }

    #[test]
    fn bad_runtime_override_uses_clamped_default_and_reports_source() {
        let payload = consumer_settings(Some("bad"), 88);
        assert_eq!(payload["concurrency"], 16);
        assert_eq!(payload["source"], "redis");
        assert_eq!(consumer_settings(Some(" -8 "), 4)["concurrency"], 1);
        assert_eq!(consumer_settings(None, 4)["source"], "env");
    }

    #[test]
    fn drain_defaults_to_restoring_previous_maintenance() {
        assert!(matches!(leave_maintenance(None), Ok(false)));
        assert!(matches!(leave_maintenance(Some("On")), Ok(true)));
        assert!(matches!(leave_maintenance(Some("0")), Ok(false)));
        assert!(leave_maintenance(Some("")).is_err());
    }
}
