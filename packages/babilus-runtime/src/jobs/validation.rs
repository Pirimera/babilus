use super::*;
use serde_json::Map;
use std::collections::{BTreeMap, HashSet};

#[derive(Deserialize)]
pub(super) struct Submission {
    pub tenant_id: String,
    pub job_type: String,
    input_urls: Vec<BTreeMap<String, String>>,
    pub callback_url: String,
    pub callback_secret: String,
    #[serde(default)]
    processing: Map<String, Value>,
    #[serde(default)]
    options: Map<String, Value>,
    #[serde(default = "normal")]
    pub priority: String,
    pub idempotency_key: Option<String>,
}
fn normal() -> String {
    "normal".into()
}

fn bad(code: &'static str, message: &'static str) -> Error {
    Error::new(StatusCode::BAD_REQUEST, code, message)
}
pub(super) fn secret(value: &str) -> Result<(), Error> {
    if value.trim().chars().count() < 8 {
        return Err(bad(
            "INVALID_CALLBACK_SECRET",
            "callback_secret must be at least 8 characters",
        ));
    }
    if value.chars().count() > 256 {
        return Err(bad(
            "INVALID_CALLBACK_SECRET",
            "callback_secret must be at most 256 characters",
        ));
    }
    Ok(())
}

pub(super) fn available(kind: &str) -> Result<(), Error> {
    let code = match kind {
        "image.generate" => "IMAGE_GENERATION_UNAVAILABLE",
        "voice.clone" => "VOICE_CLONE_UNAVAILABLE",
        _ => return Ok(()),
    };
    Err(Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        code,
        "Job capability unavailable",
    ))
}

async fn check_cpu_route(app: &Gateway, kind: &str, policy: &Value) -> Result<(), Error> {
    if kind != "content.enrich" || !babilus_core::permitted(policy, &parents(kind)?) {
        return Err(Error::task_unavailable());
    }
    crate::text::Routing::resolve(app, "content_enrich", policy).await?;
    Ok(())
}

// Use the caller's transaction. Do not wait for another pool slot while holding a job lock.
pub(super) async fn republishable(
    app: &Gateway,
    tx: &Transaction<'_>,
    tenant: &str,
    kind: &str,
) -> Result<(), Error> {
    if !app.config.cpu_only() {
        return Ok(());
    }
    available(kind)?;
    if kind != "content.enrich" {
        return Err(Error::task_unavailable());
    }
    let policy = tx
        .query_opt(
            "SELECT policy_json FROM tenant_policies WHERE tenant_id=$1",
            &[&tenant],
        )
        .await
        .map_err(|_| backend())?
        .and_then(|row| crate::tenants::policy::normalize(row.get(0)))
        .filter(|policy| policy["tenant_id"] == tenant)
        .ok_or_else(Error::task_unavailable)?;
    check_cpu_route(app, kind, &policy).await
}

impl Submission {
    pub fn payload(&self) -> Value {
        json!({"input_urls":self.input_urls,"options":self.options,"processing":self.processing})
    }
    pub async fn validate(&self, app: &Gateway, policy: &Value) -> Result<(), Error> {
        crate::require_tenant_match(policy, &self.tenant_id)?;
        let kind = self.job_type.trim();
        let required = parents(kind)?;
        if self.callback_url.trim().is_empty() {
            return Err(bad("INVALID_CALLBACK_URL", "callback_url is required"));
        }
        secret(&self.callback_secret)?;
        if kind == "capability.run" {
            crate::capabilities::Job::authorize(&self.payload(), policy, &self.callback_url)?;
        } else if kind == "content.enrich" {
            if ["cache", "no_cache"]
                .iter()
                .any(|name| self.options.get(*name).is_some_and(|v| !v.is_boolean()))
            {
                return Err(bad("INVALID_OPTIONS", "Cache options must be booleans"));
            }
            if self
                .options
                .get("input")
                .and_then(Value::as_str)
                .is_none_or(|s| s.trim().is_empty())
            {
                return Err(bad(
                    "INVALID_OPTIONS",
                    "content.enrich requires options.input (non-empty text)",
                ));
            }
        } else if self.input_urls.is_empty() {
            return Err(bad(
                "INVALID_INPUT_URLS",
                "input_urls must contain at least one entry",
            ));
        }
        if self.input_urls.len() > 20 {
            return Err(bad(
                "INVALID_INPUT_URLS",
                "input_urls exceeds maximum of 20",
            ));
        }
        if self
            .input_urls
            .iter()
            .any(|entry| entry.get("url").is_none_or(|url| url.trim().is_empty()))
        {
            return Err(bad("INVALID_INPUT_URLS", "Input URL is required"));
        }
        if !matches!(
            self.priority.as_str(),
            "normal" | "high" | "low" | "critical"
        ) {
            return Err(bad(
                "INVALID_PRIORITY",
                "priority must be one of: critical, high, low, normal",
            ));
        }
        if let Some(k) = &self.idempotency_key {
            if k.trim().is_empty() {
                return Err(bad(
                    "INVALID_IDEMPOTENCY_KEY",
                    "idempotency_key cannot be empty",
                ));
            }
            if k.chars().count() > 128 {
                return Err(bad(
                    "INVALID_IDEMPOTENCY_KEY",
                    "idempotency_key must be at most 128 characters",
                ));
            }
        }
        let catalog = providers(app, kind).await?;
        let names = expand(&catalog, kind, &self.options, required)?;
        let required: Vec<_> = names.iter().map(String::as_str).collect();
        app.stores
            .guard(policy, Some(&self.tenant_id), &required)
            .await?;
        available(kind)?;
        if app.config.cpu_only() {
            check_cpu_route(app, kind, policy).await?;
        }
        let invalid = || bad("INVALID_URL", "Untrusted destination");
        // Bound validation across the whole list rather than multiplying the
        // DNS timeout by the maximum number of inputs.
        tokio::time::timeout(std::time::Duration::from_secs(10), async {
            app.outbound.validate_callback(&self.callback_url).await?;
            for entry in &self.input_urls {
                app.outbound.validate_input(&entry["url"]).await?;
            }
            Ok::<_, babilus_jobs::outbound::Blocked>(())
        })
        .await
        .map_err(|_| invalid())?
        .map_err(|_| invalid())?;
        Ok(())
    }
}

