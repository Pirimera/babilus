//! Gateway and job-consumer processes share admission, routing and inference.
mod audio;
mod capabilities;
mod cloud;
mod cloud_routes;
mod config;
mod config_write;
mod console;
mod consumer;
mod dispatch;
mod embedding;
mod feedback;
mod findings;
mod glossary;
mod gpu;
mod hub;
mod jobs;
mod local;
mod logs;
mod model_catalog;
mod operations;
mod platform;
mod playground;
mod prompt_catalog;
mod routing_catalog;
mod runtime;
mod tenants;
mod text;
mod vision;
mod voice_catalog;
mod voices;
mod worker;
mod worker_json;
include!(concat!(env!("OUT_DIR"), "/contract.rs"));
mod admission;
mod filter;
mod inference;
mod writers;

use std::{
    net::SocketAddr,
    sync::Arc,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use admission::Stores;
use axum::serve::ListenerExt;
use axum::{
    Json, Router,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    routing::post,
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tokio::{net::TcpListener, time::timeout};
use tokio_util::sync::CancellationToken;

#[derive(Debug)]
pub struct StartupError(pub &'static str);

// A one-shot probe can finish before the lease task has returned its Redis key.
// Give all worker cancellations a bounded chance to release both locks on exit.
async fn finish(
    tracker: tokio_util::task::TaskTracker,
    result: Result<(), StartupError>,
) -> Result<(), StartupError> {
    tracker.close();
    timeout(Duration::from_secs(8), tracker.wait())
        .await
        .map_err(|_| StartupError("lease cleanup"))?;
    result
}

pub async fn start_consumer() -> Result<(), StartupError> {
    let state = runtime::load(true).await?;
    let tracker = state.gpu_leases.clone();
    let result = consumer::start(state)
        .await
        .map_err(|_| StartupError("consumer"));
    finish(tracker, result).await
}

#[derive(Clone)]
struct Gateway {
    stores: Stores,
    cloud: Arc<cloud::Cloud>,
    gpu_leases: tokio_util::task::TaskTracker,
    gpu_shared: Arc<gpu::Shared>,
    logs: Option<reqwest::Client>,
    job_keys: Arc<babilus_jobs::Keyring>,
    outbound: Arc<babilus_jobs::outbound::Policy>,
    bind: Option<SocketAddr>,
    consumer_metrics: Option<Arc<operations::JobMetrics>>,
    metrics: Arc<operations::Metrics>,
    config: Arc<config::Config>,
    admin_digest: Option<[u8; 32]>,
    /// Settings of the separate console listener. `None` leaves it closed.
    console: Option<Arc<console::Console>>,
    require_identity: bool,
    http: reqwest::Client,
    workers: runtime::Workers,
    /// Set when local text bypasses llm-service.
    direct_text: Option<local::Mode>,
}

fn digest(value: &str) -> [u8; 32] {
    use sha2::{Digest, Sha256};
    Sha256::digest(value.as_bytes()).into()
}

impl Gateway {
    fn admin(&self, headers: &HeaderMap) -> Result<(), Error> {
        use subtle::ConstantTimeEq;
        // The console listener has already checked the session and role.
        if console::actor().is_some() {
            return Ok(());
        }
        let unauthorized = |msg| Error::new(StatusCode::UNAUTHORIZED, "UNAUTHORIZED", msg);
        if self.require_identity
            && !["tailscale-user-login", "x-tailscale-user-login"]
                .iter()
                .any(|h| {
                    headers
                        .get(*h)
                        .and_then(|v| v.to_str().ok())
                        .is_some_and(|v| !v.trim().is_empty())
                })
        {
            return Err(unauthorized("Tailscale identity required for admin access"));
        }
        let key = headers
            .get("authorization")
            .and_then(|h| h.to_str().ok())
            .and_then(|h| h.split_once(' '))
            .filter(|(kind, key)| kind.eq_ignore_ascii_case("bearer") && !key.is_empty())
            .map(|(_, v)| v)
            .ok_or_else(|| unauthorized("Invalid admin key"))?;
        if self
            .admin_digest
            .is_some_and(|expected| digest(key).ct_eq(&expected).into())
        {
            Ok(())
        } else {
            Err(unauthorized("Invalid admin key"))
        }
    }
}

fn require_tenant_match(policy: &Value, supplied: &str) -> Result<(), Error> {
    if policy["tenant_id"].as_str() == Some(supplied) && !supplied.is_empty() {
        Ok(())
    } else {
        Err(Error::new(
            StatusCode::FORBIDDEN,
            "TENANT_MISMATCH",
            "tenant_id does not match the authenticated tenant",
        ))
    }
}

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum Role {
    Assistant,
    System,
    User,
}

#[derive(Deserialize)]
struct Message {
    role: Role,
    content: String,
}

#[derive(Deserialize)]
struct Chat {
    tenant_id: Option<String>,
    model: Option<String>,
    messages: Vec<Message>,
    max_tokens: Option<u64>,
    temperature: Option<f64>,
    #[serde(default)]
    stream: bool,
}

impl Chat {
    fn valid(&self) -> bool {
        !self.messages.is_empty()
            && self.max_tokens != Some(0)
            && self.temperature.is_none_or(|t| (0.0..=2.0).contains(&t))
    }

    fn prompt(&self) -> String {
        let mut text = String::new();
        for msg in &self.messages {
            text.push_str(match msg.role {
                Role::System => "SYSTEM:\n",
                Role::User => "USER:\n",
                Role::Assistant => "ASSISTANT:\n",
            });
            text.push_str(&msg.content);
            text.push_str("\n\n");
        }
        text.push_str("/no_think\n\nASSISTANT:");
        text
    }
}

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
}

#[derive(Serialize)]
struct Error {
    #[serde(skip)]
    status: StatusCode,
    code: &'static str,
    message: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    attempts: Option<Vec<Value>>,
    #[serde(skip)]
    retry_after: Option<u64>,
}
impl Error {
    fn task_unavailable() -> Self {
        Self::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "TASK_UNAVAILABLE",
            "Task unavailable on this deployment",
        )
    }

    fn new(status: StatusCode, code: &'static str, message: &'static str) -> Self {
        Self {
            status,
            code,
            message,
            attempts: None,
            retry_after: None,
        }
    }
    fn invalid() -> Self {
        Self::new(
            StatusCode::UNPROCESSABLE_ENTITY,
            "INVALID_REQUEST",
            "Invalid request",
        )
    }
    fn backend() -> Self {
        Self::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "BACKEND_UNAVAILABLE",
            "Maintenance state unavailable",
        )
    }
    fn auth() -> Self {
        Self::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "AUTH_BACKEND_UNAVAILABLE",
            "Auth backend down",
        )
    }
    fn inference(attempts: Vec<Value>) -> Self {
        Self {
            attempts: Some(attempts),
            ..Self::new(
                StatusCode::BAD_GATEWAY,
                "INFERENCE_FAILED",
                "No primary or fallback backend available",
            )
        }
    }
}

