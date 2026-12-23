//! Private text endpoint bound to an operator-supplied IP, TLS identity and trust root.
use crate::{StartupError, text::Target};
use base64::{Engine, engine::general_purpose::STANDARD};
use reqwest::{Certificate, Client, Response, header, redirect};
use serde_json::Value;
use std::{env, net::Ipv4Addr, time::Duration};

pub(crate) const RESPONSE_LIMIT: usize = 4 * 1024 * 1024;
const INVALID: StartupError = StartupError("private model registration");

pub(crate) struct Remote {
    id: String,
    model: String,
    url: String,
    client: Client,
    auth: header::HeaderValue,
}

fn valid_dns(host: &str) -> bool {
    host.len() <= 253
        && host.contains('.')
        && host
            .rsplit('.')
            .next()
            .is_some_and(|s| s.bytes().all(|b| b.is_ascii_lowercase()))
        && host.split('.').all(|s| {
            (1..=63).contains(&s.len())
                && !s.starts_with('-')
                && !s.ends_with('-')
                && s.bytes()
                    .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
        })
}

impl Remote {
    pub(super) fn load(cpu: bool, isolated: bool) -> Result<Option<Self>, StartupError> {
        let fields = ["ID", "MODEL", "HOST", "IP", "PORT", "CA_DER", "TOKEN"];
        if env::var("BABILUS_DEPLOYMENT_PROFILE").as_deref() != Ok("cpu-remote") {
            if fields
                .iter()
                .any(|k| env::var_os(format!("BABILUS_REMOTE_{k}")).is_some())
            {
                return Err(INVALID);
            }
            return Ok(None);
        }
        let read = |key: &str| env::var(format!("BABILUS_REMOTE_{key}")).map_err(|_| INVALID);
        let id = read("ID")?;
        let model = read("MODEL")?;
        let host = read("HOST")?;
        let ip: Ipv4Addr = read("IP")?.parse().map_err(|_| INVALID)?;
        let raw_port = read("PORT")?;
        let port: u16 = raw_port.parse().map_err(|_| INVALID)?;
        let token = read("TOKEN")?;
        if !cpu
            || !valid_dns(&host)
            || port == 0
            || port.to_string() != raw_port
            || !(ip.is_private() || (ip == Ipv4Addr::LOCALHOST && port >= 1024))
            || (isolated && (ip != Ipv4Addr::LOCALHOST || token != "synthetic-remote-token"))
            || !id.starts_with(|c: char| c.is_ascii_lowercase())
            || id.len() > 63
            || !id
                .bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b"_-".contains(&b))
            || !model.starts_with(|c: char| c.is_ascii_alphanumeric())
            || model.len() > 128
            || !model
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"_./:-".contains(&b))
            || !(16..=4096).contains(&token.len())
            || !token
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._~+/=-".contains(&b))
        {
            return Err(INVALID);
        }
        let der = STANDARD.decode(read("CA_DER")?).map_err(|_| INVALID)?;
        let ca = Certificate::from_der(&der).map_err(|_| INVALID)?;
        let client = Client::builder()
            .https_only(true)
            .no_proxy()
            .redirect(redirect::Policy::none())
            .tls_certs_only([ca])
            .resolve(&host, (ip, port).into())
            .build()
            .map_err(|_| INVALID)?;
        let mut auth =
            header::HeaderValue::from_str(&format!("Bearer {token}")).map_err(|_| INVALID)?;
        auth.set_sensitive(true);
        Ok(Some(Self {
            id,
            model,
            url: format!("https://{host}:{port}/v1/chat/completions"),
            client,
            auth,
        }))
    }

    pub(crate) fn target(&self, task: &str, policy: &Value) -> Option<Target> {
        let grants = &policy["cloud_fallback"];
        let grant = &grants["remote"];
        let slots = &policy["task_overrides"][task];
        (grants["enabled"] == true
            && grants["allow_text"] == true
            && grant["endpoint"] == self.id
            && grant["model"] == self.model
            && grant["tasks"].as_array()?.iter().any(|entry| entry == task)
            && slots.get("primary").is_none()
            && slots.get("fallback").is_none())
        .then(|| Target {
            source: "device.profile",
            model: self.model.clone(),
            slot: "primary",
            provider: "remote".into(),
            ollama_model: None,
        })
    }

    pub(super) async fn send(
        &self,
        input: &super::Text<'_>,
        body: &Value,
        stream: bool,
        remaining: Duration,
    ) -> Result<Response, ()> {
        let bytes = serde_json::to_vec(body).map_err(|_| ())?;
        if input.provider != "remote"
            || input.model != self.model
            || bytes.len() > 1024 * 1024
            || remaining.is_zero()
        {
            return Err(());
        }
        let media = if stream {
            "text/event-stream"
        } else {
            "application/json"
        };
        let response = self
            .client
            .post(&self.url)
            .header(header::AUTHORIZATION, self.auth.clone())
            .header(header::ACCEPT_ENCODING, "identity")
            .header(header::ACCEPT, media)
            .header(header::CONTENT_TYPE, "application/json")
            .body(bytes)
            .timeout(remaining.min(Duration::from_secs(60)))
            .send()
            .await
            .map_err(|_| ())?;
        let kind = response
            .headers()
            .get(header::CONTENT_TYPE)
            .and_then(|v| v.to_str().ok())
            .and_then(|v| v.split(';').next());
        if response.status() != 200
            || !kind.is_some_and(|v| v.trim().eq_ignore_ascii_case(media))
            || response
                .headers()
                .get_all(header::CONTENT_ENCODING)
                .iter()
                .any(|v| !v.as_bytes().eq_ignore_ascii_case(b"identity"))
        {
            return Err(());
        }
        Ok(response)
    }
}
