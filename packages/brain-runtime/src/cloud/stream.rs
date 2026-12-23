//! Incremental provider SSE decoding. Transport bytes never escape a protocol error.
use super::wire;
use async_stream::try_stream;
use axum::body::Bytes;
use futures_util::{Stream, StreamExt};
use serde_json::{Value, json};

const MAX_EVENT: usize = 1 << 20;

// Preserve only the current UTF-8 line and one bounded event. A CR is a line
// terminator even if the next read stalls or starts with a non-LF byte.
#[derive(Default)]
struct Sse {
    line: Vec<u8>,
    after_cr: bool,
    started: bool,
    payload: Option<String>,
    size: usize,
}

impl Sse {
    fn push(&mut self, byte: u8) -> Result<Option<String>, ()> {
        let after_cr = std::mem::replace(&mut self.after_cr, byte == b'\r');
        if after_cr && byte == b'\n' {
            return Ok(None);
        }
        if matches!(byte, b'\r' | b'\n') {
            return self.finish_line();
        }
        if self.line.len() >= MAX_EVENT {
            return Err(());
        }
        self.line.push(byte);
        Ok(None)
    }

    fn finish_line(&mut self) -> Result<Option<String>, ()> {
        let mut line = std::str::from_utf8(&self.line).map_err(|_| ())?;
        if !self.started {
            self.started = true;
            line = line.strip_prefix('\u{feff}').unwrap_or(line);
        }
        if line.is_empty() {
            self.size = 0;
            self.line.clear();
            return Ok(self.payload.take().filter(|s| !s.is_empty()));
        }
        self.size += self.line.len() + 1;
        if self.size > MAX_EVENT {
            return Err(());
        }
        let (field, value) = line.split_once(':').unwrap_or((line, ""));
        if field == "data" {
            if let Some(data) = &mut self.payload {
                data.push('\n');
            }
            self.payload
                .get_or_insert_with(String::new)
                .push_str(value.strip_prefix(' ').unwrap_or(value));
        }
        self.line.clear();
        Ok(None)
    }

    fn eof(mut self) -> Result<(), ()> {
        if !self.line.is_empty() {
            self.finish_line()?;
        }
        if self.payload.is_some() {
            return Err(());
        }
        Ok(())
    }
}

#[derive(Debug)]
pub(crate) enum Event {
    Delta {
        content: String,
        model: Option<String>,
    },
    End {
        reason: String,
        usage: Option<Value>,
        model: Option<String>,
    },
}

#[derive(Default)]
struct Decoder {
    model: Option<String>,
    reason: Option<&'static str>,
    usage: Option<Value>,
    native_meta: Option<bool>,
    anthropic_initial: Value,
    marker: bool,
}

fn one<'a>(body: &'a Value, list: &str, meter: &str) -> Result<Option<&'a Value>, ()> {
    let choices = match body.get(list) {
        Some(value) => value.as_array().ok_or(())?.as_slice(),
        None => &[],
    };
    match choices {
        [] if body[meter].is_object() => Ok(None),
        [choice]
            if choice.is_object() && choice.get("index").is_none_or(|v| v.as_u64() == Some(0)) =>
        {
            Ok(Some(choice))
        }
        _ => Err(()),
    }
}

fn reason(value: &Value) -> Result<Option<&'static str>, ()> {
    if value.is_null() {
        return Ok(None);
    }
    match value.as_str() {
        Some("stop") => Ok(Some("stop")),
        Some("length") => Ok(Some("length")),
        _ => Err(()),
    }
}

impl Decoder {
    fn update_usage(&mut self, provider: &str, body: &Value) {
        if let Some(usage) = wire::usage(provider, body) {
            self.usage = Some(usage);
        }
    }

    fn openai(&mut self, provider: &str, body: &Value) -> Result<String, ()> {
        self.update_usage(provider, body);
        let Some(choice) = one(body, "choices", "usage")? else {
            return Ok(String::new());
        };
        if self.reason.is_some() {
            return Err(());
        }
        self.reason = reason(&choice["finish_reason"])?;
        let Some(delta) = choice.get("delta") else {
            return Ok(String::new());
        };
        let refusal = &delta["refusal"];
        if !delta.is_object() || !(refusal.is_null() || refusal == "" || refusal == false) {
            return Err(());
        }
        if delta["content"].is_null() {
            return Ok(String::new());
        }
        Ok(delta["content"].as_str().ok_or(())?.to_owned())
    }

