//! Bounded job diagnostics. Public errors and retry decisions are independent.
use std::{collections::BTreeMap, fmt::Write};

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub(crate) enum Category {
    Admission,
    Authorization,
    Input,
    Capacity,
    Model,
    Schema,
    Delivery,
    Internal,
}

impl Category {
    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Admission => "admission",
            Self::Authorization => "authorization",
            Self::Input => "input",
            Self::Capacity => "capacity",
            Self::Model => "model",
            Self::Schema => "schema",
            Self::Delivery => "delivery",
            Self::Internal => "internal",
        }
    }

    pub(super) fn submission(status: u16) -> Self {
        match status {
            401 | 403 => Self::Authorization,
            400 | 413 | 415 | 422 => Self::Input,
            429 => Self::Capacity,
            _ => Self::Admission,
        }
    }
}

/// Why a job was refused. Clients, logs and metrics share this closed set.
/// It never says which address rule matched and never quotes the source.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub(crate) enum Rejection {
    InputInvalid,
    AccessDenied,
    WorkerFailed,
    WorkerResponseInvalid,
    SourceUrl,
    SourceForbidden,
    SourceNotFound,
    SourceHttp,
    MediaType,
    MediaSize,
    MediaPixels,
    MediaInvalid,
}

impl Rejection {
    pub(crate) fn category(self) -> Category {
        match self {
            Self::AccessDenied => Category::Authorization,
            Self::WorkerFailed => Category::Model,
            Self::WorkerResponseInvalid => Category::Schema,
            _ => Category::Input,
        }
    }

    pub(crate) fn code(self) -> &'static str {
        match self {
            Self::InputInvalid => "JOB_INPUT_INVALID",
            Self::AccessDenied => "JOB_ACCESS_DENIED",
            Self::WorkerFailed => "WORKER_FAILED",
            Self::WorkerResponseInvalid => "WORKER_RESPONSE_INVALID",
            Self::SourceUrl => "SOURCE_URL_REJECTED",
            Self::SourceForbidden => "SOURCE_FORBIDDEN",
            Self::SourceNotFound => "SOURCE_NOT_FOUND",
            Self::SourceHttp => "SOURCE_HTTP_ERROR",
            Self::MediaType => "MEDIA_TYPE_UNSUPPORTED",
            Self::MediaSize => "MEDIA_TOO_LARGE",
            Self::MediaPixels => "MEDIA_PIXEL_LIMIT_EXCEEDED",
            Self::MediaInvalid => "MEDIA_INVALID",
        }
    }
}

type Key = (&'static str, Category, Option<Rejection>);

#[derive(Default, Clone)]
pub(super) struct Counters(BTreeMap<Key, u64>);

impl Counters {
    pub(super) fn record(
        &mut self,
        phase: &'static str,
        category: Category,
        rejection: Option<Rejection>,
    ) {
        *self.0.entry((phase, category, rejection)).or_default() += 1;
    }

    pub(super) fn render(&self, out: &mut String, component: &'static str) {
        if !self.0.is_empty() {
            out.push_str("# TYPE babilus_job_failures_total counter\n");
        }
        for ((phase, category, rejection), count) in &self.0 {
            // Failures without a code keep their existing series.
            let code = rejection.map_or_else(String::new, |reason| {
                format!(",error_code=\"{}\"", reason.code())
            });
            writeln!(
                out,
                "babilus_job_failures_total{{component=\"{component}\",category=\"{}\",phase=\"{phase}\"{code}}} {count}",
                category.label()
            ).unwrap();
        }
    }
}
