//! Administrator runs of a pinned pack on one approved local model. They take the path of
//! the public route. Nothing is stored except the request count and a content-free audit record.
use super::{Decision, Error, Gateway, PACKS, Run, Scope, envelope, execute};
use crate::{
    playground::{Access, PLAYGROUND},
    text::{RunTrace, Thinking, ollama_model, refusal, thinking},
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
use tokio::time::{sleep, timeout};
use uuid::Uuid;

/// Every pinned pack runs as this task.
const TASK: &str = "text_generate";
/// SQL condition. Jobs that wait or run go before an evaluation.
pub(super) const JOBS: &str = "EXISTS(SELECT FROM jobs WHERE status='queued')
    OR EXISTS(SELECT FROM jobs WHERE status='processing')";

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
    /// The name an administrator chooses. Usually the registered model itself.
    pub model: String,
    default: bool,
    pub refusal: Option<&'static str>,
    /// Set for an approval that runs a registered model with thinking.
    pub thinking: Option<Thinking>,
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
        .map(|model| {
            let thinking = thinking(&devices, &registry, device, model).unwrap_or_default();
            let registered = thinking.as_ref().map_or(model, |t| &t.model);
            Candidate {
                model: model.to_owned(),
                default: model == default,
                refusal: refusal(&devices, &registry, device, model, TASK),
                engine_model: ollama_model(&registry["registry"], registered)
                    .unwrap_or(registered)
                    .to_owned(),
                thinking,
            }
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
                "reason":c.refusal.unwrap_or("ALLOWED"),"thinking":c.thinking})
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

fn busy() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "GPU_BUSY",
        "Normal work needs the device",
    )
}

/// An unreadable store counts as no job, because the call has its own checks of the store.
async fn jobs(app: &Gateway) -> bool {
    let Ok(db) = app.stores.pg.get().await else {
        return false;
    };
    db.query_one(&format!("SELECT {JOBS}"), &[])
        .await
        .is_ok_and(|row| row.get(0))
}

/// Returns as soon as a job or a local text request needs the device.
async fn normal_work(app: &Gateway) {
    let mut demand = app.gpu_shared.demand();
    let queue = async {
        while !jobs(app).await {
            sleep(Duration::from_secs(1)).await;
        }
    };
    tokio::select! {
        _ = queue => (),
        Ok(_) = demand.wait_for(|waiting| *waiting > 0) => (),
    }
}

/// One call of one local model. The caller has checked the input and the model.
/// The grant, the pin and the empty fallback exist for this call only.
pub(super) async fn run_pinned(
    app: &Gateway,
    mut policy: Value,
    id: &str,
    request: &Run,
    target: &Candidate,
    scope: Scope<'_>,
    trace: &mut RunTrace,
) -> Result<(Value, &'static str, Decision), Error> {
    let key = format!("capability.{id}@{}", request.version);
    policy["features"][&key] = json!(true);
    policy["models"] = json!({ &key: target.model });
    let model = target.thinking.as_ref().map_or(&target.model, |t| &t.model);
    policy["task_overrides"] =
        json!({TASK:{"primary":{"tier":"local","model":model},"fallback":null}});
    if let Some(settings) = &target.thinking {
        policy["task_overrides"][TASK]["max_ms"] = json!(settings.max_seconds * 1000);
    }
    let result = execute(app, &policy, id, request, scope, trace).await;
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
    let target = candidates(&app)
        .await?
        .into_iter()
        .find(|c| c.model == model && c.refusal.is_none())
        .ok_or_else(not_allowed)?;
    // Such a call can take minutes, so it gives way like a stored comparison.
    let yields = target.thinking.is_some();
    if yields && jobs(&app).await {
        return Err(busy());
    }
    // Recorded first, because a failed run has also sent the text to the model.
    crate::platform::audit(
        &app,
        &headers,
        "playground.invoke",
        Some(PLAYGROUND),
        json!({"endpoint":"capabilities/run","capability":key,"model":model,"thinking":yields}),
    )
    .await?;

    let started = Instant::now();
    let mut trace = RunTrace::default();
    let call = run_pinned(
        &app,
        policy,
        &id,
        &request,
        &target,
        Scope::Live,
        &mut trace,
    );
    let result = if yields {
        tokio::select! {
            result = crate::gpu::background(call) => result,
            _ = normal_work(&app) => Err(busy()),
        }
    } else {
        call.await
    };
    let (output, code, decision) = result.map_err(|error| {
        // Without a duration the engine was never asked, so another holder has the device.
        let waited = trace
            .attempts
            .last()
            .is_some_and(|a| a["status"] == "failed" && a["latency_ms"].is_null());
        if yields && waited && error.code == "INFERENCE_FAILED" {
            busy()
        } else {
            error
        }
    })?;
    let elapsed = started.elapsed().as_millis() as u64;
    app.stores.record_usage(PLAYGROUND, 0).await?;
    let run_id = Uuid::new_v4().to_string();
    Ok(Json(json!({
        "model":model, "duration_ms":elapsed,
        "result":envelope(&run_id, &id, &request, output, code, &decision),
    })))
}
