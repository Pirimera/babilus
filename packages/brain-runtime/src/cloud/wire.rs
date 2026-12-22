//! Request and response shapes shared by buffered and streaming cloud inference.
use super::{Completion, Text};
use serde_json::{Value, json};

pub(super) fn payload(input: &Text<'_>, stream: bool) -> Value {
    // Build a fresh payload. Client options, provider hints, tenant IDs and
    // application metadata do not cross this boundary.
    let collect = |role: &str| {
        input
            .messages
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter(|m| m["role"] == role)
            .filter_map(|m| m["content"].as_str())
            .filter(|s| !s.is_empty())
            .collect::<Vec<_>>()
            .join("\n\n")
    };
    let system = collect("system");
    let user = collect("user");
    let user = if user.is_empty() { input.prompt } else { &user };
    if input.provider == "google" {
        let text = [system.as_str(), user]
            .into_iter()
            .filter(|s| !s.is_empty())
            .collect::<Vec<_>>()
            .join("\n\n");
        return json!({"contents":[{"parts":[{"text":text}]}],"generationConfig":{"maxOutputTokens":input.max_tokens}});
    }
    let mut body = json!({"model":input.model});
    let mut messages = Vec::new();
    if !system.is_empty() {
        if input.provider == "anthropic" {
            body["system"] = Value::String(system);
        } else {
            messages.push(json!({"role":"system","content":system}));
        }
    }
    messages.push(json!({"role":"user","content":user}));
    body["messages"] = Value::Array(messages);
    // OpenAI reasoning models reject max_tokens.
    let limit = if matches!(input.provider, "meta" | "openai") {
        "max_completion_tokens"
    } else {
        "max_tokens"
    };
    body[limit] = json!(input.max_tokens);
    if stream {
        body["stream"] = json!(true);
        if input.provider == "openai" {
            body["stream_options"] = json!({"include_usage":true});
        }
    }
    body
}

pub(super) fn vision(instruction: &str, image_b64: &str, mime_type: &str) -> Value {
    json!({
        "contents":[{"parts":[
            {"text":instruction},
            {"inline_data":{"mime_type":mime_type,"data":image_b64}}
        ]}],
        "generationConfig":{"maxOutputTokens":1024,"responseMimeType":"application/json"}
    })
}

/// Apply the reasoning setting a model accepted in its trial.
pub(super) fn tune(provider: &str, body: &mut Value, effort: Option<&str>) {
    let Some(effort) = effort else {
        return;
    };
    match provider {
        "openai" => body["reasoning_effort"] = json!(effort),
        "anthropic" if effort == "none" => body["thinking"] = json!({"type":"disabled"}),
        "google" => {
            body["generationConfig"]["thinkingConfig"] = json!({"thinkingLevel":effort});
        }
        _ => (),
    }
}

pub(crate) fn document(bytes: &[u8]) -> Option<Value> {
    let body = crate::worker_json::decode(bytes)?;
    (body.is_object() && body["error"].is_null() && body["type"] != "error").then_some(body)
}

pub(crate) fn served_model(provider: &str, body: &Value) -> Option<String> {
    let raw = body[if provider == "google" {
        "modelVersion"
    } else {
        "model"
    }]
    .as_str()?;
    if raw.is_empty()
        || raw.chars().count() > 256
        || raw.chars().any(|c| c.is_control() || c.is_whitespace())
    {
        return None;
    }
    let model = raw.strip_prefix(&format!("{provider}:")).unwrap_or(raw);
    (!model.is_empty()).then(|| model.to_owned())
}

fn count(value: &Value) -> Option<u64> {
    value
        .as_u64()
        .or_else(|| value.as_f64().filter(|v| *v >= 0.0).map(|v| v as u64))
        .filter(|&n| i64::try_from(n).is_ok())
}

fn normalized(input: u64, output: u64, total: u64) -> Option<Value> {
    if total == 0 || total > i64::MAX as u64 {
        return None;
    }
    Some(
        json!({"input_tokens":input,"output_tokens":output,"total_tokens":total,"meter":"provider"}),
    )
}

