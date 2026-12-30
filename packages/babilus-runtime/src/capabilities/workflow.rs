//! The fixed Studio handoff for application callers. Only the cited claims cross steps.
use super::{
    Document, Error, Gateway, Input, Params, Run, Source, require_tenant_match, resolve, run_live,
    tenant,
};
use crate::{platform::audit_as, tenants::access};
use axum::{
    Json,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
};
use serde::{Deserialize, Deserializer};
use serde_json::{Value, json};
use uuid::Uuid;

const NAME: &str = "publishing.brief_proofread";
const VERSION: &str = "1.0.0";
const BRIEF: &str = "publishing.brief";
const DRAFT_VERSION: &str = "0.1.0";
const PROOFREAD: &str = "publishing.proofread";
const CHECK_VERSION: &str = "0.2.0";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Request {
    #[serde(default, deserialize_with = "supplied_tenant")]
    tenant_id: Option<String>,
    version: String,
    locale: String,
    sources: Vec<Source>,
}

// An omitted tenant is inferred. An explicit null is not an identity.
fn supplied_tenant<'de, D: Deserializer<'de>>(d: D) -> Result<Option<String>, D::Error> {
    String::deserialize(d).map(Some)
}

fn application(policy: &Value) -> Result<&str, Error> {
    access::id(policy).ok_or_else(|| {
        Error::new(
            StatusCode::FORBIDDEN,
            "APPLICATION_KEY_REQUIRED",
            "Application key required",
        )
    })
}

// Require both grants up front, even when the brief would stop before the handoff.
fn authorize(policy: &Value) -> Result<(), Error> {
    resolve(policy, BRIEF, DRAFT_VERSION)?;
    resolve(policy, PROOFREAD, CHECK_VERSION)?;
    Ok(())
}

async fn step(
    app: &Gateway,
    policy: &Value,
    workflow: &str,
    id: &str,
    request: &Run,
) -> Result<Value, Error> {
    let owner = policy["tenant_id"].as_str().ok_or_else(Error::auth)?;
    let actor = application(policy)?;
    let run_id = Uuid::new_v4().to_string();
    let result = run_live(app, policy, id, request, &run_id).await;
    // Only server-controlled identifiers and codes. Never log sources, references or model output.
    let code = match &result {
        Ok(answer) => answer["decision"]["code"]
            .as_str()
            .ok_or_else(Error::backend)?,
        Err(error) => error.code,
    };
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    audit_as(
        &db,
        &format!("application:{actor}"),
        "workflow.step",
        Some(owner),
        json!({"workflow_id":NAME, "version":VERSION, "workflow_run_id":workflow,
            "run_id":run_id, "capability_id":id, "capability_version":request.version,
            "success":result.is_ok(), "code":code}),
    )
    .await?;
    result
}

pub(super) async fn run(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Params,
    body: Result<Json<Request>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    let policy = tenant(&app, &headers, query).await?;
    let actor = application(&policy)?;
    let owner = policy["tenant_id"].as_str().ok_or_else(Error::auth)?;
    let Json(input) = body.map_err(|_| Error::invalid())?;
    if let Some(id) = input.tenant_id {
        require_tenant_match(&policy, &id)?;
    }
    let request = Run {
        tenant_id: None,
        version: DRAFT_VERSION.into(),
        locale: input.locale,
        sources: input.sources,
        input: Input::Empty {},
    };
    if input.version != VERSION || !request.valid() {
        return Err(Error::invalid());
    }
    authorize(&policy)?;
    let workflow = Uuid::new_v4().to_string();
    let brief = step(&app, &policy, &workflow, BRIEF, &request).await?;
    let mut result = json!({"workflow_id":NAME, "version":VERSION, "run_id":workflow,
        "review_status":"required", "status":"stopped", "proofread":null});
    let output = &brief["output"];
    if output["status"] != "draft" {
        result["stop_reason"] = brief["decision"]["code"].clone();
    } else {
        let claims = output["items"]
            .as_array()
            .ok_or_else(Error::backend)?
            .iter()
            .map(|item| item["claim"].as_str().ok_or_else(Error::backend))
            .collect::<Result<Vec<_>, _>>()?
            .join("\n");
        let revision = brief["run_id"].as_str().ok_or_else(Error::backend)?;
        let check = Run {
            tenant_id: None,
            version: CHECK_VERSION.into(),
            sources: vec![],
            input: Input::Document(Document::draft(
                revision.into(),
                request.locale.clone(),
                claims,
            )),
            locale: request.locale,
        };
        if !check.valid() {
            result["stop_reason"] = json!("DRAFT_TOO_LONG");
        } else {
            // Re-read the original secret, including expiry, instead of trusting the first step.
            let current = app.stores.authenticate_app(&headers).await?;
            require_tenant_match(&current, owner)?;
            if application(&current)? != actor
                || access::secret_id(&current) != access::secret_id(&policy)
            {
                return Err(Error::auth());
            }
            authorize(&current)?;
            let proofread = step(&app, &current, &workflow, PROOFREAD, &check).await?;
            result["status"] = proofread["output"]["status"].clone();
            result["proofread"] = proofread;
        }
    }
    result["brief"] = brief;
    Ok(Json(result))
}
