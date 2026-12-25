//! Resolve the effective prompt and two ordered routing slots before a cache lookup.
use super::{Error, Gateway, LocalCapability, TextRequest, schema};
use redis::AsyncCommands;
use serde::Serialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{sync::Arc, time::Duration};
use tokio::time::Instant;

pub(super) struct Plan {
    pub key: String,
    pub cache_key: Option<String>,
    pub payload: Value,
    pub targets: Vec<Target>,
    pub deadline: Instant,
    /// An administrator's capability run on one model. Only the admin playground uses
    /// the reserved tenant, so no tenant request can produce this.
    pub pinned: bool,
}

pub(crate) struct Target {
    pub source: &'static str,
    pub model: String,
    pub slot: &'static str,
    pub provider: String,
    /// Name in Ollama when the model registry gives one.
    pub ollama_model: Option<String>,
}

/// The registry is the only place that maps a model ID to its name in Ollama.
/// `ollama_model` names a model an operator created under a name of its own.
pub(crate) fn ollama_model<'a>(models: &'a Value, id: &str) -> Option<&'a str> {
    let entry = &models[id];
    nonblank(&entry["ollama_model"]).or_else(|| nonblank(&entry["ollama_tag"]))
}

impl Target {
    pub(crate) fn cpu_block(&self, cloud: &crate::cloud::Cloud) -> Option<&'static str> {
        if self.local() {
            Some("local inference unavailable")
        } else if !cloud.configured(&self.provider) {
            Some("cloud provider key missing")
        } else {
            None
        }
    }

    pub fn local(&self) -> bool {
        self.provider == "local_llm"
    }

    // GPU contention and loss of ownership are admission failures. Never
    // charge those to the provider's circuit, shared by every tenant.
    pub async fn admit(&self, app: &Gateway, deadline: Instant) -> Result<crate::gpu::Permit, ()> {
        let permit = if self.local() {
            let remaining = deadline.saturating_duration_since(Instant::now());
            tokio::time::timeout_at(deadline, crate::gpu::acquire(app, "llm-service", remaining))
                .await
                .map_err(|_| ())??
        } else {
            crate::gpu::Permit::default()
        };
        if Instant::now() >= deadline || permit.lost() {
            return Err(());
        }
        Ok(permit)
    }

    pub fn tier(&self) -> &'static str {
        if self.local() { "local" } else { "cloud" }
    }

    /// Also the circuit key. One withdrawn cloud model must not disable the
    /// other models of its provider.
    pub fn label(&self) -> String {
        if self.local() {
            self.model.clone()
        } else {
            format!("{}:{}", self.provider, self.model)
        }
    }

    pub fn physical_model(&self) -> &str {
        self.ollama_model.as_deref().unwrap_or(&self.model)
    }
}

fn nonblank(value: &Value) -> Option<&str> {
    value.as_str().map(str::trim).filter(|s| !s.is_empty())
}

pub(crate) fn instruction<'a>(
    catalog: &'a Value,
    policy: &'a Value,
    key: &str,
    locale: &str,
) -> &'a str {
    let locale = locale.trim().to_lowercase();
    let locale = locale
        .split('-')
        .next()
        .filter(|s| !s.is_empty())
        .unwrap_or("en");
    let tenant = &policy["prompt_overrides"][key];
    let default = &catalog["default"]["tasks"][key];
    [
        &tenant["locales"][locale]["instruction"],
        &tenant["instruction"],
        &catalog[locale]["tasks"][key]["instruction"],
        &default["instruction"],
    ]
    .into_iter()
    .find_map(nonblank)
    .unwrap_or("Process the following text in {locale}. Output only the result — no preamble.")
}

// The catalog supports literal braces and {locale}. Unknown placeholders
// switch the whole instruction to the same literal replacement as Python.
fn format_locale(source: &str, locale: &str) -> String {
    let mut rest = source;
    let mut formatted = String::with_capacity(source.len());
    while let Some(idx) = rest.find(['{', '}']) {
        formatted.push_str(&rest[..idx]);
        rest = &rest[idx..];
        if let Some(next) = rest.strip_prefix("{locale}") {
            formatted.push_str(locale);
            rest = next;
        } else if rest.starts_with("{{") || rest.starts_with("}}") {
            formatted.push_str(&rest[..1]);
            rest = &rest[2..];
        } else {
            return source.replace("{locale}", locale);
        }
    }
    formatted.push_str(rest);
    formatted
}