pub(crate) fn parents(kind: &str) -> Result<Vec<&'static str>, Error> {
    let required = match kind {
        "capability.run" => vec!["capability_run", "text", "capability.run"],
        "content.enrich" => vec!["content_enrich", "text", "content.enrich"],
        "vision.analyze" => vec!["vision_analyze", "vision", "vision.analyze"],
        "recognize" => vec!["recognize", "vision"],
        "transform" => vec!["transform"],
        "recognize_and_transform" => vec![
            "recognize_and_transform",
            "vision",
            "recognize",
            "transform",
        ],
        "video.keyframe" => vec!["video_keyframe", "video.keyframe", "vision", "labels"],
        "image.generate" => vec!["image_generate", "image_gen", "image.generate"],
        "voice.clone" => vec!["voice_clone", "voice.clone", "tts", "audio"],
        _ => {
            return Err(bad(
                "UNSUPPORTED_JOB_TYPE",
                "Unsupported job_type. Supported: capability.run, content.enrich, image.generate, recognize, recognize_and_transform, transform, video.keyframe, vision.analyze, voice.clone",
            ));
        }
    };

    Ok(required)
}
pub(crate) async fn providers(app: &Gateway, kind: &str) -> Result<yaml_serde::Value, Error> {
    if matches!(
        kind,
        "recognize" | "recognize_and_transform" | "transform" | "video.keyframe"
    ) {
        app.config.ordered_yaml("providers.yaml").await
    } else {
        Ok(yaml_serde::Value::Null)
    }
}

