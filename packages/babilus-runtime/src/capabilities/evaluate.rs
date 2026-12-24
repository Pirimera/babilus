//! Administrator runs of a pinned pack on one approved local model. They take the path of
//! the public route. Nothing is stored except the request count and a content-free audit record.
use super::{Decision, Error, Gateway, PACKS, Run, envelope, execute};
use crate::{
    playground::{Access, PLAYGROUND},
    text::{RunTrace, ollama_model, refusal},
};
use axum::{
    Json, Router,
    extract::{Path, State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    routing::{get, post},
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::time::{Duration, Instant};
use tokio::time::timeout;
use uuid::Uuid;

/// Every pinned pack runs as this task.
const TASK: &str = "text_generate";

pub(super) fn routes() -> Router<Gateway> {
    Router::new()
        .route(
            "/v1/admin/playground/capabilities/{capability_id}/versions/{version}",
            get(preview),
        )
        .route(
            "/v1/admin/playground/capabilities/{capability_id}/run",
            post(run),
        )
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Pinned {
    model: String,
    run: Run,
}

pub(super) struct Candidate {
    pub model: String,
    default: bool,
    pub refusal: Option<&'static str>,
    /// The name of this model in the engine, from the registry.
    pub engine_model: String,
}

/// The device default and every model the operator listed for capabilities.
pub(super) async fn candidates(app: &Gateway) -> Result<Vec<Candidate>, Error> {
    if app.config.require_local_engine().is_err() {
        return Ok(Vec::new());
    }
    let (devices, registry) = tokio::try_join!(
        app.config.shared_yaml("device-profiles.yaml"),
        app.config.shared_yaml("models/registry.yaml")
    )?;
    let device = &app.config.device_profile;
    let profile = &devices["profiles"][device];
    let Some(default) = profile["models"]["llm"].as_str().filter(|m| !m.is_empty()) else {
        return Ok(Vec::new());
    };
    let listed = profile["capability_models"].as_object();
    let others = listed
        .into_iter()
        .flat_map(|models| models.keys().map(String::as_str))
        .filter(|model| *model != default);
    Ok(std::iter::once(default)
        .chain(others)
        .map(|model| Candidate {
            model: model.to_owned(),
            default: model == default,
            refusal: refusal(&devices, &registry, device, model, TASK),
            engine_model: ollama_model(&registry["registry"], model)
                .unwrap_or(model)
                .to_owned(),
        })
        .collect())
}

pub(super) fn missing() -> Error {
    Error::new(
        StatusCode::NOT_FOUND,
        "CAPABILITY_NOT_FOUND",
        "Capability not found",
    )
}

/// Reads configuration only. It reaches no engine and counts as no request.
async fn preview(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path((id, version)): Path<(String, String)>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let pack = PACKS
        .0
        .get(&format!("capability.{id}@{version}"))
        .ok_or_else(missing)?;
    let targets: Vec<_> = candidates(&app)
        .await?
        .into_iter()
        .map(|c| {
            json!({"model":c.model,"default":c.default,"allowed":c.refusal.is_none(),
                "reason":c.refusal.unwrap_or("ALLOWED")})
        })
        .collect();
    Ok(Json(json!({
        "capability_id":id, "version":version, "execution":"local", "external_allowed":false,
        "limitations":pack.detail()["limitations"], "targets":targets,
    })))
}

pub(super) fn not_allowed() -> Error {
    Error::new(
        StatusCode::FORBIDDEN,
        "TARGET_NOT_ALLOWED",
        "This model is not approved for the capability",
    )
}

/// One call of one local model. The caller has checked the input and the model.
/// The grant, the pin and the empty fallback exist for this call only.
pub(super) async fn run_pinned(
    app: &Gateway,
    mut policy: Value,
    id: &str,
    request: &Run,
    model: &str,
    trace: &mut RunTrace,
) -> Result<(Value, &'static str, Decision), Error> {
    let key = format!("capability.{id}@{}", request.version);
    policy["features"][&key] = json!(true);
    policy["models"] = json!({ &key: model });
    policy["task_overrides"] =
        json!({TASK:{"primary":{"tier":"local","model":model},"fallback":null}});
    let result = execute(app, &policy, id, request, trace).await;
    let paused = trace
        .attempts
        .last()
        .is_some_and(|attempt| attempt["reason"] == "circuit_open");
    let (output, code, _, decision) = result.map_err(|error| {
        // A late answer that was refused keeps its own reason.
        if trace.timeout && error.code == "INFERENCE_FAILED" {
            Error::new(
                StatusCode::GATEWAY_TIMEOUT,
                "TIMEOUT",
                "The model did not answer in time",
            )
        } else if paused {
            Error::new(
                StatusCode::SERVICE_UNAVAILABLE,
                "MODEL_UNAVAILABLE",
                "The model is paused after repeated failures",
            )
        } else {
            error
        }
    })?;
    Ok((output, code, decision))
}

async fn run(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(id): Path<String>,
    body: Result<Json<Pinned>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    let policy = timeout(
        Duration::from_secs(3),
        Access::Playground.policy(&app, &headers),
    )
    .await
    .map_err(|_| Error::auth())??;
    let Json(Pinned {
        model,
        run: request,
    }) = body.map_err(|_| Error::invalid())?;
    if !request.valid() || request.tenant_id.is_some() {
        return Err(Error::invalid());
    }
    let key = format!("capability.{id}@{}", request.version);
    if !PACKS
        .0
        .get(&key)
        .ok_or_else(missing)?
        .accepts(&request.input)
    {
        return Err(Error::invalid());
    }
    if !candidates(&app)
        .await?
        .iter()
        .any(|c| c.model == model && c.refusal.is_none())
    {
        return Err(not_allowed());
    }
    // Recorded first, because a failed run has also sent the text to the model.
    crate::platform::audit(
        &app,
        &headers,
        "playground.invoke",
        Some(PLAYGROUND),
        json!({"endpoint":"capabilities/run","capability":key,"model":model}),
    )
    .await?;

    let started = Instant::now();
    let mut trace = RunTrace::default();
    let (output, code, decision) =
        run_pinned(&app, policy, &id, &request, &model, &mut trace).await?;
    let elapsed = started.elapsed().as_millis() as u64;
    app.stores.record_usage(PLAYGROUND, 0).await?;
    let run_id = Uuid::new_v4().to_string();
    Ok(Json(json!({
        "model":model, "duration_ms":elapsed,
        "result":envelope(&run_id, &id, &request, output, code, &decision),
    })))
}
