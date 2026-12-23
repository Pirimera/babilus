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
}
