//! Application records of one tenant. A record keeps its identity and its jobs while its
//! secrets change. It can only narrow the tenant policy.
use super::unavailable;
use crate::{Error, Gateway, platform::audit_on};
use axum::{
    Json, Router,
    extract::{Path, State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    routing::{delete, get, post},
};
use babilus_core::identity::{Token, token_digest};
use babilus_jobs::store::Claim;
use deadpool_postgres::{GenericClient, Transaction};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::HashSet;
use tokio_postgres::Row;
use uuid::Uuid;

/// Marks application secrets for secret scanners and for the lookup.
pub(crate) const PREFIX: &str = "babilus_app_";
const MAX_OVERLAP: i32 = 7 * 24 * 3600;
const DEFAULT_OVERLAP: i32 = 24 * 3600;

pub(super) fn routes() -> Router<Gateway> {
    Router::new()
        .route(
            "/v1/admin/tenants/{tenant_id}/access",
            get(list).post(create),
        )
        .route(
            "/v1/admin/tenants/{tenant_id}/access/{access_id}",
            delete(revoke).patch(update),
        )
        .route(
            "/v1/admin/tenants/{tenant_id}/access/{access_id}/rotate",
            post(rotate),
        )
        .route(
            "/v1/admin/tenants/{tenant_id}/access/{access_id}/secrets/{secret_id}",
            delete(revoke_secret),
        )
}

/// The owning record of an authenticated request or a claimed job.
pub(crate) fn id(policy: &Value) -> Option<&str> {
    policy["_access"]["id"].as_str()
}

pub(crate) fn secret_id(policy: &Value) -> Option<&str> {
    policy["_access"]["secret_id"].as_str()
}

fn record(id: &str, secret: Option<&str>, permissions: Vec<String>) -> Value {
    json!({"id":id,"secret_id":secret,"permissions":permissions})
}

/// Look up a live secret. The first two columns match the tenant key lookup.
pub(crate) async fn find(
    db: &deadpool_postgres::Client,
    credential: &str,
) -> Result<Option<(Row, Value)>, Error> {
    let lookup = db
        .prepare_cached(
            "SELECT p.policy_json,p.policy_version,a.id::text,s.id::text,a.permissions,
                    a.disabled_at IS NOT NULL,
                    s.last_used_at IS NULL OR s.last_used_at<now()-interval '1 minute'
             FROM app_access_secrets s JOIN app_access a ON a.id=s.access_id
             JOIN tenant_policies p ON p.tenant_id=a.tenant_id
             WHERE s.digest=$1 AND s.revoked_at IS NULL AND a.revoked_at IS NULL
               AND (s.expires_at IS NULL OR s.expires_at>now())",
        )
        .await
        .map_err(|_| Error::auth())?;
    let digest = token_digest(credential);
    let Some(row) = db
        .query_opt(&lookup, &[&digest.as_slice()])
        .await
        .map_err(|_| Error::auth())?
    else {
        return Ok(None);
    };
    if row.get(5) {
        return Err(Error::new(
            StatusCode::FORBIDDEN,
            "ACCESS_DISABLED",
            "Application access is disabled",
        ));
    }
    if row.get(6) {
        // Shows which secret still has traffic during a rotation. Losing it is harmless.
        let _ = db
            .execute(
                "UPDATE app_access_secrets SET last_used_at=now() WHERE digest=$1",
                &[&digest.as_slice()],
            )
            .await;
    }
    let found = record(row.get(2), Some(row.get(3)), row.get(4));
    Ok(Some((row, found)))
}

/// Read the current permissions for a claimed job. `None` stops the job.
pub(crate) async fn for_job(app: &Gateway, job: &Claim) -> Result<Option<Value>, ()> {
    let db = app.stores.pg.get().await.map_err(|_| ())?;
    let row = db
        .query_opt(
            "SELECT id::text,permissions FROM app_access WHERE id=$2::text::uuid
             AND app_access_allows($1,id,$3::text::uuid,NULL)",
            &[&job.tenant_id, &job.access_id, &job.access_secret_id],
        )
        .await
        .map_err(|_| ())?;
    Ok(row.map(|row| record(row.get(0), job.access_secret_id.as_deref(), row.get(1))))
}

/// True while the record is active with the permissions this request started with.
pub(super) async fn unchanged(db: &impl GenericClient, policy: &Value) -> Result<bool, Error> {
    let Some(access) = id(policy) else {
        return Ok(policy.get("_access").is_none());
    };
    db.query_one(
        "SELECT EXISTS(SELECT FROM app_access WHERE id=$2::text::uuid
            AND to_jsonb(permissions)=$4 AND app_access_allows($1,id,$3::text::uuid,NULL))",
        &[
            &policy["tenant_id"].as_str(),
            &access,
            &secret_id(policy),
            &policy["_access"]["permissions"],
        ],
    )
    .await
    .and_then(|row| row.try_get(0))
    .map_err(|_| unavailable())
}

