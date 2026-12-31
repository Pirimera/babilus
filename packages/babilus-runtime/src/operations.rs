//! Liveness, readiness checks and per-process Prometheus histograms.
use crate::{Error, Gateway};
use axum::{
    Json, Router,
    body::{Body, Bytes},
    extract::{MatchedPath, Request, State},
    http::{HeaderMap, header},
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::get,
};
use http_body::{Body as HttpBody, Frame, SizeHint};
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    fmt::Write,
    pin::Pin,
    sync::{Arc, Mutex},
    task::{Context, Poll},
    time::{Duration, Instant},
};
use tokio::time::timeout;

const PROBE_LIMIT: Duration = Duration::from_secs(2);

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/health", get(health))
        .route("/ready", get(ready))
        .route("/metrics", get(metrics))
}

async fn health() -> Json<Value> {
    Json(json!({"status": "ok"}))
}

struct Dependencies {
    postgres_ok: bool,
    redis_ok: bool,
    maintenance: bool,
}

async fn dependencies(app: &Gateway) -> Dependencies {
    let redis = async {
        let (ping, flag): (String, Option<String>) = redis::pipe()
            .cmd("PING")
            .cmd("GET")
            .arg("platform:maintenance_mode")
            .query_async(&mut app.stores.redis.clone())
            .await?;
        Ok::<_, redis::RedisError>((ping, flag))
    };
    let pg = async {
        let db = app.stores.pg.get().await.ok()?;
        db.simple_query("SELECT 1").await.ok()
    };
    let (cache, db) = tokio::join!(timeout(PROBE_LIMIT, redis), timeout(PROBE_LIMIT, pg));
    let postgres_ok = matches!(db, Ok(Some(_)));
    let (redis_ok, maintenance) = match cache {
        Ok(Ok((ping, value))) if ping == "PONG" => (
            true,
            value.is_some_and(|v| matches!(v.to_ascii_lowercase().as_str(), "true" | "yes" | "1")),
        ),
        _ => (false, false),
    };
    Dependencies {
        postgres_ok,
        redis_ok,
        maintenance,
    }
}

// Build from the allowlist directly. Never forward the device or admin health response.
pub(crate) async fn console_status(State(app): State<Gateway>) -> Json<Value> {
    let Dependencies {
        postgres_ok,
        redis_ok,
        maintenance,
    } = dependencies(&app).await;
    let state = if !redis_ok || !postgres_ok {
        "disrupted"
    } else if maintenance {
        "maintenance"
    } else {
        "operational"
    };
    Json(json!({
        "state": state,
        "storage_available": postgres_ok,
        "queue_available": redis_ok,
    }))
}

async fn ready(State(app): State<Gateway>) -> Result<Json<Value>, Error> {
    let profiles = app.config.yaml("device-profiles.yaml").await?;
    let profile = &profiles["profiles"][&app.config.device_profile];
    let count = profile["gpu"]["count"]
        .as_u64()
        .ok_or_else(Error::backend)?;
    let Dependencies {
        postgres_ok,
        redis_ok,
        maintenance,
    } = dependencies(&app).await;
    Ok(Json(json!({
        "ready": redis_ok && postgres_ok && !maintenance,
        "device_profile": app.config.device_profile,
        "deploy_target": profile["deploy_target"],
        "maintenance_mode": maintenance,
        "dependencies": {
            "redis": if redis_ok {"ok"} else {"down"},
            "postgres": if postgres_ok {"ok"} else {"down"},
        },
        "gpu": {"available": count > 0, "count": count, "mock": false},
    })))
}

async fn metrics(State(app): State<Gateway>, headers: HeaderMap) -> Result<Response, Error> {
    app.admin(&headers)?;
    Ok((
        [(
            header::CONTENT_TYPE,
            "text/plain; version=0.0.4; charset=utf-8",
        )],
        app.consumer_metrics
            .as_ref()
            .map_or_else(|| app.metrics.render(), |metrics| metrics.render()),
    )
        .into_response())
}

const BOUNDS: [u64; 15] = [
    1, 5, 10, 20, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000, 60000, 300000,
];
const NAMES: [&str; 3] = [
    "babilus_gateway_duration_ms",
    "babilus_gateway_application_ms",
    "babilus_gateway_send_ms",
];

#[derive(Clone, Default)]
pub(crate) struct Histogram {
    buckets: [u64; BOUNDS.len() + 1],
    total_ms: f64,
}

impl Histogram {
    pub(crate) fn observe(&mut self, elapsed: Duration) {
        let index = BOUNDS.partition_point(|limit| Duration::from_millis(*limit) < elapsed);
        self.buckets[index] += 1;
        self.total_ms += elapsed.as_secs_f64() * 1000.0;
    }