    fn meta(&mut self, event: &Value) -> Result<String, ()> {
        self.update_usage("meta", event);
        let kind = event["event_type"].as_str().ok_or(())?;
        if kind == "metrics" {
            return Ok(String::new());
        }
        if self.reason.is_some() {
            return Err(());
        }
        if kind == "start" {
            return Ok(String::new());
        }
        if !matches!(kind, "progress" | "complete") || event["delta"]["type"] != "text" {
            return Err(());
        }
        self.reason = reason(&event["stop_reason"])?;
        if self.reason.is_some() != (kind == "complete") {
            return Err(());
        }
        Ok(event["delta"]["text"].as_str().ok_or(())?.to_owned())
    }

    fn google(&mut self, body: &Value) -> Result<String, ()> {
        self.update_usage("google", body);
        let Some(candidate) = one(body, "candidates", "usageMetadata")? else {
            return Ok(String::new());
        };
        if self.reason.is_some() {
            return Err(());
        }
        self.reason = match candidate["finishReason"].as_str() {
            Some("STOP") => Some("stop"),
            Some("MAX_TOKENS") => Some("length"),
            None if candidate["finishReason"].is_null() => None,
            _ => return Err(()),
        };
        let Some(content) = candidate.get("content") else {
            return Ok(String::new());
        };
        if !content.is_object() {
            return Err(());
        }
        match content.get("parts") {
            Some(parts) => wire::google_text(parts).ok_or(()),
            None => Ok(String::new()),
        }
    }

    fn anthropic(&mut self, body: &Value) -> Result<String, ()> {
        match body["type"].as_str().ok_or(())? {
            "ping" | "content_block_stop" => (),
            "message_stop" => self.marker = true,
            _ if self.reason.is_some() => return Err(()),
            "message_start" => {
                let message = &body["message"];
                if !message.is_object() {
                    return Err(());
                }
                self.model = wire::served_model("anthropic", message);
                self.anthropic_initial = message["usage"].clone();
            }
            "message_delta" => {
                self.reason = Some(match body["delta"]["stop_reason"].as_str() {
                    Some("max_tokens") => "length",
                    Some("end_turn" | "stop_sequence") => "stop",
                    _ => return Err(()),
                });
                // Final output_tokens is cumulative, including the initial output.
                if let Some(final_usage) = body["usage"].as_object()
                    && final_usage.contains_key("output_tokens")
                {
                    let mut raw = self
                        .anthropic_initial
                        .as_object()
                        .cloned()
                        .unwrap_or_default();
                    raw.extend(final_usage.clone());
                    self.update_usage("anthropic", &json!({"usage":raw}));
                }
            }
            kind @ ("content_block_start" | "content_block_delta") => {
                let block = &body[if kind == "content_block_start" {
                    "content_block"
                } else {
                    "delta"
                }];
                if matches!(block["type"].as_str().ok_or(())?, "text" | "text_delta") {
                    return Ok(block["text"].as_str().ok_or(())?.to_owned());
                }
            }
            _ => (),
        }
        Ok(String::new())
    }

    fn decode(
        &mut self,
        provider: &str,
        data: &str,
        expected_model: Option<&str>,
    ) -> Result<Option<Event>, ()> {
        if !matches!(provider, "google" | "anthropic") && data == "[DONE]" {
            self.marker = true;
            return Ok(None);
        }
        let body = wire::document(data.as_bytes()).ok_or(())?;
        if expected_model.is_some_and(|model| body["model"] != model) {
            return Err(());
        }
        let text = if provider == "anthropic" {
            self.anthropic(&body)?
        } else {
            if let Some(model) = wire::served_model(provider, &body) {
                self.model = Some(model);
            }
            if provider == "google" {
                self.google(&body)?
            } else if *self
                .native_meta
                .get_or_insert(provider == "meta" && body.get("event").is_some())
            {
                self.meta(&body["event"])?
            } else {
                self.openai(provider, &body)?
            }
        };
        Ok((!text.is_empty()).then(|| Event::Delta {
            content: text,
            model: self.model.clone(),
        }))
    }

    fn finish(self, provider: &str) -> Result<Event, ()> {
        // Google and native Meta may terminate at EOF, but the provider still
        // has to confirm stop/length. A clean EOF alone never settles usage.
        if !self.marker && provider != "google" && self.native_meta != Some(true) {
            return Err(());
        }
        Ok(Event::End {
            reason: self.reason.ok_or(())?.to_owned(),
            usage: self.usage,
            model: self.model,
        })
    }
}

/// A server that must answer with one model, within a total reply size.
pub(crate) struct Expected {
    pub model: String,
    pub limit: usize,
}

