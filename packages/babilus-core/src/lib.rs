//! Pure helpers shared by the gateway and consumer.
pub mod identity;

use serde_json::Value;

// Match json.dumps(sort_keys=True, ensure_ascii=False, separators=(",", ":")).
// CPython's fixed/exponent switch and zero-padded exponent differ from JSON writers.
pub fn compact(v: &Value, out: &mut String) {
    match v {
        Value::Object(fields) => {
            out.push('{');
            let mut fields: Vec<_> = fields.iter().collect();
            fields.sort_unstable_by_key(|(key, _)| *key);
            for (i, (name, item)) in fields.into_iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                out.push_str(&Value::String(name.clone()).to_string());
                out.push(':');
                compact(item, out);
            }
            out.push('}');
        }
        Value::Array(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                compact(item, out);
            }
            out.push(']');
        }
        Value::Number(n) if n.is_f64() => {
            let x = n.as_f64().expect("JSON float");
            let mut s = n.to_string();
            if x != 0.0 && !(1e-4..1e16).contains(&x.abs()) {
                if !s.contains('e') {
                    s = format!("{x:e}");
                }
                if let Some((mantissa, exp)) = s.split_once('e') {
                    let exp = exp.parse::<i32>().expect("decimal exponent");
                    s = format!("{mantissa}e{exp:+03}");
                }
            } else if s.contains('e') {
                s = x.to_string();
                if !s.contains('.') {
                    s.push_str(".0");
                }
            }
            out.push_str(&s);
        }
        _ => out.push_str(&v.to_string()),
    }
}

/// Check a validated policy before a synchronous request and again after job claim.
/// Missing optional feature flags inherit the default, malformed sections fail closed.
pub fn permitted(policy: &Value, features: &[&str]) -> bool {
    let Some(flags) = policy["features"].as_object() else {
        return false;
    };
    if policy["enabled"] != true
        || policy["tenant_id"]
            .as_str()
            .is_none_or(|id| id.trim().is_empty())
    {
        return false;
    }
    if features.contains(&"text")
        && features
            .iter()
            .any(|name| matches!(*name, "labels" | "moderation"))
    {
        return false;
    }
    if features.contains(&"voice_clone")
        && policy["voice_clone"]
            .get("enabled")
            .is_some_and(|flag| flag != true)
    {
        return false;
    }
    features
        .iter()
        .all(|&name| flags.get(name).is_none_or(|flag| flag == true))
}

/// Parents and job type aliases. A record cannot list them, because each one spans several tasks.
pub const GROUPS: [&str; 12] = [
    "audio",
    "capability.run",
    "capability_run",
    "content.enrich",
    "image.generate",
    "image_gen",
    "text",
    "tts",
    "video.keyframe",
    "vision",
    "vision.analyze",
    "voice.clone",
];

/// Narrow the tenant policy to one application. The caller checks `permitted` as well, so a
/// record never opens what the tenant closed. The tenant key carries no record.
pub fn granted(policy: &Value, features: &[&str]) -> bool {
    let Some(access) = policy.get("_access") else {
        return true;
    };
    let listed = |name: &str| {
        access["permissions"]
            .as_array()
            .is_some_and(|names| names.iter().any(|item| item == name))
    };
    features
        .iter()
        .filter(|name| !GROUPS.contains(name))
        .all(|name| listed(name))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn denied_capabilities_are_never_resurrected_by_a_subtask() {
        let mut policy = json!({"tenant_id":"test","enabled":true,"features":{"ocr":false}});
        assert!(!permitted(&policy, &["vision", "ocr"]));
        assert!(!permitted(&policy, &["text", "labels"]));
        assert!(permitted(&policy, &["vision", "labels"]));
        policy["features"] = json!([]);
        assert!(!permitted(&policy, &["vision"]));
    }

    #[test]
    fn a_record_lists_every_task_it_may_use() {
        let mut policy = json!({"tenant_id":"test","enabled":true,"features":{}});
        assert!(granted(&policy, &["text", "text_rewrite"]));
        policy["_access"] = json!({"permissions":["text_summarize"]});
        assert!(granted(&policy, &["text", "text_summarize"]));
        for features in [
            &["text", "text_rewrite"][..],
            &["text", "text_summarize", "seo_metadata"],
            &["capability.publishing.proofread@0.1.0"],
        ] {
            assert!(!granted(&policy, features));
        }
        // A damaged record grants nothing.
        policy["_access"] = Value::Null;
        assert!(!granted(&policy, &["text_summarize"]));
    }
}
