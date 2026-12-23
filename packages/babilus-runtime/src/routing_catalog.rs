//! Platform routing snapshots and dry-run policy previews.
mod preview;
mod validation;

use crate::{
    Error, Gateway,
    config_write::{self, Revision, Snapshot, unavailable},
    platform::audit,
};
use axum::{
    Json, Router,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    routing::{get, post},
};
use serde::Deserialize;
use serde_json::{Map, Value, json};
use std::collections::BTreeMap;
use yaml_serde::Value as Yaml;

pub(crate) const FILE: &str = "models/routing.yaml";

pub(crate) const TEXT_TASKS: [&str; 6] = [
    "chat_completions",
    "content_enrich",
    "text_generate",
    "text_rewrite",
    "text_summarize",
    "text_translate",
];

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/admin/routing/catalog", get(get_catalog).put(update))
        .route("/v1/admin/routing/effective", get(preview::effective))
        .route("/v1/admin/routing/validate", post(preview::check))
}

fn invalid() -> Error {
    Error::new(
        StatusCode::BAD_REQUEST,
        "INVALID_ROUTING",
        "Invalid routing configuration",
    )
}

#[derive(Clone)]
pub(crate) struct Settings {
    profile_id: String,
    profiles: Value,
    defaults: Value,
    registry: Value,
    providers: Value,
    jobs: Value,
    groups: Value,
}

fn entries(value: &Value) -> impl Iterator<Item = (&str, &Value)> {
    value
        .as_object()
        .into_iter()
        .flatten()
        .map(|(k, v)| (k.as_str(), v))
}

pub(crate) fn local_provider<'a>(providers: &'a Value, capability: &str) -> Option<&'a str> {
    let mut matches = entries(providers).filter(|(_, provider)| {
        provider["tier"] == "local"
            && provider["capabilities"]
                .as_array()
                .is_some_and(|list| list.iter().any(|item| item == capability))
    });
    let (name, _) = matches.next()?;
    matches.next().is_none().then_some(name)
}

pub(crate) async fn preflight(app: &Gateway) -> Result<(), Error> {
    let settings = Settings::load(app).await?;
    settings.validate(&app.config.ordered_yaml(FILE).await?)
}

/// Catalogs a routing candidate must agree with.
pub(crate) async fn references(app: &Gateway) -> Result<Settings, Error> {
    Settings::load(app).await
}

impl Settings {
    async fn load(app: &Gateway) -> Result<Self, Error> {
        let cfg = &app.config;
        let (mut devices, mut models, mut registry, mut catalog, mut gpu) = tokio::try_join!(
            cfg.yaml("device-profiles.yaml"),
            cfg.yaml("models/defaults.yaml"),
            cfg.yaml("models/registry.yaml"),
            cfg.yaml("providers.yaml"),
            cfg.yaml("models/gpu.yaml"),
        )?;
        Ok(Self {
            profile_id: cfg.device_profile.clone(),
            profiles: devices["profiles"].take(),
            defaults: models["models"].take(),
            registry: registry["registry"].take(),
            providers: catalog["providers"].take(),
            jobs: catalog["job_routing"].take(),
            groups: gpu["gpu_mutex_groups"].take(),
        })
    }

    fn profile(&self) -> Value {
        let mut profile = self.profiles[&self.profile_id].clone();
        let mut models = profile["models"].as_object().cloned().unwrap_or_default();
        for (key, family, slot) in [
            ("llm", "llm", "production"),
            ("llm_fast", "llm", "fast"),
            ("vlm", "vlm", "production"),
            ("ocr", "ocr", "production"),
            ("image_gen", "image_gen", "production"),
            ("image_gen_quality", "image_gen", "quality"),
            ("tts", "tts", "production"),
            ("face", "face", "production"),
        ] {
            models
                .entry(key)
                .or_insert_with(|| self.defaults[family][slot].clone());
        }
        profile["models"] = Value::Object(models);
        profile
    }

    fn speech(&self) -> Option<(&str, &str)> {
        let provider = local_provider(&self.providers, "tts")?;
        let model = self.providers[provider]["default_model"]
            .as_str()
            .filter(|s| !s.is_empty())?;
        Some((provider, model))
    }

    fn view(&self, snapshot: Snapshot) -> Result<Json<Value>, Error> {
        let doc = serde_json::to_value(snapshot.document).map_err(|_| unavailable())?;
        let routing = &doc["task_routing"];
        let mut sync = Map::new();
        for (name, task) in entries(&routing["sync"]) {
            let mut entry = json!({"stream":name=="chat_completions" && task["stream"]==true});
            for field in [
                "endpoint",
                "primary",
                "fallback",
                "default_max_ms",
                "pipeline",
                "model",
            ] {
                entry[field] = task[field].clone();
            }
            if name == "audio_tts"
                && let Some((_, model)) = self.speech()
            {
                entry["primary"] = json!({"tier":"local","model":model});
            }
            sync.insert(name.to_owned(), entry);
        }
        let profile = self.profile();
        let mut providers = Vec::new();
        let mut cloud = Vec::new();
        for (name, definition) in entries(&self.providers) {
            match definition["tier"].as_str() {
                Some("local") => providers.push(name),
                Some("cloud") => {
                    providers.push(name);
                    cloud.push(name);
                }
                _ => {}
            }
        }
        providers.sort_unstable();
        cloud.sort_unstable();
        Ok(Json(json!({
            "revision":snapshot.revision,"device_profile":self.profile_id,"device_models":profile["models"],
            "device_text_routing":profile["text_routing"],"sync_tasks":sync,
            "async_tasks":routing.get("async").cloned().unwrap_or_else(||json!({})),
            "model_defaults":self.defaults,"cloud_providers":cloud,"providers":providers,
        })))
    }
}

