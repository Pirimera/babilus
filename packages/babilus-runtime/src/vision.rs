//! Share one verified image across local vision workers and permitted cloud fallbacks.
//! All branches share a deadline. A slow branch never cancels completed siblings.
pub(crate) mod media;
mod schema;

use crate::{
    Error, Gateway,
    playground::{Access, default_locale, supplied_tenant},
    text,
    worker::Failure,
};
use axum::{
    Json, Router,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    routing::post,
};
use futures_util::future::join_all;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::time::Duration;
use tokio::time::{Instant, timeout, timeout_at};

const TASK: &str = "vision_analyze";

#[derive(Clone, Copy, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
enum Task {
    Labels,
    Moderation,
    Text,
    Faces,
}

impl Task {
    fn key(self) -> &'static str {
        match self {
            Self::Labels => "labels",
            Self::Moderation => "moderation",
            Self::Text => "text",
            Self::Faces => "faces",
        }
    }
    fn service(self) -> &'static str {
        match self {
            Self::Labels | Self::Moderation => "vlm-service",
            Self::Text => "ocr-service",
            Self::Faces => "face-service",
        }
    }
    fn multimodal(self) -> bool {
        matches!(self, Self::Labels | Self::Moderation)
    }
    fn supported(self, providers: &Value, mocked: bool) -> bool {
        let Some(provider) = crate::routing_catalog::local_provider(providers, self.key()) else {
            return false;
        };
        !(mocked && provider == "local_vlm")
            && providers[provider]["worker_service"] == self.service()
    }
}

#[derive(Deserialize)]
struct Request {
    #[serde(default, deserialize_with = "supplied_tenant")]
    tenant_id: Option<String>,
    image_url: String,
    tasks: Vec<Task>,
    #[serde(default = "default_locale")]
    locale: String,
}

impl Request {
    fn features(&self) -> Result<Vec<&'static str>, Error> {
        if !(1..=4).contains(&self.tasks.len()) {
            return Err(Error::invalid());
        }
        let mut names = vec!["vision", TASK, "vision.analyze"];
        for task in &self.tasks {
            let name = if *task == Task::Text {
                "ocr"
            } else {
                task.key()
            };
            if names.contains(&name) {
                return Err(Error::invalid());
            }
            names.push(name);
        }
        Ok(names)
    }
}

type Outcome = Result<Value, Failure>;

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/vision/analyze", endpoint(Access::Tenant))
        .route(
            "/v1/admin/playground/vision/analyze",
            endpoint(Access::Playground),
        )
}

fn endpoint(access: Access) -> axum::routing::MethodRouter<Gateway> {
    post(
        move |State(app): State<Gateway>,
              headers: HeaderMap,
              payload: Result<Json<Request>, JsonRejection>| async move {
            let (request, tenant, policy) = timeout(Duration::from_secs(3), async {
                let policy = access.policy(&app, &headers).await?;
                let Json(request) = payload.map_err(|_| Error::invalid())?;
                let id = access.requested_tenant(request.tenant_id.as_deref())?;
                let features = request.features()?;
                let tenant = app.stores.guard(&policy, Some(id), &features).await?;
                app.config.require_local_engine()?;
                Ok::<_, Error>((request, tenant, policy))
            })
            .await
            .map_err(|_| Error::auth())??;
            let url = source(&app, &request.image_url).await?;
            let response = analyze(&app, url, &request, &tenant, &policy).await?;
            if response["status"] != "failed" {
                // Match the reference vision API. Each partial or successful request
                // has one usage event, independent of its number of subtasks.
                app.stores.record_usage(&tenant, 0).await?;
            }
            // The admin endpoint audits 200 responses including all-failed vision reports.
            access.audit(&app, &headers, "vision/analyze").await?;
            Ok::<_, Error>(Json(response))
        },
    )
}

#[derive(Serialize)]
struct Payload<'a> {
    task: Task,
    tenant_id: &'a str,
    image_base64: &'a str,
    locale: &'a str,
    model: &'a str,
    #[serde(skip_serializing_if = "Option::is_none")]
    ollama_model: Option<&'a str>,
    #[serde(skip_serializing_if = "Option::is_none")]
    instruction: Option<&'a str>,
}

pub(crate) async fn source(app: &Gateway, value: &str) -> Result<reqwest::Url, Error> {
    media::validate(app, value)
        .await
        .map_err(|msg| Error::new(StatusCode::BAD_REQUEST, "INVALID_URL", msg))
}

