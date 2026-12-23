//! Cloud adapters receive only the rendered text or selected vision input.
//! The operator catalog cannot redirect a credential to a different authority.
pub(crate) mod listing;
pub(crate) mod notices;
pub(crate) mod remote;
pub(crate) mod series;
pub(crate) mod stream;
pub(crate) mod trial;
pub(crate) mod wire;

use crate::{
    Gateway, StartupError,
    worker::{self, Failure},
};
use reqwest::{
    Response, StatusCode,
    header::{self, HeaderValue},
};
use serde_json::Value;
use std::{collections::BTreeMap, env, time::Duration};

// Trust anchors, independent of the mutable provider catalog. Each credential
// is bound to one vendor, one environment variable and one HTTPS base.
const PROVIDERS: [(&str, &str, &str); 7] = [
    ("openai", "OPENAI_API_KEY", "https://api.openai.com/v1"),
    (
        "anthropic",
        "ANTHROPIC_API_KEY",
        "https://api.anthropic.com",
    ),
    (
        "google",
        "GOOGLE_API_KEY",
        "https://generativelanguage.googleapis.com",
    ),
    ("deepseek", "DEEPSEEK_API_KEY", "https://api.deepseek.com"),
    ("zai", "ZAI_API_KEY", "https://api.z.ai/api/paas/v4"),
    ("meta", "META_API_KEY", "https://api.llama.com/v1"),
    ("moonshot", "MOONSHOT_API_KEY", "https://api.moonshot.ai/v1"),
];

struct Endpoint {
    key_name: &'static str,
    original: &'static str,
    base: String,
    header: &'static str,
    credential: HeaderValue,
    /// Public deprecation page. It never receives the credential.
    notices: Option<String>,
}

impl Endpoint {
    fn matches(&self, definition: &Value) -> bool {
        definition["tier"] == "cloud"
            && definition["api_key_env"] == self.key_name
            && definition["base_url"].as_str().is_some_and(|url| {
                let base = url.trim_end_matches('/');
                base == self.original || base == self.base
            })
    }
}

#[derive(Default)]
pub(crate) struct Cloud {
    endpoints: BTreeMap<&'static str, Endpoint>,
    pub(crate) remote: Option<remote::Remote>,
    /// Public model hub. A private remote profile never contacts it.
    pub(crate) hub: Option<String>,
}

impl Cloud {
    pub(crate) fn preflight(&self, providers: &Value) -> Result<(), StartupError> {
        if self
            .endpoints
            .iter()
            .all(|(id, endpoint)| endpoint.matches(&providers[*id]))
        {
            Ok(())
        } else {
            Err(StartupError("cloud provider catalog"))
        }
    }

    pub(crate) fn service(cpu: bool) -> Result<Self, StartupError> {
        if let Some(remote) = remote::Remote::load(cpu, false)? {
            return Ok(Self {
                remote: Some(remote),
                ..Self::default()
            });
        }
        Self::load(None, |key| match env::var(key) {
            Ok(s) => Ok(s),
            Err(env::VarError::NotPresent) => Ok(String::new()),
            Err(_) => Err(StartupError(key)),
        })
    }

    pub(crate) fn isolated(cpu: bool) -> Result<Self, ()> {
        if let Some(remote) = remote::Remote::load(cpu, true).map_err(|_| ())? {
            return Ok(Self {
                remote: Some(remote),
                ..Self::default()
            });
        }
        let port = match env::var("BABILUS_TEST_CLOUD_PORT") {
            Err(env::VarError::NotPresent) => return Ok(Self::default()),
            Ok(s) => s.parse::<u16>().ok().filter(|p| *p >= 32768).ok_or(())?,
            _ => return Err(()),
        };
        // Never read a real provider key, including in a fixture with a copied catalog.
        Self::load(Some(port), |_| unreachable!()).map_err(|_| ())
    }

    fn load(
        port: Option<u16>,
        read: impl Fn(&'static str) -> Result<String, StartupError>,
    ) -> Result<Self, StartupError> {
        let mut endpoints = BTreeMap::new();
        for (provider, key_name, original) in PROVIDERS {
            let (base, key) = match port {
                Some(port) => (
                    format!("http://127.0.0.1:{port}/{provider}"),
                    format!("fixture-{provider}"),
                ),
                None => (original.to_owned(), read(key_name)?),
            };
            if key.trim().is_empty() {
                continue;
            }
            if !key.bytes().all(|b| b.is_ascii_graphic()) {
                return Err(StartupError(key_name));
            }
            let (header, auth) = match provider {
                "google" => ("x-goog-api-key", key),
                "anthropic" => ("x-api-key", key),
                _ => ("authorization", format!("Bearer {key}")),
            };
            let mut credential =
                HeaderValue::from_str(&auth).map_err(|_| StartupError(key_name))?;
            credential.set_sensitive(true);
            let notices = notices::PAGES
                .iter()
                .find(|(id, _)| *id == provider)
                .map(|(_, page)| match port {
                    Some(_) => format!("{base}/deprecations"),
                    None => (*page).to_owned(),
                });
            endpoints.insert(
                provider,
                Endpoint {
                    key_name,
                    original,
                    base,
                    header,
                    credential,
                    notices,
                },
            );
        }
        Ok(Self {
            endpoints,
            remote: None,
            hub: Some(port.map_or_else(
                || crate::hub::ORIGIN.to_owned(),
                |port| format!("http://127.0.0.1:{port}/hub"),
            )),
        })
    }

    pub(crate) fn configured(&self, provider: &str) -> bool {
        self.endpoints.contains_key(provider) || (provider == "remote" && self.remote.is_some())
    }

    /// Fixed vendors with a credential. A private remote endpoint is not one.
    pub(crate) fn vendors(&self) -> Vec<&'static str> {
        self.endpoints.keys().copied().collect()
    }

