//! Asynchronous job dispatch. The consumer owns authorization, leases, usage and callbacks.
//! A worker error string or input URL must never be copied into a failure message.
use crate::{
    Gateway, gpu,
    operations::{Category, Rejection},
    text,
    vision::{self, media},
};
use futures_util::{StreamExt, stream::FuturesOrdered};
use serde::Serialize;
use serde_json::{Value, json};
use tokio::time::timeout;
use yaml_serde::Value as Yaml;

#[derive(Debug)]
pub struct Failure {
    pub(crate) category: Category,
    pub(crate) rejection: Option<Rejection>,
    pub measured_cloud_tokens: i64,
    pub error: &'static str,
    pub retryable: bool,
    pub result: Option<Value>,
}

type Outcome = Result<Value, Failure>;
pub(crate) type JobResult = Result<(Value, Option<text::CacheWrite>), Failure>;

impl Failure {
    pub(crate) fn permanent(error: &'static str, category: Category) -> Self {
        Self {
            category,
            rejection: None,
            error,
            retryable: false,
            result: None,
            measured_cloud_tokens: 0,
        }
    }

    fn reject() -> Self {
        Self::refused(Rejection::InputInvalid)
    }

    // The stored document carries the code to polling and the signed callback.
    pub(crate) fn refused(rejection: Rejection) -> Self {
        Self {
            rejection: Some(rejection),
            result: Some(json!({"error_code":rejection.code()})),
            ..Self::permanent("Job rejected", rejection.category())
        }
    }

    fn invalid_output() -> Self {
        Self::refused(Rejection::WorkerResponseInvalid)
    }

    pub(crate) fn retry(error: &'static str, category: Category) -> Self {
        Self {
            category,
            rejection: None,
            error,
            retryable: true,
            result: None,
            measured_cloud_tokens: 0,
        }
    }

    fn unavailable() -> Self {
        Self::retry("Provider unavailable", Category::Model)
    }

    fn provider(error: crate::worker::Failure) -> Self {
        match error {
            crate::worker::Failure::Unavailable => Self::unavailable(),
            crate::worker::Failure::Invalid => Self::invalid_output(),
            crate::worker::Failure::Failed => Self::refused(Rejection::WorkerFailed),
        }
    }
}

struct Job<'a> {
    app: &'a Gateway,
    id: &'a str,
    kind: &'a str,
    tenant: &'a str,
    payload: &'a Value,
    url: &'a str,
    providers: Yaml,
}

#[derive(Serialize)]
struct Detection<'a> {
    job_id: &'a str,
    tenant_id: &'a str,
    image_base64: &'a str,
    task: &'a str,
    #[serde(skip_serializing_if = "Option::is_none")]
    locale: Option<&'a str>,
}

#[derive(Serialize)]
struct Transform<'a> {
    job_id: &'a str,
    tenant_id: &'a str,
    image_base64: &'a str,
    processing: &'a Value,
    options: &'a Value,
}

