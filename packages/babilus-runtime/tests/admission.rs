//! HTTP admission on a disposable gateway. tests/contract/check_admission.py
//! supplies isolated credentials and checks both stores after the Rust cases.
use reqwest::{Client, StatusCode, redirect::Policy};
use serde_json::{Value, json};
use std::{env, time::Duration};

struct Gateway {
    http: Client,
    origin: String,
    tokens: Value,
}

impl Gateway {
    fn fixture() -> Self {
        let port: u16 = env::var("TEST_GATEWAY_PORT").unwrap().parse().unwrap();
        assert!(port >= 32768);
        Self {
            http: Client::builder()
                .no_proxy()
                .redirect(Policy::none())
                .timeout(Duration::from_secs(5))
                .build()
                .unwrap(),
            origin: format!("http://127.0.0.1:{port}/v1"),
            tokens: serde_json::from_str(&env::var("TEST_GATEWAY_TOKENS").unwrap()).unwrap(),
        }
    }

    async fn reject(&self, path: &str, account: &str, body: Value, status: u16, code: &str) {
        let mut request = self.http.post(format!("{}{path}", self.origin)).json(&body);
        if account != "anonymous" {
            request = request.bearer_auth(self.tokens[account].as_str().unwrap());
        }
        let response = request.send().await.unwrap();
        assert_eq!(
            response.status(),
            StatusCode::from_u16(status).unwrap(),
            "{path} {account} expected {code}"
        );
        assert!(
            response.headers()["content-type"]
                .to_str()
                .unwrap()
                .starts_with("application/json")
        );
        let text = response.text().await.unwrap();
        for token in self.tokens.as_object().unwrap().values() {
            assert!(
                !text.contains(token.as_str().unwrap()),
                "{path} disclosed credentials"
            );
        }
        for marker in ["private-marker", "receiver.invalid", "media.invalid"] {
            assert!(!text.contains(marker), "{path} disclosed private input");
        }
        let data: Value = serde_json::from_str(&text).unwrap();
        assert_eq!(data["detail"]["error"]["code"], code, "{path} {account}");
    }
}

fn job(kind: &str) -> Value {
    json!({"job_type":kind,"tenant_id":"normal",
        "input_urls":[{"url":"https://media.invalid/data"}],
        "options":{"input":"private-marker"},
        "callback_url":"https://receiver.invalid/result","callback_secret":"private-marker"})
}

fn inference() -> [(&'static str, Value, &'static str); 11] {
    [
        ("/text/summarize", json!({"input":"private-marker"}), "text"),
        (
            "/text/rewrite",
            json!({"input":"private-marker"}),
            "text_rewrite",
        ),
        (
            "/text/rewrite",
            json!({"input":"private-marker","options":{"prompt_key":"text_summarize"}}),
            "text_summarize",
        ),
        (
            "/text/generate",
            json!({"input":"private-marker","options":{"prompt_key":"feed_enrich"}}),
            "content.enrich",
        ),
        (
            "/text/translate",
            json!({"input":"private-marker"}),
            "text_translate",
        ),
        ("/jobs/submit", job("content.enrich"), "text"),
        ("/text/embed", json!({"input":"private-marker"}), "text"),
        ("/audio/tts", json!({"text":"private-marker"}), "tts"),
        (
            "/chat/completions",
            json!({"messages":[{"role":"user","content":"private-marker"}],"stream":true}),
            "text",
        ),
        (
            "/chat/completions",
            json!({"messages":[{"role":"user","content":"private-marker"}]}),
            "chat_completions",
        ),
        (
            "/vision/analyze",
            json!({"image_url":"https://media.invalid/input","tasks":["labels","text"]}),
            "ocr",
        ),
    ]
}

#[tokio::test]
#[ignore = "requires the private fixture started by tests/contract/check_admission.py"]
async fn all_inference_routes_enforce_features_ownership_and_quota_before_work() {
    let gateway = Gateway::fixture();
    for (path, mut body, feature) in inference() {
        for (account, owner, status, code) in [
            ("anonymous", "normal", 401, "UNAUTHORIZED"),
            ("normal", "limited", 403, "TENANT_MISMATCH"),
            ("fallback", "fallback", 503, "QUOTA_UNAVAILABLE"),
            ("blocked", "blocked", 503, "RATE_LIMIT_UNAVAILABLE"),
            ("disabled", "disabled", 403, "TENANT_DISABLED"),
            (feature, feature, 403, "FEATURE_DISABLED"),
            ("limited", "limited", 429, "QUOTA_EXCEEDED"),
        ] {
            body["tenant_id"] = json!(owner);
            gateway
                .reject(path, account, body.clone(), status, code)
                .await;
        }
    }
}

