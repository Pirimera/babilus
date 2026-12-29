//! Text requests to Ollama and vLLM without llm-service. Callers own the GPU
//! permit and drop these futures to stop an engine. Engine text never leaves an error.
use crate::{
    Gateway, StartupError,
    cloud::{
        stream::{self, Event, Expected},
        wire,
    },
    worker,
};
use async_stream::try_stream;
use axum::body::Bytes;
use futures_util::{Stream, StreamExt};
use reqwest::Response;
use serde_json::{Value, json};
use std::{io, pin::Pin, time::Duration};
use tokio::time::Instant;
use tokio_util::{
    codec::{FramedRead, LinesCodec},
    io::StreamReader,
};

const MAX_REPLY: usize = 24 << 20;
const MAX_LINE: usize = 1 << 20;
const LOOKUP: Duration = Duration::from_secs(5);
// Routing ID of a model on the managed server, for example vllm:publisher/name.
const PINNED: &str = "vllm:";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Engine {
    Ollama,
    Vllm,
}

impl Engine {
    pub(crate) fn service(self) -> &'static str {
        match self {
            Self::Ollama => "ollama",
            Self::Vllm => "vllm-llm",
        }
    }

    /// The engine field in a llm-service reply.
    pub(crate) fn from_worker(name: &Value) -> Option<Self> {
        match name.as_str()? {
            "ollama" => Some(Self::Ollama),
            "vllm" => Some(Self::Vllm),
            _ => None,
        }
    }

    fn name<'a>(self, model: &'a str, ollama_model: Option<&'a str>) -> &'a str {
        match self {
            Self::Ollama => ollama_model.unwrap_or(model).trim(),
            Self::Vllm => model.strip_prefix(PINNED).unwrap_or(model),
        }
    }

    /// Whether the engine itself names the requested model. A missing name proves nothing.
    fn answered_as(self, model: &str, ollama_model: Option<&str>, reported: &Value) -> bool {
        let name = self.name(model, ollama_model);
        reported.as_str().is_some_and(|found| {
            found == name || (self == Self::Ollama && found.strip_suffix(":latest") == Some(name))
        })
    }

    /// The name the engine reported, only if it is the requested model.
    pub(crate) fn confirm(
        self,
        model: &str,
        ollama_model: Option<&str>,
        reported: &Value,
    ) -> Option<String> {
        self.answered_as(model, ollama_model, reported)
            .then(|| reported.as_str().unwrap_or_default().to_owned())
    }
}

/// LLM_ENGINE. Only `Auto` may choose Ollama when vLLM does not serve a model.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Mode {
    Ollama,
    Vllm,
    Auto,
}

impl Mode {
    /// None keeps llm-service, which reads LLM_ENGINE itself.
    pub(crate) fn parse(transport: &str, engine: &str) -> Result<Option<Self>, StartupError> {
        match transport {
            "worker" => return Ok(None),
            "direct" => (),
            _ => return Err(StartupError("LOCAL_TEXT_TRANSPORT")),
        }
        match engine.to_ascii_lowercase().as_str() {
            "ollama" => Ok(Some(Self::Ollama)),
            "vllm" => Ok(Some(Self::Vllm)),
            "auto" => Ok(Some(Self::Auto)),
            _ => Err(StartupError("LLM_ENGINE")),
        }
    }

    pub(crate) fn name(self) -> &'static str {
        match self {
            Self::Ollama => "ollama",
            Self::Vllm => "vllm",
            Self::Auto => "auto",
        }
    }

    /// Service and path that show whether text is available. Ollama is the
    /// fallback of auto, so it decides there.
    pub(crate) fn health(self) -> (&'static str, &'static str) {
        match self {
            Self::Vllm => (Engine::Vllm.service(), "/v1/models"),
            Self::Ollama | Self::Auto => (Engine::Ollama.service(), "/api/version"),
        }
    }
}

