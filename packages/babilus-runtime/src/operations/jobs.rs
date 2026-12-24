//! Consumer metrics share the gateway's buckets. Job types come from a closed
//! set. No tenant identifier, queue payload or callback address is a label.
use super::{Category, Histogram, Rejection, failures::Counters};
use babilus_jobs::outbox::{Attempt, Status};
use std::{collections::BTreeMap, fmt::Write, sync::Mutex, time::Duration};

#[derive(Default, Clone)]
struct Series {
    wait: BTreeMap<String, Histogram>,
    processing: BTreeMap<(String, &'static str), Histogram>,
    delivery: Histogram,
    callbacks: BTreeMap<&'static str, u64>,
    failures: Counters,
}
#[derive(Default)]
pub(crate) struct JobMetrics(Mutex<Series>);

fn kind(name: &str) -> String {
    if crate::jobs::validation::parents(name).is_ok() {
        name.to_owned()
    } else {
        "unknown".into()
    }
}

impl JobMetrics {
    pub(crate) fn failure(
        &self,
        phase: &'static str,
        category: Category,
        rejection: Option<Rejection>,
    ) {
        let mut data = self.0.lock().unwrap();
        data.failures.record(phase, category, rejection);
    }

    pub(crate) fn queue(&self, name: &str, ms: Option<f64>) {
        if let Some(duration) = ms.and_then(|value| Duration::try_from_secs_f64(value / 1000.).ok())
        {
            self.0
                .lock()
                .unwrap()
                .wait
                .entry(kind(name))
                .or_default()
                .observe(duration);
        }
    }
    pub(crate) fn processed(&self, name: &str, status: &'static str, duration: Duration) {
        self.0
            .lock()
            .unwrap()
            .processing
            .entry((kind(name), status))
            .or_default()
            .observe(duration);
    }
    pub(crate) fn delivery(&self, attempt: Attempt, duration: Duration) {
        let mut data = self.0.lock().unwrap();
        data.delivery.observe(duration);
        let status = match attempt.status {
            Status::Success => "success",
            Status::Failed => "failed",
            Status::MissingSecret => "missing_secret",
        };
        *data.callbacks.entry(status).or_default() += 1;
        if !matches!(attempt.status, Status::Success) {
            data.failures.record("callback", Category::Delivery, None);
        }
        if attempt.exhausted {
            *data.callbacks.entry("exhausted").or_default() += 1;
        }
    }
    pub(super) fn render(&self) -> String {
        let data = self.0.lock().unwrap().clone();
        let mut output = String::from(
            "# TYPE babilus_process_info gauge\nbabilus_process_info{component=\"job_consumer\"} 1\n",
        );
        for name in [
            "babilus_job_queue_wait_ms",
            "babilus_job_processing_ms",
            "babilus_delivery_attempt_ms",
        ] {
            writeln!(output, "# TYPE {name} histogram").unwrap();
        }
        for (job, hist) in data.wait {
            hist.render(
                "babilus_job_queue_wait_ms",
                &format!("component=\"job_consumer\",job_type=\"{job}\""),
                &mut output,
            );
        }
        for ((job, status), hist) in data.processing {
            hist.render(
                "babilus_job_processing_ms",
                &format!("component=\"job_consumer\",job_type=\"{job}\",status=\"{status}\""),
                &mut output,
            );
        }
        data.delivery.render(
            "babilus_delivery_attempt_ms",
            "component=\"job_consumer\"",
            &mut output,
        );
        output.push_str("# TYPE babilus_callback_deliveries_total counter\n");
        for (status, count) in data.callbacks {
            writeln!(
                output,
                "babilus_callback_deliveries_total{{component=\"job_consumer\",status=\"{status}\"}} {count}"
            )
            .unwrap();
        }
        data.failures.render(&mut output, "job_consumer");
        crate::gpu::render(&mut output, "job_consumer");
        output
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exhaustion_is_an_additional_counter_not_another_attempt() {
        let metrics = JobMetrics::default();
        assert!(
            !metrics
                .render()
                .contains("babilus_callback_deliveries_total{")
        );
        for (status, exhausted) in [
            (Status::Success, false),
            (Status::Failed, false),
            (Status::Failed, true),
            (Status::MissingSecret, false),
        ] {
            metrics.delivery(Attempt { status, exhausted }, Duration::from_millis(2));
        }
        let body = metrics.render();
        for (label, value) in [
            ("success", 1),
            ("failed", 2),
            ("missing_secret", 1),
            ("exhausted", 1),
        ] {
            assert!(body.contains(&format!(
                "babilus_callback_deliveries_total{{component=\"job_consumer\",status=\"{label}\"}} {value}\n"
            )));
        }
        assert!(body.contains("babilus_delivery_attempt_ms_count{component=\"job_consumer\"} 4\n"));
        assert!(body.contains(
            "babilus_job_failures_total{component=\"job_consumer\",category=\"delivery\",phase=\"callback\"} 3\n"
        ));
    }

    #[test]
    fn execution_failures_distinguish_retries_from_final_failures() {
        let metrics = JobMetrics::default();
        metrics.failure("retry", Category::Model, None);
        metrics.failure("failed", Category::Schema, None);
        metrics.failure("failed", Category::Input, None);
        for _ in 0..2 {
            metrics.failure("failed", Category::Input, Some(Rejection::MediaType));
        }
        let body = metrics.render();
        assert!(body.contains(
            "babilus_job_failures_total{component=\"job_consumer\",category=\"model\",phase=\"retry\"} 1\n"
        ));
        assert!(body.contains(
            "babilus_job_failures_total{component=\"job_consumer\",category=\"schema\",phase=\"failed\"} 1\n"
        ));
        assert!(body.contains(
            "babilus_job_failures_total{component=\"job_consumer\",category=\"input\",phase=\"failed\"} 1\n"
        ));
        assert!(body.contains(
            "babilus_job_failures_total{component=\"job_consumer\",category=\"input\",phase=\"failed\",error_code=\"MEDIA_TYPE_UNSUPPORTED\"} 2\n"
        ));
    }

    #[test]
    fn labels_are_bounded() {
        let metrics = JobMetrics::default();
        metrics.queue("private", Some(4.1));
        metrics.queue("private", Some(f64::NAN));
        metrics.processed("private", "failed", Duration::from_millis(3));
        let body = metrics.render();
        assert!(!body.contains("private"));
        assert!(body.contains(
            "babilus_job_queue_wait_ms_count{component=\"job_consumer\",job_type=\"unknown\"} 1"
        ));
    }
}
