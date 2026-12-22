//! The optional vLLM server runs one downloaded model at a time. Starting holds the
//! text GPU so that no other local model loads while the memory is being claimed.
use super::{fit::Engine, fit::Hardware, valid_repository};
use crate::{Error, Gateway, gpu, platform::audit, worker, worker_json};
use axum::{
    Json,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, Method, StatusCode},
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::time::Duration;
use tokio::time::{Instant, sleep};

pub(super) const SERVICE: &str = "vllm-llm";
/// Longer than the server's own start limit.
const START: Duration = Duration::from_secs(32 * 60);

/// Only fixed words from the server reach a response.
fn known(value: &Value, words: &[&'static str]) -> Option<&'static str> {
    words.iter().find(|word| value == **word).copied()
}

pub(super) struct Server {
    pub token: bool,
    state: &'static str,
    repository: Option<String>,
    error: Option<&'static str>,
    models: Vec<(String, String, u64)>,
    memory: Option<u64>,
    free: Option<u64>,
}

async fn call(
    app: &Gateway,
    method: Method,
    path: &str,
    body: Option<&Value>,
    limit: Duration,
) -> Result<(StatusCode, Value), ()> {
    let base = app.workers.url(SERVICE).ok_or(())?;
    let mut request = app
        .http
        .request(method, format!("{base}{path}"))
        .timeout(limit);
    if let Some(body) = body {
        request = request.json(body);
    }
    let response = request.send().await.map_err(|_| ())?;
    let status = response.status();
    let data = worker::bounded(response, 1 << 20).await.map_err(|_| ())?;
    Ok((status, worker_json::decode(&data).ok_or(())?))
}

impl Server {
    pub(super) async fn probe(app: &Gateway) -> Option<Self> {
        if app.config.cpu_only() || app.cloud.remote.is_some() {
            return None;
        }
        // An absent server is the normal case on most sites.
        let limit = Duration::from_secs(5);
        let (status, raw) = call(app, Method::GET, "/state", None, limit).await.ok()?;
        if !status.is_success() {
            return None;
        }
        Self::parse(&raw)
    }

    fn parse(raw: &Value) -> Option<Self> {
        let repository = |value: &Value| {
            value
                .as_str()
                .filter(|id| valid_repository(id))
                .map(str::to_owned)
        };
        let models = raw["models"].as_array()?.iter().filter_map(|item| {
            let revision = item["revision"]
                .as_str()
                .filter(|s| s.len() == 40 && s.bytes().all(|b| b.is_ascii_hexdigit()))?;
            Some((
                repository(&item["repository"])?,
                revision.to_owned(),
                item["size_bytes"].as_u64()?,
            ))
        });
        Some(Self {
            token: raw["access_token"] == true,
            state: known(&raw["state"], &["stopped", "starting", "running", "failed"])?,
            repository: repository(&raw["repository"]),
            error: known(
                &raw["error"],
                &[
                    "start_failed",
                    "start_timeout",
                    "trial_failed",
                    "engine_stopped",
                ],
            ),
            models: models.collect(),
            memory: raw["memory_bytes"].as_u64(),
            free: raw["free_memory_bytes"].as_u64(),
        })
    }

    /// Ask with the site's own account. The token never leaves the server.
    pub(super) async fn access(app: &Gateway, repository: &str, revision: &str) -> Option<bool> {
        let body = json!({"repository":repository,"revision":revision});
        let limit = Duration::from_secs(20);
        let (_, reply) = call(app, Method::POST, "/access", Some(&body), limit)
            .await
            .ok()?;
        match reply["status"].as_str()? {
            "granted" => Some(true),
            "denied" | "no_token" => Some(false),
            _ => None,
        }
    }
}

fn view(hardware: &Hardware) -> Value {
    let Some(server) = &hardware.server else {
        return json!({"state":"unavailable","repository":null,"error":null,"access_token":false,
            "models":[],"memory_bytes":null,"free_memory_bytes":null});
    };
    let models: Vec<_> = server
        .models
        .iter()
        .map(|(repository, revision, bytes)| {
            json!({"repository":repository,"revision":revision,"size_bytes":bytes,
                "required_memory_bytes":Engine::Vllm.required_memory(*bytes),
                "fits":fits(hardware, *bytes)})
        })
        .collect();
    json!({"state":server.state,"repository":server.repository,"error":server.error,
        "access_token":server.token,"models":models,
        "memory_bytes":server.memory,"free_memory_bytes":server.free})
}

/// The weights are already on disk. Only memory matters here.
fn fits(hardware: &Hardware, bytes: u64) -> bool {
    hardware.blockers().is_empty()
        && !hardware
            .capacity(Engine::Vllm, bytes)
            .contains(&"insufficient_memory")
}

pub(super) async fn get(
    State(app): State<Gateway>,
    headers: HeaderMap,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    Ok(Json(view(&Hardware::load(&app).await?)))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Update {
    // A missing field must not be read as a request to stop.
    repository: Value,
}

fn unavailable() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "MODEL_SERVER_UNAVAILABLE",
        "The vLLM server is not running on this site",
    )
}

fn busy() -> Error {
    Error::new(
        StatusCode::CONFLICT,
        "MODEL_SERVER_BUSY",
        "The server or the GPU is busy. Try again shortly",
    )
}

pub(super) async fn put(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Update>, JsonRejection>,
) -> Result<(StatusCode, Json<Value>), Error> {
    app.admin(&headers)?;
    let Json(input) = body.map_err(|_| Error::invalid())?;
    let hardware = Hardware::load(&app).await?;
    let server = hardware.server.as_ref().ok_or_else(unavailable)?;
    match &input.repository {
        Value::Null => {
            let details = json!({"repository":server.repository});
            record(&app, &headers, "model.server_stop", details).await?;
            stop(&app).await?;
        }
        Value::String(id) if valid_repository(id) => {
            let bytes = server
                .models
                .iter()
                .find(|(name, ..)| name == id)
                .map(|(.., bytes)| *bytes)
                .ok_or_else(|| {
                    Error::new(
                        StatusCode::NOT_FOUND,
                        "MODEL_NOT_INSTALLED",
                        "Download the model first",
                    )
                })?;
            if !fits(&hardware, bytes) {
                return Err(super::incompatible());
            }
            if server.state == "starting" {
                return Err(busy());
            }
            let details = json!({"repository":id});
            record(&app, &headers, "model.server_start", details).await?;
            start(&app, id, Engine::Vllm.required_memory(bytes)).await?;
        }
        _ => return Err(Error::invalid()),
    }
    let current = view(&Hardware::load(&app).await?);
    Ok((StatusCode::ACCEPTED, Json(current)))
}

async fn record(
    app: &Gateway,
    headers: &HeaderMap,
    action: &str,
    details: Value,
) -> Result<(), Error> {
    audit(app, headers, action, Some("__platform__"), details).await
}

async fn stop(app: &Gateway) -> Result<(), Error> {
    let limit = Duration::from_secs(30);
    match call(app, Method::POST, "/stop", Some(&json!({})), limit).await {
        Ok((status, _)) if status.is_success() => Ok(()),
        _ => Err(unavailable()),
    }
}

async fn start(app: &Gateway, repository: &str, memory: u64) -> Result<(), Error> {
    let permit = gpu::acquire(app, SERVICE, Duration::from_secs(60))
        .await
        .map_err(|()| busy())?;
    unload(app).await;
    let body = json!({"repository":repository,"memory_bytes":memory});
    let limit = Duration::from_secs(25);
    let (status, reply) = call(app, Method::POST, "/start", Some(&body), limit)
        .await
        .map_err(|()| unavailable())?;
    if !status.is_success() {
        return Err(match reply["error"].as_str() {
            Some("insufficient_memory") => Error::new(
                StatusCode::CONFLICT,
                "INSUFFICIENT_MEMORY",
                "Not enough memory is free now",
            ),
            _ => busy(),
        });
    }
    tokio::spawn(hold(app.clone(), permit));
    Ok(())
}

/// Release the memory of idle Ollama models. They load again on the next request.
async fn unload(app: &Gateway) {
    let Some(base) = app.workers.url("ollama") else {
        return;
    };
    let deadline = Instant::now() + Duration::from_secs(10);
    let limit = Duration::from_secs(3);
    let mut asked = false;
    while Instant::now() < deadline {
        let Ok(response) = app
            .http
            .get(format!("{base}/api/ps"))
            .timeout(limit)
            .send()
            .await
        else {
            return;
        };
        let Ok(data) = worker::bounded(response, 1 << 20).await else {
            return;
        };
        let loaded = worker_json::decode(&data).unwrap_or(Value::Null);
        let names: Vec<_> = loaded["models"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|m| m["name"].as_str())
            .collect();
        if names.is_empty() {
            return;
        }
        for name in names.iter().filter(|_| !asked) {
            let _ = app
                .http
                .post(format!("{base}/api/generate"))
                .json(&json!({"model":name,"keep_alive":0,"stream":false}))
                .timeout(limit)
                .send()
                .await;
        }
        asked = true;
        sleep(Duration::from_millis(500)).await;
    }
}

/// Keep the GPU until the model answers or fails. Losing the lease means another
/// process may load a model, so stop instead of competing for memory.
async fn hold(app: Gateway, permit: gpu::Permit) {
    let deadline = Instant::now() + START;
    let mut missed = 0;
    while Instant::now() < deadline {
        if permit.lost() {
            let _ = stop(&app).await;
            return;
        }
        match Server::probe(&app).await {
            Some(server) if server.state != "starting" => return,
            Some(_) => missed = 0,
            None => missed += 1,
        }
        if missed > 5 {
            return;
        }
        sleep(Duration::from_secs(1)).await;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn server_replies_are_reduced_to_known_facts() {
        let raw = json!({"state":"running","repository":"lab/a","error":"private text",
            "access_token":"yes","memory_bytes":9,"free_memory_bytes":-1,"models":[
                {"repository":"lab/a","revision":"a".repeat(40),"size_bytes":5},
                {"repository":"../a","revision":"a".repeat(40),"size_bytes":5},
                {"repository":"lab/b","revision":"main","size_bytes":5}]});
        let server = Server::parse(&raw).unwrap();
        assert_eq!((server.state, server.error), ("running", None));
        assert!(!server.token && server.free.is_none());
        assert_eq!(server.models.len(), 1);
        assert!(Server::parse(&json!({"state":"odd","models":[]})).is_none());
        assert!(Server::parse(&json!({})).is_none());
    }

    #[test]
    fn an_omitted_repository_is_not_a_stop_request() {
        assert!(serde_json::from_str::<Update>("{}").is_err());
        let stop: Update = serde_json::from_str(r#"{"repository":null}"#).unwrap();
        assert!(stop.repository.is_null());
    }
}