impl IntoResponse for Error {
    fn into_response(self) -> Response {
        let retry_after = self.retry_after;
        let mut res = (self.status, Json(json!({"detail":{"error":self}}))).into_response();
        if let Some(seconds) = retry_after {
            res.headers_mut().insert("retry-after", seconds.into());
        }
        if self.code == "RATE_LIMIT_EXCEEDED" {
            res.headers_mut()
                .insert("retry-after", (60 - now() % 60).into());
        }
        res
    }
}

async fn complete(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Chat>, JsonRejection>,
) -> Result<Response, Error> {
    let (request, plan) = timeout(Duration::from_secs(3), async {
        let policy = app.stores.authenticate_app(&headers).await?;
        let Json(chat) = body.map_err(|_| Error::invalid())?;
        if !chat.valid() {
            return Err(Error::invalid());
        }
        let plan = app.admit(&chat, policy).await?;
        Ok((chat, plan))
    })
    .await
    .map_err(|_| Error::auth())??;
    inference::execute(app, request, plan).await
}

pub async fn serve_gateway() -> Result<(), StartupError> {
    let state = runtime::load(false).await?;
    let tracker = state.gpu_leases.clone();
    let args: Vec<_> = std::env::args().skip(1).collect();
    let result = match args.as_slice() {
        [] => serve(state).await,
        [flag] if flag == "--check" && state.bind.is_some() => Ok(()),
        [flag] if flag == "--probe" && state.bind.is_some() => runtime::probe(&state).await,
        [command, username] if command == "console-setup" => {
            console::issue_from_server(&state, username).await
        }
        _ => Err(StartupError("gateway arguments")),
    };
    finish(tracker, result).await
}

fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/chat/completions", post(complete))
        .merge(audio::routes())
        .merge(capabilities::routes())
        .merge(voices::routes())
        .merge(routing_catalog::routes())
        .merge(logs::routes())
        .merge(vision::routes())
        .merge(prompt_catalog::routes())
        .merge(tenants::routes())
        .merge(glossary::routes())
        .merge(jobs::routes())
        .merge(voice_catalog::routes())
        .merge(platform::routes())
        .merge(model_catalog::routes())
        .merge(hub::routes())
        .merge(cloud_routes::routes())
        .merge(text::routes())
        .merge(embedding::routes())
        .merge(feedback::routes())
        .merge(operations::routes())
}

async fn bind(address: SocketAddr) -> Result<TcpListener, StartupError> {
    let listener = TcpListener::bind(address)
        .await
        .map_err(|_| StartupError("listener"))?;
    let port = listener
        .local_addr()
        .map_err(|_| StartupError("listener"))?
        .port();
    println!("{port}");
    Ok(listener)
}

async fn accept(
    listener: TcpListener,
    app: Router,
    stop: CancellationToken,
) -> Result<(), StartupError> {
    let listener = listener.tap_io(|stream| {
        let _ = stream.set_nodelay(true);
    });
    axum::serve(listener, app)
        .with_graceful_shutdown(stop.cancelled_owned())
        .await
        .map_err(|_| StartupError("http server"))
}

async fn serve(state: Gateway) -> Result<(), StartupError> {
    // Isolated runs refresh on request only, which keeps their traffic deterministic.
    if state.bind.is_some() {
        model_catalog::schedule(state.clone());
    }
    let stop = CancellationToken::new();
    let public = accept(
        bind(state.bind.unwrap_or_else(|| ([127, 0, 0, 1], 0).into())).await?,
        operations::instrument(routes(), &state).with_state(state.clone()),
        stop.clone(),
    );
    // Sessions exist on their own port, because tunnels can expose the public one.
    let console = match &state.console {
        Some(console) => {
            let gated = console::protect(routes().merge(console::routes()), &state);
            let app = operations::instrument(gated, &state).with_state(state.clone());
            Some(accept(bind(console.bind).await?, app, stop.clone()))
        }
        None => None,
    };
    capabilities::schedule(state.clone(), stop.clone());
    let mut term = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
        .map_err(|_| StartupError("signal"))?;
    let signalled = stop.clone();
    tokio::spawn(async move {
        tokio::select! { _=term.recv()=>(), _=tokio::signal::ctrl_c()=>() }
        signalled.cancel();
    });
    let result = tokio::try_join!(public, async {
        match console {
            Some(server) => server.await,
            None => Ok(()),
        }
    });
    // A failed listener must also end the background work.
    stop.cancel();
    result.map(|_| ())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strict_request_types_and_bounds() {
        for errors in [
            json!({"stream":1}),
            json!({"temperature":2.1}),
            json!({"temperature":true}),
            json!({"max_tokens":0}),
            json!({"max_tokens":"8"}),
            json!({"messages":[]}),
            json!({"messages":[{"role":"tool","content":"x"}]}),
        ] {
            let mut value = json!({"messages":[{"role":"user","content":"أهلاً"}]});
            value
                .as_object_mut()
                .unwrap()
                .extend(errors.as_object().unwrap().clone());
            assert!(!serde_json::from_value::<Chat>(value).is_ok_and(|v| v.valid()));
        }
    }

    #[test]
    fn prompt_preserves_roles_and_spacing() {
        let chat: Chat = serde_json::from_value(json!({"messages":[
            {"role":"system","content":"Türkçe"},{"role":"user","content":"  ماذا؟\n"}
        ]}))
        .unwrap();
        assert_eq!(
            chat.prompt(),
            "SYSTEM:\nTürkçe\n\nUSER:\n  ماذا؟\n\n\n/no_think\n\nASSISTANT:"
        );
    }
}
