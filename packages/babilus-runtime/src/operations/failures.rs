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

#[derive(Default, Clone)]
pub(super) struct Counters(BTreeMap<(&'static str, Category), u64>);

impl Counters {
    pub(super) fn record(&mut self, phase: &'static str, category: Category) {
        *self.0.entry((phase, category)).or_default() += 1;
    }

    pub(super) fn render(&self, out: &mut String, component: &'static str) {
        if !self.0.is_empty() {
            out.push_str("# TYPE babilus_job_failures_total counter\n");
        }
        for ((phase, category), count) in &self.0 {
            writeln!(
                out,
                "babilus_job_failures_total{{component=\"{component}\",category=\"{}\",phase=\"{phase}\"}} {count}",
                category.label()
            ).unwrap();
        }
    }
}
