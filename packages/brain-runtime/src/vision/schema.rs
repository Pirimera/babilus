//! Only normalized task values cross the gateway. Discard worker metadata and errors.
use super::{Failure, Outcome, Task};
use serde_json::{Value, json};

fn fields(value: &Value, names: &[&str]) -> bool {
    value
        .as_object()
        .is_some_and(|map| map.keys().all(|name| names.contains(&name.as_str())))
}

fn string(value: &Value) -> Option<&str> {
    value
        .as_str()
        .map(str::trim)
        .filter(|s| !s.is_empty() && !s.contains('\0'))
}

fn confidence(value: &Value, max: f64) -> bool {
    value.as_f64().is_some_and(|v| (0.0..=max).contains(&v))
}

fn label(value: &Value) -> Option<Value> {
    if !fields(value, &["name", "confidence"]) {
        return None;
    }
    let mut label = json!({"name":string(&value["name"])?});
    if let Some(score) = value.get("confidence") {
        if !confidence(score, 1.) {
            return None;
        }
        label["confidence"] = score.clone();
    }
    Some(label)
}

fn ocr(value: &Value) -> Option<Value> {
    if !fields(value, &["detected_text", "confidence", "page"])
        || (!value["confidence"].is_null() && !confidence(&value["confidence"], 1.))
        || (!value["page"].is_null() && !value["page"].as_u64().is_some_and(|p| p > 0))
    {
        return None;
    }
    let mut hit = json!({"detected_text":string(&value["detected_text"])?});
    for name in ["confidence", "page"] {
        if !value[name].is_null() {
            hit[name] = value[name].clone();
        }
    }
    Some(hit)
}

fn face(value: &Value) -> Option<Value> {
    let area = &value["bounding_box"];
    let person = &value["celebrity"];
    if !fields(value, &["bounding_box", "celebrity"])
        || !fields(area, &["x", "y", "width", "height"])
        || area["x"].as_u64().is_none()
        || area["y"].as_u64().is_none()
        || area["width"].as_u64()? == 0
        || area["height"].as_u64()? == 0
    {
        return None;
    }
    let mut result = json!({"bounding_box":area});
    if !person.is_null() {
        if !fields(person, &["id", "name", "confidence"])
            || !confidence(&person["confidence"], 100.)
        {
            return None;
        }
        result["celebrity"] = json!({
            "id": string(&person["id"])?,
            "name": string(&person["name"])?,
            "confidence": person["confidence"],
        });
    }
    Some(result)
}

pub(super) fn normalize(task: Task, value: &Value) -> Option<Value> {
    if task == Task::Moderation {
        if !fields(value, &["safe", "categories"]) {
            return None;
        }
        let categories = value
            .get("categories")
            .cloned()
            .unwrap_or_else(|| json!({}));
        if !categories.is_object() || categories.to_string().contains("\\u0000") {
            return None;
        }
        return Some(json!({"safe":value["safe"].as_bool()?,"categories":categories}));
    }
    let items = value.as_array()?;
    let validate = match task {
        Task::Labels if items.len() <= 15 => label,
        Task::Faces => face,
        Task::Text => ocr,
        _ => return None,
    };
    items
        .iter()
        .map(validate)
        .collect::<Option<Vec<_>>>()
        .map(Value::Array)
}

// The cloud model returns the task value directly, optionally in one JSON fence.
// Keep exact document boundaries and reject duplicate keys, even inside categories.
pub(super) fn cloud(task: Task, raw: &str) -> Outcome {
    if !matches!(task, Task::Labels | Task::Moderation) {
        return Err(Failure::Invalid);
    }
    let data = raw.trim();
    let data = if let Some(document) = data.strip_prefix("```") {
        let (language, body) = document.split_once('\n').ok_or(Failure::Invalid)?;
        let language = language
            .strip_suffix('\r')
            .unwrap_or(language)
            .trim_end_matches([' ', '\t']);
        if !language.is_empty() && !language.eq_ignore_ascii_case("json") {
            return Err(Failure::Invalid);
        }
        body.strip_suffix("\n```").ok_or(Failure::Invalid)?
    } else {
        data
    };
    let payload = crate::worker_json::decode(data.as_bytes()).ok_or(Failure::Invalid)?;
    normalize(task, &payload).ok_or(Failure::Invalid)
}

