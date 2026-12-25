use super::{
    Chat, Error, Gateway,
    admission::{Plan, Stores},
    cloud::{self, stream::Event},
    filter::Filter,
    local, now,
    text::Target,
};
use async_stream::{stream, try_stream};
use axum::{
    Json,
    body::{Body, Bytes},
    response::{IntoResponse, Response},
};
use futures_util::{Stream, StreamExt, TryStreamExt};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{convert::Infallible, io, pin::Pin};
use tokio::{
    sync::mpsc,
    time::{Instant, sleep_until, timeout_at},
};
use tokio_util::{
    codec::{FramedRead, LinesCodec},
    io::StreamReader,
    task::TaskTracker,
};
use uuid::Uuid;

#[derive(Deserialize)]
#[serde(untagged, deny_unknown_fields)]
enum Frame {
    Delta {
        content: String,
    },
    Terminal {
        done: bool,
        model: String,
        finish_reason: String,
        usage: Option<Value>,
    },
}
enum Part {
    First { text: String, model: String },
    Text(String),
    End { reason: String, usage: Value },
}
type Parts = Pin<Box<dyn Stream<Item = Result<Part, ()>> + Send>>;

fn usage(raw: &Value, prompt_words: usize, words: usize, stream: bool) -> Value {
    let input = raw["input_tokens"].as_u64().unwrap_or(0);
    let output = raw["output_tokens"].as_u64().unwrap_or(0);
    let total = raw["total_tokens"]
        .as_u64()
        .filter(|n| *n > 0)
        .unwrap_or(input.saturating_add(output));
    if raw.is_object()
        && (!stream || total > 0)
        && !matches!(raw["meter"].as_str(), Some("estimate" | "cache"))
    {
        return json!({"prompt_tokens":input,"completion_tokens":output,"total_tokens":total});
    }
    let input = prompt_words.max(1);
    let output = words.max(1);
    json!({"prompt_tokens":input,"completion_tokens":output,"total_tokens":input+output})
}

fn local_events(
    response: reqwest::Response,
    expected: String,
) -> impl Stream<Item = Result<Event, ()>> + Send {
    try_stream! {
        let bytes = response.bytes_stream().map_err(io::Error::other);
        let mut lines = FramedRead::new(
            StreamReader::new(bytes),
            LinesCodec::new_with_max_length(1 << 20),
        );
        while let Some(item) = lines.next().await {
            let line = item.map_err(|_| ())?;
            if line.trim().is_empty() {
                continue;
            }
            let frame: Frame = serde_json::from_str(&line).map_err(|_| ())?;
            match frame {
                Frame::Delta { content } => yield Event::Delta { content, model: None },
                Frame::Terminal {
                    done,
                    model,
                    finish_reason,
                    usage,
                } => {
                    if !done
                        || model != expected
                        || !matches!(finish_reason.as_str(), "stop" | "length")
                    {
                        Err(())?;
                    }
                    yield Event::End { reason: finish_reason, usage, model: None };
                    return;
                }
            };
        }
        Err(())?;
    }
}

// Filter and meter local and external streams identically. A model alias may be
// resolved before visible content, after which the emitted identity is fixed.
fn parts(
    events: impl Stream<Item = Result<Event, ()>> + Send + 'static,
    mut model: String,
    prompt_words: usize,
) -> Parts {
    Box::pin(try_stream! {
        let _provider = crate::operations::provider_span();
        let mut events = Box::pin(events);
        let mut filter = Filter::default();
        let mut indentation = String::new();
        let mut words = 0;
        let mut in_word = false;
        while let Some(item) = events.next().await {
            let (mut text, end, served) = match item? {
                Event::Delta { content, model } => (filter.feed(&content), None, model),
                Event::End { reason, usage, model } => (filter.finish(), Some((reason, usage)), model),
            };
            let first = words == 0;
            if let Some(served) = served {
                if !first && model != served {
                    Err(())?;
                }
                model = served;
            }
            if first && !text.is_empty() {
                if text.trim().is_empty() {
                    indentation.push_str(&text);
                    if indentation.chars().count() > 4096 {
                        Err(())?;
                    }
                    text.clear();
                } else if !indentation.is_empty() {
                    text.insert_str(0, &indentation);
                }
            }
            for c in text.chars() {
                let next = !c.is_whitespace();
                words += usize::from(next && !in_word);
                in_word = next;
            }
            if !text.is_empty() {
                if first {
                    yield Part::First { text, model: model.clone() };
                } else {
                    yield Part::Text(text);
                }
            }
            if let Some((reason, raw)) = end {
                if words == 0 {
                    Err(())?;
                }
                yield Part::End {
                    reason,
                    usage: usage(&raw.unwrap_or(Value::Null), prompt_words, words, true),
                };
                return;
            }
        }
        Err(())?;
    })
}

