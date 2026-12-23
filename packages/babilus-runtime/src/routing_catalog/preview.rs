//! Resolve the same configured text targets as inference. Previews describe
//! blocked slots without opening a connection to any provider.
use super::{FILE, Settings, TEXT_TASKS, local_provider};
use crate::{
    Error, Gateway, capabilities,
    cloud::Cloud,
    config_write::{self, preview_policy, unavailable},
    tenants::policy::{normalize, policy_routing_issues},
    text::{Routing, Target},
};
use axum::{
    Json,
    extract::{
        Query, State,
        rejection::{JsonRejection, QueryRejection},
    },
    http::HeaderMap,
};
use redis::AsyncCommands;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

#[derive(Deserialize)]
pub(super) struct Preview {
    task: String,
    tenant_id: Option<String>,
    #[serde(flatten)]
    extra: std::collections::HashMap<String, String>,
}

fn valid_selector(task: &str) -> bool {
    let Some((id, version)) = task
        .strip_prefix("capability.")
        .and_then(|s| s.split_once('@'))
    else {
        return false;
    };
    (1..=96).contains(&id.len())
        && (1..=32).contains(&version.len())
        && id
            .bytes()
            .chain(version.bytes())
            .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
}

#[derive(Serialize)]
pub(super) struct Plan {
    task: String,
    primary: Option<Value>,
    fallback: Option<Value>,
    timeout_ms: u64,
    stream: bool,
    provider_chain: Vec<Value>,
    blocked_reasons: Vec<String>,
}

impl Plan {
    fn add(&mut self, name: &str, slot: Value, subtask: Option<&str>) {
        let mut entry = json!({"tier":slot["tier"],"provider_id":slot["provider"],
            "model":slot["model"],"key_status":slot["key_status"],"slot":name});
        if let Some(step) = subtask {
            entry["subtask"] = json!(step);
        } else if name == "primary" {
            self.primary = Some(slot);
        } else {
            self.fallback = Some(slot);
        }
        self.provider_chain.push(entry);
    }

    fn text(&mut self, route: &Routing<'_>, promoted: Option<&str>, cloud: &Cloud, cpu: bool) {
        if let Some(remote) = &cloud.remote {
            self.timeout_ms = self.timeout_ms.min(60_000);
            self.stream = self.task == "chat_completions" && route.task["stream"] == true;
            if let Some(target) = remote.target(&self.task, route.policy) {
                self.add("primary", describe(&target, cloud), None);
            } else {
                self.blocked_reasons
                    .push("Remote text route not authorized".into());
            }
            return;
        }
        let mut primary: Option<Target> = None;
        for name in ["primary", "fallback"] {
            let Some(target) = route.configured_slot(name, promoted) else {
                self.blocked_reasons
                    .push(format!("no {name} route configured"));
                continue;
            };
            let access = &route.policy["cloud_fallback"];
            if !target.local() && !(access["enabled"] == true && access["allow_text"] == true) {
                self.blocked_reasons
                    .push(format!("{name}: cloud disallowed by tenant policy"));
                continue;
            }
            if cpu && let Some(reason) = target.cpu_block(cloud) {
                self.blocked_reasons.push(format!("{name}: {reason}"));
                continue;
            }
            if primary.as_ref().is_some_and(|first| {
                first.provider == target.provider
                    && first.physical_model() == target.physical_model()
            }) {
                self.blocked_reasons
                    .push("fallback: same target as primary".into());
                continue;
            }
            self.add(name, describe(&target, cloud), None);
            if name == "primary" {
                primary = Some(target);
            }
        }
        if self.provider_chain.is_empty() {
            self.blocked_reasons.push("empty provider chain".into());
        }
        self.stream = self.task == "chat_completions" && route.task["stream"] == true;
    }

