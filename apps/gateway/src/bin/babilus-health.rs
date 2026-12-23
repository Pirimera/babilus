//! Local liveness and readiness probes for the runtime images.
//! No credentials, proxy, service discovery, or external destinations.
use reqwest::{Client, StatusCode, redirect::Policy};
use serde_json::Value;
use std::{env, process::ExitCode, time::Duration};

const LIMIT: usize = 16 * 1024;

#[derive(Clone, Copy)]
enum Probe {
    Health,
    Ready,
}

impl Probe {
    fn path(self) -> &'static str {
        match self {
            Self::Health => "health",
            Self::Ready => "ready",
        }
    }

    fn valid(self, bytes: &[u8]) -> bool {
        serde_json::from_slice::<Value>(bytes).is_ok_and(|value| match self {
            Self::Health => value["status"] == "ok",
            Self::Ready => value["ready"] == true,
        })
    }

    async fn run(self, port: u16) -> Result<bool, reqwest::Error> {
        let mut response = Client::builder()
            .no_proxy()
            .redirect(Policy::none())
            .timeout(Duration::from_secs(3))
            .build()?
            .get(format!("http://127.0.0.1:{port}/{}", self.path()))
            .send()
            .await?;
        if response.status() != StatusCode::OK {
            return Ok(false);
        }
        let mut bytes = Vec::new();
        while let Some(chunk) = response.chunk().await? {
            if bytes.len() + chunk.len() > LIMIT {
                return Ok(false);
            }
            bytes.extend_from_slice(&chunk);
        }
        Ok(self.valid(&bytes))
    }
}

fn parameters() -> Option<(Probe, u16)> {
    let mut args = env::args().skip(1);
    let (key, default) = match args.next()?.as_str() {
        "gateway" => ("BABILUS_BIND_PORT", 3080),
        "consumer" => ("JOB_METRICS_PORT", 3081),
        _ => return None,
    };
    let probe = match args.next().as_deref() {
        None => Probe::Health,
        Some("--ready") => Probe::Ready,
        _ => return None,
    };
    let port = match env::var(key) {
        Ok(value) => value.parse().ok()?,
        Err(env::VarError::NotPresent) => default,
        Err(_) => return None,
    };
    (port != 0 && args.next().is_none()).then_some((probe, port))
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> ExitCode {
    let Some((probe, port)) = parameters() else {
        eprintln!("Usage: babilus-health <gateway|consumer> [--ready]");
        return ExitCode::from(2);
    };
    if probe.run(port).await.unwrap_or(false) {
        ExitCode::SUCCESS
    } else {
        ExitCode::FAILURE
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn readiness_requires_an_explicit_boolean_even_on_http_success() {
        assert!(Probe::Ready.valid(br#"{"ready":true}"#));
        for body in [
            r#"{"ready":false}"#,
            r#"{"ready":"true"}"#,
            r#"{"status":"ok"}"#,
            "{}",
            "",
        ] {
            assert!(!Probe::Ready.valid(body.as_bytes()));
        }
    }

    #[test]
    fn liveness_requires_ok() {
        assert!(Probe::Health.valid(br#"{"status":"ok"}"#));
        assert!(!Probe::Health.valid(br#"{"status":"down"}"#));
        assert!(!Probe::Health.valid(br#"{"ready":true}"#));
    }
}