    pub(crate) fn render(&self, name: &str, labels: &str, out: &mut String) {
        let mut count = 0;
        for (index, value) in self.buckets.iter().enumerate() {
            count += value;
            if let Some(bound) = BOUNDS.get(index) {
                writeln!(out, "{name}_bucket{{{labels},le=\"{bound}\"}} {count}").unwrap();
            } else {
                writeln!(out, "{name}_bucket{{{labels},le=\"+Inf\"}} {count}").unwrap();
            }
        }
        writeln!(out, "{name}_sum{{{labels}}} {}", self.total_ms).unwrap();
        writeln!(out, "{name}_count{{{labels}}} {count}").unwrap();
    }
}

// Only operation IDs from the contract and a fixed status category enter this map.
type Series = BTreeMap<(&'static str, &'static str), [Histogram; NAMES.len()]>;

#[derive(Default)]
pub struct Metrics {
    http: Mutex<Series>,
    failures: Mutex<failures::Counters>,
    pub(crate) chat: Arc<chat::Workload>,
}

impl Metrics {
    fn render(&self) -> String {
        let data = self.http.lock().unwrap().clone();
        let mut output = String::from(
            "# TYPE babilus_process_info gauge\nbabilus_process_info{component=\"gateway\"} 1\n",
        );
        if !data.is_empty() {
            for (index, name) in NAMES.iter().enumerate() {
                writeln!(output, "# TYPE {name} histogram").unwrap();
                for ((op, status), histograms) in &data {
                    let labels =
                        format!("component=\"gateway\",operation=\"{op}\",status=\"{status}\"");
                    histograms[index].render(name, &labels, &mut output);
                }
            }
        }
        self.failures.lock().unwrap().render(&mut output, "gateway");
        self.chat.render(&mut output);
        crate::gpu::render(&mut output, "gateway");
        output
    }
}

pub(crate) mod chat;
mod failures;
pub(crate) use failures::{Category, Rejection};
mod jobs;
pub(crate) use jobs::JobMetrics;

// Accumulate the union of provider calls and transport waits. Streaming can
// write output while the provider is still active, so simple addition overcounts.
#[derive(Default)]
struct Timeline {
    depth: usize,
    start: Option<Instant>,
    excluded: Duration,
}

impl Timeline {
    fn enter(&mut self, now: Instant) {
        if self.depth == 0 {
            self.start = Some(now);
        }
        self.depth += 1;
    }

    fn leave(&mut self, now: Instant) {
        self.depth -= 1;
        if self.depth == 0 {
            self.excluded += now - self.start.take().unwrap();
        }
    }

    fn excluded_at(&self, now: Instant) -> Duration {
        self.excluded + self.start.map_or(Duration::ZERO, |t| now - t)
    }
}

type Clock = Arc<Mutex<Timeline>>;

tokio::task_local! {
    static CURRENT: Clock;
}

pub(crate) struct ProviderSpan(Option<Clock>);

impl Drop for ProviderSpan {
    fn drop(&mut self) {
        if let Some(timeline) = &self.0 {
            timeline.lock().unwrap().leave(Instant::now());
        }
    }
}

#[must_use]
pub(crate) fn provider_span() -> ProviderSpan {
    ProviderSpan(
        CURRENT
            .try_with(|timeline| {
                timeline.lock().unwrap().enter(Instant::now());
                timeline.clone()
            })
            .ok(),
    )
}

struct RequestTime {
    started: Instant,
    operation: &'static str,
    status: &'static str,
    metrics: Arc<Metrics>,
    clock: Clock,
    sending: Duration,
    transfer: Option<Instant>,
}

impl RequestTime {
    fn start(metrics: Arc<Metrics>, operation: &'static str) -> Self {
        Self {
            started: Instant::now(),
            operation,
            status: "cancelled",
            metrics,
            clock: Clock::default(),
            sending: Duration::ZERO,
            transfer: None,
        }
    }

    // Count downstream wait only between returning a header or data frame
    // and the next body poll. Poll::Pending belongs to the upstream producer.
    fn sent_frame(&mut self) {
        let now = Instant::now();
        self.clock.lock().unwrap().enter(now);
        self.transfer = Some(now);
    }

    fn resume(&mut self) {
        if let Some(start) = self.transfer.take() {
            let now = Instant::now();
            self.clock.lock().unwrap().leave(now);
            self.sending += now - start;
        }
    }
}

impl Drop for RequestTime {
    fn drop(&mut self) {
        self.resume();
        let now = Instant::now();
        let elapsed = now - self.started;
        let app = elapsed.saturating_sub(self.clock.lock().unwrap().excluded_at(now));
        let mut data = self.metrics.http.lock().unwrap();
        let histograms = data.entry((self.operation, self.status)).or_default();
        for (histogram, duration) in histograms.iter_mut().zip([elapsed, app, self.sending]) {
            histogram.observe(duration);
        }
    }
}