    fn vision(&mut self, route: &Routing<'_>, steps: &[String], mocked: bool, cloud: &Cloud) {
        let fallback = crate::vision::fallback(route.task, route.policy, route.registry);
        for step in steps {
            let feature = if step == "text" { "ocr" } else { step };
            if disabled(route.policy, feature) {
                self.blocked_reasons
                    .push(format!("Feature disabled: {feature}"));
                continue;
            }
            let start = self.provider_chain.len();
            if let Some(provider) = local_provider(route.registry, step)
                && !(provider == "local_vlm" && mocked)
            {
                let slot = json!({"tier":"local","provider":provider,"model":route.task["pipeline"][step],"key_status":"n/a"});
                self.add("primary", slot, Some(step));
            }
            if matches!(step.as_str(), "labels" | "moderation")
                && let Some(slot) = fallback
                && let Some(provider) = slot["provider"].as_str()
            {
                self.add("fallback",json!({"tier":"cloud","provider":provider,"model":slot["model"],"key_status":cloud.status(provider)}),Some(step));
            }
            if start == self.provider_chain.len() {
                self.blocked_reasons
                    .push(format!("{step}: no permitted provider"));
            }
        }
    }

    fn warnings(&self, output: &mut Vec<String>) {
        let task = &self.task;
        if self
            .blocked_reasons
            .iter()
            .any(|reason| reason == "fallback: same target as primary")
        {
            output.push(format!("{task}: fallback duplicates primary"));
        }
        if self.primary.is_none() {
            output.push(format!("{task}: no primary route resolved"));
        }
        if self.fallback.is_none() {
            output.push(format!("{task}: no fallback route configured"));
        }
        for slot in [&self.primary, &self.fallback].into_iter().flatten() {
            if slot["tier"] == "cloud"
                && slot["key_status"] == "missing"
                && let Some(provider) = slot["provider"].as_str()
            {
                output.push(format!("{task}: cloud provider {provider} missing API key"));
            }
        }
    }
}

fn describe(target: &Target, cloud: &Cloud) -> Value {
    let status = if target.local() {
        "n/a"
    } else {
        cloud.status(&target.provider)
    };
    json!({"tier":target.tier(),"provider":target.provider,"model":target.model,"source":target.source,"key_status":status})
}

fn disabled(policy: &Value, feature: &str) -> bool {
    policy["features"].get(feature).is_some_and(|v| v != true)
}

fn denial(policy: &Value, task: &str) -> Option<String> {
    if policy["enabled"] == false {
        return Some("Tenant disabled".into());
    }
    let features: &[&str] = match task {
        "content_enrich" => &["text", "content.enrich"],
        t if TEXT_TASKS.contains(&t) => &["text"],
        "vision_analyze" => &["vision", "vision.analyze"],
        "audio_tts" => &["tts", "audio"],
        "recognize" => &["vision"],
        "transform" => &["transform"],
        "recognize_and_transform" => &["vision", "recognize", "transform"],
        "video_keyframe" => &["video.keyframe", "vision"],
        "image_generate" => &["image_gen", "image.generate"],
        "text_embed" => &["text"],
        "voice_clone"
            if policy["voice_clone"]
                .get("enabled")
                .is_some_and(|v| v != true) =>
        {
            return Some("Voice cloning disabled".into());
        }
        "voice_clone" => &["voice.clone", "tts", "audio"],
        _ => return Some("Unknown inference task".into()),
    };
    std::iter::once(task)
        .chain(features.iter().copied())
        .find(|f| disabled(policy, f))
        .map(|f| format!("Feature disabled: {f}"))
}

struct Context {
    cloud: std::sync::Arc<Cloud>,
    settings: Settings,
    tasks: Value,
    device: Value,
    vision_steps: Vec<String>,
    vlm_mock: bool,
}

impl Context {
    async fn load(app: &Gateway) -> Result<Self, Error> {
        let (settings, snapshot) =
            tokio::try_join!(Settings::load(app), config_write::read(app, FILE))?;
        let device = settings.profile();
        // Execution order follows YAML order, not alphabetical map order.
        let vision_steps = snapshot.document["task_routing"]["sync"]["vision_analyze"]["pipeline"]
            .as_mapping()
            .into_iter()
            .flatten()
            .filter_map(|(key, _)| key.as_str().map(str::to_owned))
            .collect();
        let tasks =
            serde_json::to_value(&snapshot.document["task_routing"]).map_err(|_| unavailable())?;
        Ok(Self {
            cloud: app.cloud.clone(),
            settings,
            tasks,
            device,
            vision_steps,
            vlm_mock: app.bind.is_none()
                && std::env::var("VLM_MOCK")
                    .ok()
                    .and_then(|v| crate::platform::parse_bool(&v))
                    .unwrap_or(true),
        })
    }

