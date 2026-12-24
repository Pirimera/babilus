//! Tenant administration. PostgreSQL owns identities, versions and usage.
//! Redis receives a compatible cache entry only after the database commit.
pub(crate) mod access;
pub(crate) mod policy;

use crate::{Error, Gateway, platform::audit_on};
use axum::{
    Json, Router,
    extract::{
        Path, Query, State,
        rejection::{JsonRejection, QueryRejection},
    },
    http::{HeaderMap, StatusCode},
    routing::get,
};
use serde_json::{Value, json};
use std::collections::HashMap;

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/admin/tenants", get(list))
        .route("/v1/admin/tenants/{tenant_id}/policy", get(read).put(write))
        .route("/v1/admin/usage", get(usage))
        .merge(access::routes())
}

fn unavailable() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "POLICY_STORE_UNAVAILABLE",
        "Policy store unavailable",
    )
}

fn write_error(error: tokio_postgres::Error) -> Error {
    if error.as_db_error().and_then(|e| e.constraint()) == Some("tenant_policies_api_key_hash_key")
    {
        Error::new(
            StatusCode::CONFLICT,
            "POLICY_KEY_CONFLICT",
            "Credential is already assigned",
        )
    } else {
        unavailable()
    }
}

async fn list(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let rows = db
        .query(
            "SELECT policy_json FROM tenant_policies ORDER BY tenant_id",
            &[],
        )
        .await
        .map_err(|_| unavailable())?;
    let mut tenants = Vec::with_capacity(rows.len());
    for row in rows {
        let policy = policy::normalize(row.try_get(0).map_err(|_| unavailable())?)
            .ok_or_else(unavailable)?;
        tenants.push(json!({
            "tenant_id":policy["tenant_id"], "display_name":policy["display_name"],
            "status":"synced", "enabled":policy["enabled"], "models":policy["models"],
        }));
    }
    Ok(Json(json!({"tenants":tenants})))
}

// A delayed publisher must never overwrite a newer revision. Comparing digit strings
// avoids precision loss for PostgreSQL BIGINT revisions larger than 2^53.
const PUBLISH: &str = r#"
local current = redis.call('GET', KEYS[1])
if current then
    if current == ARGV[2] then return 0 end
    local old = string.match(current, '^([0-9]+)\n') or string.match(current, '^([0-9]+)$')
    if old and #old <= 19 then
        old = string.gsub(old, '^0+', '')
        if #old > #ARGV[1] or (#old == #ARGV[1] and old > ARGV[1]) then return 0 end
    end
end
redis.call('SET', KEYS[1], ARGV[2], 'EX', 900)
return 1
"#;

async fn publish(app: &Gateway, tenant: &str, version: i64, document: &str) {
    let _ = redis::cmd("EVAL")
        .arg(PUBLISH)
        .arg(1)
        .arg(format!("policy:v2:{tenant}"))
        .arg(version)
        .arg(format!("{version}\n{document}"))
        .query_async::<i64>(&mut app.stores.redis.clone())
        .await;
}

pub(crate) async fn require_current(app: &Gateway, policy: &Value) -> Result<(), Error> {
    let tenant = policy["tenant_id"].as_str().ok_or_else(unavailable)?;
    let version = policy["_revision"].as_i64().ok_or_else(unavailable)?;
    let digest = policy["auth"]["api_key_hash"].as_str();
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    db.query_opt("SELECT 1 FROM tenant_policies WHERE tenant_id=$1 AND policy_version=$2 AND api_key_hash IS NOT DISTINCT FROM $3", &[&tenant,&version,&digest])
        .await.map_err(|_| unavailable())?.ok_or_else(unavailable)?;
    if !access::unchanged(&db, policy).await? {
        return Err(unavailable());
    }
    Ok(())
}

pub(crate) async fn read_policy(
    app: &Gateway,
    tenant: &str,
    refresh_cache: bool,
) -> Result<Option<Value>, Error> {
    Ok(versioned(app, tenant, refresh_cache)
        .await?
        .map(|(policy, _)| policy))
}

pub(crate) async fn versioned(
    app: &Gateway,
    tenant: &str,
    refresh_cache: bool,
) -> Result<Option<(Value, i64)>, Error> {
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let row = db
        .query_opt(
            "SELECT policy_version,policy_json::text FROM tenant_policies WHERE tenant_id=$1",
            &[&tenant],
        )
        .await
        .map_err(|_| unavailable())?;
    drop(db);
    let Some(row) = row else {
        return Ok(None);
    };
    let version = row.try_get(0).map_err(|_| unavailable())?;
    let document: &str = row.try_get(1).map_err(|_| unavailable())?;
    let policy = serde_json::from_str(document)
        .ok()
        .and_then(policy::normalize)
        .ok_or_else(unavailable)?;
    if refresh_cache {
        publish(app, tenant, version, document).await;
    }
    Ok(Some((policy, version)))
}

