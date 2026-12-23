//! Only aggregate request outcomes, concurrency and token bands. Do not record
//! text, tenant identifiers or model names. Match Python's inclusive bands.
use serde_json::Value;
use std::{
    collections::BTreeMap,
    fmt::Write,
    sync::{Arc, Mutex},
};
const CONCURRENCY: &[u64] = &[1, 2, 4, 8, 16, 32, 64];
const TOKENS: &[u64] = &[0, 32, 128, 512, 1024, 2048, 4096, 8192, 16384, 32768];

fn band(value: u64, bounds: &[u64]) -> String {
    bounds
        .iter()
        .find(|&&n| value <= n)
        .map_or_else(|| "more".into(), ToString::to_string)
}

#[derive(Default)]
struct State {
    active: u64,
    counts: BTreeMap<(&'static str, String), u64>,
}

#[derive(Default)]
pub(crate) struct Workload(Mutex<State>);

pub(crate) struct Sample {
    stats: Arc<Workload>,
    mode: &'static str,
    result: &'static str,
    concurrency: u64,
    lengths: Option<(u64, u64)>,
}

impl Workload {
    pub(crate) fn start(self: &Arc<Self>, stream: bool) -> Sample {
        let mut state = self.0.lock().unwrap();
        state.active += 1;
        Sample {
            stats: self.clone(),
            mode: if stream { "sse" } else { "json" },
            result: "cancelled",
            concurrency: state.active,
            lengths: None,
        }
    }
    pub(super) fn render(&self, out: &mut String) {
        let counts = self.0.lock().unwrap().counts.clone();
        let mut previous = "";
        for ((metric, labels), count) in counts {
            if previous != metric {
                writeln!(out, "# TYPE {metric} counter").unwrap();
                previous = metric;
            }
            writeln!(out, "{metric}{{component=\"gateway\",{labels}}} {count}").unwrap();
        }
    }
}
impl Sample {
    pub(crate) fn failed(&mut self) {
        self.result = "error";
    }
    pub(crate) fn completed(&mut self, usage: &Value) {
        self.result = "completed";
        self.lengths = usage["prompt_tokens"]
            .as_u64()
            .zip(usage["completion_tokens"].as_u64());
    }
}
impl Drop for Sample {
    fn drop(&mut self) {
        let mut state = self.stats.0.lock().unwrap();
        state.active -= 1;
        let mut count = |metric, labels: String| {
            let key = (metric, format!("mode=\"{}\",{labels}", self.mode));
            *state.counts.entry(key).or_default() += 1;
        };
        count(
            "babilus_chat_requests_total",
            format!("result=\"{}\"", self.result),
        );
        count(
            "babilus_chat_concurrency_total",
            format!("upper=\"{}\"", band(self.concurrency, CONCURRENCY)),
        );
        if let Some((prompt, completion)) = self.lengths {
            for (part, n) in [("prompt", prompt), ("completion", completion)] {
                count(
                    "babilus_chat_token_lengths_total",
                    format!("part=\"{part}\",upper=\"{}\"", band(n, TOKENS)),
                );
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn overlap_and_drop_are_counted_once() {
        let stats = Arc::new(Workload::default());
        let mut first = stats.start(false);
        drop(stats.start(true));
        first.completed(&serde_json::json!({"prompt_tokens":128,"completion_tokens":32769}));
        drop(first);
        stats.start(false).failed();
        let mut out = String::new();
        stats.render(&mut out);
        for line in [
            "mode=\"sse\",upper=\"2\"} 1",
            "mode=\"json\",upper=\"1\"} 2",
            "mode=\"sse\",result=\"cancelled\"} 1",
            "mode=\"json\",result=\"error\"} 1",
            "mode=\"json\",result=\"completed\"} 1",
            "part=\"prompt\",upper=\"128\"} 1",
            "part=\"completion\",upper=\"more\"} 1",
        ] {
            assert!(out.contains(line));
        }
    }
}
