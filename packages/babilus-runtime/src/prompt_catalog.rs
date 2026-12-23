//! A single prompt snapshot covers the default and all localized instructions.
use crate::{
    Error, Gateway,
    config_write::{self, Revision, Snapshot, preview_policy, unavailable},
    platform::audit,
    text::{self, TextRequest},
};
use axum::{
    Json, Router,
    extract::{
        Query, State,
        rejection::{JsonRejection, QueryRejection},
    },
    http::{HeaderMap, StatusCode},
    routing::get,
};
use serde::Deserialize;
use serde_json::{Map, Value, json};
use std::collections::BTreeMap;
use yaml_serde::Value as Yaml;

const FILE: &str = "prompts/catalog.yaml";
const LOCALES: [&str; 3] = ["tr", "en", "ar"];
const KEYS: [&str; 15] = [
    "proofread",
    "improve_writing",
    "fix_grammar",
    "simplify",
    "text_rewrite",
    "headline",
    "seo_metadata",
    "content_classify",
    "content_enrich",
    "text_generate",
    "text_summarize",
    "text_translate",
    "chat_completions",
    "labels",
    "moderation",
];

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/admin/prompts/catalog", get(get_catalog).put(update))
        .route("/v1/admin/prompts/effective", get(effective))
}

fn invalid() -> Error {
    Error::new(
        StatusCode::BAD_REQUEST,
        "INVALID_PROMPTS",
        "Invalid prompt catalog",
    )
}

// A volume with only split prompt files requires explicit migration. In
// particular a PUT may not create an empty consolidated catalog over them.
async fn check_layout(app: &Gateway) -> Result<(), Error> {
    if !tokio::fs::try_exists(app.config.root.join(FILE))
        .await
        .map_err(|_| unavailable())?
    {
        for section in ["default", "tr", "en", "ar"] {
            if tokio::fs::try_exists(app.config.root.join(format!("prompts/{section}.yaml")))
                .await
                .map_err(|_| unavailable())?
            {
                return Err(unavailable());
            }
        }
    }
    Ok(())
}

fn validate(document: &Yaml) -> Result<(), Error> {
    let root = document.as_mapping().ok_or_else(invalid)?;
    if !root.is_empty() && !root.contains_key("default") {
        return Err(invalid());
    }
    for section in ["default", "tr", "en", "ar"] {
        let Some(doc) = document.get(section) else {
            continue;
        };
        if !doc.is_mapping()
            || doc.get("version").is_some_and(|v| v.as_i64().is_none())
            || doc.get("text_label").is_some_and(|v| v.as_str().is_none())
        {
            return Err(invalid());
        }
        if let Some(tasks) = doc.get("tasks") {
            for entry in tasks.as_mapping().ok_or_else(invalid)?.values() {
                if !entry.is_mapping()
                    || ["instruction", "tone", "style"].iter().any(|field| {
                        entry
                            .get(*field)
                            .is_some_and(|value| !value.is_null() && value.as_str().is_none())
                    })
                {
                    return Err(invalid());
                }
            }
        }
    }
    Ok(())
}

fn nonblank(value: &Value) -> Option<&str> {
    value.as_str().map(str::trim).filter(|s| !s.is_empty())
}
fn label(doc: &Value) -> &str {
    doc["default"]["text_label"]
        .as_str()
        .filter(|s| !s.trim().is_empty())
        .unwrap_or("Text:")
}

fn view(snapshot: Snapshot) -> Result<Json<Value>, Error> {
    validate(&snapshot.document).map_err(|_| unavailable())?;
    let doc = serde_json::to_value(snapshot.document).map_err(|_| unavailable())?;
    let mut tasks = Map::new();
    for key in KEYS {
        let entry = &doc["default"]["tasks"][key];
        let locales: Map<_, _> = LOCALES
            .into_iter()
            .map(|loc| {
                (
                    loc.to_owned(),
                    json!(nonblank(&doc[loc]["tasks"][key]["instruction"])),
                )
            })
            .collect();
        tasks.insert(key.to_owned(),json!({"instruction":entry["instruction"],"tone":entry["tone"],"style":entry["style"],"locale_overrides":locales}));
    }
    Ok(Json(
        json!({"revision":snapshot.revision,"version":doc["default"]["version"].as_i64().unwrap_or(1),
        "text_label":label(&doc),"supported_locales":LOCALES,"catalog_keys":KEYS,"tasks":tasks}),
    ))
}

async fn get_catalog(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    check_layout(&app).await?;
    view(config_write::read(&app, FILE).await?)
}

// Omitted keys preserve existing values. An explicit null clears a field.
#[derive(Default, Deserialize)]
#[serde(untagged)]
enum Field {
    #[default]
    #[serde(skip)]
    Missing,
    Present(Option<String>),
}

#[derive(Deserialize, Default)]
#[serde(default)]
struct Edit {
    instruction: Field,
    tone: Field,
    style: Field,
    locale_overrides: BTreeMap<String, Option<String>>,
}

#[derive(Deserialize)]
struct Update {
    revision: Revision,
    #[serde(default)]
    text_label: Field,
    #[serde(default)]
    tasks: BTreeMap<String, Edit>,
}

