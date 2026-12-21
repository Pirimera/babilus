//! Physical GPU admission shared with the Python gateway and consumer.
//! Keep the database fence while an upstream stream or inference future is alive.
mod fence;

use crate::{Gateway, operations::Histogram};
use serde_json::{Value, json};
use std::{collections::BTreeMap, fmt::Write, future::Future, sync::Mutex, time::Duration};
use tokio::{
    sync::watch,
    time::{Instant, timeout},
};

const HEAVY: [&str; 3] = ["A", "B", "C"];
const PROBE: Duration = Duration::from_secs(2);
type Assignments = BTreeMap<&'static str, i32>;

fn assignments(profile: &Value) -> Result<Assignments, ()> {
    let count = profile["gpu"]["count"]
        .as_u64()
        .and_then(|n| i32::try_from(n).ok())
        .ok_or(())?;
    let mutex = &profile["gpu_mutex"];
    match (mutex["mode"].as_str(), count) {
        (Some("none"), 0) => Ok(BTreeMap::new()),
        (Some("single_heavy"), 1) => Ok(HEAVY.map(|group| (group, 0)).into()),
        (Some("multi_gpu"), 2..) => {
            let map = mutex["device_by_group"]
                .as_object()
                .filter(|map| map.len() == HEAVY.len())
                .ok_or(())?;
            HEAVY
                .into_iter()
                .map(|name| {
                    let ordinal = map
                        .get(name)
                        .and_then(Value::as_u64)
                        .filter(|n| *n < count as u64)
                        .ok_or(())?;
                    Ok((name, ordinal as i32))
                })
                .collect()
        }
        _ => Err(()),
    }
}

pub(crate) fn validate_profile(profile: &Value) -> Result<(), ()> {
    assignments(profile).map(drop)
}

fn group(groups: &Value, service: &str) -> Result<&'static str, ()> {
    let mut key = service.trim().to_ascii_lowercase().replace('_', "-");
    if !key.ends_with("-service") && !key.starts_with("vllm-") {
        key.push_str("-service");
    }
    let mut found = groups
        .as_object()
        .ok_or(())?
        .iter()
        .filter_map(|(group, members)| {
            members
                .as_array()?
                .iter()
                .any(|name| name == &key)
                .then_some(group.as_str())
        });
    let name = found.next().ok_or(())?;
    if found.next().is_some() {
        return Err(());
    }
    ["A", "B", "C", "light"]
        .into_iter()
        .find(|&candidate| candidate == name)
        .ok_or(())
}

async fn devices(app: &Gateway) -> Result<Assignments, ()> {
    let docs = app
        .config
        .shared_yaml("device-profiles.yaml")
        .await
        .map_err(|_| ())?;
    assignments(&docs["profiles"][app.config.device_profile.as_str()])
}

fn key(device: i32) -> String {
    format!("gpu_mutex:device:{device}")
}

// Never put worker addresses, raw profile names, or lease tokens in metric labels.
type Waits = BTreeMap<(&'static str, &'static str), Histogram>;
static WAITS: Mutex<Waits> = Mutex::new(BTreeMap::new());
static EVENTS: Mutex<BTreeMap<&'static str, u64>> = Mutex::new(BTreeMap::new());

fn event(kind: &'static str) {
    *EVENTS.lock().unwrap().entry(kind).or_default() += 1;
}

struct Wait {
    group: &'static str,
    status: &'static str,
    start: Instant,
}
impl Drop for Wait {
    fn drop(&mut self) {
        WAITS
            .lock()
            .unwrap()
            .entry((self.group, self.status))
            .or_default()
            .observe(self.start.elapsed());
    }
}

pub(crate) fn render(out: &mut String, component: &'static str) {
    let waits = WAITS.lock().unwrap().clone();
    if !waits.is_empty() {
        out.push_str("# TYPE brain_gpu_mutex_wait_ms histogram\n");
        for ((group, status), histogram) in waits {
            let labels = format!("component=\"{component}\",group=\"{group}\",status=\"{status}\"");
            histogram.render("brain_gpu_mutex_wait_ms", &labels, out);
        }
    }
    let events = EVENTS.lock().unwrap().clone();
    if !events.is_empty() {
        out.push_str("# TYPE brain_gpu_lease_events_total counter\n");
        for (name, count) in events {
            writeln!(
                out,
                "brain_gpu_lease_events_total{{component=\"{component}\",event=\"{name}\"}} {count}"
            )
            .unwrap();
        }
    }
}

pub(crate) async fn active(app: &Gateway) -> Value {
    let mut active = json!({});
    let Ok(assignments) = devices(app).await else {
        return active;
    };
    let mut devices: Vec<i32> = assignments.values().copied().collect();
    devices.sort_unstable();
    devices.dedup();
    if devices.is_empty() {
        return active;
    }
    let mut redis = app.stores.redis.clone();
    let mut query = redis::cmd("MGET");
    for &device in &devices {
        query.arg(key(device));
    }
    let Ok(Ok(values)) = timeout(PROBE, query.query_async::<Vec<Option<String>>>(&mut redis)).await
    else {
        return active;
    };
    for (device, value) in devices.into_iter().zip(values) {
        if let Some((group, token)) = value.as_deref().and_then(|s| s.split_once(':'))
            && assignments.get(group) == Some(&device)
            && token.len() == 32
            && token.bytes().all(|c| c.is_ascii_hexdigit())
        {
            active[group] = json!(&token[..8]);
        }
    }
    active
}

