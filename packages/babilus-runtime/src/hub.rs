//! Hugging Face catalog for local models. Search text is the only operator input
//! sent to the hub. Model cards are untrusted and never render as markup here.
//! The compatibility result is computed again on the server for every install.
mod fit;
mod installs;
mod server;

use crate::{Error, Gateway, platform::audit, worker, worker_json};
use axum::{
    Json, Router,
    extract::{
        Path, Query, State,
        rejection::{PathRejection, QueryRejection},
    },
    http::{HeaderMap, StatusCode, header},
    routing::{delete, get, post, put},
};
use fit::{Engine, Hardware};
use futures_util::StreamExt;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    time::Duration,
};

pub(crate) const ORIGIN: &str = "https://huggingface.co";
const PAGE_BYTES: usize = 16 * 1024 * 1024;
const FAVORITES: i64 = 50;
const FIELDS: [&str; 10] = [
    "config",
    "gguf",
    "safetensors",
    "gated",
    "tags",
    "cardData",
    "pipeline_tag",
    "downloads",
    "likes",
    "lastModified",
];

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/admin/hub/models", get(search))
        .route("/v1/admin/hub/models/{publisher}/{name}", get(detail))
        .route(
            "/v1/admin/hub/favorites/{publisher}/{name}",
            put(add_favorite).merge(delete(remove_favorite)),
        )
        .route(
            "/v1/admin/hub/installs",
            get(installs::list).merge(post(installs::create)),
        )
        .route(
            "/v1/admin/hub/server",
            get(server::get).merge(put(server::put)),
        )
        .route(
            "/v1/admin/hub/installs/{install_id}",
            delete(installs::cancel),
        )
}

fn unavailable() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "HUB_UNAVAILABLE",
        "Hugging Face is not reachable from this site",
    )
}

fn missing() -> Error {
    Error::new(
        StatusCode::NOT_FOUND,
        "HUB_MODEL_NOT_FOUND",
        "Model not found on Hugging Face",
    )
}

fn incompatible() -> Error {
    Error::new(
        StatusCode::CONFLICT,
        "MODEL_INCOMPATIBLE",
        "This model cannot be installed on this device",
    )
}

/// One path segment. Excludes delimiters, escapes and traversal.
fn segment(raw: &str, limit: usize) -> bool {
    !raw.is_empty()
        && raw.len() <= limit
        && !raw.starts_with('.')
        && !raw.contains("..")
        && raw
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
}

fn repository(publisher: &str, name: &str) -> Option<String> {
    (segment(publisher, 96) && segment(name, 96)).then(|| format!("{publisher}/{name}"))
}

fn valid_repository(raw: &str) -> bool {
    raw.split_once('/')
        .is_some_and(|(publisher, name)| repository(publisher, name).is_some())
}

async fn fetch(app: &Gateway, path: &str, query: &[(&str, &str)]) -> Result<Value, Error> {
    let origin = app.cloud.hub.as_deref().ok_or_else(unavailable)?;
    // The shared client follows no redirects and carries no credential.
    let response = app
        .http
        .get(format!("{origin}{path}"))
        .query(query)
        .header(header::ACCEPT_ENCODING, "identity")
        .timeout(Duration::from_secs(15))
        .send()
        .await
        .map_err(|_| unavailable())?;
    match response.status() {
        s if s.is_success() => {}
        // The hub answers 401 for unknown repositories without a session.
        StatusCode::NOT_FOUND | StatusCode::UNAUTHORIZED | StatusCode::BAD_REQUEST => {
            return Err(missing());
        }
        _ => return Err(unavailable()),
    }
    let data = worker::bounded(response, PAGE_BYTES)
        .await
        .map_err(|_| unavailable())?;
    worker_json::decode(&data).ok_or_else(unavailable)
}

fn short(value: &Value) -> Option<String> {
    let text: String = value
        .as_str()?
        .chars()
        .filter(|c| !c.is_control())
        .take(200)
        .collect();
    (!text.trim().is_empty()).then_some(text)
}

fn license(row: &Value) -> Option<String> {
    let card = &row["cardData"];
    let named = short(&card["license_name"]);
    let declared = short(&card["license"]).or_else(|| {
        row["tags"]
            .as_array()?
            .iter()
            .find_map(|tag| Some(tag.as_str()?.strip_prefix("license:")?.to_owned()))
    });
    match declared.as_deref() {
        Some("other") | None => named.or(declared),
        _ => declared,
    }
}