pub(crate) fn expand(
    providers: &yaml_serde::Value,
    kind: &str,
    options: &Map<String, Value>,
    parents: Vec<&'static str>,
) -> Result<Vec<String>, Error> {
    let mut required: Vec<&str> = parents;
    if kind == "content.enrich"
        && let Some(key) = options
            .get("prompt_key")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|key| !key.is_empty())
    {
        required.push(match key {
            "feed_enrich" => "content_enrich",
            "feed_classify" => "content_classify",
            k => k,
        });
    }
    let tasks = options.get("tasks");
    match kind {
        "vision.analyze" => {
            if let Some(raw) = tasks {
                let invalid = || {
                    bad(
                        "INVALID_OPTIONS",
                        "vision.analyze requires a non-empty list of distinct, supported tasks",
                    )
                };
                let list = raw
                    .as_array()
                    .filter(|v| (1..=4).contains(&v.len()))
                    .ok_or_else(invalid)?;
                let mut seen = HashSet::new();
                for item in list {
                    let name = item
                        .as_str()
                        .filter(|s| matches!(*s, "labels" | "moderation" | "text" | "faces"))
                        .ok_or_else(invalid)?;
                    if !seen.insert(name) {
                        return Err(invalid());
                    }
                    required.push(if name == "text" { "ocr" } else { name });
                }
            } else {
                required.extend(["labels", "moderation"]);
            }
        }
        "recognize" | "recognize_and_transform" => {
            let names: Vec<Option<&str>> =
                if let Some(raw) = tasks.and_then(Value::as_array).filter(|v| !v.is_empty()) {
                    raw.iter().map(Value::as_str).collect()
                } else {
                    providers["job_routing"]["recognize"]
                        .as_mapping()
                        .ok_or_else(Error::backend)?
                        .values()
                        .map(yaml_serde::Value::as_str)
                        .collect()
                };
            for name in names {
                let name = name.ok_or_else(Error::invalid)?;
                required.push(if name == "text" { "ocr" } else { name });
            }
        }
        _ => {}
    }

    Ok(required.into_iter().map(str::to_owned).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn callback_secret_checks_trimmed_minimum_but_original_maximum() {
        for (value, valid) in [
            ("      \n\t".to_owned(), false),
            (" şşşşşşş ".to_owned(), false),
            (" şşşşşşşş ".to_owned(), true),
            ("🔑".repeat(256), true),
            (format!(" {}", "🔑".repeat(256)), false),
        ] {
            let result = secret(&value);
            assert_eq!(result.is_ok(), valid);
            if let Err(e) = result {
                assert_eq!(e.code, "INVALID_CALLBACK_SECRET");
                assert!(!e.message.contains(&value));
            }
        }
    }

    #[test]
    fn admission_and_consumer_require_parent_and_task_permissions_together() {
        let providers =
            yaml_serde::from_str("job_routing:\n  recognize:\n    a: faces\n    b: text\n")
                .unwrap();
        for (kind, options, required) in [
            (
                "recognize",
                json!({}),
                vec!["recognize", "vision", "faces", "ocr"],
            ),
            (
                "recognize_and_transform",
                json!({"tasks":[]}),
                vec![
                    "recognize_and_transform",
                    "recognize",
                    "transform",
                    "vision",
                    "faces",
                    "ocr",
                ],
            ),
            (
                "recognize",
                json!({"tasks":["text"]}),
                vec!["recognize", "vision", "ocr"],
            ),
            (
                "vision.analyze",
                json!({}),
                vec![
                    "vision_analyze",
                    "vision",
                    "vision.analyze",
                    "labels",
                    "moderation",
                ],
            ),
            (
                "vision.analyze",
                json!({"tasks":["text","labels","faces","moderation"]}),
                vec![
                    "vision_analyze",
                    "vision",
                    "vision.analyze",
                    "ocr",
                    "labels",
                    "faces",
                    "moderation",
                ],
            ),
            (
                "content.enrich",
                json!({"prompt_key":" feed_classify "}),
                vec![
                    "content_enrich",
                    "text",
                    "content.enrich",
                    "content_classify",
                ],
            ),
            (
                "content.enrich",
                json!({"prompt_key":"feed_enrich"}),
                vec!["content_enrich", "text", "content.enrich"],
            ),
            (
                "video.keyframe",
                json!({}),
                vec!["video_keyframe", "video.keyframe", "vision", "labels"],
            ),
            (
                "voice.clone",
                json!({}),
                vec!["voice_clone", "voice.clone", "tts", "audio"],
            ),
            (
                "image.generate",
                json!({}),
                vec!["image_generate", "image_gen", "image.generate"],
            ),
            (
                "capability.run",
                json!({}),
                vec!["capability_run", "text", "capability.run"],
            ),
        ] {
            let actual = expand(
                &providers,
                kind,
                options.as_object().unwrap(),
                parents(kind).ok().unwrap(),
            )
            .ok()
            .unwrap();
            let features: Vec<_> = actual.iter().map(String::as_str).collect();
            assert_eq!(
                features.iter().copied().collect::<HashSet<_>>(),
                required.iter().copied().collect(),
                "{kind}"
            );
            let allowed = json!({"tenant_id":"test","enabled":true,"features":{}});
            assert!(babilus_core::permitted(&allowed, &features));
            // Only capability.run may reach a record without a listed task, because
            // its version grant is checked separately.
            let mut record = allowed.clone();
            record["_access"] = json!({"permissions":[]});
            assert_eq!(
                babilus_core::granted(&record, &features),
                kind == "capability.run",
                "{kind}"
            );
            for feature in required {
                let mut policy = allowed.clone();
                policy["features"][feature] = json!(false);
                assert!(
                    !babilus_core::permitted(&policy, &features),
                    "{kind}: {feature}"
                );
            }
        }
        assert_eq!(
            parents("unknown").err().unwrap().code,
            "UNSUPPORTED_JOB_TYPE"
        );
    }
}