struct TimedBody {
    body: Body,
    status: &'static str,
    timing: RequestTime,
}

impl HttpBody for TimedBody {
    type Data = Bytes;
    type Error = axum::Error;

    fn poll_frame(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
    ) -> Poll<Option<Result<Frame<Bytes>, axum::Error>>> {
        let this = self.get_mut();
        this.timing.resume();
        let frame = CURRENT.sync_scope(this.timing.clock.clone(), || {
            Pin::new(&mut this.body).poll_frame(cx)
        });
        match &frame {
            Poll::Pending => (),
            Poll::Ready(Some(Err(_))) => this.timing.status = "error",
            Poll::Ready(None) => this.timing.status = this.status,
            Poll::Ready(Some(Ok(_))) => {
                if this.body.is_end_stream() {
                    this.timing.status = this.status;
                }
                this.timing.sent_frame();
            }
        }
        frame
    }

    fn is_end_stream(&self) -> bool {
        self.body.is_end_stream()
    }

    fn size_hint(&self) -> SizeHint {
        self.body.size_hint()
    }
}

async fn time_request(
    State(metrics): State<Arc<Metrics>>,
    request: Request,
    next: Next,
) -> Response {
    if request.uri().path() == "/metrics" {
        return next.run(request).await;
    }
    let operation = request
        .extensions()
        .get::<MatchedPath>()
        .and_then(|path| crate::operation_id(request.method().as_str(), path.as_str()))
        .unwrap_or("unmatched");
    let mut timing = RequestTime::start(metrics, operation);
    let response = CURRENT.scope(timing.clock.clone(), next.run(request)).await;
    if operation == "submitJob" && response.status().as_u16() >= 400 {
        timing.metrics.failures.lock().unwrap().record(
            "submit",
            Category::submission(response.status().as_u16()),
            None,
        );
    }
    let status = match response.status().as_u16() / 100 {
        1 => "1xx",
        2 => "2xx",
        3 => "3xx",
        4 => "4xx",
        5 => "5xx",
        _ => "other",
    };
    response.map(|body| {
        if body.is_end_stream() {
            timing.status = status;
            drop(timing);
            body
        } else {
            timing.sent_frame();
            Body::new(TimedBody {
                body,
                status,
                timing,
            })
        }
    })
}

pub fn instrument(router: Router<Gateway>, app: &Gateway) -> Router<Gateway> {
    router.layer(middleware::from_fn_with_state(
        app.metrics.clone(),
        time_request,
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn inclusive_histograms_count_each_sample_once() {
        let mut hist = Histogram::default();
        for micros in [20_000, 20_001, 50_000, 301_000_000] {
            hist.observe(Duration::from_micros(micros));
        }
        let mut out = String::new();
        hist.render("x", "component=\"gateway\"", &mut out);
        for (bound, count) in [("20", 1), ("50", 3), ("300000", 3), ("+Inf", 4)] {
            assert!(out.contains(&format!("le=\"{bound}\"}} {count}\n")));
        }
        assert!(out.contains("x_count{component=\"gateway\"} 4\n"));
    }

    #[tokio::test]
    async fn interrupted_body_releases_provider_and_records_one_cancel() {
        let metrics = Arc::new(Metrics::default());
        let timing = RequestTime::start(metrics.clone(), "chatCompletions");
        let timeline = timing.clock.clone();
        let events = async_stream::stream! {
            let _span = provider_span();
            yield Ok::<_, std::convert::Infallible>(Bytes::from_static(b"event"));
            std::future::pending::<()>().await;
        };
        let mut stream = TimedBody {
            body: Body::from_stream(events),
            status: "2xx",
            timing,
        };
        let frame = std::future::poll_fn(|cx| Pin::new(&mut stream).poll_frame(cx))
            .await
            .unwrap()
            .unwrap();
        assert_eq!(frame.data_ref().unwrap(), b"event".as_slice());
        assert!(!metrics.render().contains("chatCompletions"));
        assert_eq!(timeline.lock().unwrap().depth, 2);
        drop(stream);
        assert_eq!(timeline.lock().unwrap().depth, 0);
        let text = metrics.render();
        assert!(!text.contains("2xx"));
        assert!(text.contains("babilus_gateway_duration_ms_count{component=\"gateway\",operation=\"chatCompletions\",status=\"cancelled\"} 1\n"));
    }

    #[test]
    fn provider_and_output_overlap_counts_once() {
        let mut t = Timeline::default();
        let start = Instant::now();
        let at = |ms| start + Duration::from_millis(ms);
        t.enter(at(4));
        t.enter(at(5));
        t.leave(at(6));
        assert_eq!(t.excluded_at(at(7)), Duration::from_millis(3));
        t.leave(at(8));
        t.enter(at(10));
        t.leave(at(15));
        assert_eq!(t.excluded_at(at(18)), Duration::from_millis(9));
    }
}
