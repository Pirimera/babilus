//! Service mode is explicit. Harness addresses, roots and test-only switches
//! cannot participate in service startup. Only static error labels leave here.
use crate::console::Console;
use crate::local::{self, Mode};
use crate::{Gateway, LEDGER, StartupError, Stores, config, digest, gpu, logs, routing_catalog};
use babilus_jobs::{Keyring, outbound::Policy};
use std::{collections::BTreeMap, env, net::SocketAddr, path::PathBuf, sync::Arc, time::Duration};
use tokio_postgres::config::{Host, SslMode};

pub(crate) const WORKERS: [(&str, &str, u16); 8] = [
    ("llm-service", "LLM_SERVICE_URL", 8010),
    ("vlm-service", "VLM_SERVICE_URL", 8020),
    ("face-service", "FACE_SERVICE_URL", 8030),
    ("ocr-service", "OCR_SERVICE_URL", 8040),
    ("image-gen-service", "IMAGE_GEN_SERVICE_URL", 8050),
    ("tts-service", "TTS_SERVICE_URL", 8060),
    ("video-service", "VIDEO_SERVICE_URL", 8070),
    ("transform-service", "TRANSFORM_SERVICE_URL", 8080),
];

fn value(key: &'static str, default: &str) -> Result<String, StartupError> {
    match env::var(key) {
        Ok(s) if !s.trim().is_empty() && s.trim() == s => Ok(s),
        Err(env::VarError::NotPresent) if !default.is_empty() => Ok(default.to_owned()),
        _ => Err(StartupError(key)),
    }
}
/// Vision requests that may run on the GPU together. Above one needs an engine
/// that answers them in one batch.
pub(crate) fn vision_concurrency() -> Result<usize, StartupError> {
    value("VISION_CONCURRENCY", "1")?
        .parse::<usize>()
        .ok()
        .filter(|n| (1..=16).contains(n))
        .ok_or(StartupError("VISION_CONCURRENCY"))
}
fn flag(key: &'static str) -> Result<bool, StartupError> {
    match value(key, "false")?.to_ascii_lowercase().as_str() {
        "true" | "1" | "yes" | "on" => Ok(true),
        "false" | "0" | "no" | "off" => Ok(false),
        _ => Err(StartupError(key)),
    }
}
fn circuit_settings() -> Result<crate::admission::Circuit, StartupError> {
    use crate::admission::Circuit;
    let defaults = Circuit::default();
    let positive = |key: &'static str, default: u32| {
        value(key, &default.to_string())?
            .parse::<u32>()
            .ok()
            .filter(|n| *n > 0)
            .ok_or(StartupError(key))
    };
    let key = "PROVIDER_CIRCUIT_ENABLED";
    let enabled = crate::platform::parse_bool(&value(key, &defaults.enabled.to_string())?)
        .ok_or(StartupError(key))?;
    Ok(Circuit {
        enabled,
        threshold: positive("PROVIDER_CIRCUIT_FAILURE_THRESHOLD", defaults.threshold)?,
        window: positive("PROVIDER_CIRCUIT_WINDOW_SECONDS", defaults.window)?,
        open: positive("PROVIDER_CIRCUIT_OPEN_SECONDS", defaults.open)?,
    })
}

fn origin(raw: &str) -> Option<String> {
    let (_, authority) = raw.split_once("://")?;
    if authority.is_empty()
        || authority.starts_with('/')
        || authority.trim_end_matches('/').contains('/')
    {
        return None;
    }
    let url = reqwest::Url::parse(raw).ok()?;
    (matches!(url.scheme(), "http" | "https")
        && url.host().is_some()
        && url.username().is_empty()
        && url.password().is_none()
        && url.path() == "/"
        && url.query().is_none()
        && url.fragment().is_none()
        && !raw.contains(['\\', '@'])
        && !raw.chars().any(char::is_whitespace))
    .then(|| url.origin().ascii_serialization())
}

