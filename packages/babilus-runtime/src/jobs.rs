//! Durable admission, polling, cancellation and operator retries.
//! Job ownership is always checked in Postgres, never in the Redis index. An application
//! sees its own jobs. The tenant key sees jobs submitted without an application record.
mod admission;
mod retry;
pub(crate) mod validation;

use crate::{Error, Gateway, platform, tenants::access};
use axum::{
    Json, Router,
    extract::{
        Path, Query, State,
        rejection::{JsonRejection, QueryRejection},
    },
    http::{HeaderMap, StatusCode},
    routing::{get, post},
};
use babilus_jobs::{Context, Keyring};
use deadpool_postgres::Transaction;
use serde::Deserialize;
use serde_json::{Value, json};
use tokio_postgres::Row;

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/jobs/submit", post(admission::submit))
        .route("/v1/jobs", get(list))
        .route("/v1/jobs/{job_id}", get(one).delete(cancel))
        .route("/v1/jobs/{job_id}/ensure-enqueued", post(ensure))
        .route("/v1/admin/jobs/{job_id}/requeue", post(retry::requeue))
}

fn backend() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "BACKEND_UNAVAILABLE",
        "Queue or store down",
    )
}
fn missing() -> Error {
    Error::new(StatusCode::NOT_FOUND, "JOB_NOT_FOUND", "Job not found")
}
fn bad_key() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "CALLBACK_KEY_UNAVAILABLE",
        "Callback key unavailable",
    )
}

// The consumer stores a refused input's code in the result document. Report it
// beside `error` and leave `result` as it was before codes existed.
fn take_code(result: &mut Value) -> Option<Value> {
    let fields = result.as_object_mut()?;
    let code = fields.remove("error_code")?;
    if fields.is_empty() {
        *result = Value::Null;
    }
    Some(code)
}

fn view(row: &Row) -> Value {
    let mut result = row
        .get::<_, Option<Value>>("result_json")
        .unwrap_or(Value::Null);
    let code = (row.get::<_, &str>("status") == "failed")
        .then(|| take_code(&mut result))
        .flatten();
    let mut response = json!({"job_id":row.get::<_,&str>("id"),"tenant_id":row.get::<_,&str>("tenant_id"),
        "job_type":row.get::<_,&str>("job_type"),"status":row.get::<_,&str>("status"),
        "result":result,"error":row.get::<_,Option<&str>>("error_message")});
    if let Some(code) = code {
        response["error_code"] = code;
    }
    if let Some(raw) = result.get("_delivery").filter(|v| v.is_object()) {
        let mut delivery = json!({"callback_delivered":raw["callback_delivered"],"callback_attempts":raw["callback_attempts"]});
        for key in ["delivery_id", "state"] {
            if let Some(value) = raw.get(key) {
                delivery[key] = value.clone();
            }
        }
        response["callback_delivery"] = delivery;
    }
    response
}

#[derive(Deserialize)]
struct Filters {
    tenant_id: String,
    status: Option<String>,
    limit: Option<i64>,
}

async fn list(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Result<Query<Filters>, QueryRejection>,
) -> Result<Json<Value>, Error> {
    let policy = app.stores.authenticate_app(&headers).await?;
    let Query(q) = query.map_err(|_| Error::invalid())?;
    let limit = q.limit.unwrap_or(50);
    if !(1..=100).contains(&limit)
        || q.status.as_deref().is_some_and(|s| {
            !matches!(
                s,
                "queued" | "processing" | "failed" | "completed" | "cancelled"
            )
        })
    {
        return Err(Error::invalid());
    }
    crate::require_tenant_match(&policy, &q.tenant_id)?;
    let db = app.stores.pg.get().await.map_err(|_| backend())?;
    let rows = db
        .query(
            "SELECT id,tenant_id,job_type,status,result_json,error_message FROM jobs
         WHERE tenant_id=$1 AND ($2::text IS NULL OR status=$2)
           AND access_id IS NOT DISTINCT FROM $4::text::uuid ORDER BY created_at DESC LIMIT $3",
            &[&q.tenant_id, &q.status, &limit, &access::id(&policy)],
        )
        .await
        .map_err(|_| backend())?;
    Ok(Json(
        json!({"jobs":rows.iter().map(view).collect::<Vec<_>>()}),
    ))
}

/// The tenant and the application record of the caller.
async fn owner(app: &Gateway, headers: &HeaderMap) -> Result<(String, Option<String>), Error> {
    let policy = app.stores.authenticate_app(headers).await?;
    let tenant = policy["tenant_id"].as_str().ok_or_else(Error::auth)?;
    Ok((tenant.to_owned(), access::id(&policy).map(str::to_owned)))
}