/// Why a call gave no answer. Only a call with thinking reports more than `Unavailable`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Failure {
    Unavailable,
    /// The output limit ended the reply, so the answer is missing or cut.
    OutputLimit,
    /// The engine refused to think or sent no sign of it.
    NotThinking,
}

impl From<()> for Failure {
    fn from((): ()) -> Self {
        Self::Unavailable
    }
}

impl Failure {
    pub(crate) fn code(self) -> &'static str {
        match self {
            Self::Unavailable => "INFERENCE_FAILED",
            Self::OutputLimit => "OUTPUT_LIMIT_REACHED",
            Self::NotThinking => "THINKING_UNAVAILABLE",
        }
    }

    /// The code field in a failed llm-service reply.
    pub(crate) fn from_worker(code: &Value) -> Self {
        [Self::OutputLimit, Self::NotThinking]
            .into_iter()
            .find(|failure| code == failure.code())
            .unwrap_or(Self::Unavailable)
    }
}

pub(crate) struct Input<'a> {
    pub model: &'a str,
    pub ollama_model: Option<&'a str>,
    pub prompt: &'a str,
    pub messages: Option<&'a Value>,
    pub options: &'a Value,
    /// Set by the gateway for a reviewed capability, never from client options.
    pub schema: Option<&'a Value>,
    /// Set by the gateway for an approved evaluation target, never from client options.
    pub thinking: bool,
}

impl Input<'_> {
    fn name(&self, engine: Engine) -> &str {
        engine.name(self.model, self.ollama_model)
    }

    fn json_mode(&self) -> bool {
        ["response_format", "format"]
            .iter()
            .map(|key| &self.options[*key])
            .find(|v| !v.is_null() && *v != "" && *v != false)
            .and_then(Value::as_str)
            .is_some_and(|s| s.trim().eq_ignore_ascii_case("json"))
    }

    fn body(&self, engine: Engine, stream: bool) -> Value {
        let limit = &self.options["max_tokens"];
        let limit = if limit.is_i64() || limit.is_u64() {
            limit.clone()
        } else {
            json!(1024)
        };
        let messages = self
            .messages
            .and_then(Value::as_array)
            .filter(|m| !m.is_empty());
        let mut body = json!({"model":self.name(engine),"stream":stream});
        match engine {
            Engine::Ollama => {
                body["prompt"] = match messages {
                    Some(messages) => messages
                        .iter()
                        .filter_map(|m| m["content"].as_str())
                        .map(str::trim)
                        .filter(|s| !s.is_empty())
                        .collect::<Vec<_>>()
                        .join("\n\n")
                        .into(),
                    None => self.prompt.into(),
                };
                body["think"] = json!(self.thinking);
                // The client's temperature is not applied by this engine path.
                body["options"] = json!({"num_predict":limit});
                if self.json_mode() {
                    body["format"] = self.schema.cloned().unwrap_or_else(|| json!("json"));
                    // Match the worker for gateway-constrained reviews only.
                    if !self.thinking && self.schema.is_some() {
                        body["options"]["temperature"] = json!(0);
                    }
                }
            }
            Engine::Vllm => {
                body["messages"] = messages.map_or_else(
                    || json!([{"role":"user","content":self.prompt}]),
                    |messages| json!(messages),
                );
                body["max_tokens"] = limit;
                body["temperature"] = json!(self.options["temperature"].as_f64().unwrap_or(0.7));
                body["chat_template_kwargs"] = json!({"enable_thinking":self.thinking});
                // Without a reasoning parser the format would apply from the first token
                // and leave no room to think. The gateway checks the answer in any case.
                if self.json_mode() && !self.thinking {
                    body["response_format"] = json!({"type":"json_object"});
                }
                if stream {
                    body["stream_options"] = json!({"include_usage":true});
                }
            }
        }
        body
    }
}

fn remaining(deadline: Instant) -> Result<Duration, ()> {
    let left = deadline.saturating_duration_since(Instant::now());
    (!left.is_zero()).then_some(left).ok_or(())
}