// Hyper can stop polling a response entirely when the client stops reading.
// Reserve space before each worker read so at most one frame can be queued.
// Keep the deadline and lease watcher independently runnable during backpressure.
fn monitored_parts(
    tasks: &TaskTracker,
    mut upstream: Parts,
    deadline: Instant,
    revoked: impl Future<Output = ()> + Send + 'static,
) -> Parts {
    let (sender, mut receiver) = mpsc::channel(1);
    tasks.spawn(async move {
        let forward = async {
            while let Ok(slot) = sender.reserve().await {
                let Some(frame) = upstream.next().await else {
                    break;
                };
                let terminal = !matches!(frame, Ok(Part::Text(_)));
                slot.send(frame);
                if terminal {
                    break;
                }
            }
        };
        // Keep the permit alive until the worker socket has been dropped.
        tokio::pin!(revoked);
        tokio::select! {
            biased;
            _ = sender.closed() => (),
            _ = sleep_until(deadline) => (),
            _ = &mut revoked => (),
            _ = forward => (),
        }
        drop(upstream);
    });
    Box::pin(stream! {
        while let Some(frame) = receiver.recv().await {
            yield frame;
        }
    })
}

enum Answer {
    Json {
        text: String,
        usage: Value,
        cloud_tokens: i64,
    },
    Stream {
        first: String,
        rest: Parts,
    },
}

fn json_answer(output: &str, raw: &Value, prompt_words: usize, cloud_tokens: i64) -> Answer {
    let mut filter = Filter::default();
    let text = filter.feed(output) + &filter.finish();
    let usage = usage(raw, prompt_words, text.split_whitespace().count(), false);
    Answer::Json {
        text,
        usage,
        cloud_tokens,
    }
}

type Attempt = Result<(String, Answer), ()>;

async fn external(
    app: &Gateway,
    chat: &Chat,
    prompt: &str,
    route: &Target,
    deadline: Instant,
) -> Attempt {
    let request = cloud::Text {
        provider: &route.provider,
        model: &route.model,
        prompt,
        messages: None,
        max_tokens: chat.max_tokens.unwrap_or(4096),
    };
    let budget = deadline.saturating_duration_since(Instant::now());
    if budget.is_zero() {
        return Err(());
    }
    let prompt_words = prompt.split_whitespace().count();
    if !chat.stream {
        let result = cloud::complete(app, &request, budget).await?;
        // Cloud estimates use the provider output for billing. The public chat
        // estimate counts only visible output, matching the Python gateway.
        let charged = result.usage["total_tokens"]
            .as_i64()
            .filter(|&n| n >= 0)
            .ok_or(())?;
        return Ok((
            result.model,
            json_answer(&result.output, &result.usage, prompt_words, charged),
        ));
    }
    let response = cloud::send(app, &request, true, budget).await?;
    let events = cloud::stream::events(
        route.provider.clone(),
        response.bytes_stream(),
        (route.provider == "remote").then(|| cloud::stream::Expected {
            model: route.model.clone(),
            limit: cloud::remote::RESPONSE_LIMIT,
        }),
    );
    let mut rest = parts(events, route.model.clone(), prompt_words);
    let Some(Ok(Part::First { text: first, model })) = rest.next().await else {
        return Err(());
    };
    let rest = monitored_parts(&app.gpu_leases, rest, deadline, std::future::pending());
    Ok((model, Answer::Stream { first, rest }))
}

async fn streamed(
    app: &Gateway,
    events: impl Stream<Item = Result<Event, ()>> + Send + 'static,
    route: &Target,
    prompt_words: usize,
    deadline: Instant,
    permit: &mut crate::gpu::Permit,
) -> Attempt {
    // Poll once in the request task to capture its provider timing context
    // and keep fallback available until the first visible text.
    let mut rest = parts(events, route.model.clone(), prompt_words);
    let Some(Ok(Part::First { text: first, model })) = permit.run(rest.next()).await? else {
        return Err(());
    };
    let rest = monitored_parts(&app.gpu_leases, rest, deadline, permit.transfer().revoked());
    Ok((model, Answer::Stream { first, rest }))
}