pub(crate) fn usage(provider: &str, body: &Value) -> Option<Value> {
    match provider {
        "google" => {
            let usage = &body["usageMetadata"];
            let mut input = count(&usage["promptTokenCount"]).unwrap_or_default();
            let output = count(&usage["candidatesTokenCount"]).unwrap_or_default();
            // The total includes any reasoning charged in addition to visible tokens.
            let combined = input.checked_add(output)?;
            let total = count(&usage["totalTokenCount"])
                .unwrap_or_default()
                .max(combined);
            if combined == 0 {
                input = total;
            }
            normalized(input, output, total)
        }
        "anthropic" => {
            let usage = &body["usage"];
            let input = count(&usage["input_tokens"]).unwrap_or_default();
            let output = count(&usage["output_tokens"]).unwrap_or_default();
            let mut result = normalized(input, output, input.checked_add(output)?)?;
            for key in ["cache_read_input_tokens", "cache_creation_input_tokens"] {
                if let Some(value) = count(&usage[key]) {
                    result[key] = json!(value);
                }
            }
            Some(result)
        }
        _ => {
            let metrics = body["metrics"]
                .as_array()
                .filter(|m| provider == "meta" && !m.is_empty());
            let get = |name: &str| {
                match metrics {
                    Some(items) => items
                        .iter()
                        .rev()
                        .find(|item| {
                            item["metric"].as_str().and_then(|s| s.strip_prefix("num_"))
                                == Some(name)
                        })
                        .and_then(|item| count(&item["value"])),
                    None => count(&body["usage"][name]),
                }
                .unwrap_or_default()
            };
            let input = get("prompt_tokens");
            let output = get("completion_tokens");
            if input == 0 && output == 0 {
                let total = get("total_tokens");
                normalized(total, 0, total)
            } else {
                normalized(input, output, input.checked_add(output)?)
            }
        }
    }
}

pub(crate) fn google_text(parts: &Value) -> Option<String> {
    let mut out = String::new();
    for part in parts.as_array()? {
        if part["thought"] == true {
            continue;
        }
        if part.get("thought").is_some_and(|v| !v.is_boolean()) {
            return None;
        }
        out.push_str(part["text"].as_str()?);
    }
    Some(out)
}

pub(super) fn vision_text(body: &Value) -> Option<String> {
    let [candidate] = body["candidates"].as_array()?.as_slice() else {
        return None;
    };
    if candidate.get("finishReason").is_some_and(|v| v != "STOP") {
        return None;
    }
    let parts = candidate["content"]["parts"].as_array()?;
    let mut out = Vec::new();
    for part in parts {
        if part["thought"] == true {
            continue;
        }
        if part.get("thought").is_some_and(|v| !v.is_boolean()) {
            return None;
        }
        let text = part["text"].as_str()?;
        if !text.is_empty() {
            out.push(text);
        }
    }
    let value = out.join("\n");
    let text = value.trim();
    (!text.is_empty()).then(|| text.to_owned())
}