/// Whether the publisher admits this site to a gated repository.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Access {
    Unchecked,
    Granted,
    Denied,
    Unavailable,
}

struct Model {
    row: Value,
    gated: bool,
    access: Access,
    engine: Option<Engine>,
    chat: bool,
    custom_code: bool,
    task: Option<String>,
    /// Estimated weight size in the format the selected engine would load.
    estimate: Option<u64>,
}

/// Safetensors metadata states how many parameters each number format holds.
fn stored_bytes(raw: &Value) -> Option<u64> {
    let formats = raw["safetensors"]["parameters"].as_object()?;
    formats.iter().try_fold(0u64, |sum, (format, count)| {
        let bits = match format.as_str() {
            "F64" | "I64" | "U64" => 64,
            "F32" | "I32" | "U32" => 32,
            "F8_E4M3" | "F8_E5M2" | "I8" | "U8" | "BOOL" => 8,
            "I4" | "U4" | "F4" => 4,
            _ => 16,
        };
        sum.checked_add(count.as_u64()?.checked_mul(bits)? / 8)
    })
}

impl Model {
    fn parse(raw: &Value) -> Option<Self> {
        let id = raw["id"].as_str().filter(|id| valid_repository(id))?;
        let gguf = raw["gguf"].is_object();
        let safetensors = raw["safetensors"].is_object();
        let gated = raw["gated"] != false;
        let task = short(&raw["pipeline_tag"]);
        let parameters = raw["gguf"]["total"]
            .as_u64()
            .or_else(|| raw["safetensors"]["total"].as_u64());
        let engine = if gguf {
            Some(Engine::Ollama)
        } else {
            safetensors.then_some(Engine::Vllm)
        };
        let estimate = match engine {
            // List rows have no file sizes. Assume a common four-bit file.
            Some(Engine::Ollama) => parameters.map(|n| n / 5 * 3),
            Some(Engine::Vllm) => stored_bytes(raw),
            None => None,
        };
        let config = &raw["config"];
        let chat = !config["tokenizer_config"]["chat_template"].is_null()
            || !config["chat_template_jinja"].is_null();
        let row = json!({
            "id":id,
            "publisher":id.split_once('/')?.0,
            "task":task,
            "format":if gguf {"gguf"} else if safetensors {"safetensors"} else {"other"},
            "parameters":parameters,
            "license":license(raw),
            "gated":gated,
            "downloads":raw["downloads"].as_u64(),
            "likes":raw["likes"].as_u64(),
            "updated_at":short(&raw["lastModified"]),
            "url":format!("{ORIGIN}/{id}"),
        });
        Some(Self {
            row,
            gated,
            access: Access::Unchecked,
            engine,
            chat,
            custom_code: !config["auto_map"].is_null(),
            task,
            estimate,
        })
    }

    /// Reasons that hold for every file in the repository. Translation tuned
    /// language models answer chat requests like any other text model.
    fn blockers(&self, hardware: &Hardware) -> Vec<&'static str> {
        let mut reasons = hardware.blockers();
        match self.engine {
            None => reasons.push("unsupported_format"),
            Some(Engine::Ollama) => {}
            Some(Engine::Vllm) => {
                if hardware.server.is_none() {
                    reasons.push("model_server_unavailable");
                }
                if !self.chat {
                    reasons.push("no_chat_template");
                }
                if self.custom_code {
                    reasons.push("custom_code");
                }
            }
        }
        if self
            .task
            .as_deref()
            .is_some_and(|t| !matches!(t, "text-generation" | "image-text-to-text" | "translation"))
        {
            reasons.push("unsupported_task");
        }
        if self.gated {
            reasons.extend(self.gate(hardware));
        }
        reasons
    }

    /// Only the vLLM server can hold an account token.
    fn gate(&self, hardware: &Hardware) -> Option<&'static str> {
        match (self.engine, &hardware.server) {
            (Some(Engine::Vllm), Some(server)) if !server.token => Some("access_token_required"),
            (Some(Engine::Vllm), Some(_)) => match self.access {
                Access::Granted | Access::Unchecked => None,
                Access::Denied => Some("license_approval_required"),
                Access::Unavailable => Some("hub_unavailable"),
            },
            _ => Some("license_approval_required"),
        }
    }

    /// Estimate from the metadata. The detail view has exact file sizes.
    fn summary(mut self, hardware: &Hardware, marks: &Marks) -> Value {
        let mut reasons = self.blockers(hardware);
        let sized = self.engine.zip(self.estimate);
        reasons.extend(sized.map_or_else(Vec::new, |(engine, n)| hardware.capacity(engine, n)));
        let unchecked = self.gated && self.access == Access::Unchecked;
        let status = match (reasons.is_empty(), sized) {
            (false, _) => "incompatible",
            (true, Some(_)) if !unchecked => "compatible",
            _ => "unknown",
        };
        self.row["compatibility"] = json!({"status":status,"reasons":reasons,"estimated":true,
            "required_memory_bytes":sized.map(|(engine, n)| engine.required_memory(n))});
        marks.apply(&mut self.row);
        self.row
    }
}

