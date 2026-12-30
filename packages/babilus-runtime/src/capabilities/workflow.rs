//! The Studio workflow and bounded review agent share a source-only handoff.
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

const AGENT: &str = "publishing.review";
const AGENT_VERSION: &str = "0.1.0";
const AGENT_GRANT: &str = "agent.publishing.review@0.1.0";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct AgentRequest {
    #[serde(default, deserialize_with = "supplied_tenant")]
    tenant_id: Option<String>,
    version: String,
    max_steps: u8,
    locale: String,
    sources: Vec<Source>,
}

/// Only these server-defined transitions are possible. A model can supply
/// evidence, never a grant, a next tool or a larger budget.
#[derive(Clone, Copy)]
enum Plan {
    Workflow,
    AgentDraft,
    AgentReview,
}

impl Plan {
    fn can_proofread(self) -> bool {
        !matches!(self, Self::AgentDraft)
    }

    fn authorize(self, policy: &Value) -> Result<(), Error> {
        if !matches!(self, Self::Workflow)
            && (policy["features"][AGENT_GRANT] != true
                || !babilus_core::granted(policy, &[AGENT_GRANT]))
        {
            return Err(Error::new(
                StatusCode::FORBIDDEN,
                "FEATURE_DISABLED",
                "Review agent not allowed",
            ));
        }
        // Check every reachable action before any inference.
        resolve(policy, BRIEF, DRAFT_VERSION)?;
        if self.can_proofread() {
            resolve(policy, PROOFREAD, CHECK_VERSION)?;
        }
        Ok(())
    }

    fn describe(self) -> Value {
        match self {
            Self::Workflow => json!({"workflow_id": NAME, "version": VERSION}),
            Self::AgentDraft | Self::AgentReview => json!({
                "agent_id": AGENT, "version": AGENT_VERSION,
                "max_steps": if self.can_proofread() { 2 } else { 1 }
            }),
        }
    }
}

async fn step(
    app: &Gateway,
    policy: &Value,
    plan: Plan,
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
    let mut details = plan.describe();
    let event = match plan {
        Plan::Workflow => {
            details["workflow_run_id"] = json!(workflow);
            "workflow.step"
        }
        Plan::AgentDraft | Plan::AgentReview => {
            details["agent_run_id"] = json!(workflow);
            details["step"] = json!(if id == BRIEF { 1 } else { 2 });
            "agent.step"
        }
    };
    details["run_id"] = json!(run_id);
    details["capability_id"] = json!(id);
    details["capability_version"] = json!(request.version);
    details["success"] = json!(result.is_ok());
    details["code"] = json!(code);
    audit_as(
        &db,
        &format!("application:{actor}"),
        event,
        Some(owner),
        details,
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
    application(&policy)?;
    let Json(input) = body.map_err(|_| Error::invalid())?;
    execute(&app, &headers, &policy, Plan::Workflow, input).await
}

pub(super) async fn run_agent(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Params,
    body: Result<Json<AgentRequest>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    let policy = tenant(&app, &headers, query).await?;
    application(&policy)?;
    let Json(input) = body.map_err(|_| Error::invalid())?;
    let plan = match input.max_steps {
        1 => Plan::AgentDraft,
        2 => Plan::AgentReview,
        _ => return Err(Error::invalid()),
    };
    execute(
        &app,
        &headers,
        &policy,
        plan,
        Request {
            tenant_id: input.tenant_id,
            version: input.version,
            locale: input.locale,
            sources: input.sources,
        },
    )
    .await
}

async fn execute(
    app: &Gateway,
    headers: &HeaderMap,
    policy: &Value,
    plan: Plan,
    input: Request,
) -> Result<Json<Value>, Error> {
    let actor = application(policy)?;
    let owner = policy["tenant_id"].as_str().ok_or_else(Error::auth)?;
    if let Some(id) = input.tenant_id {
        require_tenant_match(policy, &id)?;
    }
    let request = Run {
        tenant_id: None,
        version: DRAFT_VERSION.into(),
        locale: input.locale,
        sources: input.sources,
        input: Input::Empty {},
    };
    let version = match plan {
        Plan::Workflow => VERSION,
        _ => AGENT_VERSION,
    };
    if input.version != version || !request.valid() {
        return Err(Error::invalid());
    }
    plan.authorize(policy)?;
    let workflow = Uuid::new_v4().to_string();
    let brief = step(app, policy, plan, &workflow, BRIEF, &request).await?;
    let mut result = plan.describe();
    result["run_id"] = json!(workflow);
    result["review_status"] = json!("required");
    result["status"] = json!("stopped");
    result["proofread"] = Value::Null;
    let output = &brief["output"];
    if output["status"] != "draft" {
        result["stop_reason"] = brief["decision"]["code"].clone();
    } else if !plan.can_proofread() {
        result["stop_reason"] = json!("STEP_LIMIT");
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
            let current = app.stores.authenticate_app(headers).await?;
            require_tenant_match(&current, owner)?;
            if application(&current)? != actor
                || access::secret_id(&current) != access::secret_id(policy)
            {
                return Err(Error::auth());
            }
            plan.authorize(&current)?;
            let proofread = step(app, &current, plan, &workflow, PROOFREAD, &check).await?;
            result["status"] = proofread["output"]["status"].clone();
            result["proofread"] = proofread;
        }
    }
    if !matches!(plan, Plan::Workflow) {
        result["steps_used"] = json!(if result["proofread"].is_null() { 1 } else { 2 });
    }
    result["brief"] = brief;
    Ok(Json(result))
}