async fn read(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(tenant): Path<String>,
) -> Result<(HeaderMap, Json<Value>), Error> {
    app.admin(&headers)?;
    let mut response = HeaderMap::new();
    let policy = if let Some((policy, revision)) = versioned(&app, &tenant, true).await? {
        response.insert(
            "etag",
            format!("\"{revision}\"")
                .parse()
                .map_err(|_| unavailable())?,
        );
        policy
    } else {
        json!({"tenant_id":tenant,"status":"not_synced"})
    };
    Ok((response, Json(policy)))
}

async fn write(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(tenant): Path<String>,
    body: Result<Json<Value>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let policy =
        policy::normalize(body.map_err(|_| Error::invalid())?.0).ok_or_else(Error::invalid)?;
    let invalid = |msg| Error::new(StatusCode::UNPROCESSABLE_ENTITY, "INVALID_REQUEST", msg);
    if policy["tenant_id"] != tenant {
        return Err(invalid("Tenant ID mismatch"));
    }
    if !policy::valid_routing(&app, &policy).await? {
        return Err(invalid("Invalid routing policy"));
    }
    let mut db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let tx = db.transaction().await.map_err(|_| unavailable())?;
    if let Some(raw) = headers.get("if-match") {
        let raw = raw.to_str().map_err(|_| Error::invalid())?;
        let expected = raw
            .trim_matches('"')
            .parse::<i64>()
            .map_err(|_| Error::invalid())?;
        if expected <= 0
            || format!("\"{expected}\"") != raw
            || headers.get_all("if-match").iter().count() != 1
        {
            return Err(Error::invalid());
        }
        if tx
            .query_opt(
                "SELECT 1 FROM tenant_policies WHERE tenant_id=$1 AND policy_version=$2 FOR UPDATE",
                &[&tenant, &expected],
            )
            .await
            .map_err(|_| unavailable())?
            .is_none()
        {
            return Err(Error::new(
                StatusCode::PRECONDITION_FAILED,
                "POLICY_REVISION_CONFLICT",
                "Policy revision changed",
            ));
        }
    }
    let row = tx
        .query_one(
            "INSERT INTO tenant_policies(tenant_id,policy_json) VALUES ($1,$2)
        ON CONFLICT (tenant_id) DO UPDATE SET policy_json=EXCLUDED.policy_json,updated_at=now()
        RETURNING policy_version,policy_json::text",
            &[&tenant, &policy],
        )
        .await
        .map_err(write_error)?;
    let version: i64 = row.try_get(0).map_err(|_| unavailable())?;
    let document: &str = row.try_get(1).map_err(|_| unavailable())?;
    audit_on(
        &tx,
        &headers,
        "tenant.policy_sync",
        Some(&tenant),
        json!({"enabled":policy["enabled"],"policy_version":version}),
    )
    .await
    .map_err(|_| unavailable())?;
    tx.commit().await.map_err(|_| unavailable())?;
    drop(db);
    publish(&app, &tenant, version, document).await;
    Ok(Json(policy))
}

async fn usage(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Result<Query<HashMap<String, String>>, QueryRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let query = query.map_err(|_| Error::invalid())?;
    let tenant = query
        .get("tenant_id")
        .filter(|id| !id.is_empty())
        .ok_or_else(Error::invalid)?;
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let row = db
        .query_one(
            "SELECT to_char(today,'YYYY-MM-DD'), COALESCE(request_count,0),
                COALESCE(gpu_seconds,0), COALESCE(cloud_tokens,0)
           FROM (SELECT current_date AS today) AS d
           LEFT JOIN usage_daily u ON u.tenant_id=$1 AND u.date=d.today",
            &[tenant],
        )
        .await
        .map_err(|_| unavailable())?;
    let date: &str = row.try_get(0).map_err(|_| unavailable())?;
    let requests: i32 = row.try_get(1).map_err(|_| unavailable())?;
    let seconds: f64 = row.try_get(2).map_err(|_| unavailable())?;
    let tokens: i64 = row.try_get(3).map_err(|_| unavailable())?;
    Ok(Json(json!({
        "tenant_id": tenant, "date":date, "request_count":requests,
        "gpu_seconds":seconds,"cloud_tokens":tokens,
    })))
}