/// Dropping the last receiver notifies the independent cleanup task, even when a
/// caller times out while Redis is answering SET or a browser closes an SSE stream.
#[derive(Default)]
pub(crate) struct Permit(Option<watch::Receiver<bool>>);
impl Permit {
    pub(crate) fn lost(&self) -> bool {
        self.0
            .as_ref()
            .is_some_and(|rx| *rx.borrow() || rx.has_changed().is_err())
    }

    /// Move the lease to the producer when it takes over a running stream.
    pub(crate) fn transfer(&mut self) -> Self {
        Self(self.0.take())
    }

    /// Hold the device for the lifetime of a producer, interrupting on ownership loss.
    pub(crate) async fn revoked(mut self) {
        if let Some(lost) = &mut self.0 {
            let _ = lost.wait_for(|lost| *lost).await;
        } else {
            std::future::pending::<()>().await;
        }
    }

    pub(crate) async fn run<F: Future>(&mut self, work: F) -> Result<F::Output, ()> {
        let Some(lost) = &mut self.0 else {
            return Ok(work.await);
        };
        if *lost.borrow() {
            return Err(());
        }
        tokio::select! {
            biased;
            _=lost.changed()=>Err(()),
            value=work=>Ok(value)
        }
    }
}

fn budget(service: &str, remaining: Duration) -> Duration {
    if matches!(service, "llm-service" | "vllm-llm") {
        remaining.min((remaining / 4).clamp(Duration::from_secs(5), Duration::from_secs(15)))
    } else {
        remaining.min(Duration::from_secs(30))
    }
}

pub(crate) async fn acquire(
    app: &Gateway,
    service: &str,
    remaining: Duration,
) -> Result<Permit, ()> {
    let start = Instant::now();
    let assignments = devices(app).await?;
    if assignments.is_empty() {
        return Ok(Permit(None));
    }
    let groups = app
        .config
        .shared_yaml("models/gpu.yaml")
        .await
        .map_err(|_| ())?;
    let name = group(&groups["gpu_mutex_groups"], service)?;
    if name == "light" {
        return Ok(Permit(None));
    }
    let device = assignments[name];
    let mut wait = Wait {
        group: name,
        status: "cancelled",
        start,
    };
    let limit = budget(service, remaining).saturating_sub(start.elapsed());
    if limit.is_zero() {
        wait.status = "timeout";
        return Err(());
    }
    let result = timeout(limit, fence::admit(app, name, device)).await;
    wait.status = match &result {
        Err(_) => "timeout",
        Ok(Err(())) => "error",
        Ok(Ok(_)) => "acquired",
    };
    result.map_err(|_| ())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn groups_are_unambiguous_and_only_explicit_light_bypasses() {
        let mut groups = json!({"A":["llm-service","vllm-llm"],"B":["image-gen-service"],"light":["ocr-service"]});
        assert_eq!(group(&groups, "LLM"), Ok("A"));
        assert_eq!(group(&groups, "vllm-llm"), Ok("A"));
        assert_eq!(group(&groups, "image_gen"), Ok("B"));
        assert_eq!(group(&groups, "ocr"), Ok("light"));
        assert!(group(&groups, "unknown").is_err());
        groups["unrecognized"] = json!(["llm-service"]);
        assert!(group(&groups, "llm").is_err());
        groups["light"] = json!(["image-gen-service"]);
        assert!(group(&groups, "image-gen").is_err());
    }

    #[test]
    fn rejects_invalid_ordinals_and_profile_mode_mismatches() {
        let mut profile = json!({"gpu":{"count":4},"gpu_mutex":{"mode":"multi_gpu","device_by_group":{"A":1,"B":1,"C":2}}});
        let map = assignments(&profile).unwrap();
        assert_eq!(map["A"], map["B"]);
        assert_ne!(map["A"], map["C"]);
        for ids in [
            json!({}),
            json!({"A":0,"B":1}),
            json!({"A":true,"B":2,"C":2}),
            json!({"A":4,"B":0,"C":2}),
            json!({"A":-1,"B":1,"C":1}),
            json!({"A":0,"B":0,"C":1,"D":2}),
        ] {
            profile["gpu_mutex"]["device_by_group"] = ids;
            assert!(validate_profile(&profile).is_err());
        }
        profile["gpu_mutex"] = json!({"mode":"single_heavy"});
        assert!(validate_profile(&profile).is_err());
        profile["gpu"]["count"] = json!(1);
        assert!(assignments(&profile).unwrap().values().all(|d| *d == 0));
        profile["gpu_mutex"]["mode"] = json!("none");
        assert!(validate_profile(&profile).is_err());
        profile["gpu"]["count"] = json!(0);
        assert!(assignments(&profile).unwrap().is_empty());
        profile["gpu"]["count"] = json!(false);
        assert!(validate_profile(&profile).is_err());
    }

    #[test]
    fn limits_match_worker_budget() {
        let seconds = Duration::from_secs;
        for (total, expected) in [(1, 1), (10, 5), (40, 10), (90, 15)] {
            assert_eq!(budget("llm-service", seconds(total)), seconds(expected));
        }
        assert_eq!(budget("tts-service", seconds(120)), seconds(30));
        assert_eq!(budget("vlm-service", seconds(12)), seconds(12));
    }

    #[tokio::test]
    async fn revocation_survives_multiple_reads_and_early_disconnect() {
        let (state, rx) = watch::channel(false);
        let mut permit = Permit(Some(rx));
        assert_eq!(permit.run(async { 1 }).await, Ok(1));
        assert!(!permit.lost());
        state.send(true).unwrap();
        assert!(permit.lost());
        assert_eq!(permit.run(async { 1 }).await, Err(()));
        assert_eq!(permit.run(async { 2 }).await, Err(()));
        drop(permit);
        assert!(state.is_closed());
    }
}
