//! Platform defaults are revisioned configuration, separate from tenant voice records.
use crate::{
    Error, Gateway,
    config_write::{self, Revision, Snapshot, unavailable},
    platform::audit,
    voices,
};
use axum::{
    Json, Router,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    routing::get,
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::HashSet;
use uuid::Uuid;
use yaml_serde::Value as Yaml;

const FILE: &str = "voices/default.yaml";
const LOCALES: [&str; 3] = ["tr", "en", "ar"];

pub fn routes() -> Router<Gateway> {
    Router::new().route("/v1/admin/voice/catalog", get(get_catalog).put(replace))
}

#[derive(Deserialize)]
struct Profile {
    id: Option<String>,
    name: String,
    #[serde(default = "voices::default_locale")]
    locale: String,
    description: Option<String>,
}

#[derive(Deserialize)]
struct Update {
    revision: Revision,
    profiles: Vec<Profile>,
}

fn invalid() -> Error {
    Error::new(
        StatusCode::BAD_REQUEST,
        "INVALID_VOICE_CATALOG",
        "Invalid voice catalog",
    )
}

fn normalize(profiles: Vec<Profile>, assign: bool) -> Result<Vec<Value>, Error> {
    let mut seen = HashSet::new();
    profiles
        .into_iter()
        .map(|item| {
            let mut id = item.id.as_deref().unwrap_or_default().trim().to_owned();
            if id.is_empty() && assign {
                id = format!("vd_{}", &Uuid::new_v4().simple().to_string()[..12]);
            }
            let name = item.name.trim();
            let description = item.description.as_deref().unwrap_or_default().trim();
            let locale = item
                .locale
                .trim()
                .split('-')
                .next()
                .unwrap_or_default()
                .to_ascii_lowercase();
            if id.is_empty()
                || id.chars().count() > 64
                || !seen.insert(id.clone())
                || name.is_empty()
                || name.chars().count() > 120
                || !LOCALES.contains(&locale.as_str())
                || description.chars().count() > 500
            {
                return Err(invalid());
            }
            Ok(json!({"id":id,"name":name,"locale":locale,"description":description}))
        })
        .collect()
}

fn validated(document: &Yaml) -> Result<(i64, Vec<Value>), Error> {
    let version = match document.get("version") {
        None => 1,
        Some(value) => value.as_i64().ok_or_else(invalid)?,
    };
    let data = match document.get("profiles") {
        None => Vec::new(),
        Some(value) => {
            let raw = serde_json::to_value(value).map_err(|_| invalid())?;
            serde_json::from_value(raw).map_err(|_| invalid())?
        }
    };
    Ok((version, normalize(data, false)?))
}

fn response(snapshot: Snapshot) -> Result<Json<Value>, Error> {
    let (version, profiles) = validated(&snapshot.document).map_err(|_| unavailable())?;
    Ok(Json(json!({"revision":snapshot.revision,"version":version,
        "supported_locales":LOCALES,"profiles":profiles})))
}

async fn get_catalog(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    response(config_write::read(&app, FILE).await?)
}

async fn replace(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Update>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let Json(edit) = body.map_err(|_| Error::invalid())?;
    if edit.profiles.iter().any(|p| p.name.trim().is_empty()) {
        return Err(Error::invalid());
    }
    let count = edit.profiles.len();
    let saved = config_write::update(
        &app,
        FILE,
        edit.revision,
        move |doc| {
            if doc.get("version").is_none() {
                doc["version"] = Yaml::from(1);
            }
            doc["profiles"] =
                yaml_serde::to_value(normalize(edit.profiles, true)?).map_err(|_| invalid())?;
            Ok(())
        },
        |doc| validated(doc).map(|_| ()),
    )
    .await?;
    config_write::invalidate(&app, "voice").await;
    audit(
        &app,
        &headers,
        "voice.catalog.update",
        Some("__platform__"),
        json!({"profile_count":count}),
    )
    .await?;
    response(saved)
}