pub(super) fn validate(task: Task, bytes: &[u8]) -> Outcome {
    let data = crate::worker_json::decode(bytes).ok_or(Failure::Invalid)?;
    match data["status"].as_str() {
        Some("failed") if data["error"] != "INVALID_RESPONSE" => Err(Failure::Failed),
        Some("completed" | "ok")
            if data["error"].is_null() && data.get("mock").is_none_or(|flag| flag == false) =>
        {
            normalize(task, &data[task.key()]).ok_or(Failure::Invalid)
        }
        _ => Err(Failure::Invalid),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reject_contradictions_bad_types_and_extra_fields() {
        for raw in [
            r#"{"status":"ok","status":"failed","labels":[]}"#,
            r#"{"status":"ok","mock":true,"labels":[]}"#,
            r#"{"status":"ok","labels":[{"name":"x","confidence":true}]}"#,
            r#"{"status":"ok","labels":[{"name":"x","debug":1}]}"#,
            r#"{"status":"completed","error":"invalid","labels":[]}"#,
        ] {
            assert_eq!(
                validate(Task::Labels, raw.as_bytes()),
                Err(Failure::Invalid)
            );
        }
    }

    #[test]
    fn parse_a_single_complete_model_value() {
        assert_eq!(
            cloud(
                Task::Labels,
                " ```Json \r\n[{\"name\":\"  Şehir \"}]\r\n``` "
            )
            .unwrap(),
            json!([{"name":"Şehir"}])
        );
        assert_eq!(
            cloud(Task::Moderation, "```\n{\"safe\":true}\n```").unwrap(),
            json!({"safe":true,"categories":{}})
        );
        for raw in [
            r#"{"safe":true,"safe":false}"#,
            r#"{"safe":true,"categories":{"a":0,"a":1}}"#,
            r#"{"safe":true} {"safe":true}"#,
            r#"{"safe":0}"#,
            r#"{"moderation":{"safe":true}}"#,
            "```javascript\n{\"safe\":true}\n```",
            "```json\n{\"safe\":true}\n```\nExplanation",
        ] {
            assert_eq!(cloud(Task::Moderation, raw), Err(Failure::Invalid));
        }
        assert_eq!(cloud(Task::Text, "[]"), Err(Failure::Invalid));
    }

    #[test]
    fn face_matches_require_a_complete_identity_and_unmatched_faces_do_not() {
        let area = json!({"x":0,"y":2,"width":10,"height":20});
        let unmatched = json!({"bounding_box":area,"celebrity":null});
        let matched = json!({"bounding_box":area,"celebrity":{
            "id":" person-42 ","name":" Örnek ","confidence":93.5
        }});
        assert_eq!(
            normalize(Task::Faces, &json!([unmatched, matched])),
            Some(json!([
                {"bounding_box":area},
                {"bounding_box":area,"celebrity":{"id":"person-42","name":"Örnek","confidence":93.5}}
            ]))
        );
        for invalid in [
            json!({"name":"x","confidence":95}),
            json!({"id":"  ","name":"x","confidence":95}),
            json!({"id":42,"name":"x","confidence":95}),
            json!({"id":"42","name":"x","confidence":101}),
            json!({"id":"42","name":"x","confidence":95,"extra":true}),
        ] {
            let faces = json!([matched, {"bounding_box":area,"celebrity":invalid}]);
            assert!(normalize(Task::Faces, &faces).is_none());
        }
    }

    #[test]
    fn validate_entire_detection_array() {
        assert!(
            normalize(
                Task::Text,
                &json!([{"detected_text":"x","page":1},{"detected_text":"bad","page":0}])
            )
            .is_none()
        );
        assert_eq!(
            normalize(Task::Moderation, &json!({"safe":false})),
            Some(json!({"safe":false,"categories":{}}))
        );
        assert!(normalize(Task::Labels, &json!(vec![json!({"name":"x"}); 16])).is_none());
    }

    #[test]
    fn malformed_moderation_is_not_a_safety_decision() {
        for value in [
            json!({}),
            json!(null),
            json!([]),
            json!({"safe": null}),
            json!({"safe": "true"}),
            json!({"safe": 1}),
            json!({"safe": false, "categories": []}),
            json!({"safe": true, "raw": "private-marker"}),
            json!({"safe": true, "extra": 1}),
        ] {
            assert_eq!(normalize(Task::Moderation, &value), None);
        }
        for raw in [
            r#"{"safe":"true"}"#,
            r#"{"safe":false,"safe":true}"#,
            r#"broken {"safe":true}"#,
            r#"{"safe":true} trailing"#,
            r#"{}"#,
            r#""#,
        ] {
            assert_eq!(cloud(Task::Moderation, raw), Err(Failure::Invalid));
        }
        for raw in [
            r#"{"status": "completed"}"#,
            r#"{"moderation": {"safe": true}}"#,
            r#"{"status": "completed", "mock": true, "moderation": {"safe": true}}"#,
            r#"{"status": "ok", "error": "private-marker", "moderation": {"safe": true}}"#,
            r#"{"status": "failed", "moderation": {"safe": true}}"#,
        ] {
            assert!(validate(Task::Moderation, raw.as_bytes()).is_err());
        }
    }

    #[test]
    fn invalid_results_are_distinct_from_valid_empty_detections() {
        for task in [Task::Labels, Task::Text, Task::Faces] {
            assert_eq!(normalize(task, &json!([])), Some(json!([])));
            for value in [
                json!(null),
                json!({}),
                json!("hello"),
                json!([{}]),
                json!(["noise"]),
            ] {
                assert_eq!(normalize(task, &value), None);
            }
        }
        assert_eq!(
            normalize(Task::Labels, &json!(vec![json!({"name":"tag"}); 16])),
            None
        );
        for value in [
            json!([{"name":"  "}]),
            json!([{"name":"tag","confidence":1.1}]),
        ] {
            assert_eq!(normalize(Task::Labels, &value), None);
        }
        for value in [
            json!([{"detected_text":" "}]),
            json!([{"detected_text":"x","page":0}]),
        ] {
            assert_eq!(normalize(Task::Text, &value), None);
        }
    }
}