async fn attempt(
    app: &Gateway,
    chat: &Chat,
    prompt: &str,
    route: &Target,
    deadline: Instant,
    permit: &mut crate::gpu::Permit,
) -> Attempt {
    let _provider = crate::operations::provider_span();
    if !route.local() {
        return external(app, chat, prompt, route, deadline).await;
    }
    let mut options = json!({"max_tokens":chat.max_tokens.unwrap_or(4096)});
    if let Some(value) = chat.temperature {
        options["temperature"] = json!(value);
    }
    let prompt_words = prompt.split_whitespace().count();
    if let Some(mode) = app.direct_text {
        let input = local::Input {
            model: &route.model,
            ollama_model: route.ollama_model.as_deref(),
            prompt,
            messages: None,
            options: &options,
            schema: None,
            thinking: false,
        };
        if chat.stream {
            let events = permit
                .run(local::events(app, mode, &input, deadline))
                .await??;
            return streamed(app, events, route, prompt_words, deadline, permit).await;
        }
        let reply = permit
            .run(local::complete(app, mode, &input, deadline))
            .await?
            .map_err(drop)?;
        return Ok((
            route.model.clone(),
            json_answer(&reply.output, &reply.usage, prompt_words, 0),
        ));
    }
    let service = "llm-service";
    let worker = app.workers.url(service).ok_or(())?;
    let remaining = deadline.saturating_duration_since(Instant::now());
    if remaining.is_zero() {
        return Err(());
    }
    let payload = json!({
        "task":"chat_completions","model":route.model,"ollama_model":route.ollama_model,"locale":"tr","input":"",
        "prompt":prompt,"options":options,"timeout_seconds":remaining.as_secs_f64(),
    });
    let path = if chat.stream {
        "/infer/stream"
    } else {
        "/infer"
    };
    let request = app
        .http
        .post(format!("{worker}{path}"))
        .json(&payload)
        .timeout(remaining)
        .send();
    let mut response = permit.run(request).await?.map_err(|_| ())?;
    if !response.status().is_success() {
        return Err(());
    }
    if chat.stream {
        let events = local_events(response, route.model.clone());
        return streamed(app, events, route, prompt_words, deadline, permit).await;
    }
    let mut data = Vec::<u8>::new();
    while let Some(chunk) = permit.run(response.chunk()).await?.map_err(|_| ())? {
        if data.len() + chunk.len() > 24 * 1024 * 1024 {
            return Err(());
        }
        data.extend_from_slice(&chunk);
    }
    let result = crate::worker_json::decode(&data).ok_or(())?;
    if result["status"] != "completed" {
        return Err(());
    }
    let output = result["output"]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or(())?;
    Ok((
        route.model.clone(),
        json_answer(output, &result["usage"], prompt_words, 0),
    ))
}

struct Envelope {
    id: String,
    created: u64,
    model: String,
    target: Target,
}

impl Envelope {
    fn new(mut target: Target, model: String) -> Self {
        target.model = model;
        Self {
            id: format!("chatcmpl-{:.24}", Uuid::new_v4().simple().to_string()),
            created: now(),
            model: target.label(),
            target,
        }
    }

    fn chunk(&self, delta: Value, reason: Option<&str>, usage: Option<Value>) -> Bytes {
        let mut value = json!({
            "id":self.id,"object":"chat.completion.chunk","created":self.created,"model":self.model,
            "choices":[{"index":0,"delta":delta,"finish_reason":reason}],
        });
        if let Some(stats) = usage {
            value["usage"] = stats;
        }
        Bytes::from(format!("data: {value}\n\n"))
    }

    fn complete(self, text: String, usage: Value, cloud_tokens: i64) -> Response {
        Json(json!({
            "id":self.id,"object":"chat.completion","created":self.created,"model":self.model,
            "choices":[{"index":0,"message":{"role":"assistant","content":text},"finish_reason":"stop"}],
            "source":self.target.tier(),"cloud_tokens":cloud_tokens,"usage":usage,
        })).into_response()
    }