async fn get_catalog(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let (settings, snapshot) =
        tokio::try_join!(Settings::load(&app), config_write::read(&app, FILE))?;
    settings.view(snapshot)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Update {
    revision: Revision,
    #[serde(default)]
    sync_tasks: BTreeMap<String, Value>,
    #[serde(default)]
    async_tasks: BTreeMap<String, Value>,
}

// Validate shape before checking the revision, preserving omitted keys and
// explicit nulls. Reference integrity is checked on the whole edited catalog.
fn shape(update: &Value, is_async: bool) -> bool {
    let optional_string = |s: &Value| s.is_null() || s.is_string();
    update.as_object().is_some_and(|fields| {
        fields.iter().all(|(key, value)| match key.as_str() {
            "primary" | "fallback" => {
                value.is_null()
                    || (matches!(value["tier"].as_str(), Some("local" | "cloud"))
                        && value["model"].is_string()
                        && optional_string(&value["provider"])
                        && entries(value)
                            .all(|(field, _)| matches!(field, "tier" | "provider" | "model")))
            }
            "default_max_ms" => value.is_null() || value.is_i64() || value.is_u64(),
            "pipeline" => {
                value.is_null()
                    || value
                        .as_object()
                        .is_some_and(|items| items.values().all(optional_string))
            }
            "model" | "quality_override" => is_async && optional_string(value),
            _ => false,
        })
    })
}

fn apply(task: &mut Yaml, patch: &Value) -> Result<(), Error> {
    let fields = task.as_mapping_mut().ok_or_else(invalid)?;
    for (name, value) in entries(patch) {
        if name == "pipeline" {
            if value.is_null() {
                continue;
            }
            let pipeline = fields
                .entry(Yaml::from(name))
                .or_insert(Yaml::Mapping(Default::default()));
            let steps = pipeline.as_mapping_mut().ok_or_else(invalid)?;
            for (step, model) in entries(value) {
                let step = step.trim();
                if step.is_empty() {
                    return Err(invalid());
                }
                if model.is_null() || model == "" {
                    steps.remove(step);
                } else {
                    steps.insert(Yaml::from(step), Yaml::from(required(model)?));
                }
            }
            continue;
        }
        if value.is_null() || value == "" {
            if name == "model" {
                fields.insert(Yaml::from(name), Yaml::Null);
            } else {
                fields.remove(name);
            }
            continue;
        }
        let next = match name {
            "primary" | "fallback" => {
                let mut slot = json!({"tier":value["tier"],"model":required(&value["model"])?});
                if let Ok(provider) = required(&value["provider"]) {
                    slot["provider"] = json!(provider);
                }
                yaml_serde::to_value(slot).map_err(|_| invalid())?
            }
            "default_max_ms" => {
                Yaml::from(value.as_u64().filter(|ms| *ms > 0).ok_or_else(invalid)?)
            }
            _ => Yaml::from(required(value)?),
        };
        fields.insert(Yaml::from(name), next);
    }
    Ok(())
}

fn required(value: &Value) -> Result<&str, Error> {
    value
        .as_str()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .ok_or_else(invalid)
}

async fn update(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Update>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let Json(edit) = body.map_err(|_| Error::invalid())?;
    if !edit.sync_tasks.values().all(|v| shape(v, false))
        || !edit.async_tasks.values().all(|v| shape(v, true))
    {
        return Err(Error::invalid());
    }
    let details =
        json!({"sync_task_count":edit.sync_tasks.len(),"async_task_count":edit.async_tasks.len()});
    let settings = std::sync::Arc::new(Settings::load(&app).await?);
    let references = settings.clone();
    let saved = config_write::update(
        &app,
        FILE,
        edit.revision,
        move |doc| {
            for (kind, patches) in [("sync", edit.sync_tasks), ("async", edit.async_tasks)] {
                for (task, patch) in patches {
                    let target = doc["task_routing"][kind]
                        .get_mut(task.as_str())
                        .ok_or_else(invalid)?;
                    apply(target, &patch)?;
                }
            }
            Ok(())
        },
        move |doc| references.validate(doc),
    )
    .await?;
    config_write::invalidate(&app, "routing").await;
    audit(
        &app,
        &headers,
        "routing.update",
        Some("__platform__"),
        details,
    )
    .await?;
    settings.view(saved)
}