    fn notices(&self, provider: &str) -> Option<&str> {
        self.endpoints.get(provider)?.notices.as_deref()
    }

    pub(crate) fn status(&self, provider: &str) -> &'static str {
        if self.configured(provider) {
            "configured"
        } else {
            "missing"
        }
    }
}

pub(crate) struct Text<'a> {
    pub provider: &'a str,
    pub model: &'a str,
    pub prompt: &'a str,
    pub messages: Option<&'a Value>,
    pub max_tokens: u64,
}

pub(crate) struct Completion {
    pub output: String,
    pub model: String,
    pub usage: Value,
}

fn request(
    client: &reqwest::Client,
    endpoint: &Endpoint,
    provider: &str,
    model: &str,
    stream: bool,
) -> Result<reqwest::RequestBuilder, ()> {
    // A Gemini model name is one path segment. Reject escapes, delimiters and
    // traversal instead of allowing it to change the operation or query.
    let path = match provider {
        "google" => {
            if model.is_empty()
                || matches!(model, "." | "..")
                || !model
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
            {
                return Err(());
            }
            let op = if stream {
                "streamGenerateContent?alt=sse"
            } else {
                "generateContent"
            };
            format!("/v1beta/models/{model}:{op}")
        }
        "anthropic" => "/v1/messages".into(),
        _ => "/chat/completions".into(),
    };
    let mut post = client
        .post(format!("{}{path}", endpoint.base))
        .header(endpoint.header, endpoint.credential.clone())
        .header(header::ACCEPT_ENCODING, "identity");
    if provider == "anthropic" {
        post = post.header("anthropic-version", "2023-06-01");
    }
    if stream {
        post = post.header(header::ACCEPT, "text/event-stream");
    }
    Ok(post)
}

async fn post(
    app: &Gateway,
    provider: &str,
    model: &str,
    stream: bool,
    remaining: Duration,
    payload: &Value,
) -> Result<Response, ()> {
    let catalog = app
        .config
        .shared_yaml("providers.yaml")
        .await
        .map_err(|_| ())?;
    let spec = &catalog["providers"][provider];
    let effort = spec["models"][model]["effort"].as_str();
    call(
        app, spec, provider, model, stream, remaining, payload, effort,
    )
    .await
    .map_err(|_| ())
}

/// The status is present only when the provider itself answered with an error.
#[allow(clippy::too_many_arguments)]
async fn call(
    app: &Gateway,
    spec: &Value,
    provider: &str,
    model: &str,
    stream: bool,
    remaining: Duration,
    payload: &Value,
    effort: Option<&str>,
) -> Result<Response, Option<StatusCode>> {
    if remaining.is_zero() {
        return Err(None);
    }
    let endpoint = app
        .cloud
        .endpoints
        .get(provider)
        .filter(|e| e.matches(spec))
        .ok_or(None)?;
    let mut body = payload.clone();
    wire::tune(provider, &mut body, effort);
    // The runtime HTTP client disables both proxies and redirects.
    let response = request(&app.http, endpoint, provider, model, stream)
        .map_err(|()| None)?
        .timeout(remaining)
        .json(&body)
        .send()
        .await
        .map_err(|_| None)?;
    if !response.status().is_success() {
        return Err(Some(response.status()));
    }
    if response
        .headers()
        .get_all(header::CONTENT_ENCODING)
        .iter()
        .any(|v| !v.as_bytes().eq_ignore_ascii_case(b"identity"))
    {
        return Err(None);
    }
    Ok(response)
}

pub(crate) async fn send(
    app: &Gateway,
    input: &Text<'_>,
    stream: bool,
    remaining: Duration,
) -> Result<Response, ()> {
    let body = wire::payload(input, stream);
    if let Some(remote) = &app.cloud.remote {
        return remote.send(input, &body, stream, remaining).await;
    }
    post(app, input.provider, input.model, stream, remaining, &body).await
}