    // Dropping the body closes the sole receiver and wakes the worker task.
    fn stream(
        self,
        stores: Stores,
        tenant: String,
        first: String,
        mut rest: Parts,
        deadline: Instant,
        mut sample: crate::operations::chat::Sample,
    ) -> Response {
        let events = stream! {
            yield Ok::<_, Infallible>(self.chunk(json!({"role":"assistant"}), None, None));
            yield Ok(self.chunk(json!({"content":first}), None, None));
            let mut upstream_failed = false;
            let completion = loop {
                // If downstream backpressure consumed the budget between polls,
                // the provider did not fail. A dropped client cancels this body.
                if Instant::now() >= deadline {
                    break None;
                }
                match timeout_at(deadline, rest.next()).await {
                    Ok(Some(Ok(Part::Text(text)))) => yield Ok(self.chunk(json!({"content":text}), None, None)),
                    Ok(Some(Ok(Part::End { reason, usage }))) => break Some((reason, usage)),
                    // Normal upstream EOF without a terminal frame is emitted
                    // as Err by parts(). A closed monitor before its deadline
                    // indicates local lease revocation instead.
                    Ok(None) if Instant::now() < deadline => break None,
                    _ => {
                        upstream_failed = true;
                        break None;
                    }
                }
            };
            // Stop requesting upstream frames before bookkeeping.
            drop(rest);
            if let Some((reason, usage)) = completion {
                let finish = async {
                    let tokens = if self.target.local() {
                        0
                    } else {
                        usage["total_tokens"].as_i64().ok_or(())?
                    };
                    stores.finish_attempt(self.target.tier(), &self.target.label(), true).await?;
                    stores.record_usage(&tenant, tokens).await.map_err(|_| ())
                };
                if matches!(timeout_at(deadline, finish).await, Ok(Ok(()))) {
                    yield Ok(self.chunk(json!({}), Some(&reason), Some(usage.clone())));
                    yield Ok(Bytes::from_static(b"data: [DONE]\n\n"));
                    sample.completed(&usage);
                    return;
                }
            } else if upstream_failed {
                stores.fail_attempt(&self.target).await;
            }
            sample.failed();
            yield Ok(Bytes::from_static(b"data: {\"error\":{\"code\":\"INFERENCE_FAILED\",\"message\":\"Chat stream interrupted\"}}\n\n"));
        };
        (
            [
                ("content-type", "text/event-stream; charset=utf-8"),
                ("cache-control", "no-cache"),
                ("x-accel-buffering", "no"),
            ],
            Body::from_stream(events),
        )
            .into_response()
    }
}

pub async fn execute(app: Gateway, chat: Chat, plan: Plan) -> Result<Response, Error> {
    let mut sample = plan.sample;
    let (envelope, answer) = select(&app, &chat, plan.routes, &plan.tenant, plan.deadline)
        .await
        .inspect_err(|_| sample.failed())?;
    match answer {
        Answer::Json {
            text,
            usage,
            cloud_tokens,
        } => {
            sample.completed(&usage);
            Ok(envelope.complete(text, usage, cloud_tokens))
        }
        Answer::Stream { first, rest } => {
            Ok(envelope.stream(app.stores, plan.tenant, first, rest, plan.deadline, sample))
        }
    }
}

