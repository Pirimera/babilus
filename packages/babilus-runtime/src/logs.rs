//! Read-only operational summaries over a dedicated local relay protocol.
use crate::{Error, Gateway};
use axum::{
    Json, Router,
    extract::{Path, Query, State, rejection::QueryRejection},
    http::{HeaderMap, StatusCode},
    response::{
        IntoResponse, Response,
        sse::{Event, Sse},
    },
    routing::get,
};
use reqwest::Client;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    io,
    os::unix::fs::FileTypeExt,
    path::{Component, PathBuf},
    time::Duration,
};
use tokio::time::timeout;

const SERVICES: [&str; 13] = [
    "face-service",
    "gateway",
    "image-gen-service",
    "job-consumer",
    "llm-service",
    "ocr-service",
    "ops-console",
    "postgres",
    "transform-service",
    "tts-service",
    "valkey",
    "video-service",
    "vlm-service",
];
const LIMIT: usize = 4 * 1024 * 1024;
const WAIT: Duration = Duration::from_secs(10);

pub fn isolated(root: &std::path::Path) -> Result<Option<Client>, ()> {
    if std::env::var("DOCKER_LOGS_ENABLED").as_deref() != Ok("true") {
        return Ok(None);
    }
    let socket = root.join("log-test.sock");
    if !socket
        .symlink_metadata()
        .map_err(|_| ())?
        .file_type()
        .is_socket()
    {
        return Err(());
    }
    client(socket)
}

pub fn service() -> Result<Option<Client>, ()> {
    let Some(dir) = std::env::var_os("HOST_LOG_RELAY_DIR") else {
        return Ok(None);
    };
    let mut socket = PathBuf::from(std::env::var_os("HOST_ROOT_PATH").ok_or(())?);
    if !socket.is_absolute() || dir.is_empty() {
        return Err(());
    }
    for part in std::path::Path::new(&dir).components() {
        let Component::Normal(name) = part else {
            return Err(());
        };
        socket.push(name);
        if socket.symlink_metadata().is_ok_and(|m| !m.is_dir()) {
            return Err(());
        }
    }
    socket.push("babilus-logs.sock");
    if socket
        .symlink_metadata()
        .is_ok_and(|m| !m.file_type().is_socket())
    {
        return Err(());
    }
    // The relay can start after the gateway. Never fall back to a Docker socket.
    client(socket)
}

fn client(socket: PathBuf) -> Result<Option<Client>, ()> {
    Client::builder()
        .unix_socket(socket)
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .map(Some)
        .map_err(|_| ())
}

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/admin/logs/services", get(services))
        .route("/v1/admin/logs/{service}", get(history))
        .route("/v1/admin/logs/{service}/stream", get(stream))
}

fn failed() -> Error {
    Error::new(
        StatusCode::BAD_GATEWAY,
        "DOCKER_API_ERROR",
        "Failed to read container logs",
    )
}
fn disabled() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "DOCKER_LOGS_UNAVAILABLE",
        "Container logs unavailable",
    )
}

async fn bounded(mut response: reqwest::Response) -> Result<Vec<u8>, Error> {
    let mut data = Vec::new();
    while let Some(chunk) = response.chunk().await.map_err(|_| failed())? {
        if data.len() + chunk.len() > LIMIT {
            return Err(failed());
        }
        data.extend_from_slice(&chunk);
    }
    Ok(data)
}

async fn catalog(client: &Client) -> Result<Value, Error> {
    let res = client
        .get("http://relay/catalog")
        .timeout(WAIT)
        .send()
        .await
        .map_err(|_| failed())?;
    if !res.status().is_success() {
        return Err(failed());
    }
    let data = crate::worker_json::decode(&bounded(res).await?).ok_or_else(failed)?;
    for (name, value) in data.as_object().ok_or_else(failed)? {
        let id = value.as_str().ok_or_else(failed)?;
        if !SERVICES.contains(&name.as_str())
            || id.len() != 64
            || !id.bytes().all(|c| c.is_ascii_hexdigit())
        {
            return Err(failed());
        }
    }
    Ok(data)
}

async fn services(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let fallback = |status: &str| {
        Json(
            json!({"services":SERVICES.map(|service|json!({"service":service,"status":status,"container_id":null}))}),
        )
    };
    let Some(client) = &app.logs else {
        return Ok(fallback("unavailable"));
    };
    let Ok(active) = catalog(client).await else {
        return Ok(fallback("docker_error"));
    };
    let mut rows = Vec::new();
    for service in SERVICES {
        let value = match active[service].as_str() {
            None => json!({"service":service,"status":"not_found","container_id":null}),
            Some(id) => {
                json!({"service":service,"status":"running","container_id":&id[..12],"name":service})
            }
        };
        rows.push(value);
    }
    Ok(Json(json!({"services":rows})))
}

#[derive(Deserialize)]
struct Options {
    tail: Option<u16>,
}
type Params = Result<Query<Options>, QueryRejection>;
struct Open {
    service: String,
    id: String,
    tail: u16,
    body: reqwest::Response,
}

