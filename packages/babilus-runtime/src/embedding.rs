//! Embeddings are accepted only for the configured local model and vector space.
use crate::{Error, Gateway, operations::provider_span};
use axum::{
    Json, Router,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    routing::post,
};
use serde::Deserialize;
use serde_json::{Map, Value, json};
use std::time::Duration;

pub fn routes() -> Router<Gateway> {
    Router::new().route("/v1/text/embed", post(embed))
}

#[derive(Deserialize)]
struct Input {
    tenant_id: String,
    input: String,
    #[serde(rename = "locale", default)]
    _locale: String,
    #[serde(rename = "options", default)]
    _options: Map<String, Value>,
}

fn unavailable() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "MODEL_UNAVAILABLE",
        "Embedding unavailable",
    )
}

#[derive(Deserialize, Default)]
#[serde(untagged)]
enum MissingOr<T> {
    Provided(T),
    // This variant is skipped for deserialization. Only an absent field may select it.
    #[default]
    #[serde(skip)]
    Missing,
}
impl<T: PartialEq> MissingOr<T> {
    fn agrees(&self, expected: &T) -> bool {
        match self {
            Self::Missing => true,
            Self::Provided(v) => v == expected,
        }
    }
}

// Typed fields keep explicit nulls, strings, bools and duplicate metadata distinct.
#[derive(Deserialize)]
struct Vector {
    embedding: Vec<f64>,
    #[serde(default)]
    model: MissingOr<String>,
    #[serde(default)]
    dimensions: MissingOr<usize>,
    #[serde(default)]
    source: MissingOr<String>,
    #[serde(default)]
    done: MissingOr<bool>,
    #[serde(default)]
    mock: MissingOr<bool>,
    #[serde(default)]
    status: MissingOr<String>,
    error: Option<Value>,
}

impl Vector {
    fn validated(self, model: &str, dimensions: usize) -> Result<Vec<f64>, Error> {
        if !self.model.agrees(&model.to_owned())
            || !self.dimensions.agrees(&dimensions)
            || !self.source.agrees(&"local".to_owned())
            || !self.done.agrees(&true)
            || !self.mock.agrees(&false)
            || self.error.is_some()
            || matches!(self.status,MissingOr::Provided(ref v) if v!="ok" && v!="completed")
            || self.embedding.len() != dimensions
            || !self.embedding.iter().all(|v| (*v as f32).is_finite())
            || !self.embedding.iter().any(|v| (*v as f32) != 0.0)
        {
            return Err(unavailable());
        }
        Ok(self.embedding)
    }
}

async fn infer(
    app: &Gateway,
    prompt: &str,
    model: &str,
    dimensions: usize,
) -> Result<Vec<f64>, Error> {
    let _span = provider_span();
    let mut response = app
        .http
        .post(format!(
            "{}/api/embeddings",
            app.workers.url("ollama").ok_or_else(unavailable)?
        ))
        .timeout(Duration::from_secs(60))
        .json(&json!({"model":model,"prompt":prompt}))
        .send()
        .await
        .map_err(|_| unavailable())?;
    if !response.status().is_success() {
        return Err(unavailable());
    }
    let mut data = Vec::new();
    while let Some(bytes) = response.chunk().await.map_err(|_| unavailable())? {
        if data.len() + bytes.len() > 1024 * 1024 {
            return Err(unavailable());
        }
        data.extend_from_slice(&bytes);
    }
    serde_json::from_slice::<Vector>(&data)
        .map_err(|_| unavailable())?
        .validated(model, dimensions)
}