    fn resolve(&self, task: &str, policy: &Value, promoted: Option<&str>) -> Plan {
        let kind = if task == "content_enrich" {
            "async"
        } else {
            "sync"
        };
        let route = Routing {
            overrides: &policy["task_overrides"][task],
            profile: &self.device,
            policy,
            registry: &self.settings.providers,
            models: &self.settings.registry,
            task: &self.tasks[kind][task],
            production: &self.settings.defaults["llm"]["production"],
        };
        let mut plan = Plan {
            task: task.into(),
            timeout_ms: route.max_ms(),
            stream: false,
            primary: None,
            fallback: None,
            provider_chain: Vec::new(),
            blocked_reasons: Vec::new(),
        };
        let cpu = self.settings.profile_id == "vps-cpu";
        if let Some(reason) = denial(policy, task) {
            plan.blocked_reasons.push(reason);
        } else if cpu && !TEXT_TASKS.contains(&task) {
            plan.blocked_reasons
                .push("Task unavailable on this deployment".into());
        } else if task == "audio_tts" {
            if let Some((provider, model)) = self.settings.speech() {
                plan.add(
                    "primary",
                    json!({"tier":"local","model":model,"source":"platform.provider",
                    "provider":provider,"key_status":"n/a"}),
                    None,
                );
            } else {
                plan.blocked_reasons
                    .push("Speech provider unavailable".into());
            }
        } else if task == "vision_analyze" {
            plan.vision(&route, &self.vision_steps, self.vlm_mock, &self.cloud);
        } else if TEXT_TASKS.contains(&task) {
            plan.text(&route, promoted, &self.cloud, cpu);
        } else {
            plan.blocked_reasons.push("No text or vision route".into());
        }
        plan
    }
}

pub(super) async fn effective(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Result<Query<Preview>, QueryRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let Query(params) = query.map_err(|_| Error::invalid())?;
    if params.task.is_empty() || params.tenant_id.as_ref().is_some_and(String::is_empty) {
        return Err(Error::invalid());
    }
    if params.task.starts_with("capability.") {
        if !valid_selector(&params.task) || params.tenant_id.is_none() || !params.extra.is_empty() {
            return Err(Error::invalid());
        }
        let policy = preview_policy(&app, params.tenant_id.as_deref()).await?;
        let decision = capabilities::decide(&policy, &params.task);
        return Ok(Json(json!({
            "task": params.task, "primary": null, "fallback": null, "stream": false,
            "provider_chain": [],
            "blocked_reasons": if decision.allowed() { vec![] } else { vec![decision.reason] },
            "capability_decision": decision.preview()
        })));
    }
    let task = params.task.replace('.', "_");
    let policy = preview_policy(&app, params.tenant_id.as_deref()).await?;
    let ctx = Context::load(&app).await?;
    let mut plan = ctx.resolve(&task, &policy, None);
    if plan
        .primary
        .as_ref()
        .is_some_and(|entry| entry["source"] == "platform.registry")
        && let Ok(model) = app
            .stores
            .redis
            .clone()
            .get::<_, String>("models:production:llm")
            .await
        && !model.is_empty()
    {
        plan = ctx.resolve(&task, &policy, Some(&model));
    }
    Ok(Json(json!(plan)))
}

pub(super) async fn check(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Query(query): Query<Vec<(String, String)>>,
    body: Result<Json<Value>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let policy = body
        .ok()
        .and_then(|Json(value)| normalize(value))
        .ok_or_else(Error::invalid)?;
    let selector = query.iter().find(|(k, _)| k == "task");
    if let Some((_, task)) = selector
        && (query.len() != 1 || !valid_selector(task))
    {
        return Err(Error::invalid());
    }
    let ctx = Context::load(&app).await?;
    let errors = policy_routing_issues(&policy, &ctx.settings.registry, &ctx.settings.providers);
    let mut warnings = Vec::new();
    for task in TEXT_TASKS {
        ctx.resolve(task, &policy, None).warnings(&mut warnings);
    }
    let mut result = json!({"valid":errors.is_empty(),"errors":errors,"warnings":warnings});
    if let Some((_, task)) = selector {
        result["capability_decision"] = capabilities::decide(&policy, task).preview();
    }
    Ok(Json(result))
}