#[derive(Clone)]
pub(crate) struct Workers {
    origins: Arc<BTreeMap<&'static str, String>>,
    probes: Arc<[&'static str]>,
}

fn health_workers(raw: Option<&str>) -> Result<Arc<[&'static str]>, StartupError> {
    let invalid = StartupError("BABILUS_HEALTH_WORKERS");
    let Some(raw) = raw else {
        // Bare runtimes predate deployment plans and probe all configured origins.
        return Ok(WORKERS.map(|(name, _, _)| name).into());
    };
    if raw == "none" {
        return Ok(Arc::from([]));
    }
    let mut selected = Vec::new();
    for name in raw.split(',') {
        let Some(&(service, _, _)) = WORKERS.iter().find(|item| item.0 == name) else {
            return Err(invalid);
        };
        if selected.contains(&service) {
            return Err(invalid);
        }
        selected.push(service);
    }
    Ok(selected.into())
}

impl Workers {
    fn from_origins(
        mut read: impl FnMut(&'static str, &str, u16) -> Result<String, StartupError>,
    ) -> Result<Self, StartupError> {
        let mut origins = BTreeMap::new();
        for (service, key, port) in WORKERS.into_iter().chain([
            ("ollama", "OLLAMA_URL", 11434),
            ("vllm-llm", "VLLM_SERVER_URL", 8000),
        ]) {
            origins.insert(service, read(key, service, port)?);
        }
        Ok(Self {
            origins: Arc::new(origins),
            probes: health_workers(env::var("BABILUS_HEALTH_WORKERS").ok().as_deref())?,
        })
    }
    fn isolated(port: u16) -> Result<Self, StartupError> {
        Self::from_origins(|_, _, _| Ok(format!("http://127.0.0.1:{port}")))
    }
    fn service() -> Result<Self, StartupError> {
        Self::from_origins(|key, service, port| {
            let raw = value(key, &format!("http://{service}:{port}"))?;
            origin(&raw).ok_or(StartupError(key))
        })
    }
    pub fn url(&self, service: &str) -> Option<&str> {
        self.origins.get(service).map(String::as_str)
    }
    pub fn probes(&self) -> &[&'static str] {
        &self.probes
    }
}

// Both roles read the same values. A mismatch would send jobs to another engine.
fn direct_text() -> Result<Option<Mode>, StartupError> {
    Mode::parse(
        &value("LOCAL_TEXT_TRANSPORT", "worker")?,
        &env::var("LLM_ENGINE").unwrap_or_else(|_| "ollama".into()),
    )
}

/// The worker's former vLLM address must not silently point to another server.
fn check_vllm(raw: Option<&str>, server: &str) -> Result<(), StartupError> {
    let Some(raw) = raw.filter(|s| !s.is_empty()) else {
        return Ok(());
    };
    let base = raw.trim_end_matches('/').strip_suffix("/v1").unwrap_or(raw);
    if origin(base).as_deref() == Some(server) {
        Ok(())
    } else {
        Err(StartupError("VLLM_LLM_URL"))
    }
}

fn http() -> Result<reqwest::Client, StartupError> {
    reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .pool_max_idle_per_host(20)
        .connect_timeout(Duration::from_secs(5))
        .build()
        .map_err(|_| StartupError("http client"))
}

fn keys() -> Result<Arc<Keyring>, StartupError> {
    Keyring::parse(
        &value("JOB_SECRET_KEYS", "")?,
        value("JOB_SECRET_ACTIVE_VERSION", "v1")?,
    )
    .map(Arc::new)
    .map_err(|_| StartupError("job keyring"))
}

/// Origins must match what browsers send exactly. Plain HTTP works only on loopback.
fn console_origins(raw: &str) -> Option<Vec<String>> {
    raw.split(',')
        .map(|item| {
            let item = item.trim();
            let loopback = |scheme: &str| {
                item.strip_prefix(scheme).is_some_and(|rest| {
                    ["localhost", "127.0.0.1", "[::1]"].iter().any(|host| {
                        rest.strip_prefix(host)
                            .is_some_and(|port| port.is_empty() || port.starts_with(':'))
                    })
                })
            };
            (origin(item).as_deref() == Some(item)
                && (item.starts_with("https://") || loopback("http://")))
            .then(|| item.to_owned())
        })
        .collect()
}

/// The console listener stays closed until `CONSOLE_ORIGIN` names its address.
fn console(isolated: bool) -> Result<Option<Arc<Console>>, StartupError> {
    let raw = env::var("CONSOLE_ORIGIN").unwrap_or_default();
    if raw.trim().is_empty() {
        return Ok(None);
    }
    let origins = console_origins(&raw).ok_or(StartupError("CONSOLE_ORIGIN"))?;
    let keys = value("CONSOLE_SECRET_KEYS", "")?;
    if env::var("JOB_SECRET_KEYS").is_ok_and(|jobs| jobs == keys) {
        return Err(StartupError(
            "CONSOLE_SECRET_KEYS must differ from job keys",
        ));
    }
    let keys = Keyring::parse(&keys, value("CONSOLE_SECRET_ACTIVE_VERSION", "v1")?)
        .map_err(|_| StartupError("console keyring"))?;
    let bind = if isolated {
        ([127, 0, 0, 1], 0).into()
    } else {
        address("CONSOLE_BIND_HOST", "CONSOLE_BIND_PORT", "3082")?
    };
    Ok(Some(Arc::new(Console::new(bind, origins, keys))))
}

fn bind(consumer: bool) -> Result<SocketAddr, StartupError> {
    if consumer {
        address("JOB_METRICS_HOST", "JOB_METRICS_PORT", "3081")
    } else {
        address("BABILUS_BIND_HOST", "BABILUS_BIND_PORT", "3080")
    }
}

fn address(
    host: &'static str,
    port: &'static str,
    default: &str,
) -> Result<SocketAddr, StartupError> {
    let ip = value(host, "127.0.0.1")?
        .parse()
        .map_err(|_| StartupError(host))?;
    let port = value(port, default)?
        .parse()
        .ok()
        .filter(|p| *p != 0)
        .ok_or(StartupError(port))?;
    Ok(SocketAddr::new(ip, port))
}

fn database(url: &str) -> Result<tokio_postgres::Config, StartupError> {
    let invalid = StartupError("DATABASE_URL");
    let db = url
        .parse::<tokio_postgres::Config>()
        .map_err(|_| StartupError("DATABASE_URL"))?;
    // The reference deployment uses a private Compose network or Unix sockets.
    // NoTls must never satisfy a caller that explicitly requires encryption.
    if !url.starts_with("postgresql://") && !url.starts_with("postgres://")
        || db.get_user().is_none_or(str::is_empty)
        || db.get_dbname().is_none_or(str::is_empty)
        || db.get_hosts().is_empty()
        || db.get_ssl_mode() == SslMode::Require
        || db.get_hosts().iter().any(|h| matches!(h, Host::Tcp(_)))
            && db
                .get_password()
                .is_none_or(|s| s.len() < 16 || s == b"babilus")
    {
        return Err(invalid);
    }
    Ok(db)
}

async fn verify(stores: &Stores, keys: &Keyring) -> Result<(), StartupError> {
    let db = stores
        .pg
        .get()
        .await
        .map_err(|_| StartupError("postgres"))?;
    let history = db
        .query(
            "SELECT version,filename,checksum FROM schema_migrations ORDER BY version",
            &[],
        )
        .await
        .map_err(|_| StartupError("schema ledger"))?;
    if history.len() != LEDGER.len()
        || history
            .iter()
            .zip(LEDGER)
            .enumerate()
            .any(|(i, (r, &(file, checksum)))| {
                r.try_get::<_, i32>(0).ok() != Some((i + 1) as i32)
                    || r.try_get::<_, &str>(1).ok() != Some(file)
                    || r.try_get::<_, &str>(2).ok() != Some(checksum)
            })
    {
        return Err(StartupError("schema ledger"));
    }
    let versions = db
        .query(
            "SELECT key_version FROM job_callback_secrets
        UNION SELECT key_version FROM job_deliveries WHERE key_version IS NOT NULL
        UNION SELECT admission_key_version FROM jobs WHERE admission_key_version IS NOT NULL",
            &[],
        )
        .await
        .map_err(|_| StartupError("job key versions"))?;
    if versions.iter().any(|row| {
        !row.try_get::<_, &str>(0)
            .is_ok_and(|version| keys.contains(version))
    }) {
        return Err(StartupError("job key versions"));
    }
    Ok(())
}

async fn verify_console(stores: &Stores, console: &Console) -> Result<(), StartupError> {
    let failed = || StartupError("console key versions");
    let db = stores.pg.get().await.map_err(|_| failed())?;
    let versions = db
        .query("SELECT DISTINCT totp_key_version FROM console_users", &[])
        .await
        .map_err(|_| failed())?;
    versions
        .iter()
        .all(|row| {
            row.try_get::<_, &str>(0)
                .is_ok_and(|version| console.keys.contains(version))
        })
        .then_some(())
        .ok_or_else(failed)
}

async fn service(consumer: bool) -> Result<Gateway, StartupError> {
    if env::vars_os().any(|(k, _)| k.as_encoded_bytes().starts_with(b"BABILUS_TEST_"))
        || ["BABILUS_DEPLOYMENT_PROFILE", "DEVICE_PROFILE"]
            .iter()
            .any(|key| {
                env::var(key).is_ok_and(|profile| profile.trim().eq_ignore_ascii_case("demo"))
            })
    {
        return Err(StartupError("service environment"));
    }
    let admin = value("PLATFORM_ADMIN_KEY", "")?;
    if admin.len() < 16 || admin == "change-me-platform-admin-key" {
        return Err(StartupError("PLATFORM_ADMIN_KEY"));
    }
    for key in ["LLM_MOCK", "VLM_MOCK", "EMBED_MOCK", "DOCKER_LOGS_ENABLED"] {
        if flag(key)? {
            return Err(StartupError(key));
        }
    }
    let rpm = value("RATE_LIMIT_RPM", "120")?
        .parse::<u64>()
        .ok()
        .filter(|n| (1..=1_000_000).contains(n))
        .ok_or(StartupError("RATE_LIMIT_RPM"))?;
    let job_keys = keys()?;
    let root = PathBuf::from(value("BABILUS_CONFIG_DIR", "/app/config")?);
    if !root.is_absolute() {
        return Err(StartupError("BABILUS_CONFIG_DIR"));
    }
    let mut cfg = config::Config::new(root);
    cfg.device_profile = value("DEVICE_PROFILE", "")?;
    cfg.playground_daily_requests = value("PLAYGROUND_DAILY_REQUESTS", "0")?
        .parse::<i64>()
        .ok()
        .filter(|n| *n >= 0)
        .ok_or(StartupError("PLAYGROUND_DAILY_REQUESTS"))?;
    cfg.job_consumer_concurrency = value("JOB_CONSUMER_CONCURRENCY", "1")?
        .parse::<i64>()
        .ok()
        .filter(|n| (1..=16).contains(n))
        .ok_or(StartupError("JOB_CONSUMER_CONCURRENCY"))?;
    let profiles = cfg
        .shared_yaml("device-profiles.yaml")
        .await
        .map_err(|_| StartupError("device profiles"))?;
    gpu::validate_profile(&profiles["profiles"][&cfg.device_profile])
        .map_err(|_| StartupError("DEVICE_PROFILE"))?;
    if cfg.embed_dimensions == 0
        || cfg.embed_model.is_empty()
        || cfg
            .embed_model
            .split(':')
            .next()
            .is_some_and(|s| s.eq_ignore_ascii_case("mock"))
    {
        return Err(StartupError("embedding model"));
    }
    let cloud = crate::cloud::Cloud::service(cfg.cpu_only())?;
    let vision = vision_concurrency()?;
    let providers = cfg
        .shared_yaml("providers.yaml")
        .await
        .map_err(|_| StartupError("provider catalog"))?;
    cloud.preflight(&providers["providers"])?;
    let workers = Workers::service()?;
    let direct_text = direct_text()?;
    if direct_text.is_some() {
        let server = workers
            .url("vllm-llm")
            .ok_or(StartupError("VLLM_SERVER_URL"))?;
        check_vllm(env::var("VLLM_LLM_URL").ok().as_deref(), server)?;
    }
    let bind = Some(bind(consumer)?);
    let console = if consumer { None } else { console(false)? };
    let require_identity = flag("OPS_REQUIRE_TAILSCALE")?;
    let outbound = Policy::service(&env::var("SSRF_ALLOWED_HOSTS").unwrap_or_default())
        .map_err(|_| StartupError("SSRF_ALLOWED_HOSTS"))?;
    let db = database(&value("DATABASE_URL", "")?)?;
    // Installations from before the rename still set REDIS_URL.
    let store = if env::var_os("VALKEY_URL").is_none() && env::var_os("REDIS_URL").is_some() {
        "REDIS_URL"
    } else {
        "VALKEY_URL"
    };
    let stores = Stores::connect(db, &value(store, "")?, rpm, circuit_settings()?)
        .await
        .map_err(|_| StartupError("stores"))?;
    verify(&stores, &job_keys).await?;
    if let Some(console) = &console {
        verify_console(&stores, console).await?;
    }
    let app = Gateway {
        cloud: Arc::new(cloud),
        gpu_leases: Default::default(),
        gpu_shared: Arc::new(crate::gpu::Shared::new(vision)),
        stores,
        job_keys,
        bind,
        logs: if consumer {
            None
        } else {
            logs::service().map_err(|()| StartupError("HOST_LOG_RELAY_DIR"))?
        },
        admin_digest: Some(digest(&admin)),
        console,
        require_identity,
        config: Arc::new(cfg),
        http: http()?,
        workers,
        direct_text,
        metrics: Arc::default(),
        consumer_metrics: consumer.then(Arc::default),
        outbound: Arc::new(outbound),
    };
    routing_catalog::preflight(&app)
        .await
        .map_err(|_| StartupError("routing catalog"))?;
    Ok(app)
}

// Explicit deployment probe, independent of liveness/readiness and tenant traffic.
// Use the configured inference service and the same GPU guard as ordinary requests.
pub(crate) async fn probe(app: &Gateway) -> Result<(), StartupError> {
    const PROMPT: &str = "Reply with OK only.";
    let options = serde_json::json!({"max_tokens":16});
    if let Some(mode) = app.direct_text {
        return tokio::time::timeout(
            Duration::from_secs(210),
            probe_direct(app, mode, PROMPT, &options),
        )
        .await
        .ok()
        .flatten()
        .ok_or(StartupError("local inference"));
    }
    let payload = serde_json::json!({"input":PROMPT,"options":options});
    let result = tokio::time::timeout(
        Duration::from_secs(210),
        crate::worker::infer(app, "llm-service", &payload, Duration::from_secs(210)),
    )
    .await
    .ok()
    .and_then(Result::ok)
    .and_then(|raw| crate::worker_json::decode(&raw))
    .ok_or(StartupError("local inference"))?;
    if result["status"] == "completed"
        && result["engine"] == "ollama"
        && (result.get("mock").is_none() || result["mock"] == false)
        && result["output"]
            .as_str()
            .is_some_and(|s| !s.trim().is_empty())
    {
        Ok(())
    } else {
        Err(StartupError("local inference"))
    }
}

// Without a worker default the device profile names the model, as in routing.
async fn probe_direct(
    app: &Gateway,
    mode: Mode,
    prompt: &str,
    options: &serde_json::Value,
) -> Option<()> {
    let (devices, defaults, models) = tokio::try_join!(
        app.config.shared_yaml("device-profiles.yaml"),
        app.config.shared_yaml("models/defaults.yaml"),
        app.config.shared_yaml("models/registry.yaml"),
    )
    .ok()?;
    let model = [
        &devices["profiles"][&app.config.device_profile]["models"]["llm"],
        &defaults["models"]["llm"]["production"],
    ]
    .into_iter()
    .filter_map(|v| v.as_str().map(str::trim))
    .find(|s| !s.is_empty())?;
    let input = local::Input {
        model,
        ollama_model: crate::text::ollama_model(&models["registry"], model),
        prompt,
        messages: None,
        options,
        schema: None,
        thinking: false,
    };
    let budget = Duration::from_secs(210);
    let deadline = tokio::time::Instant::now() + budget;
    let mut permit = gpu::acquire(app, "llm-service", budget).await.ok()?;
    let reply = permit
        .run(local::complete(app, mode, &input, deadline))
        .await
        .ok()?
        .ok()?;
    (reply.engine == local::Engine::Ollama && !reply.output.trim().is_empty()).then_some(())
}

pub(crate) async fn load(consumer: bool) -> Result<Gateway, StartupError> {
    match value("BABILUS_RUNTIME", "isolated")?.as_str() {
        "isolated" => isolated(consumer)
            .await
            .map_err(|_| StartupError("isolated harness")),
        "service" => tokio::time::timeout(Duration::from_secs(20), service(consumer))
            .await
            .map_err(|_| StartupError("preflight timeout"))?,
        _ => Err(StartupError("BABILUS_RUNTIME")),
    }
}

async fn isolated(consumer: bool) -> Result<Gateway, ()> {
    let path = PathBuf::from(env::var_os("BABILUS_TEST_DIR").ok_or(())?)
        .canonicalize()
        .map_err(|_| ())?;
    if path
        .parent()
        .is_none_or(|d| d != std::path::Path::new("/tmp"))
        || !path
            .file_name()
            .and_then(|s| s.to_str())
            .is_some_and(|s| s.starts_with("babilus-chat-"))
    {
        return Err(());
    }
    let port = env::var("BABILUS_TEST_WORKER_PORT")
        .ok()
        .and_then(|s| s.parse::<u16>().ok())
        .filter(|p| *p >= 32768)
        .ok_or(())?;
    let role = env::var("BABILUS_TEST_SOURCE").map_err(|_| ())?;
    if !matches!(role.as_str(), "fresh" | "upgraded") {
        return Err(());
    }
    let (admin_digest, rpm) = if consumer {
        (None, 1)
    } else {
        let admin = env::var("PLATFORM_ADMIN_KEY").map_err(|_| ())?;
        if admin.len() < 32 {
            return Err(());
        }
        let rpm = env::var("RATE_LIMIT_RPM")
            .ok()
            .and_then(|v| v.parse::<u64>().ok())
            .filter(|v| (1..=1_000_000).contains(v))
            .ok_or(())?;
        (Some(digest(&admin)), rpm)
    };
    let stores = Stores::open(&path, &role, rpm).await?;
    let receiver = env::var("BABILUS_TEST_RECEIVER_PORT")
        .ok()
        .map(|s| s.parse::<u16>())
        .transpose()
        .map_err(|_| ())?;
    let outbound = Policy::isolated(
        port,
        env::var("BABILUS_TEST_MEDIA").as_deref() == Ok("1"),
        receiver,
    )
    .map_err(|_| ())?;
    let mut config = config::Config::new(path.join("config"));
    if env::var("BABILUS_TEST_DEVICE_PROFILE").as_deref() == Ok("vps-cpu") {
        config.device_profile = "vps-cpu".into();
    }
    Ok(Gateway {
        cloud: Arc::new(crate::cloud::Cloud::isolated(config.cpu_only())?),
        gpu_leases: Default::default(),
        gpu_shared: Arc::new(crate::gpu::Shared::new(
            vision_concurrency().map_err(|_| ())?,
        )),
        stores,
        logs: logs::isolated(&path)?,
        job_keys: keys().map_err(|_| ())?,
        outbound: Arc::new(outbound),
        bind: None,
        consumer_metrics: None,
        metrics: Arc::default(),
        config: Arc::new(config),
        admin_digest,
        console: if consumer {
            None
        } else {
            console(true).map_err(|_| ())?
        },
        require_identity: env::var("OPS_REQUIRE_TAILSCALE").as_deref() == Ok("true"),
        http: http().map_err(|_| ())?,
        workers: Workers::isolated(port).map_err(|_| ())?,
        direct_text: direct_text().map_err(|_| ())?,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn worker_origins_reject_ambiguous_destinations() {
        for raw in [
            "ftp://host",
            "http:host",
            "http:///host",
            "https://host/admin/..",
            "http://user:password@llm",
            "http://host/infer",
            "http://host?token=1",
            "http://host#x",
            "https://@host",
            "http://ho\tst",
        ] {
            assert!(origin(raw).is_none());
        }
        assert_eq!(
            origin("https://llm-service:8010/").as_deref(),
            Some("https://llm-service:8010")
        );
        assert!(Workers::isolated(53000).unwrap().url("attacker").is_none());
    }
    #[test]
    fn console_origins_need_https_or_loopback() {
        for raw in [
            "https://console.example.test",
            "https://console.example.test:8443,http://localhost:3091",
            "http://127.0.0.1:3091, http://[::1]:3091",
        ] {
            assert!(console_origins(raw).is_some(), "{raw}");
        }
        for raw in [
            "*",
            "null",
            "https://console.example.test/",
            "https://console.example.test:443",
            "https://Console.example.test",
            "http://console.example.test",
            "http://localhost.example.test",
            "http://100.64.0.1:3091",
            "https://a.example.test,",
        ] {
            assert!(console_origins(raw).is_none(), "{raw}");
        }
    }
    #[test]
    fn direct_text_accepts_only_the_managed_vllm_server() {
        let server = "http://vllm-llm:8000";
        for raw in [
            None,
            Some(""),
            Some("http://vllm-llm:8000/v1"),
            Some("http://vllm-llm:8000/v1/"),
        ] {
            assert!(check_vllm(raw, server).is_ok(), "{raw:?}");
        }
        for raw in [
            "http://other:8000/v1",
            "http://vllm-llm:9000/v1",
            "http://vllm-llm:8000/v2",
        ] {
            assert_eq!(check_vllm(Some(raw), server).unwrap_err().0, "VLLM_LLM_URL");
        }
    }
    #[test]
    fn require_explicit_database_and_credentials_for_tcp() {
        for url in [
            "postgresql://postgres/babilus",
            "postgresql://babilus:babilus@postgres/babilus",
            "postgresql://app:0123456789abcdef@postgres/babilus?sslmode=require",
        ] {
            assert!(database(url).is_err());
        }
        assert!(database("postgresql://pilot@/pilot?host=/tmp/socket").is_ok());
        assert!(database("postgresql://app:0123456789abcdef@postgres/babilus").is_ok());
    }
}