async fn embed(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Input>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    let policy = app.stores.authenticate_app(&headers).await?;
    let Json(req) = body.map_err(|_| Error::invalid())?;
    let tenant = app
        .stores
        .guard(&policy, Some(&req.tenant_id), &["text", "text_embed"])
        .await?;
    app.config.require_local_engine()?;
    let text = req.input.trim();
    if text.is_empty() {
        return Err(Error::new(
            StatusCode::BAD_REQUEST,
            "INVALID_INPUT",
            "input required",
        ));
    }
    let model = app.config.embed_model.as_str();
    let dimensions = app.config.embed_dimensions;
    if dimensions == 0
        || model.is_empty()
        || model
            .split(':')
            .next()
            .is_some_and(|s| s.eq_ignore_ascii_case("mock"))
        || app.config.embed_mock
    {
        return Err(unavailable());
    }
    let prompt = text
        .char_indices()
        .nth(24_000)
        .map_or(text, |(i, _)| &text[..i]);
    let vector = infer(&app, prompt, model, dimensions).await?;
    app.stores.record_usage(&tenant, 0).await?;
    Ok(Json(
        json!({"source":"local","embedding":vector,"dimensions":dimensions,"model":model}),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn accepts_optional_metadata_and_rejects_invalid_float32_vectors() {
        let passes = |raw: &str| {
            serde_json::from_str::<Vector>(raw).is_ok_and(|v| v.validated("model", 2).is_ok())
        };
        assert!(passes(r#"{"embedding":[1,0]}"#));
        assert!(passes(
            r#"{"embedding":[-1,0],"model":"model","dimensions":2,"done":true,"status":"ok","error":null}"#
        ));
        for raw in [
            r#"{"embedding":[0,0]}"#,
            r#"{"embedding":[1e-100,0]}"#,
            r#"{"embedding":[1e90,0]}"#,
            r#"{"embedding":[0,true]}"#,
            r#"{"embedding":[1,0],"dimensions":null}"#,
            r#"{"embedding":[1,0],"model":"other"}"#,
            r#"{"embedding":[1,0],"mock":true}"#,
            r#"{"embedding":[1,0],"source":"cloud"}"#,
            r#"{"embedding":[1,0],"embedding":[1,0]}"#,
            r#"{"embedding":[1,2],"status":null}"#,
        ] {
            assert!(!passes(raw), "{raw}");
        }
    }

    fn vector(body: &str) -> Option<Vec<f64>> {
        serde_json::from_str::<Vector>(body)
            .ok()?
            .validated("test-model", 2)
            .ok()
    }

    #[test]
    fn invalid_vectors_and_contradictory_metadata_are_never_accepted() {
        for body in [
            r#"{"embedding":[]}"#,
            r#"{"embedding":[1]}"#,
            r#"{"embedding":[0,1,0]}"#,
            r#"{"embedding":[0,-0.0]}"#,
            r#"{"embedding":[1,true]}"#,
            r#"{"embedding":[1,"0.75"]}"#,
            r#"{"embedding":[1,null]}"#,
            r#"{"embedding":[1,1e999]}"#,
            r#"{"embedding":[1,1e100]}"#,
            r#"{"embedding":[1e-100,0]}"#,
            r#"{"embedding":[1,NaN]}"#,
            r#"{"embedding":[0,1],"mock":true}"#,
            r#"{"embedding":[0,1],"source":"mock"}"#,
            r#"{"embedding":[0,1],"model":"mock:test-model"}"#,
            r#"{"embedding":[0,1],"model":"other"}"#,
            r#"{"embedding":[0,1],"dimensions":3}"#,
            r#"{"embedding":[0,1],"error":"private-marker"}"#,
            r#"{"embedding":[0,1],"status":"failed"}"#,
            r#"{"embedding":[0,1],"done":false}"#,
            r#"{"embedding":null,"embedding":[1,0]}"#,
            r#"{"embedding":[0,1],"dimensions":null}"#,
            r#"{"embedding":[0,1],"mock":0}"#,
            r#"{"embedding":[0,1],"source":null}"#,
            r#"{"embedding":[0,1],"model":"other","model":"test-model"}"#,
        ] {
            assert_eq!(vector(body), None, "{body}");
        }
    }

    #[test]
    fn optional_model_metadata_must_describe_the_configured_space() {
        for body in [
            r#"{"embedding":[-0.75,1]}"#,
            r#"{"embedding":[-0.75,1],"source":"local","dimensions":2,"model":"test-model","done":true,"mock":false,"status":"completed"}"#,
        ] {
            assert_eq!(vector(body), Some(vec![-0.75, 1.0]));
        }
    }
}