#[tokio::test]
#[ignore = "requires the private fixture started by tests/contract/check_admission.py"]
async fn denied_parent_or_child_feature_precedes_destination_checks() {
    let gateway = Gateway::fixture();
    for (kind, feature, options) in [
        (" image.generate ", "image_gen", json!({})),
        ("voice.clone", "tts", json!({})),
        ("content.enrich", "text", json!({"input":"private-marker"})),
        (
            "content.enrich",
            "text_summarize",
            json!({"input":"private-marker","prompt_key":"text_summarize"}),
        ),
        (
            "content.enrich",
            "content_classify",
            json!({"input":"private-marker","prompt_key":"feed_classify"}),
        ),
        ("vision.analyze", "vision", json!({})),
        ("vision.analyze", "moderation", json!({})),
        ("vision.analyze", "ocr", json!({"tasks":["labels","text"]})),
        ("recognize", "ocr", json!({"tasks":["text"]})),
        ("recognize_and_transform", "faces", json!({"tasks":[]})),
        ("recognize_and_transform", "transform", json!({})),
        ("transform", "transform", json!({})),
        ("video.keyframe", "vision", json!({})),
        ("video.keyframe", "labels", json!({})),
    ] {
        let mut body = job(kind);
        body["options"] = options;
        body["tenant_id"] = json!(feature);
        body["callback_url"] = json!("file:///private-marker");
        gateway
            .reject("/jobs/submit", feature, body, 403, "FEATURE_DISABLED")
            .await;
    }
}

#[tokio::test]
#[ignore = "requires the private fixture started by tests/contract/check_admission.py"]
async fn vision_tasks_and_unavailable_operations_never_create_jobs() {
    let gateway = Gateway::fixture();
    for tasks in [
        json!([]),
        Value::Null,
        json!("labels"),
        json!(["labels", "labels"]),
        json!(["unknown"]),
        json!(["faces", 1]),
        json!([{}]),
        json!(["text", "faces", "moderation", "labels", "text"]),
    ] {
        let mut body = job("vision.analyze");
        body["options"]["tasks"] = tasks;
        gateway
            .reject("/jobs/submit", "normal", body, 400, "INVALID_OPTIONS")
            .await;
    }
    for (kind, code) in [
        ("image.generate", "IMAGE_GENERATION_UNAVAILABLE"),
        ("voice.clone", "VOICE_CLONE_UNAVAILABLE"),
    ] {
        let mut body = job(kind);
        body["callback_url"] = json!("file:///private-marker");
        gateway
            .reject("/jobs/submit", "normal", body, 503, code)
            .await;
    }
}

#[tokio::test]
#[ignore = "requires the private fixture started by tests/contract/check_admission.py"]
async fn text_and_playground_reject_invalid_options_before_audit_or_usage() {
    let gateway = Gateway::fixture();
    for task in ["rewrite", "generate", "translate", "summarize"] {
        for (prefix, key) in [("", "normal"), ("/admin/playground", "admin")] {
            for options in [
                json!({"tone":null}),
                json!({"tone":"  "}),
                json!({"tone":[]}),
                json!({"tone":2}),
                json!({"cache":"yes"}),
                json!({"no_cache":1}),
                json!({"stream":0}),
                json!({"max_tokens":true}),
                json!({"style":{}}),
            ] {
                let mut body = json!({"input":"private-marker","options":options});
                if prefix.is_empty() {
                    body["tenant_id"] = json!(key);
                }
                gateway
                    .reject(
                        &format!("{prefix}/text/{task}"),
                        key,
                        body,
                        422,
                        "INVALID_REQUEST",
                    )
                    .await;
            }
        }
    }
}

#[tokio::test]
#[ignore = "requires the maintenance phase of tests/contract/check_admission.py"]
async fn shared_maintenance_blocks_every_route() {
    let gateway = Gateway::fixture();
    for (path, mut body, _) in inference() {
        body["tenant_id"] = json!("normal");
        gateway
            .reject(path, "normal", body, 503, "MAINTENANCE_MODE")
            .await;
    }
    for (path, body) in [
        (
            "/admin/playground/text/summarize",
            json!({"input":"private-marker"}),
        ),
        (
            "/admin/playground/vision/analyze",
            json!({"image_url":"https://media.invalid/input","tasks":["labels"]}),
        ),
    ] {
        gateway
            .reject(path, "admin", body, 503, "MAINTENANCE_MODE")
            .await;
    }
}
