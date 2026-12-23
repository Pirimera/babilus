//! The policy document accepted by the Python gateway. Unknown top-level fields
//! are discarded, but free-form policy sections survive a write/read round trip.
use crate::{Error, Gateway, platform::parse_bool};
use serde_json::{Value, json};

const SECTIONS: [&str; 9] = [
    "auth",
    "quota",
    "latency_policy",
    "models",
    "task_overrides",
    "prompt_overrides",
    "cloud_fallback",
    "voice_clone",
    "features",
];

fn digest_valid(value: &str) -> bool {
    value.strip_prefix("sha256:").is_some_and(|hex| {
        hex.len() == 64 && hex.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
    })
}

fn enabled(value: &Value) -> Option<bool> {
    match value {
        Value::Bool(v) => Some(*v),
        Value::String(s) => parse_bool(s),
        Value::Number(n) => match n.as_f64()? {
            1.0 => Some(true),
            0.0 => Some(false),
            _ => None,
        },
        _ => None,
    }
}

pub(crate) fn normalize(mut raw: Value) -> Option<Value> {
    let doc = raw.as_object_mut()?;
    let id = doc.get("tenant_id")?.as_str()?;
    if id.trim().is_empty()
        || doc
            .get("display_name")
            .is_some_and(|v| !v.is_null() && !v.is_string())
    {
        return None;
    }
    let active = enabled(doc.get("enabled").unwrap_or(&Value::Bool(true)))?;
    doc.retain(|key, _| {
        matches!(
            key.as_str(),
            "tenant_id" | "display_name" | "capability_data_classes"
        ) || SECTIONS.contains(&key.as_str())
    });
    if let Some(labels) = doc.get("capability_data_classes") {
        let labels = labels.as_object()?;
        if !labels.values().all(Value::is_string) {
            return None;
        }
        if labels.is_empty() {
            doc.remove("capability_data_classes");
        }
    }
    doc.insert("enabled".into(), json!(active));
    doc.entry("display_name").or_insert(Value::Null);
    for section in SECTIONS {
        doc.entry(section)
            .or_insert_with(|| json!({}))
            .as_object()?;
    }
    let hash = &doc["auth"]["api_key_hash"];
    if !hash.is_null() && !hash.as_str().is_some_and(digest_valid) {
        return None;
    }
    if !doc["models"].as_object()?.values().all(Value::is_string) {
        return None;
    }
    Some(raw)
}

fn supports(names: &Value, task: &str) -> bool {
    names
        .as_array()
        .is_some_and(|items| items.iter().any(|item| item == task))
}

struct Validation<'a> {
    registry: &'a Value,
    providers: &'a Value,
    issues: Vec<String>,
}

impl<'a> Validation<'a> {
    fn new(registry: &'a Value, providers: &'a Value) -> Self {
        Self {
            registry,
            providers,
            issues: Vec::new(),
        }
    }

    fn model(&mut self, path: &str, model: &Value) {
        if !model
            .as_str()
            .is_some_and(|m| self.registry[m]["family"] == "llm")
        {
            self.issues
                .push(format!("{path}: expected a registered llm model"));
        }
    }

    fn slot(&mut self, task: &str, path: &str, slot: &Value) {
        if slot.as_object().is_none_or(|map| {
            map.keys()
                .any(|key| !matches!(key.as_str(), "tier" | "model" | "provider"))
        }) {
            self.issues.push(format!("{path}: invalid route slot"));
            return;
        }
        if slot["tier"] == "local" && task != "vision_analyze" {
            let mut supported = self
                .providers
                .as_object()
                .into_iter()
                .flatten()
                .filter(|(_, spec)| {
                    spec["tier"] == "local" && supports(&spec["capabilities"], task)
                })
                .map(|(id, _)| id.as_str());
            if supported.next() != Some("local_llm")
                || supported.next().is_some()
                || (!slot["provider"].is_null() && slot["provider"] != "local_llm")
            {
                self.issues
                    .push(format!("{path}: unsupported local provider"));
            }
            self.model(path, &slot["model"]);
            return;
        }
        let (Some("cloud"), Some(provider), Some(model)) = (
            slot["tier"].as_str(),
            slot["provider"].as_str(),
            slot["model"].as_str(),
        ) else {
            self.issues
                .push(format!("{path}: invalid tier, provider or model"));
            return;
        };
        let spec = &self.providers[provider];
        let can_run = |task| {
            supports(&spec["capabilities"], task) && supports(&spec["models"][model]["use"], task)
        };
        let supported = if task == "vision_analyze" {
            can_run("labels") && can_run("moderation")
        } else {
            can_run(task)
        };
        if spec["tier"] != "cloud"
            || spec["base_url"].as_str().is_none_or(str::is_empty)
            || !spec["api_key_env"]
                .as_str()
                .is_some_and(|s| s.ends_with("_API_KEY"))
            || !supported
        {
            self.issues
                .push(format!("{path}: provider and model must support {task}"));
        }
    }