/// One record as JSON. The alias `a` must name the record. Digests never leave the database.
const RECORD: &str = r#"jsonb_build_object('access_id',a.id,'tenant_id',a.tenant_id,'name',a.name,
    'permissions',to_jsonb(a.permissions),
    'status',CASE WHEN a.revoked_at IS NOT NULL THEN 'revoked'
                  WHEN a.disabled_at IS NOT NULL THEN 'disabled' ELSE 'active' END,
    'created_at',to_char(a.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),
    'updated_at',to_char(a.updated_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),
    'secrets',(SELECT coalesce(jsonb_agg(jsonb_build_object('secret_id',s.id,
        'status',CASE WHEN s.revoked_at IS NOT NULL OR a.revoked_at IS NOT NULL THEN 'revoked'
                      WHEN s.expires_at<=now() THEN 'expired' ELSE 'active' END,
        'created_at',to_char(s.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),
        'expires_at',to_char(s.expires_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),
        'last_used_at',to_char(s.last_used_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'))
        ORDER BY s.created_at DESC,s.id),'[]') FROM app_access_secrets s WHERE s.access_id=a.id))"#;

async fn document(db: &impl GenericClient, access: Uuid) -> Result<Value, Error> {
    db.query_one(
        &format!("SELECT {RECORD} FROM app_access a WHERE a.id=$1"),
        &[&access],
    )
    .await
    .map(|row| row.get(0))
    .map_err(|_| unavailable())
}

fn not_synced() -> Error {
    Error::new(
        StatusCode::NOT_FOUND,
        "TENANT_NOT_SYNCED",
        "Tenant policy not found",
    )
}

fn missing() -> Error {
    Error::new(
        StatusCode::NOT_FOUND,
        "ACCESS_NOT_FOUND",
        "Application access not found",
    )
}

/// Every change locks the record first, so two administrators cannot interleave a rotation.
async fn lock(tx: &Transaction<'_>, tenant: &str, raw: &str) -> Result<(Uuid, bool), Error> {
    let access = Uuid::parse_str(raw).map_err(|_| missing())?;
    let row = tx
        .query_opt(
            "SELECT revoked_at IS NOT NULL FROM app_access
             WHERE id=$1 AND tenant_id=$2 FOR NO KEY UPDATE",
            &[&access, &tenant],
        )
        .await
        .map_err(|_| unavailable())?
        .ok_or_else(missing)?;
    Ok((access, row.get(0)))
}

/// Revocation is final. A new application needs a new record.
async fn lock_live(tx: &Transaction<'_>, tenant: &str, raw: &str) -> Result<Uuid, Error> {
    match lock(tx, tenant, raw).await? {
        (access, false) => Ok(access),
        _ => Err(Error::new(
            StatusCode::CONFLICT,
            "ACCESS_REVOKED",
            "Application access is permanently revoked",
        )),
    }
}

async fn audit(
    tx: &Transaction<'_>,
    headers: &HeaderMap,
    action: &str,
    tenant: &str,
    details: Value,
) -> Result<(), Error> {
    audit_on(tx, headers, action, Some(tenant), details)
        .await
        .map_err(|_| unavailable())
}

/// Store the digest and return the only copy of the value.
async fn issue(tx: &Transaction<'_>, access: Uuid) -> Result<(Uuid, String), Error> {
    let token = Token::generate().map_err(|_| unavailable())?;
    let value = format!("{PREFIX}{}", token.expose());
    let id = Uuid::new_v4();
    tx.execute(
        "INSERT INTO app_access_secrets(id,access_id,digest,created_at)
         VALUES ($1,$2,$3,clock_timestamp())",
        &[&id, &access, &token_digest(&value).as_slice()],
    )
    .await
    .map_err(|_| unavailable())?;
    Ok((id, value))
}

type Issued = (StatusCode, [(&'static str, &'static str); 1], Json<Value>);

fn issued(access: Value, secret: Uuid, value: &str) -> Issued {
    (
        StatusCode::CREATED,
        [("cache-control", "no-store")],
        Json(json!({"access":access,"secret_id":secret.to_string(),"secret":value})),
    )
}

fn valid_name(name: &str) -> bool {
    !name.trim().is_empty() && name.chars().count() <= 80 && !name.chars().any(char::is_control)
}

/// Unknown names grant nothing. A parent such as `text` would read as a wide grant, so refuse it.
fn valid_permissions(names: &[String]) -> bool {
    let mut seen = HashSet::new();
    (1..=64).contains(&names.len())
        && names.iter().all(|name| {
            (1..=128).contains(&name.len())
                && name.bytes().all(|b| {
                    b.is_ascii_lowercase()
                        || b.is_ascii_digit()
                        || matches!(b, b'_' | b'.' | b'-' | b'@')
                })
                && !babilus_core::GROUPS.contains(&name.as_str())
                && seen.insert(name)
        })
}

async fn list(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(tenant): Path<String>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let row = db
        .query_opt(
            &format!(
                "SELECT (SELECT coalesce(jsonb_agg({RECORD} ORDER BY a.created_at,a.id),'[]')
                         FROM app_access a WHERE a.tenant_id=p.tenant_id)
                 FROM tenant_policies p WHERE p.tenant_id=$1"
            ),
            &[&tenant],
        )
        .await
        .map_err(|_| unavailable())?
        .ok_or_else(not_synced)?;
    Ok(Json(json!({"access":row.get::<_, Value>(0)})))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Create {
    name: String,
    permissions: Vec<String>,
}

async fn create(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(tenant): Path<String>,
    body: Result<Json<Create>, JsonRejection>,
) -> Result<Issued, Error> {
    app.admin(&headers)?;
    let Json(body) = body.map_err(|_| Error::invalid())?;
    if !valid_name(&body.name) || !valid_permissions(&body.permissions) {
        return Err(Error::invalid());
    }
    let mut db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let tx = db.transaction().await.map_err(|_| unavailable())?;
    let access = Uuid::new_v4();
    let name = body.name.trim();
    let inserted = tx
        .execute(
            "INSERT INTO app_access(id,tenant_id,name,permissions)
             SELECT $1,tenant_id,$3,$4 FROM tenant_policies WHERE tenant_id=$2",
            &[&access, &tenant, &name, &body.permissions],
        )
        .await
        .map_err(|_| unavailable())?;
    if inserted == 0 {
        return Err(not_synced());
    }
    let (secret, value) = issue(&tx, access).await?;
    audit(
        &tx,
        &headers,
        "access.create",
        &tenant,
        json!({"access_id":access.to_string(),"secret_id":secret.to_string(),
               "name":name,"permissions":body.permissions}),
    )
    .await?;
    let view = document(&tx, access).await?;
    tx.commit().await.map_err(|_| unavailable())?;
    Ok(issued(view, secret, &value))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Update {
    name: Option<String>,
    permissions: Option<Vec<String>>,
    disabled: Option<bool>,
}

async fn update(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path((tenant, access)): Path<(String, String)>,
    body: Result<Json<Update>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let Json(body) = body.map_err(|_| Error::invalid())?;
    if body.name.is_none() && body.permissions.is_none() && body.disabled.is_none()
        || body.name.as_deref().is_some_and(|name| !valid_name(name))
        || body
            .permissions
            .as_deref()
            .is_some_and(|names| !valid_permissions(names))
    {
        return Err(Error::invalid());
    }
    let mut db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let tx = db.transaction().await.map_err(|_| unavailable())?;
    let access = lock_live(&tx, &tenant, &access).await?;
    let before = document(&tx, access).await?;
    tx.execute(
        "UPDATE app_access SET name=COALESCE($2,name),permissions=COALESCE($3,permissions),
            disabled_at=CASE $4::boolean WHEN true THEN COALESCE(disabled_at,now())
                                         WHEN false THEN NULL ELSE disabled_at END,
            updated_at=now() WHERE id=$1",
        &[
            &access,
            &body.name.as_deref().map(str::trim),
            &body.permissions,
            &body.disabled,
        ],
    )
    .await
    .map_err(|_| unavailable())?;
    let after = document(&tx, access).await?;
    let state = |doc: &Value| json!({"name":doc["name"],"status":doc["status"],"permissions":doc["permissions"]});
    audit(
        &tx,
        &headers,
        "access.update",
        &tenant,
        json!({"access_id":access.to_string(),"before":state(&before),"after":state(&after)}),
    )
    .await?;
    tx.commit().await.map_err(|_| unavailable())?;
    Ok(Json(after))
}

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct Rotate {
    overlap_seconds: Option<i32>,
}

async fn rotate(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path((tenant, access)): Path<(String, String)>,
    body: Result<Option<Json<Rotate>>, JsonRejection>,
) -> Result<Issued, Error> {
    app.admin(&headers)?;
    let overlap = body
        .map_err(|_| Error::invalid())?
        .map(|Json(body)| body)
        .unwrap_or_default()
        .overlap_seconds
        .unwrap_or(DEFAULT_OVERLAP);
    if !(0..=MAX_OVERLAP).contains(&overlap) {
        return Err(Error::invalid());
    }
    let mut db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let tx = db.transaction().await.map_err(|_| unavailable())?;
    let access = lock_live(&tx, &tenant, &access).await?;
    // The clock is read after the lock, so waiting never extends an old secret.
    let retiring = tx
        .execute(
            "UPDATE app_access_secrets
             SET expires_at=LEAST(expires_at,clock_timestamp()+make_interval(secs=>$2::int))
             WHERE access_id=$1 AND revoked_at IS NULL
               AND (expires_at IS NULL OR expires_at>clock_timestamp())",
            &[&access, &overlap],
        )
        .await
        .map_err(|_| unavailable())?;
    if retiring > 1 {
        return Err(Error::new(
            StatusCode::CONFLICT,
            "ROTATION_IN_PROGRESS",
            "Two secrets are already valid. Revoke one or wait for the overlap to end",
        ));
    }
    let (secret, value) = issue(&tx, access).await?;
    tx.execute(
        "UPDATE app_access SET updated_at=now() WHERE id=$1",
        &[&access],
    )
    .await
    .map_err(|_| unavailable())?;
    audit(
        &tx,
        &headers,
        "access.rotate",
        &tenant,
        json!({"access_id":access.to_string(),"secret_id":secret.to_string(),
               "overlap_seconds":overlap}),
    )
    .await?;
    let view = document(&tx, access).await?;
    tx.commit().await.map_err(|_| unavailable())?;
    Ok(issued(view, secret, &value))
}

async fn revoke_secret(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path((tenant, access, secret)): Path<(String, String, String)>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let secret = Uuid::parse_str(&secret).map_err(|_| missing())?;
    let mut db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let tx = db.transaction().await.map_err(|_| unavailable())?;
    let (access, _) = lock(&tx, &tenant, &access).await?;
    let revoked: bool = tx
        .query_opt(
            "SELECT revoked_at IS NOT NULL FROM app_access_secrets WHERE id=$1 AND access_id=$2",
            &[&secret, &access],
        )
        .await
        .map_err(|_| unavailable())?
        .ok_or_else(missing)?
        .get(0);
    if !revoked {
        tx.execute(
            "UPDATE app_access_secrets SET revoked_at=now() WHERE id=$1",
            &[&secret],
        )
        .await
        .map_err(|_| unavailable())?;
        audit(
            &tx,
            &headers,
            "access.secret_revoke",
            &tenant,
            json!({"access_id":access.to_string(),"secret_id":secret.to_string()}),
        )
        .await?;
    }
    let view = document(&tx, access).await?;
    tx.commit().await.map_err(|_| unavailable())?;
    Ok(Json(view))
}

async fn revoke(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path((tenant, access)): Path<(String, String)>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let mut db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let tx = db.transaction().await.map_err(|_| unavailable())?;
    let (access, revoked) = lock(&tx, &tenant, &access).await?;
    if !revoked {
        tx.execute(
            "UPDATE app_access SET revoked_at=now(),updated_at=now() WHERE id=$1",
            &[&access],
        )
        .await
        .map_err(|_| unavailable())?;
        audit(
            &tx,
            &headers,
            "access.revoke",
            &tenant,
            json!({"access_id":access.to_string()}),
        )
        .await?;
    }
    let view = document(&tx, access).await?;
    tx.commit().await.map_err(|_| unavailable())?;
    Ok(Json(view))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn permissions_name_tasks_and_never_a_whole_area() {
        let check = |names: &[&str]| {
            valid_permissions(&names.iter().map(|n| (*n).to_owned()).collect::<Vec<_>>())
        };
        assert!(check(&["capability.publishing.proofread@0.1.0"]));
        assert!(check(&["text_summarize", "content_enrich"]));
        for bad in [
            &[][..],
            &["text"],
            &["vision"],
            &["capability.run"],
            &["*"],
            &[""],
            &["Text_Summarize"],
            &["text_summarize", "text_summarize"],
        ] {
            assert!(!check(bad), "{bad:?}");
        }
    }

    #[test]
    fn names_are_short_and_printable() {
        assert!(valid_name("Haber CMS"));
        for bad in ["", "  ", "a\nb", &"x".repeat(81)] {
            assert!(!valid_name(bad));
        }
    }
}
