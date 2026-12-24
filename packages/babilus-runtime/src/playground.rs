//! Admission and audit shared by platform playground text and vision inference.
use crate::{Error, Gateway};
use axum::http::HeaderMap;
use serde::Deserialize;
use serde_json::{Value, json};

pub const PLAYGROUND: &str = "__platform_playground__";

#[derive(Clone, Copy)]
pub enum Access {
    Tenant,
    Playground,
}

/// Platform defaults instead of a tenant policy. No provider outside this site is allowed.
pub(crate) fn defaults(app: &Gateway) -> Value {
    json!({
        "tenant_id": PLAYGROUND, "enabled": true,
        "quota": {"daily_requests": app.config.playground_daily_requests},
        "features": {"text": true, "vision": true},
        "cloud_fallback": {"enabled": false},
        "latency_policy": {"max_wait_seconds": 45}
    })
}

impl Access {
    pub async fn policy(self, app: &Gateway, headers: &HeaderMap) -> Result<Value, Error> {
        match self {
            Self::Tenant => app.stores.authenticate_app(headers).await,
            Self::Playground => {
                app.admin(headers)?;
                app.stores.enforce_rate(PLAYGROUND).await?;
                Ok(defaults(app))
            }
        }
    }

    pub fn requested_tenant(self, requested: Option<&str>) -> Result<&str, Error> {
        match (self, requested) {
            (_, Some(id)) => Ok(id),
            (Self::Playground, None) => Ok(PLAYGROUND),
            (Self::Tenant, None) => Err(Error::invalid()),
        }
    }

    pub async fn audit(
        self,
        app: &Gateway,
        headers: &HeaderMap,
        endpoint: &str,
    ) -> Result<(), Error> {
        if matches!(self, Self::Playground) {
            crate::platform::audit(
                app,
                headers,
                "playground.invoke",
                Some(PLAYGROUND),
                json!({"endpoint": endpoint}),
            )
            .await?;
        }
        Ok(())
    }
}

// Omission is valid in the playground only. Explicit null is invalid everywhere.
pub fn supplied_tenant<'de, D: serde::Deserializer<'de>>(d: D) -> Result<Option<String>, D::Error> {
    String::deserialize(d).map(Some)
}

pub fn default_locale() -> String {
    "tr".into()
}