async fn open(
    app: &Gateway,
    headers: &HeaderMap,
    service: &str,
    query: Params,
    follow: bool,
) -> Result<Open, Error> {
    app.admin(headers)?;
    let tail = query.map_err(|_| Error::invalid())?.tail.unwrap_or(100);
    if !(1..=500).contains(&tail) {
        return Err(Error::invalid());
    }
    let service = service.trim().to_ascii_lowercase();
    if !SERVICES.contains(&service.as_str()) {
        return Err(Error::new(
            StatusCode::NOT_FOUND,
            "SERVICE_NOT_ALLOWED",
            "Unknown service",
        ));
    }
    let client = app.logs.as_ref().ok_or_else(disabled)?;
    let active = catalog(client).await?;
    let id = active[&service].as_str().ok_or_else(|| {
        Error::new(
            StatusCode::NOT_FOUND,
            "CONTAINER_NOT_FOUND",
            "No running service container",
        )
    })?;
    let mode = if follow { "follow" } else { "history" };
    let req = client.get(format!("http://relay/{mode}/{service}/{id}/{tail}"));
    let body = timeout(WAIT, req.send())
        .await
        .map_err(|_| failed())?
        .map_err(|_| failed())?;
    if !body.status().is_success() {
        return Err(failed());
    }
    Ok(Open {
        service,
        id: id[..12].into(),
        tail,
        body,
    })
}

// Docker may split the eight-byte header or a UTF-8 code point across reads.
#[derive(Default)]
struct Decoder {
    pending: Vec<u8>,
    framed: Option<bool>,
}
impl Decoder {
    fn push(&mut self, bytes: &[u8], end: bool) -> Option<Vec<String>> {
        if self.pending.len() + bytes.len() > LIMIT {
            return None;
        }
        self.pending.extend_from_slice(bytes);
        if self.pending.is_empty() {
            return Some(Vec::new());
        }
        let framed = *self.framed.get_or_insert(matches!(self.pending[0], 1 | 2));
        let mut parts = Vec::new();
        let mut offset = 0;
        while offset < self.pending.len() {
            let remaining = &self.pending[offset..];
            let (skip, len) = if framed {
                if remaining.len() < 8 {
                    break;
                }
                if !matches!(remaining[0], 1 | 2) || remaining[1..4] != [0; 3] {
                    return None;
                }
                let len = u32::from_be_bytes(remaining[4..8].try_into().ok()?) as usize;
                if len > LIMIT - 8 {
                    return None;
                }
                (8, len)
            } else if let Some(i) = remaining.iter().position(|&c| c == b'\n') {
                (0, i + 1)
            } else if end {
                (0, remaining.len())
            } else {
                break;
            };
            if remaining.len() < skip + len {
                break;
            }
            parts.push(String::from_utf8_lossy(&remaining[skip..skip + len]).into_owned());
            offset += skip + len;
        }
        self.pending.drain(..offset);
        if end && !self.pending.is_empty() {
            return None;
        }
        Some(parts)
    }
}

async fn history(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(name): Path<String>,
    query: Params,
) -> Result<Json<Value>, Error> {
    let Open {
        service,
        id,
        tail,
        body,
    } = open(&app, &headers, &name, query, false).await?;
    let bytes = timeout(WAIT, bounded(body)).await.map_err(|_| failed())??;
    let text = Decoder::default()
        .push(&bytes, true)
        .ok_or_else(failed)?
        .concat();
    Ok(Json(
        json!({"service":service,"container_id":id,"tail":tail,"lines":text.lines().collect::<Vec<_>>()}),
    ))
}

async fn stream(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(name): Path<String>,
    query: Params,
) -> Result<Response, Error> {
    // Establish the upstream connection before committing a successful SSE response.
    let mut upstream = open(&app, &headers, &name, query, true).await?.body;
    let events = async_stream::try_stream! {
        let mut decoder=Decoder::default();
        loop{
            let chunk=upstream.chunk().await.map_err(|_|io::ErrorKind::ConnectionAborted)?;
            let parts=decoder.push(chunk.as_deref().unwrap_or_default(),chunk.is_none()).ok_or(io::ErrorKind::InvalidData)?;
            for part in parts{
                for line in part.lines().filter(|s|!s.is_empty()){
                    yield Event::default().data(json!({"line":line}).to_string());
                }
            }
            if chunk.is_none(){break;}
        }
    };
    fn typed(
        s: impl futures_util::Stream<Item = Result<Event, io::ErrorKind>> + Send + 'static,
    ) -> impl futures_util::Stream<Item = Result<Event, io::Error>> + Send {
        use futures_util::TryStreamExt;
        s.map_err(io::Error::from)
    }
    Ok(([("x-accel-buffering", "no")], Sse::new(typed(events))).into_response())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn split_frames_and_incomplete_stream() {
        let bytes = b"\x01\0\0\0\0\0\0\x03\xc3\xa7\n\x02\0\0\0\0\0\0\x01x";
        for i in 0..=bytes.len() {
            let mut d = Decoder::default();
            let mut lines = d.push(&bytes[..i], false).unwrap();
            lines.extend(d.push(&bytes[i..], true).unwrap());
            assert_eq!(lines, ["ç\n", "x"]);
        }
        assert!(Decoder::default().push(&bytes[..10], true).is_none());
        assert!(
            Decoder::default()
                .push(b"\x01\0\0\0\xff\xff\xff\xff", false)
                .is_none()
        );
    }
}