async fn select(
    app: &Gateway,
    chat: &Chat,
    routes: Vec<Target>,
    tenant: &str,
    deadline: Instant,
) -> Result<(Envelope, Answer), Error> {
    let prompt = chat.prompt();
    let mut attempts = Vec::new();
    for route in routes {
        if Instant::now() >= deadline {
            break;
        }
        let mut status = json!({"tier":route.tier(),"slot":route.slot,"status":"failed"});
        if !route.local() && !app.cloud.configured(&route.provider) {
            status["status"] = json!("skipped");
            attempts.push(status);
            continue;
        }
        match timeout_at(
            deadline,
            app.stores.circuit_open(route.tier(), &route.label()),
        )
        .await
        {
            Ok(Ok(true)) => {
                status["status"] = json!("skipped");
                attempts.push(status);
                continue;
            }
            Ok(Ok(false)) => {}
            _ => return Err(Error::backend()),
        }
        if Instant::now() >= deadline {
            break;
        }
        let Ok(mut permit) = route.admit(app, deadline).await else {
            attempts.push(status);
            continue;
        };
        let result = timeout_at(
            deadline,
            attempt(app, chat, &prompt, &route, deadline, &mut permit),
        )
        .await;
        let lost = permit.lost();
        drop(permit);
        if lost {
            attempts.push(status);
            continue;
        }
        match result {
            Ok(Ok((model, answer))) => {
                if let Answer::Json { cloud_tokens, .. } = &answer {
                    timeout_at(
                        deadline,
                        app.stores
                            .finish_attempt(route.tier(), &route.label(), true),
                    )
                    .await
                    .map_err(|_| Error::backend())?
                    .map_err(|_| Error::backend())?;
                    app.stores.record_usage(tenant, *cloud_tokens).await?;
                }
                return Ok((Envelope::new(route, model), answer));
            }
            Ok(Err(())) | Err(_) => {
                app.stores.fail_attempt(&route).await;
                attempts.push(status);
            }
        }
    }
    Err(Error::inference(attempts))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[tokio::test]
    async fn stalled_client_bounds_reads_and_releases_upstream_without_polling() {
        use std::{
            sync::{
                Arc,
                atomic::{AtomicUsize, Ordering},
            },
            time::Duration,
        };
        use tokio::{sync::oneshot, time::timeout};

        for cause in ["deadline", "lease loss", "disconnect"] {
            let tasks = TaskTracker::new();
            let reads = Arc::new(AtomicUsize::new(0));
            let count = reads.clone();
            let (started, ready) = oneshot::channel();
            let (lost, revoked) = oneshot::channel();
            let (guard, dropped) = oneshot::channel::<()>();
            let upstream = Box::pin(stream! {
                let _guard = guard;
                let _ = started.send(());
                loop {
                    count.fetch_add(1, Ordering::Relaxed);
                    yield Ok(Part::Text("token".into()));
                }
            });
            let budget = if cause == "deadline" {
                Duration::from_millis(100)
            } else {
                Duration::from_secs(60)
            };
            // Keep the body open without polling it, like a full socket buffer.
            let client = monitored_parts(&tasks, upstream, Instant::now() + budget, async move {
                let _ = revoked.await;
            });
            tasks.close();
            timeout(Duration::from_secs(1), ready)
                .await
                .unwrap()
                .unwrap();
            match cause {
                "lease loss" => lost.send(()).unwrap(),
                "disconnect" => drop(client),
                _ => (),
            }
            timeout(Duration::from_secs(2), tasks.wait()).await.unwrap();
            assert!(dropped.await.is_err(), "{cause}");
            assert_eq!(reads.load(Ordering::Relaxed), 1, "{cause}");
        }
    }

    fn delta(content: &str, model: &str) -> Event {
        Event::Delta {
            content: content.into(),
            model: Some(model.into()),
        }
    }

    fn end(model: &str) -> Event {
        Event::End {
            model: Some(model.into()),
            reason: "stop".into(),
            usage: None,
        }
    }

    fn synthetic(events: Vec<Event>) -> Parts {
        parts(
            futures_util::stream::iter(events.into_iter().map(Ok)),
            "alias".into(),
            5,
        )
    }

    #[tokio::test]
    async fn served_alias_can_resolve_only_before_visible_output() {
        for next in [delta("private", "different"), end("different")] {
            let mut stream = synthetic(vec![
                delta("<think>hidden</think>", "alias"),
                delta("shown", "resolved"),
                next,
            ]);
            assert!(
                matches!(stream.next().await,Some(Ok(Part::First{text,model})) if text=="shown" && model=="resolved")
            );
            assert!(matches!(stream.next().await, Some(Err(()))));
        }
    }

    #[tokio::test]
    async fn hidden_and_whitespace_only_do_not_commit_a_provider() {
        for text in ["   ", "<think>private</think>", "<thinking>secret"] {
            let mut stream = synthetic(vec![delta(text, "m"), end("m")]);
            assert!(matches!(stream.next().await, Some(Err(()))));
        }
        let mut stream = synthetic(vec![delta("vis", "m"), delta("ible only", "m"), end("m")]);
        assert!(matches!(stream.next().await, Some(Ok(Part::First { .. }))));
        assert!(matches!(stream.next().await, Some(Ok(Part::Text(_)))));
        assert!(
            matches!(stream.next().await,Some(Ok(Part::End{usage,..})) if usage["total_tokens"]==7 && usage["completion_tokens"]==2)
        );
    }

    #[test]
    fn billing_and_public_estimate_can_differ_when_thinking_is_filtered() {
        let raw = json!({"meter":"estimate","input_tokens":4,"output_tokens":5,"total_tokens":9});
        let Answer::Json {
            text,
            usage,
            cloud_tokens,
        } = json_answer("<think>hidden content</think>shown", &raw, 4, 9)
        else {
            unreachable!()
        };
        assert_eq!(text, "shown");
        assert_eq!(usage["total_tokens"], 5);
        assert_eq!(cloud_tokens, 9);
    }

    #[test]
    fn terminal_shape_and_usage() {
        for malformed in [
            json!({"content":"x","error":"private"}),
            json!({"done":true,"model":"a","finish_reason":"stop","content":"illegal"}),
            json!({"done":true,"model":"a"}),
        ] {
            assert!(serde_json::from_value::<Frame>(malformed).is_err());
        }
        assert_eq!(usage(&Value::Null, 4, 2, true)["total_tokens"], 6);
        assert_eq!(
            usage(&json!({"input_tokens":7,"output_tokens":3}), 4, 2, true)["total_tokens"],
            10
        );
    }
}