async fn infer(app: &Gateway, payload: Payload<'_>) -> Outcome {
    let _span = crate::operations::provider_span();
    let bytes = crate::worker::infer(
        app,
        payload.task.service(),
        &payload,
        Duration::from_secs(30),
    )
    .await?;
    let task = payload.task;
    tokio::task::spawn_blocking(move || schema::validate(task, &bytes))
        .await
        .map_err(|_| Failure::Unavailable)?
}

// Vision overrides inherit only the platform vision slot. An explicit null
// disables fallback. Device text settings never grant access to image bytes.
pub(crate) fn fallback<'a>(
    route: &'a Value,
    policy: &'a Value,
    providers: &Value,
) -> Option<&'a Value> {
    let access = &policy["cloud_fallback"];
    if access["enabled"] != true || access["allow_vision"] != true {
        return None;
    }
    let slot = policy["task_overrides"][TASK]
        .get("fallback")
        .unwrap_or(&route["fallback"]);
    (slot["provider"] == "google"
        && crate::tenants::policy::valid_slot(TASK, slot, &Value::Null, providers))
    .then_some(slot)
}

struct Route<'a> {
    task: Task,
    local: Option<&'a str>,
    ollama_model: Option<&'a str>,
    google: Option<&'a str>,
}

impl Route<'_> {
    fn available(&self) -> bool {
        self.local.is_some() || self.google.is_some()
    }

    async fn run(
        &self,
        app: &Gateway,
        source: Result<&media::Image, Failure>,
        tenant: &str,
        locale: &str,
        instruction: Option<&str>,
        deadline: Instant,
    ) -> Outcome {
        if !self.available() {
            return Err(Failure::Unavailable);
        }
        let image = source?;
        let task = self.task;
        if image.pdf && task != Task::Text {
            return Err(Failure::Failed);
        }
        if Instant::now() >= deadline {
            return Err(Failure::Unavailable);
        }
        let mut last_error = Failure::Unavailable;
        if let Some(model) = self.local {
            let payload = Payload {
                task,
                locale,
                model,
                ollama_model: self.ollama_model,
                instruction,
                tenant_id: tenant,
                image_base64: &image.data,
            };
            let cap = Duration::from_secs(if task.multimodal() { 50 } else { 45 });
            if let Ok(outcome) =
                timeout_at(deadline.min(Instant::now() + cap), infer(app, payload)).await
            {
                match outcome {
                    Ok(value) => return Ok(value),
                    Err(failure) => last_error = failure,
                }
            }
        }
        let (Some(model), Some(instruction)) = (self.google, instruction) else {
            return Err(last_error);
        };
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() || !app.cloud.configured("google") {
            return Err(last_error);
        }
        let attempt = async {
            let _span = crate::operations::provider_span();
            let raw = crate::cloud::vision(
                app,
                model,
                instruction,
                &image.data,
                image.mime_type,
                remaining,
            )
            .await?;
            tokio::task::spawn_blocking(move || schema::cloud(task, &raw))
                .await
                .map_err(|_| Failure::Unavailable)?
        };
        // A missing key, unavailable provider or expired budget must not hide a
        // previous invalid local result. Other completed branches are independent.
        match timeout_at(deadline, attempt).await {
            Err(_) | Ok(Err(Failure::Unavailable)) => Err(last_error),
            Ok(outcome) => outcome,
        }
    }
}