/// A healthy vLLM server can still hold a different model, so ask for this one.
async fn serves(app: &Gateway, model: &str, deadline: Instant) -> Option<bool> {
    let base = app.workers.url(Engine::Vllm.service())?;
    let budget = remaining(deadline).ok()?.min(LOOKUP);
    let response = app
        .http
        .get(format!("{base}/v1/models"))
        .timeout(budget)
        .send()
        .await
        .ok()?;
    if response.status() != reqwest::StatusCode::OK {
        return None;
    }
    let raw = worker::bounded(response, MAX_LINE).await.ok()?;
    let list = crate::worker_json::decode(&raw)?;
    Some(
        list["data"]
            .as_array()?
            .iter()
            .any(|row| row["id"] == model),
    )
}

async fn select(app: &Gateway, mode: Mode, model: &str, deadline: Instant) -> Engine {
    // A pinned model exists on the vLLM server only. Never answer with another one.
    if model.starts_with(PINNED) || mode == Mode::Vllm {
        return Engine::Vllm;
    }
    if mode == Mode::Auto && serves(app, model, deadline).await == Some(true) {
        return Engine::Vllm;
    }
    Engine::Ollama
}

async fn open(
    app: &Gateway,
    mode: Mode,
    input: &Input<'_>,
    stream: bool,
    deadline: Instant,
) -> Result<(Engine, Response), Failure> {
    let engine = select(app, mode, input.model, deadline).await;
    let base = app.workers.url(engine.service()).ok_or(())?;
    let path = match engine {
        Engine::Ollama => "/api/generate",
        Engine::Vllm => "/v1/chat/completions",
    };
    let response = app
        .http
        .post(format!("{base}{path}"))
        .timeout(remaining(deadline)?)
        .json(&input.body(engine, stream))
        .send()
        .await
        .map_err(|_| ())?;
    if !response.status().is_success() {
        // Only Ollama says so. vLLM ignores the setting for a model that does not know it.
        let refused = input.thinking
            && engine == Engine::Ollama
            && response.status() == reqwest::StatusCode::BAD_REQUEST;
        if refused
            && let Ok(raw) = worker::bounded(response, MAX_LINE).await
            && String::from_utf8_lossy(&raw).contains("does not support thinking")
        {
            return Err(Failure::NotThinking);
        }
        return Err(Failure::Unavailable);
    }
    Ok((engine, response))
}

/// The answer without the thinking text, which must not leave this function.
fn answer_after_thinking<'a>(
    text: &'a str,
    reasoning: [&Value; 2],
    finish: &Value,
) -> Result<&'a str, Failure> {
    if finish == "length" {
        return Err(Failure::OutputLimit);
    }
    if reasoning
        .iter()
        .any(|v| v.as_str().is_some_and(|s| !s.trim().is_empty()))
    {
        return Ok(text);
    }
    // A server without a reasoning parser leaves the text in front of this marker.
    // The opening one can be part of the prompt.
    text.rsplit_once("</think>")
        .map(|(_, answer)| answer)
        .ok_or(Failure::NotThinking)
}

fn ollama_usage(body: &Value) -> Option<Value> {
    let count = |key: &str| body[key].as_u64().unwrap_or_default();
    let (input, output) = (count("prompt_eval_count"), count("eval_count"));
    let total = input.checked_add(output).filter(|n| *n > 0)?;
    Some(
        json!({"input_tokens":input,"output_tokens":output,"total_tokens":total,"meter":"provider"}),
    )
}

/// Removing one reasoning block can form another marker. Repeat until the text
/// is stable, and refuse text that never settles or holds nothing visible.
fn settled(raw: String) -> Option<String> {
    let mut text = raw;
    for _ in 0..8 {
        let next = crate::text::visible(&text);
        if next == text {
            return (!text.is_empty()).then_some(text);
        }
        text = next;
    }
    None
}

pub(crate) struct Reply {
    pub engine: Engine,
    pub output: String,
    pub usage: Value,
    /// The engine's own name for the requested model, if its reply contained it.
    pub confirmed: Option<String>,
}