impl Job<'_> {
    fn worker_payload(&self) -> Value {
        json!({
            "job_id":self.id,"tenant_id":self.tenant,"job_type":self.kind,
            "input_urls":self.payload["input_urls"],"image_url":self.url,
            "processing":self.payload["processing"],"options":self.payload["options"]
        })
    }

    async fn worker(&self, provider: &str, payload: &impl Serialize) -> Outcome {
        let config = &self.providers["providers"][provider];
        let service = config["worker_service"]
            .as_str()
            .ok_or_else(Failure::unavailable)?;
        if config["tier"].as_str() != Some("local") {
            return Err(Failure::unavailable());
        }
        let _span = crate::operations::provider_span();
        let worker = timeout(
            gpu::JOB_ADMISSION,
            crate::worker::admit(self.app, service, gpu::JOB_ADMISSION),
        )
        .await
        .map_err(|_| Failure::unavailable())?
        .map_err(Failure::provider)?;
        timeout(gpu::JOB_WORKER_TIMEOUT, async {
            let bytes = worker.infer(payload).await.map_err(Failure::provider)?;
            let data = tokio::task::spawn_blocking(move || crate::worker_json::decode(&bytes))
                .await
                .map_err(|_| Failure::unavailable())?
                .ok_or_else(Failure::invalid_output)?;
            worker_result(data)
        })
        .await
        .unwrap_or_else(|_| Err(Failure::unavailable()))
    }

    async fn detect(
        &self,
        provider: &str,
        task: &str,
        image: &str,
        locale: Option<&str>,
    ) -> Outcome {
        let result = self
            .worker(
                provider,
                &Detection {
                    job_id: self.id,
                    tenant_id: self.tenant,
                    image_base64: image,
                    task,
                    locale,
                },
            )
            .await?;
        vision::recognition(task, &result).ok_or_else(Failure::invalid_output)
    }

    async fn transform(&self, payload: &impl Serialize) -> Outcome {
        let provider = self.providers["job_routing"]["transform"]
            .as_str()
            .unwrap_or("local_transform");
        self.worker(provider, payload).await
    }

    async fn recognize(&self) -> Outcome {
        let providers = self.providers["job_routing"]["recognize"]
            .as_mapping()
            .ok_or_else(Failure::unavailable)?;
        let options = &self.payload["options"];
        let ordered = providers
            .iter()
            .filter_map(|(provider, task)| Some((task.as_str()?, provider.as_str()?)))
            .collect::<Vec<_>>();
        let selected = select(&ordered, &options["tasks"]);
        if selected.is_empty() {
            return Err(Failure::reject());
        }
        let source = vision::source(self.app, self.url)
            .await
            .map_err(|_| Failure::refused(Rejection::SourceUrl))?;
        let ocr = selected.iter().any(|(task, _)| *task == "text");
        let image =
            media::prepare_job(self.app, source, ocr)
                .await
                .map_err(|error| match error {
                    media::Error::Unavailable => {
                        Failure::retry("Provider unavailable", Category::Input)
                    }
                    media::Error::Rejected(reason) => Failure::refused(reason),
                })?;
        if image.pdf && selected.iter().any(|(task, _)| *task != "text") {
            return Err(Failure::refused(Rejection::MediaType));
        }
        let locale = options["locale"]
            .as_str()
            .filter(|s| !s.is_empty())
            .unwrap_or("tr");
        let mut result = json!({"recognition":{}});
        // Run every task at once, but settle them in the requested order. The first
        // failure in that order decides the outcome and drops the later requests.
        let mut detections = selected
            .iter()
            .map(|&(task, provider)| self.detect(provider, task, &image.data, Some(locale)))
            .collect::<FuturesOrdered<_>>();
        for &(task, _) in &selected {
            result["recognition"][task] =
                detections.next().await.ok_or_else(Failure::unavailable)??;
        }
        drop(detections);
        if self.kind == "recognize_and_transform" {
            let payload = Transform {
                job_id: self.id,
                tenant_id: self.tenant,
                image_base64: &image.data,
                processing: &self.payload["processing"],
                options,
            };
            result["transformations"] = Value::Array(vec![self.transform(&payload).await?]);
        }
        Ok(result)
    }

    async fn keyframe(&self) -> Outcome {
        let routing = self.providers["job_routing"]["video.keyframe"].as_mapping();
        let provider = |name: &str| {
            routing?
                .iter()
                .find(|(_, task)| task.as_str() == Some(name))?
                .0
                .as_str()
        };
        let mut payload = self.worker_payload();
        payload["task"] = json!("keyframe");
        let extracted = self
            .worker(provider("keyframe").unwrap_or("local_video"), &payload)
            .await?;
        let labels = if let Some(frame) = extracted["keyframes"]
            .as_array()
            .and_then(|frames| frames.first())
        {
            let raw = frame["data_base64"]
                .as_str()
                .ok_or_else(Failure::invalid_output)?;
            let image = media::frame(raw).await.map_err(|error| match error {
                crate::worker::Failure::Unavailable => {
                    Failure::retry("Provider unavailable", Category::Schema)
                }
                _ => Failure::invalid_output(),
            })?;
            self.detect(
                provider("labels").unwrap_or("local_vlm"),
                "labels",
                &image.data,
                None,
            )
            .await?
        } else {
            json!({"status":"skipped","labels":[]})
        };
        let mut result = json!({"recognition":{"labels":labels}});
        result["keyframes"] = extracted;
        Ok(result)
    }
}

fn worker_result(mut data: Value) -> Outcome {
    match data["status"].as_str() {
        Some("completed" | "ok") if data["error"].is_null() => {
            data.as_object_mut()
                .ok_or_else(Failure::invalid_output)?
                .remove("error");
            Ok(data)
        }
        Some("failed") if data["error"] != "INVALID_RESPONSE" => {
            Err(Failure::refused(Rejection::WorkerFailed))
        }
        _ => Err(Failure::invalid_output()),
    }
}

fn select<'a>(providers: &[(&'a str, &'a str)], requested: &Value) -> Vec<(&'a str, &'a str)> {
    let Some(names) = requested.as_array().filter(|v| !v.is_empty()) else {
        return providers.to_vec();
    };
    let mut selected = Vec::new();
    for name in names {
        if let Some(&pair) = providers.iter().find(|(task, _)| name == task)
            && !selected.contains(&pair)
        {
            selected.push(pair);
        }
    }
    selected
}