async fn analyze(
    app: &Gateway,
    url: reqwest::Url,
    request: &Request,
    tenant: &str,
    policy: &Value,
) -> Result<Value, Error> {
    let start = Instant::now();
    let cfg = &app.config;
    let (routing, providers, catalog, models) = tokio::try_join!(
        cfg.yaml("models/routing.yaml"),
        cfg.yaml("providers.yaml"),
        cfg.yaml("prompts/catalog.yaml"),
        cfg.shared_yaml("models/registry.yaml")
    )?;
    let route = &routing["task_routing"]["sync"][TASK];
    let ms = text::timeout_ms(&policy["task_overrides"][TASK], policy, route);
    let deadline = start
        .checked_add(Duration::from_millis(ms))
        .ok_or_else(Error::invalid)?;
    let tasks = &request.tasks;
    let providers = &providers["providers"];
    let google = fallback(route, policy, providers).and_then(|slot| slot["model"].as_str());
    let mocked = std::env::var("VLM_MOCK")
        .ok()
        .and_then(|v| crate::platform::parse_bool(&v))
        .unwrap_or(false);
    let routes = tasks
        .iter()
        .map(|&task| {
            let model = route["pipeline"][task.key()]
                .as_str()
                .filter(|id| !id.trim().is_empty());
            Route {
                task,
                local: model.filter(|_| task.supported(providers, mocked)),
                ollama_model: model.and_then(|id| text::ollama_model(&models["registry"], id)),
                google: google.filter(|_| task.multimodal() && model.is_some()),
            }
        })
        .collect::<Vec<_>>();
    let prepared = if routes.iter().any(Route::available) {
        timeout_at(
            deadline,
            media::prepare(app, url, tasks.contains(&Task::Text)),
        )
        .await
        .unwrap_or(Err(media::Error::Unavailable))
        .map_err(Failure::from)
    } else {
        Err(Failure::Unavailable)
    };
    let source = prepared.as_ref().map_err(|failure| *failure);
    let handles = routes.iter().map(|route| {
        let instruction = route
            .task
            .multimodal()
            .then(|| text::instruction(&catalog, policy, route.task.key(), &request.locale))
            .filter(|s| !s.is_empty());
        route.run(app, source, tenant, &request.locale, instruction, deadline)
    });
    let mut body = json!({"moderation":null,"errors":{}});
    let mut failures = 0;
    for (task, result) in tasks.iter().zip(join_all(handles).await) {
        match result {
            Ok(value) => body[task.key()] = value,
            Err(failure) => {
                failures += 1;
                body["errors"][task.key()] = json!(failure);
            }
        }
    }
    body["status"] = json!(if failures == tasks.len() {
        "failed"
    } else if failures == 0 {
        "completed"
    } else {
        "partial"
    });
    Ok(body)
}

// An asynchronous job owns the usage transaction and callback. Only share inference.
pub(crate) async fn job_analysis(
    app: &Gateway,
    policy: &Value,
    tenant: &str,
    url: &str,
    options: &Value,
) -> Result<Value, Error> {
    let tasks = match options.get("tasks") {
        Some(raw) => serde_json::from_value(raw.clone()).map_err(|_| Error::invalid())?,
        None => vec![Task::Labels, Task::Moderation],
    };
    let request = Request {
        tasks,
        tenant_id: Some(tenant.to_owned()),
        image_url: url.to_owned(),
        locale: options["locale"]
            .as_str()
            .filter(|s| !s.is_empty())
            .unwrap_or("tr")
            .to_owned(),
    };
    request.features()?;
    analyze(app, source(app, url).await?, &request, tenant, policy).await
}

pub(crate) fn recognition(name: &str, data: &Value) -> Option<Value> {
    let task: Task = serde_json::from_value(json!(name)).ok()?;
    if data.get("mock").is_some_and(|flag| flag != false) {
        return None;
    }
    let value = schema::normalize(task, &data[name])?;
    let mut output = json!({"status":"completed"});
    output[name] = value;
    for key in ["service", "model", "provider"] {
        if data[key].is_string() {
            output[key] = data[key].clone();
        }
    }
    Some(output)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_explicit_permissions_and_registered_vision_models_grant_fallback() {
        let slot = json!({"provider":"google","model":"vision","tier":"cloud"});
        let route = json!({"fallback":slot});
        let providers = json!({"google":{"tier":"cloud","base_url":"https://example.invalid","api_key_env":"GOOGLE_API_KEY","capabilities":["labels","moderation"],"models":{"vision":{"use":["labels","moderation"]},"text":{"use":["text_generate"]}}}});
        for invalid in [
            json!({}),
            json!({"enabled":1,"allow_vision":true}),
            json!({"enabled":true,"allow_vision":"true"}),
            json!({"enabled":true,"allow_text":true}),
        ] {
            assert!(fallback(&route, &json!({"cloud_fallback":invalid}), &providers).is_none());
        }
        let mut policy = json!({"cloud_fallback":{"enabled":true,"allow_vision":true}});
        assert_eq!(fallback(&route, &policy, &providers), Some(&slot));
        policy["task_overrides"][TASK]["fallback"] = Value::Null;
        assert!(fallback(&route, &policy, &providers).is_none());
        policy["task_overrides"][TASK]["fallback"] = slot;
        policy["task_overrides"][TASK]["fallback"]["model"] = json!("text");
        assert!(fallback(&route, &policy, &providers).is_none());
    }
}