pub(crate) async fn complete(
    app: &Gateway,
    mode: Mode,
    input: &Input<'_>,
    deadline: Instant,
) -> Result<Reply, Failure> {
    let (engine, response) = open(app, mode, input, false, deadline).await?;
    let raw = worker::bounded(response, MAX_REPLY).await.map_err(|_| ())?;
    let body = wire::document(&raw).ok_or(())?;
    let (text, usage) = match engine {
        Engine::Ollama => (&body["response"], ollama_usage(&body)),
        Engine::Vllm => (
            &body["choices"][0]["message"]["content"],
            wire::usage("openai", &body),
        ),
    };
    let mut text = text.as_str().ok_or(())?;
    if input.thinking {
        let choice = &body["choices"][0];
        let (reasoning, finish) = match engine {
            Engine::Ollama => ([&body["thinking"], &Value::Null], &body["done_reason"]),
            Engine::Vllm => (
                ["reasoning", "reasoning_content"].map(|key| &choice["message"][key]),
                &choice["finish_reason"],
            ),
        };
        text = answer_after_thinking(text, reasoning, finish)?;
    }
    Ok(Reply {
        engine,
        output: settled(text.to_owned()).ok_or(())?,
        usage: usage.unwrap_or_default(),
        confirmed: engine.confirm(input.model, input.ollama_model, &body["model"]),
    })
}

pub(crate) type Events = Pin<Box<dyn Stream<Item = Result<Event, ()>> + Send>>;

pub(crate) async fn events(
    app: &Gateway,
    mode: Mode,
    input: &Input<'_>,
    deadline: Instant,
) -> Result<Events, ()> {
    let (engine, response) = open(app, mode, input, true, deadline).await.map_err(drop)?;
    let model = input.name(engine).to_owned();
    let bytes = response.bytes_stream();
    Ok(match engine {
        Engine::Ollama => Box::pin(ollama_events(bytes, model)),
        Engine::Vllm => Box::pin(vllm_events(bytes, model)),
    })
}

fn vllm_events<E: Send + 'static>(
    bytes: impl Stream<Item = Result<Bytes, E>> + Send + 'static,
    model: String,
) -> impl Stream<Item = Result<Event, ()>> + Send {
    let expected = Expected {
        model,
        limit: MAX_REPLY,
    };
    // Clients see the routing ID, not the name on the server.
    stream::events("openai".to_owned(), bytes, Some(expected)).map(|event| {
        event.map(|event| match event {
            Event::Delta { content, .. } => Event::Delta {
                content,
                model: None,
            },
            Event::End { reason, usage, .. } => Event::End {
                reason,
                usage,
                model: None,
            },
        })
    })
}