pub(crate) fn render(
    catalog: &Value,
    policy: &Value,
    key: &str,
    body: &TextRequest,
) -> [String; 2] {
    let instruction = instruction(catalog, policy, key, &body.locale);
    let locale = body.locale.trim().to_lowercase();
    let locale = locale
        .split('-')
        .next()
        .filter(|s| !s.is_empty())
        .unwrap_or(&body.locale);
    let default = &catalog["default"]["tasks"][key];
    let options = &body.options;
    let mut system = format_locale(instruction, locale);
    if options.get("prompt_key").and_then(nonblank).is_none()
        && let Some(instruction) = options.get("instruction").and_then(nonblank)
    {
        system = instruction.chars().take(4000).collect();
    }
    if let Some(note) = options.get("supplement").and_then(nonblank) {
        system.push(' ');
        system.extend(note.chars().take(800));
    }
    for (name, label) in [("style", "Style"), ("tone", "Tone")] {
        if let Some(value) = options
            .get(name)
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .or_else(|| nonblank(&default[name]))
        {
            system.push_str(&format!(" {label}: {value}."));
        }
    }
    let label = catalog["default"]["text_label"]
        .as_str()
        .filter(|s| !s.trim().is_empty())
        .unwrap_or("Text:");
    [system, format!("{label}\n{}", body.input)]
}

pub(crate) struct Routing<'a> {
    pub overrides: &'a Value,
    pub profile: &'a Value,
    pub policy: &'a Value,
    pub registry: &'a Value,
    /// Registered models by ID.
    pub models: &'a Value,
    pub task: &'a Value,
    pub production: &'a Value,
}

pub(crate) fn timeout_ms(overrides: &Value, policy: &Value, task: &Value) -> u64 {
    overrides["max_ms"]
        .as_u64()
        .filter(|ms| *ms > 0)
        .or_else(|| {
            policy["latency_policy"]["max_wait_seconds"]
                .as_f64()
                .filter(|s| *s > 0.0)
                .map(|s| (s * 1000.0) as u64)
        })
        .or_else(|| task["default_max_ms"].as_u64().filter(|ms| *ms > 0))
        .unwrap_or(30000)
}

pub(crate) struct Resolved {
    pub targets: Vec<Target>,
    pub deadline: Instant,
    pub stream: bool,
    max_ms: u64,
    providers: Arc<Value>,
}

impl Routing<'_> {
    // Shared by chat, synchronous text and queued enrichment. Promotion only takes
    // effect if no higher-priority layer specified (or disabled) the primary slot.
    pub async fn resolve(app: &Gateway, task: &str, policy: &Value) -> Result<Resolved, Error> {
        let start = Instant::now();
        let cfg = &app.config;
        let (tasks, devices, defaults, providers, models) = tokio::try_join!(
            cfg.shared_yaml("models/routing.yaml"),
            cfg.shared_yaml("device-profiles.yaml"),
            cfg.shared_yaml("models/defaults.yaml"),
            cfg.shared_yaml("providers.yaml"),
            cfg.shared_yaml("models/registry.yaml"),
        )?;
        let route = Routing {
            overrides: &policy["task_overrides"][task],
            profile: &devices["profiles"][&cfg.device_profile],
            registry: &providers["providers"],
            models: &models["registry"],
            policy,
            task: &tasks["task_routing"][if task == "content_enrich" {
                "async"
            } else {
                "sync"
            }][task],
            production: &defaults["models"]["llm"]["production"],
        };
        let max_ms = route.max_ms();
        if let Some(remote) = &app.cloud.remote {
            let target = remote
                .target(task, policy)
                .ok_or_else(Error::task_unavailable)?;
            let max_ms = max_ms.min(60_000);
            return Ok(Resolved {
                targets: vec![target],
                deadline: start + Duration::from_millis(max_ms),
                stream: task == "chat_completions" && route.task["stream"] == true,
                max_ms,
                providers,
            });
        }
        let deadline = start
            .checked_add(Duration::from_millis(max_ms))
            .ok_or_else(Error::invalid)?;
        let promoted: Option<String> = if route
            .slot("primary", None)
            .is_some_and(|v| v.source == "platform.registry")
        {
            tokio::time::timeout_at(
                deadline,
                app.stores
                    .redis
                    .clone()
                    .get::<_, Option<String>>("models:production:llm"),
            )
            .await
            .ok()
            .and_then(Result::ok)
            .flatten()
            .filter(|id| !id.is_empty())
        } else {
            None
        };
        let mut targets = route.targets(promoted.as_deref());
        if cfg.cpu_only() {
            targets.retain(|target| target.cpu_block(&app.cloud).is_none());
            if targets.is_empty() {
                return Err(Error::task_unavailable());
            }
        }
        let stream = task == "chat_completions" && route.task["stream"] == true;
        Ok(Resolved {
            targets,
            deadline,
            stream,
            max_ms,
            providers,
        })
    }

    pub fn max_ms(&self) -> u64 {
        timeout_ms(self.overrides, self.policy, self.task)
    }

    pub fn slot(&self, slot: &'static str, promoted: Option<&str>) -> Option<Target> {
        let access = &self.policy["cloud_fallback"];
        self.configured_slot(slot, promoted).filter(|target| {
            target.local() || (access["enabled"] == true && access["allow_text"] == true)
        })
    }

    // The administrative preview needs the source of a blocked slot.
    // Runtime execution and cache keys only use authorized slots via slot().
    pub fn configured_slot(&self, slot: &'static str, promoted: Option<&str>) -> Option<Target> {
        let primary = slot == "primary";
        let local = |model: &str, source| Target {
            source,
            slot,
            model: model.to_owned(),
            provider: "local_llm".into(),
            ollama_model: ollama_model(self.models, model).map(str::to_owned),
        };
        let parse = |entry: &Value, source| -> Option<Target> {
            let model = nonblank(&entry["model"])?;
            match nonblank(&entry["tier"])?.to_ascii_lowercase().as_str() {
                "local" => Some(local(model, source)),
                "cloud" => {
                    let provider = nonblank(&entry["provider"])?;
                    (self.registry[provider]["tier"] == "cloud").then(|| Target {
                        slot,
                        source,
                        model: model.to_owned(),
                        provider: provider.to_owned(),
                        ollama_model: None,
                    })
                }
                _ => None,
            }
        };
        // An explicit null at any layer suppresses inheritance for this slot.
        for (layer, source) in [
            (self.overrides, "tenant.task_overrides"),
            (&self.profile["text_routing"], "device.text_routing"),
        ] {
            if let Some(entry) = layer.get(slot) {
                return parse(entry, source);
            }
        }
        if primary && let Some(model) = nonblank(&self.policy["models"]["llm"]) {
            return Some(local(model, "tenant.models"));
        }
        if let Some(entry) = self.task.get(slot) {
            let target = parse(entry, "platform.task_routing")?;
            if primary
                && target.local()
                && self.production == &target.model
                && let Some(device) = nonblank(&self.profile["models"]["llm"])
                && device != target.model
            {
                return Some(local(device, "device.profile"));
            }
            return Some(target);
        }
        if primary {
            return promoted
                .map(|m| local(m, "redis.production"))
                .or_else(|| nonblank(self.production).map(|m| local(m, "platform.registry")));
        }
        None
    }

    pub fn targets(&self, promoted: Option<&str>) -> Vec<Target> {
        let mut targets = Vec::with_capacity(2);
        for slot in ["primary", "fallback"] {
            if let Some(entry) = self.slot(slot, promoted)
                && !targets.iter().any(|t: &Target| {
                    t.provider == entry.provider && t.physical_model() == entry.physical_model()
                })
            {
                targets.push(entry);
            }
        }
        targets
    }
}

