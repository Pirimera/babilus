//! Canonical structured outputs shared with the Python result cache.
use serde::{Deserialize, Serialize};
use serde_json::{Value, ser::Formatter};
use std::io::{self, Write};

pub(super) fn structured(key: &str) -> bool {
    matches!(key, "content_classify" | "content_enrich" | "seo_metadata")
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
struct Seo {
    meta_title: String,
    meta_description: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    keywords: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    og_title: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    og_description: Option<String>,
}

#[derive(Deserialize, Serialize)]
struct Entity {
    #[serde(rename = "type", skip_serializing_if = "Option::is_none")]
    kind: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    confidence: Option<f64>,
}

#[derive(Deserialize, Serialize)]
struct Location {
    #[serde(skip_serializing_if = "Option::is_none")]
    name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    country: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    city: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    confidence: Option<f64>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
enum Sentiment {
    Positive,
    Negative,
    Neutral,
    Mixed,
}

#[derive(Deserialize, Serialize)]
struct Content {
    primary_topic: String,
    urgency_score: u8,
    sentiment: Sentiment,
    #[serde(default)]
    risk_flags: Vec<String>,
    #[serde(default)]
    entities: Vec<Entity>,
    #[serde(default)]
    locations: Vec<Location>,
    #[serde(skip_serializing_if = "Option::is_none")]
    story_cluster_key: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    confidence: Option<serde_json::Map<String, Value>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    summary: Option<String>,
}

// Match json.dumps(..., ensure_ascii=False) spaces for exact v2 cache round trips.
struct Spaced;

impl Formatter for Spaced {
    fn begin_array_value<W: ?Sized + Write>(
        &mut self,
        writer: &mut W,
        first: bool,
    ) -> io::Result<()> {
        if first {
            Ok(())
        } else {
            writer.write_all(b", ")
        }
    }

    fn begin_object_key<W: ?Sized + Write>(
        &mut self,
        writer: &mut W,
        first: bool,
    ) -> io::Result<()> {
        self.begin_array_value(writer, first)
    }

    fn begin_object_value<W: ?Sized + Write>(&mut self, writer: &mut W) -> io::Result<()> {
        writer.write_all(b": ")
    }
}

fn canonical<T: Serialize>(payload: &T) -> Option<String> {
    let mut bytes = Vec::new();
    payload
        .serialize(&mut serde_json::Serializer::with_formatter(
            &mut bytes, Spaced,
        ))
        .ok()?;
    String::from_utf8(bytes).ok()
}

fn seo(value: Value) -> Option<String> {
    let v: Seo = serde_json::from_value(value).ok()?;
    if !(1..=60).contains(&v.meta_title.chars().count())
        || !(1..=160).contains(&v.meta_description.chars().count())
        || v.og_title.as_ref().is_some_and(|s| s.chars().count() > 95)
        || v.og_description
            .as_ref()
            .is_some_and(|s| s.chars().count() > 200)
    {
        return None;
    }
    canonical(&v)
}

fn content(mut value: Value, enrich: bool) -> Option<String> {
    let obj = value.as_object_mut()?;
    if !enrich {
        obj.remove("summary");
    }
    // The Python schema accepts a numeric string or a whole-valued JSON number.
    let score = obj.get_mut("urgency_score")?;
    let number = score
        .as_f64()
        .or_else(|| score.as_str()?.trim().parse::<f64>().ok())?;
    if number.fract() != 0.0 || !(1.0..=5.0).contains(&number) {
        return None;
    }
    *score = Value::from(number as u8);
    let v: Content = serde_json::from_value(value).ok()?;
    if v.primary_topic.is_empty()
        || (enrich
            && !v
                .summary
                .as_ref()
                .is_some_and(|s| (1..=500).contains(&s.chars().count())))
    {
        return None;
    }
    canonical(&v)
}

pub(super) fn validate(key: &str, output: &str) -> Result<String, String> {
    let candidate = match (output.find('{'), output.rfind('}')) {
        (Some(a), Some(b)) if b > a => &output[a..=b],
        _ => output.trim(),
    };
    let value =
        serde_json::from_str::<Value>(candidate).map_err(|_| format!("Invalid JSON for {key}"))?;
    let canonical = match key {
        "seo_metadata" => seo(value),
        "content_classify" => content(value, false),
        "content_enrich" => content(value, true),
        _ => None,
    };
    // A JSON escape can conceal a reasoning delimiter until deserialization.
    canonical
        .filter(|text| super::visible(text) == *text)
        .ok_or_else(|| format!("Schema validation failed for {key}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn canonical_fields_and_defaults() {
        let input =
            r#"text {"urgency_score":"2","primary_topic":"Yerel","sentiment":"neutral","extra":5}"#;
        assert_eq!(
            validate("content_classify", input).unwrap(),
            r#"{"primary_topic": "Yerel", "urgency_score": 2, "sentiment": "neutral", "risk_flags": [], "entities": [], "locations": []}"#
        );
        assert!(validate("content_enrich", input).is_err());
        assert_eq!(
            validate(
                "seo_metadata",
                r#"{"metaDescription":"haberi","metaTitle":"العنوان","extra":4}"#
            )
            .unwrap(),
            r#"{"metaTitle": "العنوان", "metaDescription": "haberi"}"#
        );
    }

    #[test]
    fn fenced_content_preserves_entities_and_only_enrichment_keeps_a_summary() {
        let input = serde_json::json!({
            "primary_topic":"Yerel", "urgency_score":4.0, "sentiment":"negative",
            "entities":[{"type":"person","name":"Example","confidence":0.9}],
            "risk_flags":["conflict"], "summary":"Özet", "untrusted":"marker"
        });
        let fenced = format!("```json\n{input}\n```");
        for key in ["content_classify", "content_enrich"] {
            let out: Value = serde_json::from_str(&validate(key, &fenced).unwrap()).unwrap();
            assert_eq!(out["urgency_score"], 4);
            assert_eq!(out["entities"], input["entities"]);
            assert_eq!(out["risk_flags"], input["risk_flags"]);
            assert_eq!(out["sentiment"], "negative");
            assert!(out.get("untrusted").is_none());
            if key == "content_enrich" {
                assert_eq!(out["summary"], "Özet");
            } else {
                assert!(out.get("summary").is_none());
            }
        }
        for (field, bad) in [
            ("primary_topic", serde_json::json!("")),
            ("sentiment", serde_json::json!("unknown")),
            ("urgency_score", serde_json::json!(0)),
            ("urgency_score", serde_json::json!(6)),
            ("urgency_score", serde_json::json!(2.5)),
            ("summary", serde_json::json!("")),
            ("summary", serde_json::json!("ş".repeat(501))),
            ("entities", serde_json::json!([{"name":10}])),
            ("risk_flags", serde_json::json!([false])),
        ] {
            let mut invalid = input.clone();
            invalid[field] = bad;
            assert_eq!(
                validate("content_enrich", &invalid.to_string()).unwrap_err(),
                "Schema validation failed for content_enrich",
                "{field}"
            );
        }
    }

    #[test]
    fn metadata_limits_count_characters_even_in_multibyte_text() {
        let mut input = serde_json::json!({"metaTitle":"Başlık","metaDescription":"Özet"});
        for (field, limit) in [
            ("metaTitle", 60),
            ("metaDescription", 160),
            ("ogTitle", 95),
            ("ogDescription", 200),
        ] {
            input[field] = Value::String("ü".repeat(limit + 1));
            assert!(
                validate("seo_metadata", &input.to_string()).is_err(),
                "{field}"
            );
            input[field] = Value::String("ü".repeat(limit));
            let out: Value =
                serde_json::from_str(&validate("seo_metadata", &input.to_string()).unwrap())
                    .unwrap();
            assert_eq!(out, input);
        }
    }

    #[test]
    fn malformed_payload_stays_private() {
        let escaped = r#"{"metaDescription":"safe","metaTitle":"\u003cthink\u003eprivate\u003c/think\u003e"}"#;
        assert_eq!(
            validate("seo_metadata", escaped).unwrap_err(),
            "Schema validation failed for seo_metadata"
        );
        assert_eq!(
            validate("content_classify", "marker").unwrap_err(),
            "Invalid JSON for content_classify"
        );
        assert_eq!(
            validate("content_enrich", r#"{"primary_topic":"marker"}"#).unwrap_err(),
            "Schema validation failed for content_enrich"
        );
    }
}