pub(crate) fn events<S, E>(
    provider: String,
    chunks: S,
    expected: Option<Expected>,
) -> impl Stream<Item = Result<Event, ()>>
where
    S: Stream<Item = Result<Bytes, E>>,
{
    try_stream! {
        let mut chunks = Box::pin(chunks);
        let mut sse = Sse::default();
        let mut decoder = Decoder::default();
        let model = expected.as_ref().map(|e| e.model.as_str());
        let mut remaining = expected.as_ref().map(|e| e.limit);
        'read: while let Some(chunk) = chunks.next().await {
            let chunk = chunk.map_err(|_| ())?;
            if let Some(left) = &mut remaining {
                *left = left.checked_sub(chunk.len()).ok_or(())?;
            }
            for byte in chunk {
                if let Some(data) = sse.push(byte)? {
                    if let Some(delta) = decoder.decode(&provider, &data, model)? {
                        yield delta;
                    }
                    if decoder.marker {
                        break 'read;
                    }
                }
            }
        }
        drop(chunks);
        if !decoder.marker {
            sse.eof()?;
        }
        yield decoder.finish(&provider)?;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use futures_util::{TryStreamExt, stream};

    async fn parse(provider: &str, wire: &str) -> Result<Vec<Event>, ()> {
        // Every multibyte encoding and every CRLF pair straddles a read.
        let chunks = stream::iter(
            wire.as_bytes()
                .chunks(1)
                .map(|chunk| Ok::<_, ()>(Bytes::copy_from_slice(chunk))),
        );
        events(provider.to_owned(), chunks, None)
            .try_collect()
            .await
    }

    fn event(value: Value) -> String {
        format!("data: {value}\n\n")
    }

    fn check_tail(
        events: &[Event],
        output: &str,
        model: Option<&str>,
        reason: &str,
        counts: [u64; 3],
    ) {
        let [
            Event::Delta {
                content,
                model: served,
            },
            Event::End {
                model: final_model,
                reason: finish,
                usage: Some(stats),
            },
        ] = events
        else {
            panic!("Expected a single visible text block and one usage block")
        };
        assert_eq!(content, output);
        assert_eq!(served.as_deref(), model);
        assert_eq!(final_model, served);
        assert_eq!(finish, reason);
        for (label, count) in ["input_tokens", "output_tokens", "total_tokens"]
            .into_iter()
            .zip(counts)
        {
            assert_eq!(stats[label], count);
        }
    }

    #[tokio::test]
    async fn split_utf8_multiline_and_usage_after_finish() {
        let wire = concat!(
            "\u{feff}:heartbeat\r\n\r\n",
            "data:{\"model\":\"actual\",\"choices\":[{\"delta\":{\"reasoning_content\":\"hidden\"}}]}\r\r",
            "event: response\r\ndata: {\"choices\":[\r\n",
            "data: {\"delta\":{\"content\":\" ışık مرحبا\"},\"finish_reason\":\"length\"}]}\r\n\r\n",
            "data: {\"choices\":[],\"usage\":{\"prompt_tokens\":3,\"completion_tokens\":4}}\n\n",
            "data: [DONE]\n\n",
        );
        for provider in ["openai", "deepseek", "moonshot", "zai", "meta"] {
            let answer = parse(provider, wire).await.unwrap();
            check_tail(&answer, " ışık مرحبا", Some("actual"), "length", [3, 4, 7]);
        }
    }

    #[tokio::test]
    async fn native_meta_finishes_at_eof_after_metrics() {
        let wire = [
            json!({"event":{"event_type":"start"}}),
            json!({"event":{"event_type":"progress","delta":{"type":"text","text":"hello"}}}),
            json!({"event":{"event_type":"complete","delta":{"type":"text","text":""},"stop_reason":"stop"}}),
            json!({"event":{"event_type":"metrics","metrics":[
                {"metric":"num_prompt_tokens","value":3.0},
                {"metric":"num_completion_tokens","value":8.0},
                {"metric":"num_total_tokens","value":11.0}
            ]}}),
        ].map(event).concat();
        check_tail(
            &parse("meta", &wire).await.unwrap(),
            "hello",
            None,
            "stop",
            [3, 8, 11],
        );
    }

    #[tokio::test]
    async fn anthropic_usage_is_cumulative_and_private_blocks_do_not_escape() {
        let wire = [
            json!({"type":"message_start","message":{"model":"anthropic:served","usage":{"input_tokens":3,"output_tokens":1}}}),
            json!({"type":"ping"}),
            json!({"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"hidden"}}),
            json!({"type":"content_block_start","content_block":{"type":"text","text":"shown"}}),
            json!({"type":"content_block_stop"}),
            json!({"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":7}}),
            json!({"type":"message_stop"}),
        ].map(event).concat();
        check_tail(
            &parse("anthropic", &wire).await.unwrap(),
            "shown",
            Some("served"),
            "stop",
            [3, 7, 10],
        );
    }

    #[tokio::test]
    async fn google_counts_hidden_tokens_without_forwarding_thoughts() {
        let wire = [
            json!({"modelVersion":"gemini","candidates":[{"content":{"parts":[
                {"thought":true,"text":"hidden"},{"text":"x\n"},{"text":"  y"}
            ]}}]}),
            json!({"candidates":[{"finishReason":"MAX_TOKENS"}]}),
            json!({"usageMetadata":{"promptTokenCount":3,"candidatesTokenCount":4,"totalTokenCount":12}}),
        ].map(event).concat();
        check_tail(
            &parse("google", &wire).await.unwrap(),
            "x\n  y",
            Some("gemini"),
            "length",
            [3, 4, 12],
        );
    }

    #[tokio::test]
    async fn refuse_partial_malformed_and_ambiguous_answers() {
        let end = event(json!({"choices":[{"finish_reason":"stop"}]}));
        for (provider, wire) in [
            ("openai",end.clone()),
            ("openai",end.clone()+"data: [DONE]\n"),
            ("openai",end.clone()+&end+"data: [DONE]\n\n"),
            ("openai","data: {\"choices\":[],\"choices\":[{\"finish_reason\":\"stop\"}]}\n\ndata: [DONE]\n\n".into()),
            ("openai",event(json!({"choices":[{"delta":{"content":"partial"}}]}))+"data: [DONE]\n\n"),
            ("openai",event(json!({"choices":[{"index":1,"finish_reason":"stop"}]}))+"data: [DONE]\n\n"),
            ("openai",event(json!({"choices":[{"delta":{"refusal":"private"},"finish_reason":"stop"}]}))+"data: [DONE]\n\n"),
            ("openai",event(json!({"choices":[{"finish_reason":"content_filter"}]}))+"data: [DONE]\n\n"),
            ("meta",event(json!({"event":{"event_type":"progress","delta":{"type":"text","text":"a"}}}))),
            ("meta",event(json!({"event":{"event_type":"complete","delta":{"type":"tool_call"},"stop_reason":"stop"}}))),
            ("anthropic",event(json!({"type":"message_delta","delta":{"stop_reason":"end_turn"}}))),
            ("anthropic",event(json!({"type":"message_stop"}))),
            ("anthropic",event(json!({"type":"error","error":{"message":"private"}}))),
            ("google",event(json!({"candidates":[{"content":{"parts":[{"text":"partial"}]}}]}))),
            ("google",event(json!({"candidates":[{"finishReason":"SAFETY"}]}))),
            ("google",event(json!({"error":{"message":"private"}}))),
        ] {
            assert!(parse(provider,&wire).await.is_err(),"{provider}");
        }
    }

    #[test]
    fn bound_line_and_aggregate_before_decoding_and_disallow_partial_utf8() {
        let mut line = Sse::default();
        for _ in 0..MAX_EVENT {
            line.push(b'x').unwrap();
        }
        assert!(line.push(b'x').is_err());
        let mut multiline = Sse::default();
        for _ in 0..2 {
            for _ in 0..MAX_EVENT / 2 - 1 {
                multiline.push(b'x').unwrap();
            }
            multiline.push(b'\n').unwrap();
        }
        multiline.push(b'x').unwrap();
        assert!(multiline.push(b'\n').is_err());
        let mut invalid = Sse::default();
        invalid.push(0xc3).unwrap();
        assert!(invalid.eof().is_err());
    }

    #[tokio::test]
    async fn no_read_ahead_or_retained_transport_after_cancellation() {
        use tokio::sync::oneshot;
        let (sent, mut read) = oneshot::channel();
        let (guard, dropped) = oneshot::channel::<()>();
        let chunks = async_stream::stream! {
            let _guard=guard;
            let raw=event(json!({"choices":[{"delta":{"content":"first"}}]}));
            yield Ok::<_,()>(Bytes::from(raw));
            sent.send(()).unwrap();
            std::future::pending::<()>().await;
        };
        let mut events = Box::pin(events("openai".into(), chunks, None));
        assert!(matches!(events.next().await, Some(Ok(Event::Delta { .. }))));
        assert!(matches!(
            read.try_recv(),
            Err(oneshot::error::TryRecvError::Empty)
        ));
        drop(events);
        assert!(dropped.await.is_err());
    }
}