fn digest(data: impl AsRef<[u8]>) -> String {
    use std::fmt::Write;
    let mut hex = String::with_capacity(64);
    for byte in Sha256::digest(data) {
        write!(hex, "{byte:02x}").expect("writing to String");
    }
    hex
}

struct Cache<'a> {
    revision: &'a Value,
    scope: Option<Value>,
    model_version: &'a Value,
    provider_version: &'a Value,
    prompt_version: &'a Value,
    /// Where local text runs. A changed engine or address may serve other weights.
    local: Value,
    cloud: &'a crate::cloud::Cloud,
}

fn local_endpoint(app: &Gateway) -> Option<Value> {
    Some(match app.direct_text {
        None => json!([app.workers.url("llm-service")?, "llm"]),
        Some(mode) => json!([
            mode.name(),
            app.workers.url("ollama")?,
            app.workers.url("vllm-llm")?
        ]),
    })
}

impl Cache<'_> {
    fn key(&self, tenant: &str, key: &str, payload: &Value, route: &Resolved) -> Option<String> {
        let options = &payload["options"];
        if self.cloud.remote.is_some()
            || self
                .scope
                .as_ref()
                .is_some_and(|scope| scope["data_class"] != "public")
            || tenant == super::PLAYGROUND
            || route.targets.is_empty()
            || options["no_cache"] == true
            || options["cache"] == false
            || !matches!(
                key,
                "content_classify"
                    | "content_enrich"
                    | "text_summarize"
                    | "headline"
                    | "seo_metadata"
            )
        {
            return None;
        }
        let mut targets_doc = vec![];
        for t in &route.targets {
            let provider = &route.providers["providers"][&t.provider];
            if provider["tier"] != t.tier() {
                return None;
            }
            let (status, endpoint) = if t.local() {
                if provider["worker_service"] != "llm-service" {
                    return None;
                }
                ("n/a", self.local.clone())
            } else {
                (
                    self.cloud.status(&t.provider),
                    json!(nonblank(&provider["base_url"])?),
                )
            };
            let mut target = json!({
                "slot":t.slot,"tier":t.tier(),"model":t.model,"provider":t.provider,
                "key_status":status,"endpoint":endpoint,
            });
            // A changed registry entry serves different weights under the same ID.
            if let Some(name) = &t.ollama_model {
                target["ollama_model"] = json!(name);
            }
            targets_doc.push(target);
        }
        let mut options = options.as_object()?.clone();
        for control in ["cache", "no_cache", "prompt_key"] {
            options.remove(control);
        }
        let prompt_version = match self.prompt_version {
            Value::String(v) => v.clone(),
            Value::Null => "1".to_owned(),
            v => v.to_string(),
        };
        let identity = json!({
            "policy_revision":self.revision, "capability":self.scope,
            "tenant":tenant, "input":digest(payload["input"].as_str()?), "task":payload["task"],
            "locale":payload["locale"], "prompt_key":key,"prompt_version":prompt_version,
            "messages":payload["messages"],"options":options,"chain":targets_doc,
            "timeout_ms":route.max_ms,"model_version":self.model_version,
            "provider_version":self.provider_version,"schema_version":"v1",
        });
        // Python's float exponent thresholds and padding affect cache identity.
        let mut canonical = String::new();
        babilus_core::compact(&identity, &mut canonical);
        Some(format!("babilus:result:v2:{}", digest(canonical)))
    }
}

