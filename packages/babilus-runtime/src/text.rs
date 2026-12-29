//! Text endpoints. Guard each request, including a result cache hit.
mod plan;
mod schema;

use crate::{Error, Gateway, filter::Filter, local::Failure};
use axum::{
    Json, Router,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    routing::post,
};
use plan::Plan;
use redis::AsyncCommands;
use serde::Deserialize;
use serde_json::{Map, Value, json};
use std::time::Duration;
use tokio::time::{Instant, timeout, timeout_at};

use crate::playground::{Access, PLAYGROUND, default_locale, supplied_tenant};
pub(crate) use plan::{
    Routing, Target, Thinking, instruction, ollama_model, refusal, render, thinking, timeout_ms,
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct TextRequest {
    // Playground requests may omit tenant_id. Explicit null is invalid everywhere.
    #[serde(default, deserialize_with = "supplied_tenant")]
    pub(crate) tenant_id: Option<String>,
    pub(crate) input: String,
    #[serde(default = "default_locale")]
    pub(crate) locale: String,
    #[serde(default)]
    pub(crate) options: Map<String, Value>,
}

impl TextRequest {
    fn valid(&self) -> bool {
        !self.locale.trim().is_empty()
            && !self.input.trim().is_empty()
            && ["cache", "no_cache", "stream"]
                .iter()
                .all(|key| self.options.get(*key).is_none_or(Value::is_boolean))
            && self
                .options
                .get("tone")
                .is_none_or(|v| v.as_str().is_some_and(|s| !s.trim().is_empty()))
            && self.options.get("style").is_none_or(Value::is_string)
            && self
                .options
                .get("max_tokens")
                .is_none_or(|v| v.is_i64() || v.is_u64())
    }

    pub(crate) fn prompt_key<'a>(&'a self, task: &'a str) -> &'a str {
        match self
            .options
            .get("prompt_key")
            .and_then(Value::as_str)
            .map(str::trim)
        {
            None | Some("") => task,
            Some("feed_enrich") => "content_enrich",
            Some("feed_classify") => "content_classify",
            Some(key) => key,
        }
    }
}

pub fn routes() -> Router<Gateway> {
    let mut router = Router::new();
    for (path, task) in [
        ("summarize", "text_summarize"),
        ("rewrite", "text_rewrite"),
        ("generate", "text_generate"),
        ("translate", "text_translate"),
    ] {
        router = router
            .route(
                &format!("/v1/text/{path}"),
                endpoint(task, path, Access::Tenant),
            )
            .route(
                &format!("/v1/admin/playground/text/{path}"),
                endpoint(task, path, Access::Playground),
            );
    }
    router
}

fn endpoint(
    task: &'static str,
    path: &'static str,
    access: Access,
) -> axum::routing::MethodRouter<Gateway> {
    post(
        move |State(app): State<Gateway>,
              headers: HeaderMap,
              payload: Result<Json<TextRequest>, JsonRejection>| async move {
            let (policy, request, tenant) = timeout(Duration::from_secs(3), async {
                let policy = access.policy(&app, &headers).await?;
                let Json(request) = payload.map_err(|_| Error::invalid())?;
                if !request.valid() {
                    return Err(Error::invalid());
                }
                let supplied = access.requested_tenant(request.tenant_id.as_deref())?;
                let key = request.prompt_key(task);
                let mut features = vec!["text", task, key];
                if key == "content_enrich" {
                    features.push("content.enrich");
                }
                let tenant = app.stores.guard(&policy, Some(supplied), &features).await?;
                Ok((policy, request, tenant))
            })
            .await
            .map_err(|_| Error::auth())??;
            let response = execute(&app, task, request, &policy, &tenant).await?;
            if response.status().is_success() {
                access
                    .audit(&app, &headers, &format!("text/{path}"))
                    .await?;
            }
            Ok::<_, Error>(response)
        },
    )
}

struct Completion {
    source: &'static str,
    output: String,
    model: String,
    usage: Value,
    slot: Option<&'static str>,
    attempts: Vec<Value>,
    /// The local engine's own name for the requested model. Only pinned runs depend on it.
    confirmed: Option<String>,
}

fn usage(raw: &Value) -> Value {
    if !raw.is_object() {
        return Value::Null;
    }
    let cached = raw["meter"] == "cache";
    let count = |name: &str| {
        if cached {
            return None;
        }
        raw[name]
            .as_u64()
            .or_else(|| raw[name].as_f64().filter(|v| *v >= 0.0).map(|v| v as u64))
    };
    let input = count("input_tokens").unwrap_or_default();
    let output = count("output_tokens").unwrap_or_default();
    let total = count("total_tokens")
        .filter(|n| *n > 0)
        .unwrap_or_else(|| input.saturating_add(output));
    let meter = match raw["meter"].as_str() {
        Some("estimate") => "estimate",
        Some("cache") => "cache",
        _ => "provider",
    };
    json!({
        "input_tokens":input, "output_tokens":output, "total_tokens":total, "meter":meter,
        "cache_read_input_tokens":count("cache_read_input_tokens"),
        "cache_creation_input_tokens":count("cache_creation_input_tokens")
    })
}

pub(crate) fn visible(raw: &str) -> String {
    let mut filter = Filter::default();
    filter.feed(raw) + &filter.finish()
}

// This value stays out of the serializable response and job payload. Only a
// committed usage record (or terminal job transaction) may make a cache hit free.
pub(crate) struct CacheWrite {
    key: String,
    data: String,
    deadline: Instant,
}

impl CacheWrite {
    pub(crate) async fn publish(self, app: &Gateway) {
        if Instant::now() >= self.deadline {
            return;
        }
        let _ = timeout_at(
            self.deadline
                .min(Instant::now() + Duration::from_millis(150)),
            app.stores
                .redis
                .clone()
                .set_ex::<_, _, ()>(self.key, self.data, 7 * 24 * 3600),
        )
        .await;
    }
}

async fn cache_hit(app: &Gateway, plan: &Plan, key: &str) -> Option<Completion> {
    let raw: Option<Vec<u8>> = app.stores.redis.clone().get(key).await.ok()?;
    let entry = crate::worker_json::decode(&raw?)?;
    let model = entry["model"].as_str()?;
    let output = visible(entry["output"].as_str()?);
    // A cache hit must belong to the authorized tier, provider and model.
    let target = plan.targets.iter().find(|target| {
        entry["source"] == target.tier()
            && target.label() == model
            && (target.local() || app.cloud.configured(&target.provider))
    })?;
    if output.trim().is_empty()
        || (schema::structured(&plan.key) && schema::validate(&plan.key, &output).ok()? != output)
    {
        return None;
    }
    Some(Completion {
        source: target.tier(),
        output,
        model: model.to_owned(),
        usage: usage(&json!({"meter":"cache"})),
        slot: None,
        attempts: vec![
            json!({"tier":"cache","model":model,"status":"ok","provider":"result_cache"}),
        ],
        confirmed: None,
    })
}

async fn infer(
    app: &Gateway,
    plan: &Plan,
    target: &Target,
    permit: &mut crate::gpu::Permit,
) -> Result<(String, Value, Option<String>), Failure> {
    let _provider = crate::operations::provider_span();
    if !target.local() {
        let input = crate::cloud::Text {
            provider: &target.provider,
            model: &target.model,
            prompt: plan.payload["prompt"].as_str().ok_or(())?,
            messages: Some(&plan.payload["messages"]),
            max_tokens: plan.payload["options"]["max_tokens"]
                .as_u64()
                .filter(|n| *n > 0)
                .unwrap_or(1024),
        };
        let response = crate::cloud::complete(
            app,
            &input,
            plan.deadline.saturating_duration_since(Instant::now()),
        )
        .await
        .map_err(drop)?;
        return Ok((response.output, usage(&response.usage), None));
    }
    let thinking = plan.payload["thinking"] == true;
    if let Some(mode) = app.direct_text {
        let input = crate::local::Input {
            model: &target.model,
            ollama_model: target.ollama_model.as_deref(),
            prompt: plan.payload["prompt"].as_str().ok_or(())?,
            messages: Some(&plan.payload["messages"]),
            options: &plan.payload["options"],
            schema: plan.payload.get("response_schema"),
            thinking,
        };
        let reply = permit
            .run(crate::local::complete(app, mode, &input, plan.deadline))
            .await??;
        return Ok((reply.output, usage(&reply.usage), reply.confirmed));
    }
    let service = "llm-service";
    let worker = app.workers.url(service).ok_or(())?;
    let remaining = plan.deadline.saturating_duration_since(Instant::now());
    if remaining.is_zero() {
        return Err(Failure::Unavailable);
    }
    let mut payload = plan.payload.clone();
    payload["model"] = json!(target.model);
    payload["ollama_model"] = json!(target.ollama_model);
    payload["timeout_seconds"] = json!(remaining.as_secs_f64());
    let request = app
        .http
        .post(format!("{worker}/infer"))
        .timeout(remaining)
        .json(&payload)
        .send();
    let mut response = permit
        .run(request)
        .await?
        .and_then(reqwest::Response::error_for_status)
        .map_err(drop)?;
    let mut bytes = Vec::new();
    while let Some(chunk) = permit.run(response.chunk()).await?.map_err(drop)? {
        if bytes.len() + chunk.len() > 24 * 1024 * 1024 {
            return Err(Failure::Unavailable);
        }
        bytes.extend_from_slice(&chunk);
    }
    let data = crate::worker_json::decode(&bytes).ok_or(())?;
    if data["status"] != "completed" {
        return Err(Failure::from_worker(&data["code"]));
    }
    // An llm-service image that does not know the setting answers without it.
    if thinking && data["thinking"] != true {
        return Err(Failure::NotThinking);
    }
    let output = data["output"]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or(())?;
    let confirmed = crate::local::Engine::from_worker(&data["engine"]).and_then(|engine| {
        engine.confirm(
            &target.model,
            target.ollama_model.as_deref(),
            &data["engine_model"],
        )
    });
    Ok((output.to_owned(), usage(&data["usage"]), confirmed))
}

async fn run_chain(
    app: &Gateway,
    plan: &Plan,
    attempts: &mut Vec<Value>,
) -> Result<Completion, Error> {
    for target in &plan.targets {
        if Instant::now() >= plan.deadline {
            break;
        }
        let mut attempt = json!({"tier":target.tier(),"slot":target.slot,"model":target.model,"status":"skipped"});
        if !target.local() {
            attempt["provider"] = json!(target.provider);
            if !app.cloud.configured(&target.provider) {
                attempt["reason"] = json!("missing_api_key");
                attempts.push(attempt);
                continue;
            }
        }
        if timeout_at(
            plan.deadline,
            app.stores.circuit_open(target.tier(), &target.label()),
        )
        .await
        .map_err(|_| Error::backend())?
        .map_err(|_| Error::backend())?
        {
            attempt["reason"] = json!("circuit_open");
            attempts.push(attempt);
            continue;
        }
        let started = Instant::now();
        if started >= plan.deadline {
            break;
        }
        let Ok(mut permit) = target.admit(app, plan.deadline).await else {
            attempt["status"] = json!("failed");
            attempts.push(attempt);
            continue;
        };
        attempts.push(attempt);
        let attempt = attempts.last_mut().expect("just pushed");
        let result = timeout_at(plan.deadline, infer(app, plan, target, &mut permit)).await;
        let lost = permit.lost();
        drop(permit);
        attempt["latency_ms"] = json!(started.elapsed().as_millis());
        attempt["model"] = json!(target.label());
        let failure = match &result {
            Ok(Err(failure)) => *failure,
            _ => Failure::Unavailable,
        };
        if let Ok(Ok((output, usage, confirmed))) = result
            && !lost
            && Instant::now() < plan.deadline
        {
            if !plan.pinned {
                let _ = timeout_at(
                    plan.deadline,
                    app.stores
                        .finish_attempt(target.tier(), &target.label(), true),
                )
                .await;
            }
            attempt["status"] = json!("ok");
            return Ok(Completion {
                output,
                source: target.tier(),
                model: target.label(),
                usage,
                slot: Some(target.slot),
                attempts: attempts.clone(),
                confirmed,
            });
        }
        // An evaluation must not open or close the circuit that live traffic uses.
        if !lost && !plan.pinned {
            app.stores.fail_attempt(target).await;
        }
        attempt["status"] = json!("failed");
        // Only an evaluation asks for thinking, and it has no other target.
        let message = match failure {
            Failure::Unavailable => continue,
            Failure::OutputLimit => "The output limit was used up before the answer was complete",
            Failure::NotThinking => "The engine did not confirm that the model was thinking",
        };
        return Err(Error::new(StatusCode::BAD_GATEWAY, failure.code(), message));
    }
    Err(Error::inference(
        attempts
            .iter()
            .map(|a| {
                json!({
                    "slot":a["slot"],"tier":a["tier"],"status":a["status"]
                })
            })
            .collect(),
    ))
}

enum TextFailure {
    Gateway(Error),
    Schema {
        key: String,
        message: String,
        measured: i64,
    },
}

impl From<Error> for TextFailure {
    fn from(error: Error) -> Self {
        Self::Gateway(error)
    }
}

impl Completion {
    fn cloud_tokens(&self) -> i64 {
        if self.source == "cloud" && self.usage["meter"] != "cache" {
            self.usage["total_tokens"].as_i64().unwrap_or_default()
        } else {
            0
        }
    }

    fn routing(&self) -> Value {
        json!({"source":self.source,"model":self.model,"resolved_slot":self.slot,"attempts":self.attempts})
    }
}

// Both synchronous and queued callers share provider selection and the exact
// cache identity. Usage belongs to the caller's transaction.
async fn complete(
    app: &Gateway,
    task: &str,
    request: TextRequest,
    policy: &Value,
    tenant: &str,
) -> Result<(Completion, Option<CacheWrite>), TextFailure> {
    let plan = Plan::load(app, task, request, policy, tenant, None).await?;
    run_plan(app, policy, plan, None, &mut vec![]).await
}

async fn run_plan(
    app: &Gateway,
    policy: &Value,
    plan: Plan,
    capability: Option<&LocalCapability<'_>>,
    attempts: &mut Vec<Value>,
) -> Result<(Completion, Option<CacheWrite>), TextFailure> {
    if let Some(key) = plan.cache_key.as_deref()
        && let Ok(Some(hit)) = timeout_at(plan.deadline, cache_hit(app, &plan, key)).await
        && capability.is_none_or(|run| (run.decode)(&hit.output).is_ok())
    {
        crate::tenants::require_current(app, policy).await?;
        *attempts = hit.attempts.clone();
        attempts[0]["total_tokens"] = json!(0);
        return Ok((hit, None));
    }
    // A pinned run has no stored policy that could change while it runs.
    let recheck = capability.is_some() && !plan.pinned;
    if recheck {
        crate::tenants::require_current(app, policy).await?;
    }
    let mut answer = run_chain(app, &plan, attempts).await?;
    if plan.pinned {
        if let Some(name) = answer.confirmed.take() {
            if let Some(last) = attempts.last_mut() {
                last["engine_model"] = json!(name);
            }
        } else {
            return Err(Error::new(
                StatusCode::BAD_GATEWAY,
                "MODEL_MISMATCH",
                "The engine did not confirm that the chosen model answered",
            )
            .into());
        }
    }
    if answer.usage["meter"] == "provider"
        && let Some(last) = attempts.last_mut()
    {
        last["total_tokens"] = answer.usage["total_tokens"].clone();
    }
    if recheck {
        crate::tenants::require_current(app, policy).await?;
    }
    answer.output = visible(&answer.output);
    if schema::structured(&plan.key) {
        answer.output =
            schema::validate(&plan.key, &answer.output).map_err(|message| TextFailure::Schema {
                message,
                key: plan.key,
                measured: if answer.usage["meter"] == "provider" {
                    answer.cloud_tokens()
                } else {
                    0
                },
            })?;
    }
    let cache = plan
        .cache_key
        .filter(|_| !answer.output.trim().is_empty())
        .map(|key| CacheWrite {
            key,
            data: json!({"model":answer.model,"output":answer.output,"source":answer.source})
                .to_string(),
            deadline: plan.deadline,
        });
    Ok((answer, cache))
}

pub(crate) struct LocalCapability<'a> {
    pub task: &'static str,
    pub instruction: &'a str,
    /// With a schema the instruction is the whole system message. Without one it
    /// follows the general prompt of the task.
    pub reply_schema: Option<Value>,
    /// The error is the rule that refused the answer. Only stored comparisons keep it.
    pub decode: &'a (dyn Fn(&str) -> Result<Value, &'static str> + Sync),
    pub references: &'a [String],
    pub grant: &'a str,
    pub detail: &'a Value,
    pub data_class: &'a str,
}