fn ollama_events<E: Send + 'static>(
    bytes: impl Stream<Item = Result<Bytes, E>> + Send + 'static,
    model: String,
) -> impl Stream<Item = Result<Event, ()>> + Send {
    try_stream! {
        let mut left = MAX_REPLY;
        let bytes = Box::pin(bytes.map(move |chunk| {
            let chunk = chunk.map_err(|_| io::Error::other("transport"))?;
            left = left
                .checked_sub(chunk.len())
                .ok_or_else(|| io::Error::other("reply limit"))?;
            Ok::<_, io::Error>(chunk)
        }));
        let mut lines = FramedRead::new(
            StreamReader::new(bytes),
            LinesCodec::new_with_max_length(MAX_LINE),
        );
        while let Some(line) = lines.next().await {
            let line = line.map_err(|_| ())?;
            if line.trim().is_empty() {
                continue;
            }
            let frame = wire::document(line.as_bytes()).ok_or(())?;
            if let Some(name) = frame.get("model") {
                let name = name.as_str().ok_or(())?;
                if name.strip_suffix(":latest").unwrap_or(name) != model && name != model {
                    Err(())?;
                }
            }
            if let Some(content) = frame.get("response") {
                let content = content.as_str().ok_or(())?;
                if !content.is_empty() {
                    yield Event::Delta { content: content.to_owned(), model: None };
                }
            }
            if frame["done"] == true {
                let reason = match frame.get("done_reason") {
                    None => "stop",
                    Some(value) => value
                        .as_str()
                        .filter(|r| matches!(*r, "stop" | "length"))
                        .ok_or(())?,
                };
                yield Event::End {
                    reason: reason.to_owned(),
                    usage: ollama_usage(&frame),
                    model: None,
                };
                return;
            }
        }
        Err(())?;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use futures_util::{TryStreamExt, stream::iter};

    fn input<'a>(options: &'a Value, messages: Option<&'a Value>) -> Input<'a> {
        Input {
            model: "vllm:example/model",
            ollama_model: Some(" registered:7b "),
            prompt: "prompt",
            messages,
            options,
            schema: None,
            thinking: false,
        }
    }

    #[test]
    fn settings_are_exact_and_worker_mode_leaves_the_engine_to_the_worker() {
        assert_eq!(Mode::parse("worker", "unknown").unwrap(), None);
        assert_eq!(Mode::parse("direct", "AUTO").unwrap(), Some(Mode::Auto));
        for (transport, engine, field) in [
            ("Direct", "ollama", "LOCAL_TEXT_TRANSPORT"),
            ("direct", "llama", "LLM_ENGINE"),
        ] {
            assert_eq!(Mode::parse(transport, engine).unwrap_err().0, field);
        }
    }

    #[test]
    fn each_engine_receives_only_its_own_fields() {
        let options = json!({"max_tokens":45,"temperature":1,"format":" JSON ","secret":"x"});
        let messages = json!([{"role":"system","content":" a "},{"role":"user","content":"b\n"}]);
        let request = input(&options, Some(&messages));
        assert_eq!(
            request.body(Engine::Ollama, false),
            json!({"model":"registered:7b","prompt":"a\n\nb","stream":false,"think":false,
                "options":{"num_predict":45},"format":"json"})
        );
        assert_eq!(
            request.body(Engine::Vllm, true),
            json!({"model":"example/model","messages":messages,"max_tokens":45,"temperature":1.0,
                "stream":true,"chat_template_kwargs":{"enable_thinking":false},
                "response_format":{"type":"json_object"},"stream_options":{"include_usage":true}})
        );
        let schema = json!({"type":"object"});
        let constrained = Input {
            schema: Some(&schema),
            ..request
        };
        assert_eq!(constrained.body(Engine::Ollama, false)["format"], schema);
        for stream in [true, false] {
            assert_eq!(
                constrained.body(Engine::Ollama, stream)["options"],
                json!({"num_predict":45,"temperature":0})
            );
        }
        assert_eq!(
            constrained.body(Engine::Vllm, false)["response_format"],
            json!({"type":"json_object"})
        );
        let thinking = Input {
            thinking: true,
            ..constrained
        };
        let body = thinking.body(Engine::Ollama, false);
        assert_eq!(body["options"], json!({"num_predict":45}));
        assert_eq!((&body["think"], &body["format"]), (&json!(true), &schema));
        let body = thinking.body(Engine::Vllm, false);
        assert_eq!(
            body["chat_template_kwargs"],
            json!({"enable_thinking":true})
        );
        assert!(body.get("response_format").is_none());
        let defaults = json!({"max_tokens":1.5,"temperature":"hot","response_format":{"a":1}});
        let body = input(&defaults, None).body(Engine::Vllm, false);
        assert_eq!(body["max_tokens"], 1024);
        assert_eq!(body["temperature"], 0.7);
        assert_eq!(
            body["messages"],
            json!([{"role":"user","content":"prompt"}])
        );
        assert!(body.get("response_format").is_none());
    }

    #[test]
    fn only_the_name_from_the_engine_confirms_a_model() {
        let ollama = |found: Value| Engine::Ollama.answered_as("a", Some("a:7b"), &found);
        assert!(ollama(json!("a:7b")));
        for other in [json!("a"), json!("a:7b-q4"), json!("b"), Value::Null] {
            assert!(!ollama(other));
        }
        assert!(Engine::Ollama.answered_as("a", None, &json!("a:latest")));
        assert!(Engine::Vllm.answered_as("vllm:x/a", Some("a:7b"), &json!("x/a")));
        assert!(!Engine::Vllm.answered_as("x/a", None, &json!("x/a:latest")));
    }

    #[test]
    fn thinking_needs_proof_and_stays_out_of_the_answer() {
        let (none, some, stop) = (Value::Null, json!("private"), json!("stop"));
        for (text, reasoning, finish, expected) in [
            ("{}", [&some, &none], &stop, Ok("{}")),
            ("{}", [&none, &some], &stop, Ok("{}")),
            ("<think>private</think>{}", [&none, &none], &stop, Ok("{}")),
            ("private</think>{}", [&none, &none], &stop, Ok("{}")),
            ("private", [&none, &none], &stop, Err(Failure::NotThinking)),
            ("{}", [&json!(" "), &none], &stop, Err(Failure::NotThinking)),
            (
                "",
                [&some, &none],
                &json!("length"),
                Err(Failure::OutputLimit),
            ),
        ] {
            assert_eq!(answer_after_thinking(text, reasoning, finish), expected);
        }
        for failure in [Failure::OutputLimit, Failure::NotThinking] {
            assert_eq!(Failure::from_worker(&json!(failure.code())), failure);
        }
        for other in [Value::Null, json!("INFERENCE_FAILED"), json!("private")] {
            assert_eq!(Failure::from_worker(&other), Failure::Unavailable);
        }
    }

    #[test]
    fn filtering_repeats_until_no_marker_remains() {
        assert_eq!(settled("ok".into()).as_deref(), Some("ok"));
        assert_eq!(settled("<think>x</think>ok".into()).as_deref(), Some("ok"));
        for raw in ["", "<think>x</think>", "<thi<think>x</think>nk>rest"] {
            assert_eq!(settled(raw.into()), None, "{raw}");
        }
        // Each pass removes the innermost marker and forms the next one.
        let mut raw = String::from("private");
        for _ in 0..12 {
            raw = format!("<thi<think>x</think>nk>y</think>{raw}");
        }
        assert!(settled(raw).is_none_or(|text| !text.contains("<think>")));
    }

    async fn ollama(wire: &str) -> Result<Vec<Event>, ()> {
        // Every multibyte character straddles a read.
        let chunks: Vec<_> = wire
            .as_bytes()
            .chunks(1)
            .map(|c| Ok::<_, ()>(Bytes::copy_from_slice(c)))
            .collect();
        ollama_events(iter(chunks), "m".into()).try_collect().await
    }

    #[tokio::test]
    async fn ollama_frames_need_a_known_end_and_the_requested_model() {
        let events = ollama(concat!(
            "{\"model\":\"m:latest\",\"response\":\"ışık\",\"done\":false}\r\n\n",
            "{\"response\":\"\",\"done\":true,\"done_reason\":\"length\",\"eval_count\":3}",
        ))
        .await
        .unwrap();
        let [
            Event::Delta { content, .. },
            Event::End {
                reason,
                usage: Some(usage),
                ..
            },
        ] = events.as_slice()
        else {
            panic!("Expected one text and one end event")
        };
        assert_eq!((content.as_str(), reason.as_str()), ("ışık", "length"));
        assert_eq!(usage["total_tokens"], 3);
        for wire in [
            "{\"response\":\"x\"}\n",
            "{\"model\":\"other\",\"response\":\"x\",\"done\":true}\n",
            "{\"model\":\"m:7b\",\"done\":true}\n",
            "{\"response\":null,\"done\":true}\n",
            "{\"done\":true,\"done_reason\":\"load\"}\n",
            "{\"error\":\"private\",\"done\":true}\n",
            "{\"done\":false,\"done\":true}\n",
            "[]\n",
        ] {
            assert!(ollama(wire).await.is_err(), "{wire}");
        }
    }
}