pub(crate) async fn complete(
    app: &Gateway,
    input: &Text<'_>,
    remaining: Duration,
) -> Result<Completion, ()> {
    let response = send(app, input, false, remaining).await?;
    let limit = if input.provider == "remote" {
        remote::RESPONSE_LIMIT
    } else {
        24 * 1024 * 1024
    };
    let data = worker::bounded(response, limit).await.map_err(|_| ())?;
    let body = wire::document(&data).ok_or(())?;
    if input.provider == "remote"
        && (body["model"] != input.model
            || body["choices"].as_array().is_none_or(|c| c.len() != 1)
            || !matches!(
                body["choices"][0]["finish_reason"].as_str(),
                Some("stop" | "length")
            ))
    {
        return Err(());
    }
    wire::completion(input, &body).ok_or(())
}

pub(crate) async fn vision(
    app: &Gateway,
    model: &str,
    instruction: &str,
    image_b64: &str,
    mime_type: &str,
    remaining: Duration,
) -> Result<String, Failure> {
    let payload = wire::vision(instruction, image_b64, mime_type);
    let response = post(
        app,
        "google",
        model,
        false,
        remaining.min(Duration::from_secs(90)),
        &payload,
    )
    .await
    .map_err(|_| Failure::Unavailable)?;
    let data = worker::bounded(response, 1024 * 1024).await?;
    let body = wire::document(&data).ok_or(Failure::Invalid)?;
    wire::vision_text(&body).ok_or(Failure::Invalid)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn service_fixture() -> Cloud {
        Cloud::load(None, |_| Ok("synthetic".into())).unwrap()
    }

    #[test]
    fn configured_credentials_are_bound_to_one_vendor_and_one_authority() {
        let cloud = service_fixture();
        let mut providers = json!({});
        for (id, key, base) in PROVIDERS {
            providers[id] = json!({"tier":"cloud","api_key_env":key,"base_url":base});
        }
        assert!(cloud.preflight(&providers).is_ok());
        for (field, changed) in [
            ("api_key_env", "OPENAI_API_KEY"),
            ("tier", "local"),
            ("base_url", "http://127.0.0.1:40000/google"),
            (
                "base_url",
                "https://generativelanguage.googleapis.com.example.invalid",
            ),
            (
                "base_url",
                "https://generativelanguage.googleapis.com@untrusted.invalid",
            ),
            ("base_url", "https://generativelanguage.googleapis.com/v1"),
        ] {
            let mut candidate = providers.clone();
            candidate["google"][field] = json!(changed);
            assert!(cloud.preflight(&candidate).is_err());
        }
        assert!(cloud.preflight(&json!({})).is_err());
        let missing = Cloud::load(None, |_| Ok(" ".into())).unwrap();
        assert_eq!(missing.status("google"), "missing");
        assert!(missing.preflight(&json!({})).is_ok());
        assert!(Cloud::load(None, |_| Ok("injected\r\nkey".into())).is_err());
    }

    #[test]
    fn isolated_adapter_never_reads_platform_keys_or_connects_to_catalog_hosts() {
        let cloud = Cloud::load(Some(40000), |_| panic!("credential lookup")).unwrap();
        let client = reqwest::Client::builder().no_proxy().build().unwrap();
        for (id, key, base) in PROVIDERS {
            let endpoint = &cloud.endpoints[id];
            for allowed in [base, endpoint.base.as_str()] {
                assert!(
                    endpoint.matches(&json!({"tier":"cloud","api_key_env":key,"base_url":allowed}))
                );
            }
            assert!(!endpoint.matches(&json!({"tier":"cloud","api_key_env":key,"base_url":"http://127.0.0.1:40001/google"})));
            let call = request(&client, endpoint, id, "alias", true)
                .unwrap()
                .build()
                .unwrap();
            assert_eq!(call.url().host_str(), Some("127.0.0.1"));
            assert_eq!(call.url().port(), Some(40000));
            assert_eq!(call.headers()[header::ACCEPT], "text/event-stream");
            let (name, expected, suffix) = match id {
                "anthropic" => {
                    assert_eq!(call.headers()["anthropic-version"], "2023-06-01");
                    ("x-api-key", format!("fixture-{id}"), "v1/messages")
                }
                "google" => {
                    assert_eq!(call.url().query(), Some("alt=sse"));
                    (
                        "x-goog-api-key",
                        format!("fixture-{id}"),
                        "v1beta/models/alias:streamGenerateContent",
                    )
                }
                _ => (
                    "authorization",
                    format!("Bearer fixture-{id}"),
                    "chat/completions",
                ),
            };
            assert_eq!(call.url().path(), format!("/{id}/{suffix}"));
            assert!(call.headers()[name].is_sensitive());
            assert_eq!(call.headers()[name], expected);
            assert!(!format!("{call:?}").contains("fixture-"));
        }
    }

    #[test]
    fn gemini_model_is_exactly_one_path_segment() {
        let client = reqwest::Client::builder().no_proxy().build().unwrap();
        let cloud = service_fixture();
        for name in [
            "",
            "..",
            "../../other",
            "%2f",
            "a\\b",
            "a:b",
            "name?operation",
            "model#fragment",
        ] {
            assert!(request(&client, &cloud.endpoints["google"], "google", name, false).is_err());
        }
    }
}