    fn route(&mut self, task: &str, value: &Value) {
        let path = format!("task_overrides.{task}");
        if !matches!(
            task,
            "text_rewrite"
                | "text_summarize"
                | "text_generate"
                | "text_translate"
                | "chat_completions"
                | "content_enrich"
                | "vision_analyze"
        ) || !value.is_object()
        {
            self.issues.push(format!("{path}: invalid task override"));
            return;
        }
        if value.as_object().is_some_and(|fields| {
            fields
                .keys()
                .any(|k| !matches!(k.as_str(), "primary" | "fallback" | "max_ms"))
        }) {
            self.issues.push(format!("{path}: unknown override field"));
        }
        if value.get("primary").is_some_and(Value::is_null) {
            self.issues.push(format!("{path}: primary cannot be null"));
        }
        if value
            .get("max_ms")
            .is_some_and(|v| v.as_u64().is_none_or(|n| n == 0))
        {
            self.issues
                .push(format!("{path}.max_ms: expected a positive integer"));
        }
        for field in ["primary", "fallback"] {
            if value[field].is_null() {
                continue;
            }
            let name = format!("{path}.{field}");
            if task == "vision_analyze" && field == "primary" {
                self.issues.push(format!("{name}: unsupported slot"));
            } else {
                self.slot(task, &name, &value[field]);
            }
        }
    }
}

pub(crate) fn valid_slot(task: &str, slot: &Value, registry: &Value, providers: &Value) -> bool {
    let mut checks = Validation::new(registry, providers);
    checks.slot(task, "", slot);
    checks.issues.is_empty()
}

pub(crate) fn valid_override(
    task: &str,
    value: &Value,
    registry: &Value,
    providers: &Value,
) -> bool {
    let mut checks = Validation::new(registry, providers);
    checks.route(task, value);
    checks.issues.is_empty()
}

pub(crate) fn policy_routing_issues(
    doc: &Value,
    registry: &Value,
    providers: &Value,
) -> Vec<String> {
    let mut checks = Validation::new(registry, providers);
    let llm = &doc["models"]["llm"];
    if llm.as_str().is_some_and(|s| !s.is_empty()) {
        checks.model("models.llm", llm);
    }
    if let Some(tasks) = doc["task_overrides"].as_object() {
        for (task, value) in tasks {
            checks.route(task, value);
        }
    }
    checks.issues
}

pub(crate) async fn valid_routing(app: &Gateway, doc: &Value) -> Result<bool, Error> {
    if doc["models"]["llm"].as_str().is_none_or(str::is_empty)
        && doc["task_overrides"]
            .as_object()
            .is_some_and(|fields| fields.is_empty())
    {
        return Ok(true);
    }
    let (models, catalog) = tokio::try_join!(
        app.config.yaml("models/registry.yaml"),
        app.config.yaml("providers.yaml")
    )?;
    Ok(policy_routing_issues(doc, &models["registry"], &catalog["providers"]).is_empty())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn canonical_policy_rejects_malformed_digest_and_collections() {
        let doc = normalize(json!({"tenant_id":"t","extra":"discard","enabled":"false"})).unwrap();
        assert!(doc.get("extra").is_none());
        assert_eq!(doc["enabled"], false);
        assert_eq!(doc["auth"], json!({}));
        assert!(doc["display_name"].is_null());
        for invalid in [
            json!({"tenant_id":"\n"}),
            json!({"tenant_id":"t","features":null}),
            json!({"tenant_id":"t","models":{"llm":1}}),
            json!({"tenant_id":"t","auth":{"api_key_hash":format!("sha256:{}","A".repeat(64))}}),
            json!({"tenant_id":"t","enabled":2}),
        ] {
            assert!(normalize(invalid).is_none());
        }
    }

    #[test]
    fn vision_support_requires_both_labels_and_moderation() {
        let mut providers = json!({"p":{"tier":"cloud","base_url":"https://example.invalid",
            "api_key_env":"P_API_KEY","capabilities":["labels","moderation"],
            "models":{"m":{"use":["labels"]}}}});
        let slot = json!({"model":"m","provider":"p","tier":"cloud"});
        let route = json!({"fallback":slot});
        assert!(!valid_override(
            "vision_analyze",
            &route,
            &Value::Null,
            &providers
        ));
        providers["p"]["models"]["m"]["use"] = json!(["labels", "moderation"]);
        assert!(valid_override(
            "vision_analyze",
            &route,
            &Value::Null,
            &providers
        ));
        assert!(!valid_override(
            "vision_analyze",
            &json!({"primary":slot}),
            &Value::Null,
            &providers
        ));
    }

    #[test]
    fn issues_are_ordered_and_never_include_slot_values() {
        let doc = json!({"models":{"llm":"invalid-id"},"task_overrides":{"text_generate":{
            "primary":null, "max_ms":-1, "fallback":{"tier":"local","model":"invalid-id"}
        }}});
        assert_eq!(
            policy_routing_issues(&doc, &Value::Null, &Value::Null),
            [
                "models.llm: expected a registered llm model",
                "task_overrides.text_generate: primary cannot be null",
                "task_overrides.text_generate.max_ms: expected a positive integer",
                "task_overrides.text_generate.fallback: unsupported local provider",
                "task_overrides.text_generate.fallback: expected a registered llm model",
            ]
        );
    }

    #[test]
    fn ambiguous_local_provider_is_rejected() {
        let registry = json!({"m":{"family":"llm"}});
        let spec = json!({"tier":"local","capabilities":["text_generate"]});
        let mut catalog = json!({"local_llm":spec});
        let route = json!({"primary":{"tier":"local","model":"m"},"max_ms":1000});
        assert!(valid_override("text_generate", &route, &registry, &catalog));
        catalog["other"] = spec;
        assert!(!valid_override(
            "text_generate",
            &route,
            &registry,
            &catalog
        ));
    }
}