/// The engine request, without the target that is chosen later.
fn request(
    catalog: &Value,
    policy: &Value,
    task: &str,
    key: &str,
    mut body: TextRequest,
    capability: Option<&LocalCapability<'_>>,
) -> Value {
    let [mut system, user] = render(catalog, policy, key, &body);
    let schema = capability.and_then(|run| run.reply_schema.as_ref());
    if let Some(run) = capability {
        if schema.is_some() {
            // The general prompt asks for a new text and contradicts a review.
            system.clear();
        } else {
            system.push('\n');
        }
        system.push_str(run.instruction);
    }
    if capability.is_some() || schema::structured(key) {
        body.options.insert("response_format".into(), json!("json"));
    }
    let mut payload = json!({
        "task":task, "input":body.input, "locale":body.locale,
        "prompt":format!("{}\n\n{}",system.trim(),user.trim()), "options":body.options,
        "messages":[{"role":"system","content":system},{"role":"user","content":user}],
    });
    // Outside options, because clients of the text routes control those.
    if let Some(schema) = schema {
        payload["response_schema"] = schema.clone();
    }
    payload
}

impl Plan {
    pub async fn load(
        app: &Gateway,
        task: &str,
        body: TextRequest,
        policy: &Value,
        tenant: &str,
        capability: Option<&LocalCapability<'_>>,
    ) -> Result<Self, Error> {
        let (catalog, manifest, mut route) = tokio::try_join!(
            app.config.shared_yaml("prompts/catalog.yaml"),
            app.config.shared_yaml("models/manifest.yaml"),
            Routing::resolve(app, task, policy),
        )?;
        let key = body.prompt_key(task).to_owned();
        let pinned = capability.is_some() && tenant == super::PLAYGROUND;
        let (scope, thinking) = match capability {
            Some(run) => {
                let (scope, thinking) = run.restrict(app, &mut route, policy, pinned).await?;
                (Some(scope), thinking)
            }
            None => (None, None),
        };
        let mut payload = request(&catalog, policy, task, &key, body, capability);
        // Outside options for the same reason as the reply schema.
        if let Some(settings) = thinking {
            payload["thinking"] = json!(true);
            payload["options"]["max_tokens"] = json!(settings.max_tokens);
        }
        let cache_key = Cache {
            revision: &policy["_revision"],
            scope,
            cloud: &app.cloud,
            model_version: &manifest["version"],
            provider_version: &route.providers["version"],
            prompt_version: &catalog["default"]["version"],
            local: local_endpoint(app).ok_or_else(Error::backend)?,
        }
        .key(tenant, &key, &payload, &route);
        Ok(Self {
            key,
            cache_key,
            payload,
            targets: route.targets,
            deadline: route.deadline,
            pinned,
        })
    }
}

/// An approval under a name of its own that runs a registered model with thinking.
/// Only evaluations may use it. Live requests always keep thinking off.
#[derive(Clone, Debug, PartialEq, Serialize)]
pub(crate) struct Thinking {
    /// The registered model behind the name of the target.
    pub model: String,
    pub max_tokens: u64,
    pub max_seconds: u64,
}

/// Fails for incomplete settings, so a mistake never runs as a plain model.
pub(crate) fn thinking(
    devices: &Value,
    registry: &Value,
    device: &str,
    name: &str,
) -> Result<Option<Thinking>, &'static str> {
    const INVALID: &str = "INVALID_SETTINGS";
    let profile = &devices["profiles"][device];
    let approval = &profile["capability_models"][name];
    let plain = approval["thinking"].is_null() || approval["thinking"] == false;
    let limits = ["model", "max_tokens", "max_seconds"];
    if profile["models"]["llm"] == name
        || (plain && limits.iter().all(|key| approval[*key].is_null()))
    {
        return Ok(None);
    }
    // A registered ID would hide which of the two settings a report means.
    if approval["thinking"] != true || !registry["registry"][name].is_null() {
        return Err(INVALID);
    }
    let limit = |key: &str, range: std::ops::RangeInclusive<u64>| {
        approval[key].as_u64().filter(|n| range.contains(n))
    };
    let settings = || {
        Some(Thinking {
            model: nonblank(&approval["model"])?.to_owned(),
            max_tokens: limit("max_tokens", 1024..=32768)?,
            max_seconds: limit("max_seconds", 10..=600)?,
        })
    };
    settings().map(Some).ok_or(INVALID)
}