pub(crate) async fn execute(
    app: &Gateway,
    kind: &str,
    payload: &Value,
    policy: &Value,
    providers: Yaml,
) -> JobResult {
    let tenant = policy["tenant_id"]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(|| Failure::refused(Rejection::AccessDenied))?;
    let options = &payload["options"];
    match kind {
        "content.enrich" => {
            return text::enrich(app, tenant, policy, options).await.map_err(
                |(code, measured_cloud_tokens)| {
                    if code == "TASK_UNAVAILABLE" {
                        Failure::permanent(code, Category::Admission)
                    } else if code == "Job rejected" {
                        Failure::reject()
                    } else {
                        let category = match code {
                            "SCHEMA_VALIDATION_FAILED" => Category::Schema,
                            "INFERENCE_FAILED" => Category::Model,
                            _ => Category::Internal,
                        };
                        Failure {
                            measured_cloud_tokens,
                            ..Failure::retry(code, category)
                        }
                    }
                },
            );
        }
        "voice.clone" => {
            return Err(Failure::permanent(
                "VOICE_CLONE_UNAVAILABLE",
                Category::Admission,
            ));
        }
        "image.generate" => {
            return Err(Failure::permanent(
                "IMAGE_GENERATION_UNAVAILABLE",
                Category::Admission,
            ));
        }
        "vision.analyze"
        | "recognize"
        | "recognize_and_transform"
        | "transform"
        | "video.keyframe" => {}
        _ => return Err(Failure::reject()),
    }
    if app.config.cpu_only() {
        return Err(Failure::permanent("TASK_UNAVAILABLE", Category::Admission));
    }
    // Validate every input again, even URLs carried through a transform payload.
    let inputs = payload["input_urls"]
        .as_array()
        .filter(|v| (1..=20).contains(&v.len()))
        .ok_or_else(Failure::reject)?;
    let mut primary = None;
    for input in inputs {
        let url = input["url"]
            .as_str()
            .or_else(|| input.as_str())
            .ok_or_else(Failure::reject)?;
        vision::source(app, url)
            .await
            .map_err(|_| Failure::refused(Rejection::SourceUrl))?;
        primary.get_or_insert(url);
    }
    let url = primary.ok_or_else(Failure::reject)?;
    if kind == "vision.analyze" {
        let report = vision::job_analysis(app, policy, tenant, url, options)
            .await
            .map_err(|error| {
                if error.code == "INVALID_URL" {
                    Failure::refused(Rejection::SourceUrl)
                } else if error.status.is_client_error() {
                    Failure::reject()
                } else {
                    Failure::unavailable()
                }
            })?;
        let failed = report["status"] == "failed";
        let invalid = report["errors"]
            .as_object()
            .is_some_and(|errors| errors.values().any(|code| code == "INVALID_RESPONSE"));
        let result = json!({"vision":report});
        if failed {
            return Err(Failure {
                result: Some(result),
                ..Failure::permanent(
                    "VISION_ANALYSIS_FAILED",
                    if invalid {
                        Category::Schema
                    } else {
                        Category::Model
                    },
                )
            });
        }
        return Ok((result, None));
    }
    let id = payload["job_id"]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(Failure::reject)?;
    let job = Job {
        app,
        id,
        kind,
        tenant,
        payload,
        url,
        providers,
    };
    match kind {
        "recognize" | "recognize_and_transform" => job.recognize().await,
        "transform" => Ok(json!({"transformations":[job.transform(&job.worker_payload()).await?]})),
        "video.keyframe" => job.keyframe().await,
        _ => Err(Failure::reject()),
    }
    .map(|result| (result, None))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn untrusted_worker_failures_keep_the_public_rejection() {
        for (body, category) in [
            (
                json!({"status":"failed", "error":"private"}),
                Category::Model,
            ),
            (
                json!({"status":"failed", "error":"INVALID_RESPONSE"}),
                Category::Schema,
            ),
            (json!({"status":"ok", "error":"private"}), Category::Schema),
            (json!(null), Category::Schema),
        ] {
            let error = worker_result(body).unwrap_err();
            assert_eq!(error.category, category);
            assert_eq!(error.error, "Job rejected");
            assert!(!error.retryable);
            let expected = if category == Category::Model {
                "WORKER_FAILED"
            } else {
                "WORKER_RESPONSE_INVALID"
            };
            assert_eq!(error.result, Some(json!({"error_code":expected})));
        }
    }

    #[test]
    fn explicit_order_distinct_tasks_and_registry_defaults() {
        let providers = [("labels", "vlm"), ("faces", "face"), ("text", "ocr")];
        assert_eq!(select(&providers, &Value::Null), providers);
        assert_eq!(
            select(&providers, &json!(["text", "unknown", "labels", "text"])),
            [providers[2], providers[0]]
        );
    }
}
