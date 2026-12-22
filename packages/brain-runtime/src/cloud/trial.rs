//! One small synthetic request before a model may replace another. The trial also
//! finds the lowest reasoning setting the model accepts, so a replacement keeps
//! the latency and output budget of the route.
use super::{Text, call, stream, wire};
use crate::{Gateway, worker};
use futures_util::StreamExt;
use reqwest::{Response, StatusCode};
use serde_json::Value;
use std::time::Duration;
use tokio::time::Instant;

/// Below the console proxy's 60-second limit.
const BUDGET: Duration = Duration::from_secs(45);
const TOKENS: u64 = 1500;
const RESPONSE: usize = 1024 * 1024;
const PROMPT: &str = "Translate to English and output only the translation: Merhaba";
/// A 32 by 32 pixel white PNG.
const IMAGE: &str = "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAAJklEQVR42u3NMQ0AAAwDoPo33arYsQQMkB6LQCAQCAQCgUAg+BIMi1X0ptsIcT0AAAAASUVORK5CYII=";

#[derive(Clone, Copy)]
pub(crate) enum Kind {
    Text { stream: bool },
    Vision,
}

fn label(status: Option<StatusCode>) -> &'static str {
    match status.map(|s| s.as_u16()) {
        Some(400 | 422) => "rejected",
        Some(401 | 403) => "unauthorized",
        Some(404) => "not_found",
        _ => "unavailable",
    }
}

async fn document(response: Response) -> Result<Value, &'static str> {
    let data = worker::bounded(response, RESPONSE)
        .await
        .map_err(|_| "invalid_response")?;
    wire::document(&data).ok_or("invalid_response")
}

async fn streamed(provider: &str, response: Response) -> Result<(), &'static str> {
    let events = stream::events(provider.to_owned(), response.bytes_stream(), None);
    let mut events = std::pin::pin!(events);
    let mut content = false;
    while let Some(event) = events.next().await {
        match event.map_err(|()| "invalid_response")? {
            stream::Event::Delta { .. } => content = true,
            stream::Event::End { .. } if content => return Ok(()),
            stream::Event::End { .. } => break,
        }
    }
    Err("invalid_response")
}

/// Returns the accepted reasoning setting, or a stable label for the failure.
pub(crate) async fn run(
    app: &Gateway,
    provider: &str,
    model: &str,
    kind: Kind,
) -> Result<Option<&'static str>, &'static str> {
    let deadline = Instant::now() + BUDGET;
    let catalog = app
        .config
        .shared_yaml("providers.yaml")
        .await
        .map_err(|_| "unavailable")?;
    let spec = &catalog["providers"][provider];
    let input = Text {
        provider,
        model,
        prompt: PROMPT,
        messages: None,
        max_tokens: TOKENS,
    };
    let payload = match kind {
        Kind::Text { .. } => wire::payload(&input, false),
        Kind::Vision => wire::vision("Return the JSON object {\"ok\": true}.", IMAGE, "image/png"),
    };
    let send = async |body: &Value, stream, effort| {
        let remaining = deadline.saturating_duration_since(Instant::now());
        call(app, spec, provider, model, stream, remaining, body, effort).await
    };
    let efforts: &[Option<&'static str>] = match provider {
        "openai" => &[Some("none"), Some("low"), None],
        "anthropic" => &[Some("none"), None],
        "google" => &[Some("minimal"), None],
        _ => &[None],
    };
    let mut failure = "rejected";
    for &effort in efforts {
        let response = match send(&payload, false, effort).await {
            Ok(response) => response,
            Err(status) => {
                failure = label(status);
                // Only a rejected request can succeed with another setting.
                if failure == "rejected" {
                    continue;
                }
                break;
            }
        };
        let body = document(response).await?;
        let valid = match kind {
            Kind::Text { .. } => wire::completion(&input, &body).is_some(),
            Kind::Vision => wire::vision_text(&body)
                .and_then(|text| crate::worker_json::decode(text.as_bytes()))
                .is_some(),
        };
        if !valid {
            return Err("invalid_response");
        }
        if let Kind::Text { stream: true } = kind {
            let response = send(&wire::payload(&input, true), true, effort)
                .await
                .map_err(label)?;
            streamed(provider, response).await?;
        }
        return Ok(effort);
    }
    Err(failure)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn provider_errors_become_stable_labels() {
        for (status, expected) in [
            (400, "rejected"),
            (403, "unauthorized"),
            (404, "not_found"),
            (429, "unavailable"),
            (500, "unavailable"),
        ] {
            assert_eq!(label(StatusCode::from_u16(status).ok()), expected);
        }
        assert_eq!(label(None), "unavailable");
        assert!(IMAGE.starts_with("iVBOR"));
    }
}