fn apply(
    section: &mut Yaml,
    key: &str,
    fields: impl IntoIterator<Item = (&'static str, Field)>,
) -> Result<(), Error> {
    let tasks = &mut section["tasks"];
    if tasks.is_null() {
        *tasks = Yaml::Mapping(Default::default());
    }
    let task = &mut tasks[key];
    if task.is_null() {
        *task = Yaml::Mapping(Default::default());
    }
    let values = task.as_mapping_mut().ok_or_else(invalid)?;
    for (name, field) in fields {
        if let Field::Present(value) = field {
            let text = value.as_deref().unwrap_or_default().trim();
            if text.is_empty() {
                values.remove(name);
            } else if name == "instruction" && text.chars().count() > 8000 {
                return Err(invalid());
            } else {
                values.insert(Yaml::from(name), Yaml::from(text));
            }
        }
    }
    if values.is_empty() {
        tasks.as_mapping_mut().ok_or_else(invalid)?.remove(key);
    }
    Ok(())
}

async fn update(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Update>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let Json(update) = body.map_err(|_| Error::invalid())?;
    check_layout(&app).await?;
    let count = update.tasks.len();
    let saved = config_write::update(
        &app,
        FILE,
        update.revision,
        move |doc| {
            validate(doc)?;
            if doc["default"].get("version").is_none() {
                doc["default"]["version"] = Yaml::from(1);
            }
            if let Field::Present(label) = update.text_label {
                let label = label
                    .as_deref()
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .unwrap_or("Text:");
                doc["default"]["text_label"] = Yaml::from(label);
            }
            for (key, edit) in update.tasks {
                if !KEYS.contains(&key.as_str()) {
                    return Err(invalid());
                }
                apply(
                    &mut doc["default"],
                    &key,
                    [
                        ("instruction", edit.instruction),
                        ("tone", edit.tone),
                        ("style", edit.style),
                    ],
                )?;
                for (locale, text) in edit.locale_overrides {
                    if !LOCALES.contains(&locale.as_str()) {
                        return Err(invalid());
                    }
                    apply(
                        &mut doc[locale.as_str()],
                        &key,
                        [("instruction", Field::Present(text))],
                    )?;
                }
            }
            Ok(())
        },
        validate,
    )
    .await?;
    config_write::invalidate(&app, "prompts").await;
    audit(
        &app,
        &headers,
        "prompts.update",
        Some("__platform__"),
        json!({"task_count":count}),
    )
    .await?;
    view(saved)
}

#[derive(Deserialize)]
struct Preview {
    task: String,
    locale: Option<String>,
    sample_text: Option<String>,
    tenant_id: Option<String>,
}

fn layers(doc: &Value, policy: &Value, key: &str, locale: &str) -> Vec<Value> {
    let mut items = Vec::new();
    if let Some(instruction) = nonblank(&doc["default"]["tasks"][key]["instruction"]) {
        items.push(json!({"layer":"platform.default","instruction":instruction}));
    } else {
        let fallback = text::instruction(&Value::Null, &Value::Null, key, locale).to_owned();
        items.push(json!({"layer":"platform.fallback","instruction":fallback}));
    }
    if LOCALES.contains(&locale)
        && let Some(instruction) = nonblank(&doc[locale]["tasks"][key]["instruction"])
    {
        items.push(json!({"layer":format!("platform.locale.{locale}"),"instruction":instruction}));
    }
    let tenant = &policy["prompt_overrides"][key];
    if let Some(instruction) = nonblank(&tenant["locales"][locale]["instruction"]) {
        items.push(json!({"layer":"tenant.locale","instruction":instruction}));
    } else if let Some(instruction) = nonblank(&tenant["instruction"]) {
        items.push(json!({"layer":"tenant.task","instruction":instruction}));
    }
    items
}

async fn effective(
    State(app): State<Gateway>,
    headers: HeaderMap,
    params: Result<Query<Preview>, QueryRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let Query(q) = params.map_err(|_| Error::invalid())?;
    let request = TextRequest {
        tenant_id: q.tenant_id,
        locale: q.locale.unwrap_or_else(|| "en".into()),
        input: q.sample_text.unwrap_or_else(|| "Sample input text.".into()),
        options: Map::from_iter([("prompt_key".into(), json!(q.task))]),
    };
    if q.task.is_empty()
        || request.locale.chars().count() < 2
        || request.input.chars().count() > 2000
        || request.tenant_id.as_ref().is_some_and(String::is_empty)
    {
        return Err(Error::invalid());
    }
    let policy = preview_policy(&app, request.tenant_id.as_deref()).await?;
    check_layout(&app).await?;
    let snapshot = config_write::read(&app, FILE).await?;
    validate(&snapshot.document).map_err(|_| unavailable())?;
    let doc = serde_json::to_value(snapshot.document).map_err(|_| unavailable())?;
    let key = request.prompt_key(q.task.trim());
    let api = match key {
        "text_summarize" | "text_translate" | "text_generate" | "chat_completions" => key,
        "headline" | "seo_metadata" | "content_classify" | "content_enrich" => "text_generate",
        "labels" | "moderation" => "vision",
        _ => "text_rewrite",
    };
    let normalized = request
        .locale
        .trim()
        .split('-')
        .next()
        .unwrap_or_default()
        .to_lowercase();
    let locale = if normalized.is_empty() {
        &request.locale
    } else {
        &normalized
    };
    let layers = layers(
        &doc,
        &policy,
        key,
        if normalized.is_empty() {
            "en"
        } else {
            &normalized
        },
    );
    let [system, mut user] = text::render(&doc, &policy, key, &request);
    if request.input.trim().is_empty() {
        user = label(&doc).into();
    }
    let (prompt, messages) = if api == "chat_completions" {
        (request.input.clone(), json!([]))
    } else {
        (
            format!("{}\n\n{}", system.trim(), user.trim()),
            json!([{"role":"system","content":system},{"role":"user","content":user}]),
        )
    };
    Ok(Json(json!({"task":key,"api_task":api,"locale":locale,
        "instruction":text::instruction(&doc,&policy,key,&request.locale),"formatted_instruction":system,
        "prompt_preview":prompt,"messages_preview":messages,"layers":layers,"text_label":label(&doc)})))
}