pub(super) fn completion(input: &Text<'_>, body: &Value) -> Option<Completion> {
    let provider = input.provider;
    let output = match provider {
        "anthropic" => {
            let mut output = String::new();
            for part in body["content"].as_array()? {
                if !part.is_object() {
                    return None;
                }
                if part.get("type").is_none_or(|v| v == "text") {
                    output.push_str(part["text"].as_str()?);
                }
            }
            output
        }
        "google" => google_text(&body["candidates"][0]["content"]["parts"])?,
        _ => {
            let content = body["choices"][0]["message"]["content"].as_str();
            if provider == "meta" {
                body["completion_message"]["content"]["text"]
                    .as_str()
                    .or(content)
            } else {
                content
            }?
            .to_owned()
        }
    };
    if output.is_empty() {
        return None;
    }
    let usage = usage(provider, body).unwrap_or_else(|| {
        let words = (input.prompt.split_whitespace().count() + output.split_whitespace().count()).max(1);
        let half = (words / 2).max(1);
        json!({"input_tokens":half,"output_tokens":words-half,"total_tokens":words,"meter":"estimate"})
    });
    // Buffered chat reflects the actual serving model. Other tasks retain their
    // configured model alias for stable result-cache identity.
    let model = if input.messages.is_none() {
        served_model(provider, body)
    } else {
        None
    }
    .unwrap_or_else(|| input.model.to_owned());
    Some(Completion {
        output,
        model,
        usage,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn input(provider: &str) -> Text<'_> {
        Text {
            provider,
            model: "alias",
            prompt: "rendered prompt",
            messages: None,
            max_tokens: 450,
        }
    }

    #[test]
    fn only_rendered_messages_and_the_token_limit_reach_each_provider() {
        let messages = json!([
            {"role":"system","content":"instruction"},
            {"role":"user","content":"first"},
            {"role":"assistant","content":"hidden"},
            {"role":"user","content":"second","metadata":"private"},
        ]);
        for (id, _, _) in super::super::PROVIDERS {
            let req = Text {
                messages: Some(&messages),
                ..input(id)
            };
            let buffered = payload(&req, false);
            let streamed = payload(&req, true);
            for doc in [&buffered, &streamed] {
                let body = doc.to_string();
                for blocked in ["hidden", "private", "rendered prompt"] {
                    assert!(!body.contains(blocked));
                }
            }
            if id == "google" {
                assert_eq!(buffered, streamed);
                assert_eq!(
                    buffered["contents"][0]["parts"][0]["text"],
                    "instruction\n\nfirst\n\nsecond"
                );
                assert_eq!(buffered["generationConfig"]["maxOutputTokens"], 450);
            } else {
                let field = if matches!(id, "meta" | "openai") {
                    "max_completion_tokens"
                } else {
                    "max_tokens"
                };
                assert_eq!(buffered[field], 450);
                assert!(buffered.get("stream").is_none());
                assert_eq!(streamed["stream"], true);
                assert_eq!(
                    streamed["stream_options"]["include_usage"] == true,
                    id == "openai"
                );
                let user = if id == "anthropic" {
                    assert_eq!(buffered["system"], "instruction");
                    0
                } else {
                    assert_eq!(buffered["messages"][0]["content"], "instruction");
                    1
                };
                assert_eq!(buffered["messages"][user]["content"], "first\n\nsecond");
            }
        }
        assert_eq!(
            payload(&input("anthropic"), false)["messages"],
            json!([{"role":"user","content":"rendered prompt"}])
        );
    }

    #[test]
    fn reasoning_settings_use_each_provider_field() {
        for (provider, effort, path, expected) in [
            ("openai", "low", "/reasoning_effort", json!("low")),
            ("anthropic", "none", "/thinking", json!({"type":"disabled"})),
            (
                "google",
                "minimal",
                "/generationConfig/thinkingConfig/thinkingLevel",
                json!("minimal"),
            ),
        ] {
            let plain = payload(&input(provider), false);
            let mut tuned = plain.clone();
            tune(provider, &mut tuned, None);
            assert_eq!(tuned, plain);
            tune(provider, &mut tuned, Some(effort));
            assert_eq!(tuned.pointer(path), Some(&expected));
        }
        let mut other = payload(&input("zai"), false);
        tune("zai", &mut other, Some("none"));
        assert_eq!(other, payload(&input("zai"), false));
    }

    #[test]
    fn buffered_chat_uses_served_models_and_never_returns_thoughts() {
        for (id, body) in [
            (
                "anthropic",
                json!({"model":"actual","content":[{"type":"thinking","text":"private"},{"text":"answer"}]}),
            ),
            (
                "google",
                json!({"modelVersion":"actual","candidates":[{"content":{"parts":[{"thought":true,"text":"private"},{"text":"answer"}]}}]}),
            ),
            (
                "meta",
                json!({"model":"meta:actual","completion_message":{"content":{"text":"answer"}}}),
            ),
            (
                "openai",
                json!({"model":"actual","choices":[{"message":{"content":"answer"}}]}),
            ),
        ] {
            let result = completion(&input(id), &body).unwrap();
            assert_eq!(result.output, "answer");
            assert_eq!(result.model, "actual");
            assert_eq!(
                result.usage,
                json!({"input_tokens":1,"output_tokens":2,"total_tokens":3,"meter":"estimate"})
            );
            let buffered = input(id);
            let text = Text {
                messages: Some(&Value::Null),
                ..buffered
            };
            assert_eq!(completion(&text, &body).unwrap().model, "alias");
        }
        assert!(served_model("openai", &json!({"model":"untrusted\nfield"})).is_none());
    }

    #[test]
    fn normalize_charged_tokens_and_optional_provider_cache_counts() {
        let google=usage("google",&json!({"usageMetadata":{"promptTokenCount":8,"candidatesTokenCount":2,"totalTokenCount":17}})).unwrap();
        assert_eq!(google["total_tokens"], 17);
        let meta=usage("meta",&json!({"metrics":[{"metric":"num_prompt_tokens","value":7},{"metric":"num_completion_tokens","value":13}]})).unwrap();
        assert_eq!(meta["total_tokens"], 20);
        let anthropic=usage("anthropic",&json!({"usage":{"input_tokens":12,"output_tokens":4,"cache_read_input_tokens":5,"cache_creation_input_tokens":3}})).unwrap();
        assert_eq!(
            anthropic,
            json!({"input_tokens":12,"output_tokens":4,"total_tokens":16,"cache_read_input_tokens":5,"cache_creation_input_tokens":3,"meter":"provider"})
        );
        assert_eq!(
            usage("deepseek", &json!({"usage":{"total_tokens":6}})).unwrap()["input_tokens"],
            6
        );
        assert!(
            usage(
                "openai",
                &json!({"usage":{"prompt_tokens":i64::MAX,"completion_tokens":1}})
            )
            .is_none()
        );
        assert!(
            usage(
                "google",
                &json!({"usageMetadata":{"totalTokenCount":u64::MAX}})
            )
            .is_none()
        );
    }

    #[test]
    fn reject_error_documents_duplicate_fields_and_incomplete_vision_results() {
        for raw in [
            r#"{"error":{"type":"limit"}}"#,
            r#"{"type":"error"}"#,
            r#"{"usage":{"tokens":1,"tokens":2}}"#,
            "[]",
        ] {
            assert!(document(raw.as_bytes()).is_none());
        }
        let result = json!({"content":{"parts":[{"text":"start"},{"text":"end"}]}});
        assert_eq!(
            vision_text(&json!({"candidates":[result]})).as_deref(),
            Some("start\nend")
        );
        for candidates in [
            json!([]),
            json!([result, result]),
            json!([{"finishReason":"SAFETY","content":result["content"]}]),
            json!([{"content":{"parts":[{"text":123}]}}]),
        ] {
            assert!(vision_text(&json!({"candidates":candidates})).is_none());
        }
    }
}