#[derive(Default)]
pub(crate) struct RunTrace {
    pub attempts: Vec<Value>,
    pub timeout: bool,
    pub refusal: Option<&'static str>,
    // All phases of one capability share the first model's time budget.
    deadline: Option<Instant>,
}

pub(crate) async fn run_capability(
    app: &Gateway,
    policy: &Value,
    tenant: &str,
    locale: &str,
    input: &str,
    scope: &LocalCapability<'_>,
    trace: &mut RunTrace,
) -> Result<(Value, Option<CacheWrite>), Error> {
    app.config.require_local_engine()?;
    let request = TextRequest {
        tenant_id: Some(tenant.to_owned()),
        locale: locale.to_owned(),
        input: input.to_owned(),
        options: Map::new(),
    };
    let mut plan = Plan::load(app, scope.task, request, policy, tenant, Some(scope)).await?;
    if let Some(limit) = trace.deadline {
        plan.deadline = plan.deadline.min(limit);
        // Reload policy and admission for verification, but never switch models.
        let first = trace.attempts.last().ok_or_else(Error::backend)?;
        plan.targets
            .retain(|t| first["model"] == t.label() && t.local());
        if plan.targets.is_empty() {
            return Err(Error::task_unavailable());
        }
    }
    trace.deadline = Some(plan.deadline);
    let deadline = plan.deadline;
    let failed = || Error::inference(Vec::new());
    let result = timeout_at(
        deadline,
        run_plan(app, policy, plan, Some(scope), &mut trace.attempts),
    )
    .await;
    trace.timeout = Instant::now() >= deadline;
    let (answer, cache) = result.map_err(|_| failed())?.map_err(|err| match err {
        TextFailure::Gateway(e) if e.code != "INFERENCE_FAILED" => e,
        _ => failed(),
    })?;
    let output = (scope.decode)(&answer.output).map_err(|rule| {
        trace.refusal = Some(rule);
        Error::new(
            StatusCode::BAD_GATEWAY,
            "SCHEMA_VALIDATION_FAILED",
            "Invalid capability output",
        )
    })?;
    if Instant::now() >= deadline {
        trace.timeout = true;
        return Err(failed());
    }
    Ok((output, cache))
}