async fn one(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Result<Json<Value>, Error> {
    let (tenant, access) = owner(&app, &headers).await?;
    let db = app.stores.pg.get().await.map_err(|_| backend())?;
    let row = db
        .query_opt(
            "SELECT id,tenant_id,job_type,status,result_json,error_message FROM jobs
        WHERE id=$1 AND tenant_id=$2 AND access_id IS NOT DISTINCT FROM $3::text::uuid",
            &[&id, &tenant, &access],
        )
        .await
        .map_err(|_| backend())?
        .ok_or_else(missing)?;
    Ok(Json(view(&row)))
}

pub(crate) fn lane(priority: &str) -> String {
    let priority = match priority {
        "low" | "high" | "critical" => priority,
        _ => "normal",
    };
    format!("queue:jobs:v2:{priority}")
}

// Serialize index repair with cancellation. A Redis failure cannot undo admission.
pub(crate) async fn publish(
    app: &Gateway,
    id: &str,
    owner: &str,
) -> Result<(&'static str, bool), Error> {
    let mut db = app.stores.pg.get().await.map_err(|_| backend())?;
    let tx = db.transaction().await.map_err(|_| backend())?;
    let row = tx
        .query_opt(
            "SELECT status,priority,admission_seq,job_type FROM jobs WHERE id=$1 AND tenant_id=$2 FOR SHARE",
            &[&id, &owner],
        )
        .await
        .map_err(|_| backend())?
        .ok_or_else(missing)?;
    let status = match row.get::<_, &str>("status") {
        "queued" => "queued",
        "processing" => "processing",
        "cancelled" => "cancelled",
        "failed" => "failed",
        "completed" => "completed",
        _ => return Err(backend()),
    };
    let inserted = if status == "queued" {
        validation::republishable(app, &tx, owner, row.get("job_type")).await?;
        let seq: i64 = row.get("admission_seq");
        if !(1..=9_007_199_254_740_991).contains(&seq) {
            return Err(backend());
        }
        redis::cmd("ZADD")
            .arg(lane(row.get("priority")))
            .arg("NX")
            .arg(seq)
            .arg(id)
            .query_async::<i64>(&mut app.stores.redis.clone())
            .await
            .map_err(|_| backend())?
            == 1
    } else {
        false
    };
    tx.commit().await.map_err(|_| backend())?;
    Ok((status, inserted))
}

async fn ensure(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Result<Json<Value>, Error> {
    let (tenant, access) = owner(&app, &headers).await?;
    // Ownership never changes, so publish does not have to check it again.
    app.stores
        .pg
        .get()
        .await
        .map_err(|_| backend())?
        .query_opt(
            "SELECT 1 FROM jobs WHERE id=$1 AND tenant_id=$2
             AND access_id IS NOT DISTINCT FROM $3::text::uuid",
            &[&id, &tenant, &access],
        )
        .await
        .map_err(|_| backend())?
        .ok_or_else(missing)?;
    let (status, enqueued) = publish(&app, &id, &tenant).await?;
    Ok(Json(
        json!({"job_id":id,"status":status,"enqueued":enqueued}),
    ))
}

async fn cancel(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Result<StatusCode, Error> {
    let (owner, access) = owner(&app, &headers).await?;
    let mut db = app.stores.pg.get().await.map_err(|_| backend())?;
    let tx = db.transaction().await.map_err(|_| backend())?;
    let row = tx
        .query_opt(
            "SELECT status,priority FROM jobs WHERE id=$1 AND tenant_id=$2
             AND access_id IS NOT DISTINCT FROM $3::text::uuid FOR UPDATE",
            &[&id, &owner, &access],
        )
        .await
        .map_err(|_| backend())?
        .ok_or_else(missing)?;
    if row.get::<_, &str>("status") != "queued" {
        return Err(Error::new(
            StatusCode::CONFLICT,
            "NOT_CANCELLABLE",
            "Job is not queued",
        ));
    }
    tx.execute("WITH cancelled AS (
            UPDATE jobs SET status='cancelled',completed_at=clock_timestamp() WHERE id=$1 AND tenant_id=$2 AND status='queued'
            RETURNING run_id,id,tenant_id,retry_cloud_tokens
        ), event AS (
            INSERT INTO job_usage_events (run_id,job_id,tenant_id,date,request_count,cloud_tokens,gpu_seconds)
            SELECT run_id,id,tenant_id,current_date,1,retry_cloud_tokens,0 FROM cancelled WHERE retry_cloud_tokens>0
            RETURNING *
        ) INSERT INTO usage_daily (tenant_id,date,request_count,cloud_tokens,gpu_seconds)
          SELECT tenant_id,date,request_count,cloud_tokens,gpu_seconds FROM event
          ON CONFLICT (tenant_id,date) DO UPDATE SET request_count=usage_daily.request_count+1,
            cloud_tokens=usage_daily.cloud_tokens+EXCLUDED.cloud_tokens",&[&id,&owner]).await.map_err(|_|backend())?;
    tx.execute("DELETE FROM job_callback_secrets WHERE job_id=$1", &[&id])
        .await
        .map_err(|_| backend())?;
    tx.commit().await.map_err(|_| backend())?;
    let _ = redis::cmd("ZREM")
        .arg(lane(row.get("priority")))
        .arg(&id)
        .query_async::<i64>(&mut app.stores.redis.clone())
        .await;
    Ok(StatusCode::NO_CONTENT)
}