#[derive(Default)]
struct Marks {
    recommended: BTreeMap<String, Value>,
    favorites: BTreeSet<String>,
}

impl Marks {
    async fn load(app: &Gateway) -> Result<Self, Error> {
        let registry = app.config.shared_yaml("models/registry.yaml").await?;
        let recommended = crate::model_catalog::library(app, &registry)
            .await?
            .into_iter()
            .filter_map(|item| {
                let id = item["repository"]
                    .as_str()
                    .filter(|id| valid_repository(id))?;
                Some((id.to_owned(), item))
            })
            .collect();
        let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
        let favorites = db
            .query("SELECT repository FROM model_favorites", &[])
            .await
            .map_err(|_| Error::backend())?
            .iter()
            .map(|row| row.get(0))
            .collect();
        Ok(Self {
            recommended,
            favorites,
        })
    }

    fn apply(&self, row: &mut Value) {
        let id = row["id"].as_str().unwrap_or("").to_owned();
        let item = self.recommended.get(&id);
        row["recommended"] = json!(item.is_some());
        row["favorite"] = json!(self.favorites.contains(&id));
        row["notes"] = item.map_or(Value::Null, |item| item["notes"].clone());
        row["kind"] = item.map_or(Value::Null, |item| item["kind"].clone());
    }
}

struct Detail {
    model: Model,
    files: Vec<fit::File>,
    package: Option<fit::Package>,
    revision: Option<String>,
}

/// File label of a complete safetensors repository.
const PACKAGE: &str = "safetensors";