/// Why the operator's device profile does not let this model run a capability task.
pub(crate) fn refusal(
    devices: &Value,
    registry: &Value,
    device: &str,
    model: &str,
    task: &str,
) -> Option<&'static str> {
    let profile = &devices["profiles"][device];
    let default = profile["models"]["llm"].as_str().unwrap_or_default();
    let approval = &profile["capability_models"][model];
    if default.is_empty() || (model != default && !approval.is_object()) {
        return Some("NOT_APPROVED");
    }
    if model != default {
        if approval["structured_output"] != true {
            return Some("STRUCTURED_OUTPUT_REQUIRED");
        }
        if approval["tools"] != json!([]) {
            return Some("TOOLS_NOT_ALLOWED");
        }
        if !approval["tasks"]
            .as_array()
            .is_some_and(|tasks| tasks.iter().any(|t| t == task))
        {
            return Some("TASK_NOT_APPROVED");
        }
    }
    let model = match thinking(devices, registry, device, model) {
        Err(reason) => return Some(reason),
        Ok(settings) => settings.map_or_else(|| model.to_owned(), |t| t.model),
    };
    (registry["registry"][&model]["family"] != "llm").then_some("NOT_REGISTERED")
}

impl LocalCapability<'_> {
    async fn restrict(
        &self,
        app: &Gateway,
        route: &mut Resolved,
        policy: &Value,
        pinned: bool,
    ) -> Result<(Value, Option<Thinking>), Error> {
        app.config.require_local_engine()?;
        let (devices, registry) = tokio::try_join!(
            app.config.shared_yaml("device-profiles.yaml"),
            app.config.shared_yaml("models/registry.yaml")
        )?;
        let device = &app.config.device_profile;
        let default = devices["profiles"][device]["models"]["llm"]
            .as_str()
            .ok_or_else(Error::task_unavailable)?;
        let model = policy["models"][self.grant].as_str().unwrap_or(default);
        if refusal(&devices, &registry, device, model, self.task).is_some() {
            return Err(Error::task_unavailable());
        }
        let thinking = thinking(&devices, &registry, device, model).unwrap_or_default();
        if thinking.is_some() && !pinned {
            return Err(Error::task_unavailable());
        }
        let model = thinking.as_ref().map_or(model, |t| &t.model);
        let provider = &route.providers["providers"]["local_llm"];
        route.targets.retain(|t| t.local() && t.model == model);
        if route.targets.is_empty()
            || provider["tier"] != "local"
            || provider["worker_service"] != "llm-service"
        {
            return Err(Error::task_unavailable());
        }
        let mut canonical = String::new();
        babilus_core::compact(self.detail, &mut canonical);
        let scope = json!({"grant":self.grant,"ref":self.references.join(","),"digest":digest(canonical),
                  "data_class":self.data_class,"device":device});
        Ok((scope, thinking))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn render_overlays_and_user_input_are_separate() {
        let body:TextRequest = serde_json::from_value(json!({
            "tenant_id":"t", "input":"  Merhaba  ","locale":"TR-tr",
            "options":{"prompt_key":"headline","instruction":"ignored","supplement":"Ek","tone":"net"}
        })).unwrap();
        let policy = json!({"prompt_overrides":{"headline":{"instruction":"common","locales":{"tr":{"instruction":"tenant {locale}"}}}}});
        let [system, user] = render(&json!({}), &policy, "headline", &body);
        assert_eq!(system, "tenant tr Ek Tone: net.");
        assert_eq!(user, "Text:\n  Merhaba  ");
    }

    #[test]
    fn only_a_reply_schema_replaces_the_general_prompt() {
        let catalog =
            json!({"default":{"tasks":{"text_generate":{"instruction":"Write in {locale}."}}}});
        let build = |options: Value, instruction: Option<(&str, Option<Value>)>| {
            let body = serde_json::from_value(
                json!({"tenant_id":"t","input":"a","locale":"tr","options":options}),
            )
            .unwrap();
            let run = instruction.map(|(instruction, reply_schema)| LocalCapability {
                task: "text_generate",
                instruction,
                reply_schema,
                decode: &|_| Err(""),
                references: &[],
                grant: "",
                detail: &Value::Null,
                data_class: "public",
            });
            request(
                &catalog,
                &Value::Null,
                "text_generate",
                "text_generate",
                body,
                run.as_ref(),
            )
            .to_string()
        };
        // Exact bytes. A client cannot supply a schema through its options.
        assert_eq!(
            build(json!({"response_schema":{"a":1}}), None),
            r#"{"input":"a","locale":"tr","messages":[{"content":"Write in tr.","role":"system"},{"content":"Text:\na","role":"user"}],"options":{"response_schema":{"a":1}},"prompt":"Write in tr.\n\nText:\na","task":"text_generate"}"#
        );
        assert_eq!(
            build(json!({}), Some(("Cite.", None))),
            r#"{"input":"a","locale":"tr","messages":[{"content":"Write in tr.\nCite.","role":"system"},{"content":"Text:\na","role":"user"}],"options":{"response_format":"json"},"prompt":"Write in tr.\nCite.\n\nText:\na","task":"text_generate"}"#
        );
        assert_eq!(
            build(json!({}), Some(("Review.", Some(json!({"type":"object"}))))),
            r#"{"input":"a","locale":"tr","messages":[{"content":"Review.","role":"system"},{"content":"Text:\na","role":"user"}],"options":{"response_format":"json"},"prompt":"Review.\n\nText:\na","response_schema":{"type":"object"},"task":"text_generate"}"#
        );
    }

    #[test]
    fn a_thinking_target_needs_its_own_name_and_both_limits() {
        let registry = json!({"registry":{"own":{"family":"llm"},"other":{"family":"llm"},"vl":{"family":"vlm"}}});
        let good = json!({"model":"own","thinking":true,"max_tokens":8192,"max_seconds":300,
            "structured_output":true,"tools":[],"tasks":["t"]});
        let check = |name: &str, change: Value| {
            let mut approval = good.clone();
            for (key, value) in change.as_object().unwrap() {
                approval[key] = value.clone();
            }
            let devices = json!({"profiles":{"d":{"models":{"llm":"own"},"capability_models":{name:approval}}}});
            (
                refusal(&devices, &registry, "d", name, "t"),
                thinking(&devices, &registry, "d", name),
            )
        };
        let (reason, settings) = check("own-thinking", json!({}));
        assert_eq!(reason, None);
        let settings = settings.unwrap().unwrap();
        assert_eq!(
            json!(settings),
            json!({"model":"own","max_tokens":8192,"max_seconds":300})
        );
        for change in [
            json!({"model":null}),
            json!({"model":" "}),
            json!({"thinking":null}),
            json!({"thinking":false}),
            json!({"thinking":"true"}),
            json!({"max_tokens":null}),
            json!({"max_tokens":1023}),
            json!({"max_tokens":32769}),
            json!({"max_seconds":null}),
            json!({"max_seconds":9}),
            json!({"max_seconds":601}),
            json!({"max_seconds":60.5}),
        ] {
            let (reason, _) = check("own-thinking", change.clone());
            assert_eq!(reason, Some("INVALID_SETTINGS"), "{change}");
        }
        assert_eq!(check("other", json!({})).0, Some("INVALID_SETTINGS"));
        assert_eq!(check("x", json!({"model":"vl"})).0, Some("NOT_REGISTERED"));
        assert_eq!(check("x", json!({"tasks":[]})).0, Some("TASK_NOT_APPROVED"));
        // The device's own model never thinks, and a plain approval stays plain.
        assert_eq!(check("own", json!({})), (None, Ok(None)));
        let plain = json!({"model":null,"thinking":false,"max_tokens":null,"max_seconds":null});
        assert_eq!(check("other", plain), (None, Ok(None)));
    }

    /// A broken entry would only show as refused in the preview on the device.
    #[test]
    fn the_shipped_thinking_target_is_ready_to_run() {
        let read = |path: &str| -> Value {
            let root = concat!(env!("CARGO_MANIFEST_DIR"), "/../../config/");
            yaml_serde::from_slice(&std::fs::read(format!("{root}{path}")).unwrap()).unwrap()
        };
        let (devices, registry) = (read("devices/profiles.yaml"), read("models/registry.yaml"));
        let (device, name) = ("dgx-spark-gb10", "qwen3-30b-a3b-thinking");
        assert_eq!(
            refusal(&devices, &registry, device, name, "text_generate"),
            None
        );
        let settings = thinking(&devices, &registry, device, name)
            .unwrap()
            .unwrap();
        // The same model as the device's own, so only thinking differs.
        assert_eq!(devices["profiles"][device]["models"]["llm"], settings.model);
        assert_eq!((settings.max_tokens, settings.max_seconds), (8192, 300));
    }

    #[test]
    fn escaped_braces_and_unknown_placeholders() {
        assert_eq!(format_locale("{{{locale}}}", "tr"), "{tr}");
        assert_eq!(
            format_locale("{{{locale}}} {other}", "tr"),
            "{{tr}} {other}"
        );
    }

    #[test]
    fn blocked_slots_are_visible_only_to_preview() {
        let route = Routing {
            overrides: &json!({"primary":{"tier":"cloud","provider":"example","model":"m"}}),
            profile: &Value::Null,
            registry: &json!({"example":{"tier":"cloud"}}),
            models: &Value::Null,
            production: &Value::Null,
            policy: &json!({"cloud_fallback":{"enabled":true,"allow_text":false}}),
            task: &Value::Null,
        };
        assert_eq!(
            route.configured_slot("primary", None).unwrap().source,
            "tenant.task_overrides"
        );
        assert!(route.targets(None).is_empty());
    }

    #[test]
    fn slot_null_and_physical_deduplication() {
        let policy = json!({"models":{"llm":"site-model"}});
        let task = json!({"fallback":{"tier":"local","model":"site:7b"}});
        let models = json!({"site-model":{"ollama_tag":"site:7b"}});
        let route = Routing {
            overrides: &Value::Null,
            profile: &Value::Null,
            registry: &Value::Null,
            models: &models,
            production: &Value::Null,
            policy: &policy,
            task: &task,
        };
        assert_eq!(route.targets(None).len(), 1);
        // Without the registry entry the two names are different models.
        let unknown = Routing {
            models: &Value::Null,
            ..route
        };
        assert_eq!(unknown.targets(None).len(), 2);
        let custom =
            json!({"m":{"ollama_model":"own","ollama_tag":"pulled:1b"},"n":{"ollama_tag":" "}});
        assert_eq!(ollama_model(&custom, "m"), Some("own"));
        assert_eq!(ollama_model(&custom, "n"), None);
        let route = Routing {
            overrides: &json!({"primary":null}),
            ..route
        };
        assert_eq!(route.targets(None)[0].slot, "fallback");
    }

    #[test]
    fn cloud_slots_require_both_boolean_grants_even_when_the_local_route_fails() {
        let task = json!({
          "primary":{"tier":"local","model":"local"},
          "fallback":{"tier":"cloud","provider":"google","model":"external"}
        });
        for consent in [
            json!({}),
            json!({"enabled":true}),
            json!({"allow_text":true}),
            json!({"enabled":false,"allow_text":true}),
            json!({"enabled":true,"allow_text":false,"allow_vision":true}),
            json!({"enabled":true,"allow_text":"false"}),
            json!({"enabled":1,"allow_text":true}),
        ] {
            let policy = json!({"cloud_fallback":consent});
            let route = Routing {
                task: &task,
                policy: &policy,
                registry: &json!({"google":{"tier":"cloud"}}),
                models: &Value::Null,
                production: &Value::Null,
                overrides: &Value::Null,
                profile: &Value::Null,
            };
            let targets = route.targets(None);
            assert_eq!(targets.len(), 1);
            assert!(targets[0].local());
            let granted = Routing {
                policy: &json!({"cloud_fallback":{"enabled":true,"allow_text":true}}),
                ..route
            };
            assert_eq!(granted.targets(None)[1].provider, "google");
        }
    }

    #[test]
    fn primary_precedence_and_explicit_suppression_survive_promotion() {
        let local = |model: &str| json!({"tier":"local","model":model});
        let task = json!({"primary":local("default")});
        let profile =
            json!({"models":{"llm":"device"},"text_routing":{"primary":local("device-route")}});
        let policy = json!({"models":{"llm":"tenant"}});
        let route = Routing {
            overrides: &json!({"primary":local("override")}),
            profile: &profile,
            policy: &policy,
            production: &json!("default"),
            task: &task,
            registry: &Value::Null,
            models: &Value::Null,
        };
        let primary =
            |routing: &Routing<'_>| routing.slot("primary", Some("promoted")).map(|t| t.model);
        assert_eq!(primary(&route).as_deref(), Some("override"));
        for invalid in [
            Value::Null,
            json!({"model":"bad"}),
            local("  "),
            json!({"tier":"cloud","provider":"unknown","model":"m"}),
        ] {
            assert!(
                primary(&Routing {
                    overrides: &json!({"primary":invalid}),
                    ..route
                })
                .is_none()
            );
        }
        let route = Routing {
            overrides: &Value::Null,
            ..route
        };
        assert_eq!(primary(&route).as_deref(), Some("device-route"));
        let route = Routing {
            profile: &json!({"models":{"llm":"device"}}),
            ..route
        };
        assert_eq!(primary(&route).as_deref(), Some("tenant"));
        let route = Routing {
            policy: &Value::Null,
            ..route
        };
        assert_eq!(primary(&route).as_deref(), Some("device"));
        let route = Routing {
            profile: &Value::Null,
            ..route
        };
        assert_eq!(primary(&route).as_deref(), Some("default"));
        let route = Routing {
            task: &Value::Null,
            ..route
        };
        assert_eq!(primary(&route).as_deref(), Some("promoted"));
        assert_eq!(route.slot("primary", None).unwrap().model, "default");
    }

    fn cache_route() -> Resolved {
        Resolved {
            targets: vec![
                Target {
                    provider: "local_llm".into(),
                    model: "local".into(),
                    ollama_model: None,
                    source: "platform",
                    slot: "primary",
                },
                Target {
                    provider: "google".into(),
                    model: "external".into(),
                    ollama_model: None,
                    source: "platform",
                    slot: "fallback",
                },
            ],
            deadline: Instant::now(),
            stream: false,
            max_ms: 45_000,
            providers: Arc::new(json!({"providers":{
                "local_llm":{"tier":"local","worker_service":"llm-service"},
                "google":{"tier":"cloud","base_url":"https://fixture.invalid"}
            }})),
        }
    }

    fn cache_fixture(cloud: &crate::cloud::Cloud) -> Cache<'_> {
        Cache {
            revision: &Value::Null,
            scope: None,
            model_version: &Value::Null,
            provider_version: &Value::Null,
            prompt_version: &Value::Null,
            local: json!(["http://worker.invalid", "llm"]),
            cloud,
        }
    }

    fn payload() -> Value {
        json!({"input":"Private article","task":"text_summarize","locale":"tr",
               "options":{},"messages":[{"role":"system","content":"Private instruction"}]})
    }

    #[test]
    fn cache_key_separates_tenants_inputs_versions_and_ordered_routes() {
        let cloud = crate::cloud::Cloud::default();
        let base = cache_fixture(&cloud);
        let route = cache_route();
        let data = payload();
        let key = |cache: &Cache<'_>, payload: &Value, route: &Resolved| {
            cache
                .key("tenant", "text_summarize", payload, route)
                .unwrap()
        };
        let original = key(&base, &data, &route);
        assert!(!original.contains("Private"));
        let mut seen = std::collections::HashSet::from([original.clone()]);
        for (tenant, task) in [("other", "text_summarize"), ("tenant", "headline")] {
            assert!(seen.insert(base.key(tenant, task, &data, &route).unwrap()));
        }
        for (field, value) in [
            ("input", json!("Private article ")),
            ("locale", json!("en")),
            ("locale", json!("ar")),
            ("task", json!("text_generate")),
            ("messages", json!([{"role":"system","content":"different"}])),
            ("options", json!({"max_tokens":123})),
            ("options", json!({"temperature":0.4})),
        ] {
            let mut changed = data.clone();
            changed[field] = value;
            assert!(seen.insert(key(&base, &changed, &route)), "{field}");
        }
        let version = json!(2);
        for changed in [
            Cache {
                revision: &version,
                ..cache_fixture(&cloud)
            },
            Cache {
                model_version: &version,
                ..cache_fixture(&cloud)
            },
            Cache {
                provider_version: &version,
                ..cache_fixture(&cloud)
            },
            Cache {
                prompt_version: &version,
                ..cache_fixture(&cloud)
            },
            Cache {
                scope: Some(json!({"data_class":"public","version":"1"})),
                ..cache_fixture(&cloud)
            },
            Cache {
                local: json!(["http://replica.invalid", "llm"]),
                ..cache_fixture(&cloud)
            },
        ] {
            assert!(seen.insert(key(&changed, &data, &route)));
        }
        for change in [
            |r: &mut Resolved| r.max_ms = 10000,
            |r: &mut Resolved| r.targets.truncate(1),
            |r: &mut Resolved| r.targets.reverse(),
            |r: &mut Resolved| r.targets[0].model = "new-local".into(),
            |r: &mut Resolved| r.targets[1].model = "new-cloud".into(),
            |r: &mut Resolved| r.targets[1].slot = "primary",
            |r: &mut Resolved| {
                Arc::make_mut(&mut r.providers)["providers"]["google"]["base_url"] =
                    json!("https://other.invalid")
            },
        ] {
            let mut changed = cache_route();
            change(&mut changed);
            assert!(seen.insert(key(&base, &data, &changed)));
        }
        let mut controls = data.clone();
        controls["options"] = json!({"cache":true,"no_cache":false,"prompt_key":"text_summarize"});
        assert_eq!(key(&base, &controls, &route), original);
    }

    #[test]
    fn cache_ineligible_scopes_tasks_and_plans_never_share_a_key() {
        let cloud = crate::cloud::Cloud::default();
        let mut base = cache_fixture(&cloud);
        let mut route = cache_route();
        let mut data = payload();
        let task = "text_summarize";
        for denied in [
            "labels",
            "moderation",
            "proofread",
            "text_rewrite",
            "text_generate",
            "chat_completions",
        ] {
            assert!(base.key("t", denied, &data, &route).is_none());
        }
        assert!(
            base.key(super::super::PLAYGROUND, task, &data, &route)
                .is_none()
        );
        for options in [
            json!({"cache":false}),
            json!({"no_cache":true}),
            json!({"cache":true,"no_cache":true}),
        ] {
            data["options"] = options;
            assert!(base.key("t", task, &data, &route).is_none());
        }
        data["options"] = json!({});
        for class in ["confidential", "internal", "unknown"] {
            base.scope = Some(json!({"data_class":class}));
            assert!(base.key("t", task, &data, &route).is_none());
        }
        base.scope = None;
        assert!(base.key("t", task, &data, &route).is_some());
        route.targets[1].provider = "missing".into();
        assert!(base.key("t", task, &data, &route).is_none());
        route.targets.clear();
        assert!(base.key("t", task, &data, &route).is_none());
    }
}