async fn execute(
    app: &Gateway,
    task: &str,
    request: TextRequest,
    policy: &Value,
    tenant: &str,
) -> Result<Response, Error> {
    let (answer, cache) = match complete(app, task, request, policy, tenant).await {
        Ok(answer) => answer,
        Err(TextFailure::Gateway(error)) => return Err(error),
        Err(TextFailure::Schema { message, key, .. }) => {
            let error =
                json!({"code":"SCHEMA_VALIDATION_FAILED","message":message,"prompt_key":key});
            return Ok((
                StatusCode::BAD_GATEWAY,
                Json(json!({"detail":{"error":error}})),
            )
                .into_response());
        }
    };
    app.stores
        .record_usage(tenant, answer.cloud_tokens())
        .await?;
    if let Some(write) = cache {
        write.publish(app).await;
    }
    Ok(Json(json!({
        "output":answer.output,"source":answer.source,"usage":answer.usage,
        "routing":answer.routing()
    }))
    .into_response())
}

pub(crate) async fn enrich(
    app: &Gateway,
    tenant: &str,
    policy: &Value,
    options: &Value,
) -> Result<(Value, Option<CacheWrite>), (&'static str, i64)> {
    let input = options["input"]
        .as_str()
        .map(str::trim)
        .filter(|v| !v.is_empty())
        .ok_or(("Job rejected", 0))?;
    let locale = options["locale"]
        .as_str()
        .filter(|s| !s.is_empty())
        .unwrap_or("tr");
    let hash = options["content_hash"]
        .as_str()
        .map(str::trim)
        .filter(|s| !s.is_empty());
    let mut options = options.as_object().ok_or(("Job rejected", 0))?.clone();
    if !options
        .get("prompt_key")
        .and_then(Value::as_str)
        .is_some_and(|s| !s.is_empty())
    {
        options.insert("prompt_key".to_owned(), json!("content_enrich"));
    }
    options.insert("response_format".to_owned(), json!("json"));
    options.entry("max_tokens").or_insert(json!(1500));
    options.entry("temperature").or_insert(json!(0.2));
    let request = TextRequest {
        tenant_id: Some(tenant.to_owned()),
        input: input.to_owned(),
        locale: locale.to_owned(),
        options,
    };
    let (mut answer, cache) = complete(app, "content_enrich", request, policy, tenant)
        .await
        .map_err(|failure| match failure {
            TextFailure::Schema { measured, .. } => ("SCHEMA_VALIDATION_FAILED", measured),
            TextFailure::Gateway(e)
                if matches!(e.code, "INFERENCE_FAILED" | "TASK_UNAVAILABLE") =>
            {
                (e.code, 0)
            }
            TextFailure::Gateway(_) => ("Internal job error", 0),
        })?;
    if let Some(usage) = answer.usage.as_object_mut() {
        usage.retain(|_, v| !v.is_null());
    }
    Ok((
        json!({"enrichment":{
            "output":answer.output,"source":answer.source,"model":answer.model,
            "routing":answer.routing(),"usage":answer.usage,"content_hash":hash
        }}),
        cache,
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn request_validation_and_aliases() {
        let mut request: TextRequest =
            serde_json::from_value(json!({"tenant_id":"tenant","input":"خبر"})).unwrap();
        assert!(request.valid());
        assert_eq!(request.locale, "tr");
        for bad in [
            json!({"cache":"no"}),
            json!({"max_tokens":true}),
            json!({"tone":" "}),
        ] {
            request.options = bad.as_object().unwrap().clone();
            assert!(!request.valid());
        }
        request.options = json!({"prompt_key":"feed_enrich"})
            .as_object()
            .unwrap()
            .clone();
        assert_eq!(request.prompt_key("text_generate"), "content_enrich");
    }
}