async fn load(app: &Gateway, id: &str, hardware: &Hardware) -> Result<Detail, Error> {
    let raw = fetch(app, &format!("/api/models/{id}"), &[("blobs", "true")]).await?;
    // A renamed repository must not silently stand in for the requested one.
    if raw["id"] != id {
        return Err(missing());
    }
    let mut model = Model::parse(&raw).ok_or_else(unavailable)?;
    let revision = raw["sha"]
        .as_str()
        .filter(|s| s.len() == 40 && s.bytes().all(|b| b.is_ascii_hexdigit()))
        .map(str::to_owned);
    if model.gated
        && model.engine == Some(Engine::Vllm)
        && hardware.server.as_ref().is_some_and(|server| server.token)
        && let Some(revision) = &revision
    {
        model.access = match server::Server::access(app, id, revision).await {
            Some(true) => Access::Granted,
            Some(false) => Access::Denied,
            None => Access::Unavailable,
        };
    }
    let package = (model.engine == Some(Engine::Vllm))
        .then(|| fit::package(&raw["siblings"]))
        .flatten();
    Ok(Detail {
        model,
        files: fit::files(&raw["siblings"]),
        package,
        revision,
    })
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Search {
    #[serde(default)]
    query: String,
}

async fn search(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Result<Query<Search>, QueryRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let text = query.map_err(|_| Error::invalid())?.0.query;
    let text = text.trim();
    if text.chars().count() > 100 || text.chars().any(char::is_control) {
        return Err(Error::invalid());
    }
    let (hardware, marks) = tokio::try_join!(Hardware::load(&app), Marks::load(&app))?;
    let models = if text.is_empty() {
        featured(&app, &hardware, &marks).await
    } else {
        find(&app, text, &hardware, &marks).await?
    };
    Ok(Json(
        json!({"query":text,"hardware":hardware.view(),"models":models}),
    ))
}

/// Recommended models first, then the operator's own favorites.
async fn featured(app: &Gateway, hardware: &Hardware, marks: &Marks) -> Vec<Value> {
    // Owned IDs keep the concurrent requests independent of the marks borrow.
    let ids: Vec<String> = marks
        .recommended
        .keys()
        .chain(
            marks
                .favorites
                .difference(&marks.recommended.keys().cloned().collect()),
        )
        .cloned()
        .collect();
    let requests = ids.into_iter().map(|id| async move {
        let id = id.as_str();
        match load(app, id, hardware).await {
            Ok(detail) => detail.view(hardware, marks, false),
            // Keep the entry visible on a disconnected site.
            Err(error) => {
                let mut row = json!({"id":id,"publisher":id.split('/').next(),"task":null,
                    "format":"unknown","parameters":null,"license":marks.recommended.get(id)
                        .map_or(Value::Null,|item|item["license"].clone()),
                    "gated":null,"downloads":null,"likes":null,"updated_at":null,
                    "url":format!("{ORIGIN}/{id}"),
                    "compatibility":{"status":"unknown","estimated":true,"required_memory_bytes":null,
                        "reasons":[if error.code=="HUB_MODEL_NOT_FOUND" {"not_found"} else {"hub_unavailable"}]}});
                marks.apply(&mut row);
                row
            }
        }
    });
    futures_util::stream::iter(requests)
        .buffered(8)
        .collect()
        .await
}

async fn find(
    app: &Gateway,
    text: &str,
    hardware: &Hardware,
    marks: &Marks,
) -> Result<Vec<Value>, Error> {
    let mut common = vec![("search", text), ("sort", "downloads"), ("direction", "-1")];
    common.extend(FIELDS.map(|field| ("expand[]", field)));
    let runnable = [&common[..], &[("filter", "gguf"), ("limit", "40")]].concat();
    let every = [&common[..], &[("limit", "20")]].concat();
    // Popular repositories are often in a format this engine cannot load.
    let (runnable, every) = tokio::try_join!(
        fetch(app, "/api/models", &runnable),
        fetch(app, "/api/models", &every)
    )?;
    let mut seen = BTreeSet::new();
    let mut rows = Vec::new();
    for list in [&runnable, &every] {
        for raw in list.as_array().ok_or_else(unavailable)? {
            if let Some(model) = Model::parse(raw)
                && seen.insert(model.row["id"].to_string())
            {
                rows.push(model.summary(hardware, marks));
            }
        }
    }
    Ok(rows)
}

fn variant(engine: Engine, file: &str, bytes: u64, reasons: &[&str]) -> Value {
    json!({
        "engine":engine.name(),
        "file":file,
        "size_bytes":bytes,
        "required_memory_bytes":engine.required_memory(bytes),
        "installable":reasons.is_empty(),
        "reasons":reasons,
    })
}

impl Detail {
    fn view(self, hardware: &Hardware, marks: &Marks, with_files: bool) -> Value {
        let blockers = self.model.blockers(hardware);
        let projector = fit::projector(&self.files);
        let mut variants = Vec::new();
        if self.model.engine == Some(Engine::Vllm) {
            let bytes = self.package.as_ref().map(|p| p.bytes);
            let mut reasons = blockers.clone();
            if bytes.is_none() || self.revision.is_none() {
                reasons.push("unsupported_file");
            }
            let bytes = bytes.or(self.model.estimate).unwrap_or(0);
            reasons.extend(hardware.capacity(Engine::Vllm, bytes));
            variants.push((bytes, variant(Engine::Vllm, PACKAGE, bytes, &reasons)));
        }
        for file in self.files.iter().filter(|f| f.role == fit::Role::Weights) {
            let mut reasons = blockers.clone();
            reasons.extend(file.blocker());
            let bytes = file.bytes + projector;
            reasons.extend(hardware.capacity(Engine::Ollama, bytes));
            let row = variant(Engine::Ollama, &file.name, bytes, &reasons);
            variants.push((file.bytes, row));
        }
        variants.sort_by_key(|(bytes, _)| *bytes);
        let variants: Vec<_> = variants.into_iter().map(|(_, row)| row).collect();
        // A repository is compatible when at least one of its files is.
        let best = variants
            .iter()
            .rfind(|v| v["installable"] == true)
            .or_else(|| variants.first());
        let compatibility = match best {
            Some(v) => {
                json!({"status":if v["installable"]==true {"compatible"} else {"incompatible"},
                "reasons":v["reasons"],"estimated":false,"required_memory_bytes":v["required_memory_bytes"]})
            }
            None => {
                let mut reasons = blockers;
                if !reasons.contains(&"unsupported_format") {
                    reasons.push("unsupported_format");
                }
                json!({"status":"incompatible","reasons":reasons,"estimated":false,"required_memory_bytes":null})
            }
        };
        let mut row = self.model.row;
        row["compatibility"] = compatibility;
        marks.apply(&mut row);
        if with_files {
            row["variants"] = json!(variants);
        }
        row
    }
}

type Repo = Result<Path<(String, String)>, PathRejection>;

fn requested(path: Repo) -> Result<String, Error> {
    let Path((publisher, name)) = path.map_err(|_| Error::invalid())?;
    repository(&publisher, &name).ok_or_else(Error::invalid)
}

async fn detail(
    State(app): State<Gateway>,
    headers: HeaderMap,
    path: Repo,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let id = requested(path)?;
    let (hardware, marks) = tokio::try_join!(Hardware::load(&app), Marks::load(&app))?;
    let detail = load(&app, &id, &hardware).await?;
    Ok(Json(
        json!({"hardware":hardware.view(),"model":detail.view(&hardware, &marks, true)}),
    ))
}

async fn add_favorite(
    State(app): State<Gateway>,
    headers: HeaderMap,
    path: Repo,
) -> Result<StatusCode, Error> {
    app.admin(&headers)?;
    let id = requested(path)?;
    // Only an existing repository can be saved.
    let raw = fetch(&app, &format!("/api/models/{id}"), &[("blobs", "true")]).await?;
    if raw["id"] != id {
        return Err(missing());
    }
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    let saved = db
        .execute(
            "INSERT INTO model_favorites (repository)
             SELECT $1 WHERE (SELECT count(*) FROM model_favorites WHERE repository<>$1)<$2
             ON CONFLICT (repository) DO UPDATE SET repository=excluded.repository",
            &[&id, &FAVORITES],
        )
        .await
        .map_err(|_| Error::backend())?;
    if saved == 0 {
        return Err(Error::new(
            StatusCode::CONFLICT,
            "FAVORITE_LIMIT_REACHED",
            "Remove a favorite before adding another",
        ));
    }
    drop(db);
    favorite_audit(&app, &headers, "model.favorite_add", &id).await
}

async fn remove_favorite(
    State(app): State<Gateway>,
    headers: HeaderMap,
    path: Repo,
) -> Result<StatusCode, Error> {
    app.admin(&headers)?;
    let id = requested(path)?;
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    db.execute("DELETE FROM model_favorites WHERE repository=$1", &[&id])
        .await
        .map_err(|_| Error::backend())?;
    drop(db);
    favorite_audit(&app, &headers, "model.favorite_remove", &id).await
}

async fn favorite_audit(
    app: &Gateway,
    headers: &HeaderMap,
    action: &str,
    id: &str,
) -> Result<StatusCode, Error> {
    let details = json!({"repository":id});
    audit(app, headers, action, Some("__platform__"), details).await?;
    Ok(StatusCode::NO_CONTENT)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn repository_ids_cannot_change_the_request_path() {
        assert!(valid_repository("Qwen/Qwen3-30B-A3B-GGUF"));
        for raw in [
            "", "a", "/a", "a/", "a/b/c", "../a", "a/..", "a/.b", "a/b..c", "a/b?c", "a/b#c",
            "a/b%2f", "a/b c", "a/b:c", "a\\b/c",
        ] {
            assert!(!valid_repository(raw), "{raw}");
        }
        assert!(!valid_repository(&format!("a/{}", "x".repeat(97))));
    }

    #[test]
    fn licenses_prefer_the_specific_name() {
        let named = json!({"cardData":{"license":"other","license_name":"bilge-community-1.0"}});
        assert_eq!(license(&named).as_deref(), Some("bilge-community-1.0"));
        let tagged = json!({"tags":["x","license:gemma"]});
        assert_eq!(license(&tagged).as_deref(), Some("gemma"));
        assert_eq!(license(&json!({})), None);
    }

    #[test]
    fn a_model_without_an_explicit_open_gate_is_gated() {
        for (gated, expected) in [
            (json!(false), false),
            (json!("auto"), true),
            (Value::Null, true),
        ] {
            let model = Model::parse(&json!({"id":"a/b","gated":gated})).unwrap();
            assert_eq!(model.gated, expected);
        }
    }
}
