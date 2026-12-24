//! Non-streaming worker transport. The caller's deadline includes admission,
//! receiving the entire bounded response and validating the result.
use crate::Gateway;
use axum::http::header;
use reqwest::Response;
use serde::Serialize;
use std::time::Duration;

const MAX_RESPONSE: usize = 24 * 1024 * 1024;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub(crate) enum Failure {
    #[serde(rename = "PROVIDER_UNAVAILABLE")]
    Unavailable,
    #[serde(rename = "WORKER_FAILED")]
    Failed,
    #[serde(rename = "INVALID_RESPONSE")]
    Invalid,
}

pub(crate) fn encoded(response: &Response) -> bool {
    response
        .headers()
        .get_all(header::CONTENT_ENCODING)
        .iter()
        .any(|v| !v.as_bytes().eq_ignore_ascii_case(b"identity"))
}

pub(crate) async fn bounded(mut response: Response, limit: usize) -> Result<Vec<u8>, Failure> {
    if response.content_length().is_some_and(|n| n > limit as u64) || encoded(&response) {
        return Err(Failure::Invalid);
    }
    let mut bytes = Vec::new();
    while let Some(chunk) = response.chunk().await.map_err(|_| Failure::Unavailable)? {
        if chunk.len() > limit - bytes.len() {
            return Err(Failure::Invalid);
        }
        bytes.extend_from_slice(&chunk);
    }
    Ok(bytes)
}

pub(crate) async fn infer(
    app: &Gateway,
    service: &str,
    payload: &impl Serialize,
    budget: Duration,
) -> Result<Vec<u8>, Failure> {
    let worker = app.workers.url(service).ok_or(Failure::Unavailable)?;
    let mut permit = crate::gpu::acquire(app, service, budget)
        .await
        .map_err(|_| Failure::Unavailable)?;
    let request = app
        .http
        .post(format!("{worker}/infer"))
        .header(header::ACCEPT_ENCODING, "identity")
        .json(payload)
        .send();
    let response = permit
        .run(request)
        .await
        .map_err(|_| Failure::Unavailable)?
        .map_err(|_| Failure::Unavailable)?;
    if !response.status().is_success() {
        return Err(Failure::Unavailable);
    }
    permit
        .run(bounded(response, MAX_RESPONSE))
        .await
        .map_err(|_| Failure::Unavailable)?
}
