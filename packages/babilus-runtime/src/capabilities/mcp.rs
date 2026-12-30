//! A live decision for one application, one workspace and one MCP direction.
use super::{Error, Gateway, PACKS, Params, require_tenant_match, tenant};
use crate::{platform::audit_as, tenants};
use axum::{
    Json,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    response::IntoResponse,
};
use serde::Deserialize;
use serde_json::{Value, json};
use uuid::Uuid;

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum Direction {
    Incoming,
    Outgoing,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Request {
    tenant_id: String,
    access_id: String,
    direction: Direction,
}

pub(super) async fn authorize(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Params,
    body: Result<Json<Request>, JsonRejection>,
) -> Result<impl IntoResponse, Error> {
    let policy = tenant(&app, &headers, query).await?;
    let actor = tenants::access::id(&policy).ok_or_else(|| {
        Error::new(
            StatusCode::FORBIDDEN,
            "APPLICATION_KEY_REQUIRED",
            "Application key required",
        )
    })?;
    let owner = policy["tenant_id"].as_str().ok_or_else(Error::auth)?;
    let Json(request) = body.map_err(|_| Error::invalid())?;
    if request.tenant_id.is_empty() || Uuid::try_parse(&request.access_id).is_err() {
        return Err(Error::invalid());
    }
    let (direction, permission) = match request.direction {
        Direction::Incoming => ("incoming", "mcp.incoming"),
        Direction::Outgoing => ("outgoing", "mcp.outgoing"),
    };

    // The asserted IDs only narrow the identity established by authenticate_app.
    // Legacy feature flags can default to enabled. MCP always requires an explicit true.
    let decision = async {
        require_tenant_match(&policy, &request.tenant_id)?;
        if actor != request.access_id {
            return Err(Error::new(
                StatusCode::FORBIDDEN,
                "ACCESS_MISMATCH",
                "Application does not match the authenticated access",
            ));
        }
        if policy["features"][permission] != true {
            return Err(Error::new(
                StatusCode::FORBIDDEN,
                "FEATURE_DISABLED",
                "MCP direction not allowed",
            ));
        }
        app.stores.guard(&policy, None, &[permission]).await?;
        tenants::require_current(&app, &policy).await
    }
    .await;
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    audit_as(
        &db,
        &format!("application:{actor}"),
        "mcp.authorize",
        Some(owner),
        json!({"direction":direction,"code":decision.as_ref().err().map_or("ALLOWED", |e| e.code)}),
    )
    .await?;
    decision?;

    let mut packages = Vec::<Value>::new();
    if matches!(request.direction, Direction::Incoming) {
        for (key, pack) in &PACKS.0 {
            if PACKS.decide(&policy, key).allowed() {
                packages.push(json!({"permission":key,"sha256":pack.data["sha256"]}));
            }
        }
    }
    Ok((
        [("cache-control", "no-store")],
        Json(json!({
            "tenant_id":owner,"access_id":actor,"direction":direction,
            "allowed":true,"packages":packages
        })),
    ))
}
