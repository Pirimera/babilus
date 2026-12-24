//! Shared admission and authoritative tenant policy reads.
use super::{
    Chat, Error, Gateway, now,
    text::{Routing, Target},
    writers::Writers,
};
use axum::http::{HeaderMap, StatusCode};
use deadpool_postgres::{Manager, Pool};
use redis::{
    AsyncCommands,
    aio::{ConnectionManager, ConnectionManagerConfig},
};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::sync::Arc;
use std::{
    path::Path,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use tokio_postgres::NoTls;

#[derive(Clone, Copy)]
pub(crate) struct Circuit {
    pub enabled: bool,
    pub threshold: u32,
    pub window: u32,
    pub open: u32,
}

impl Default for Circuit {
    fn default() -> Self {
        Self {
            enabled: true,
            threshold: 5,
            window: 60,
            open: 120,
        }
    }
}

// The Python gateway stores fractional Unix seconds. Rounding to seconds can
// reopen an endpoint nearly a second early, especially with short test budgets.
fn timestamp() -> Result<f64, ()> {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .map_err(|_| ())
}

#[derive(Clone)]
pub struct Stores {
    pub(crate) pg: Pool,
    writers: Arc<Writers>,
    pub(crate) redis: ConnectionManager,
    redis_client: redis::Client,
    rpm: u64,
    circuit: Circuit,
}

pub struct Plan {
    pub sample: crate::operations::chat::Sample,
    pub routes: Vec<Target>,
    pub deadline: tokio::time::Instant,
    pub tenant: String,
}

// The explicit request replaces only this call's default LLM. Tenant task slots,
// device settings and provider permissions still take precedence.
fn prepare_chat(policy: &mut Value, requested: Option<&str>) {
    if let Some(model) = requested.map(str::trim).filter(|v| !v.is_empty()) {
        policy["models"]["llm"] = Value::String(model.to_owned());
    }
}

impl Gateway {
    pub async fn admit(&self, body: &Chat, mut policy: Value) -> Result<Plan, Error> {
        let tenant = self
            .stores
            .guard(
                &policy,
                body.tenant_id.as_deref(),
                &["text", "chat_completions"],
            )
            .await?;
        prepare_chat(&mut policy, body.model.as_deref());
        let route = Routing::resolve(self, "chat_completions", &policy).await?;
        let mut sample = self.metrics.chat.start(body.stream);
        if body.stream && !route.stream {
            sample.failed();
            return Err(Error::inference(Vec::new()));
        }
        Ok(Plan {
            sample,
            routes: route.targets,
            deadline: route.deadline,
            tenant,
        })
    }
}

impl Stores {
    pub async fn open(path: &Path, role: &str, rpm: u64) -> Result<Self, ()> {
        // The harness creates a socket-only cluster and a private Redis under the same root.
        let mut db = tokio_postgres::Config::new();
        db.host_path(path.join(role)).dbname("pilot").user("pilot");
        let redis_url = format!("unix://{}/{role}/redis.sock", path.display());
        Self::connect(db, &redis_url, rpm, Circuit::default()).await
    }
    pub(crate) async fn connect(
        mut db: tokio_postgres::Config,
        redis_url: &str,
        rpm: u64,
        circuit: Circuit,
    ) -> Result<Self, ()> {
        db.connect_timeout(Duration::from_secs(5));
        let pg = Pool::builder(Manager::new(db, NoTls))
            .max_size(10)
            .build()
            .map_err(|_| ())?;
        pg.get()
            .await
            .map_err(|_| ())?
            .simple_query("SELECT 1 FROM tenant_policies LIMIT 0")
            .await
            .map_err(|_| ())?;
        let redis_client = redis::Client::open(redis_url).map_err(|_| ())?;
        let redis = Self::connection(&redis_client).await?;
        Ok(Self {
            pg,
            redis,
            redis_client,
            writers: Arc::default(),
            rpm,
            circuit,
        })
    }

    async fn connection(client: &redis::Client) -> Result<ConnectionManager, ()> {
        client
            .get_connection_manager_with_config(
                ConnectionManagerConfig::new()
                    .set_number_of_retries(2)
                    .set_connection_timeout(Some(Duration::from_secs(1)))
                    .set_response_timeout(Some(Duration::from_secs(2))),
            )
            .await
            .map_err(|_| ())
    }

    pub(crate) async fn blocking_queue(&self) -> Result<ConnectionManager, ()> {
        Self::connection(&self.redis_client).await
    }

    /// Operations on tenant-wide data. Application keys are refused, because these
    /// records do not name the application that wrote them.
    pub async fn authenticate(&self, headers: &HeaderMap) -> Result<Value, Error> {
        let policy = self.authenticate_app(headers).await?;
        Self::tenant_only(&policy)?;
        Ok(policy)
    }

    /// Refuse an application key where a request reaches tenant-wide data.
    pub fn tenant_only(policy: &Value) -> Result<(), Error> {
        if policy.get("_access").is_some() {
            return Err(Error::new(
                StatusCode::FORBIDDEN,
                "FEATURE_DISABLED",
                "Not available to application keys",
            ));
        }
        Ok(())
    }

    /// Accept the tenant key or an application key. The caller must check `guard` or a
    /// capability grant before inference, and `_access` before returning stored work.
    pub async fn authenticate_app(&self, headers: &HeaderMap) -> Result<Value, Error> {
        let credential = headers
            .get("authorization")
            .and_then(|h| h.to_str().ok())
            .and_then(|s| s.split_once(' '))
            .filter(|(kind, key)| kind.eq_ignore_ascii_case("bearer") && !key.is_empty())
            .map(|(_, key)| key)
            .ok_or_else(|| {
                Error::new(
                    StatusCode::UNAUTHORIZED,
                    "UNAUTHORIZED",
                    "Missing bearer token",
                )
            })?;
        use std::fmt::Write;
        let mut digest = String::from("sha256:");
        for byte in Sha256::digest(credential.as_bytes()) {
            write!(digest, "{byte:02x}").unwrap();
        }
        let db = self.pg.get().await.map_err(|_| Error::auth())?;
        // The narrower credential wins if a tenant policy repeats its digest.
        let access = if credential.starts_with(crate::tenants::access::PREFIX) {
            crate::tenants::access::find(&db, credential).await?
        } else {
            None
        };
        let row = if let Some((row, _)) = &access {
            row
        } else {
            let lookup = db
                .prepare_cached("SELECT policy_json, policy_version FROM tenant_policies WHERE api_key_hash=$1 AND tenant_id = policy_json->>'tenant_id'")
                .await
                .map_err(|_| Error::auth())?;
            &db.query_opt(&lookup, &[&digest])
                .await
                .map_err(|_| Error::auth())?
                .ok_or_else(|| {
                    Error::new(StatusCode::UNAUTHORIZED, "UNAUTHORIZED", "Invalid API key")
                })?
        };
        let mut policy =
            crate::tenants::policy::normalize(row.try_get(0).map_err(|_| Error::auth())?)
                .ok_or_else(Error::auth)?;
        // normalize strips user-supplied metadata. Only PostgreSQL can set this revision.
        policy["_revision"] = Value::from(row.try_get::<_, i64>(1).map_err(|_| Error::auth())?);
        drop(db);
        let tenant = policy["tenant_id"].as_str().ok_or_else(Error::auth)?;
        if access.is_none() && policy["auth"]["api_key_hash"] != digest {
            return Err(Error::auth());
        }
        if policy.get("enabled").is_some_and(|v| v != true) {
            return Err(Error::new(
                StatusCode::FORBIDDEN,
                "TENANT_DISABLED",
                "Tenant is not enabled",
            ));
        }
        self.enforce_rate(tenant).await?;
        if let Some((_, record)) = access {
            policy["_access"] = record;
        }
        Ok(policy)
    }

    pub async fn enforce_rate(&self, tenant: &str) -> Result<(), Error> {
        let key = format!("ratelimit:tenant:{tenant}:{}", now() / 60);
        let (count, _): (u64, bool) = redis::pipe()
            .atomic()
            .cmd("INCR")
            .arg(&key)
            .cmd("EXPIRE")
            .arg(&key)
            .arg(70)
            .arg("NX")
            .query_async(&mut self.redis.clone())
            .await
            .map_err(|_| {
                Error::new(
                    StatusCode::SERVICE_UNAVAILABLE,
                    "RATE_LIMIT_UNAVAILABLE",
                    "Rate limit unavailable",
                )
            })?;
        if count > self.rpm {
            return Err(Error::new(
                StatusCode::TOO_MANY_REQUESTS,
                "RATE_LIMIT_EXCEEDED",
                "Too many requests",
            ));
        }
        Ok(())
    }

    pub async fn guard(
        &self,
        policy: &Value,
        requested: Option<&str>,
        features: &[&str],
    ) -> Result<String, Error> {
        let tenant = policy["tenant_id"].as_str().ok_or_else(Error::auth)?;
        let flag: Option<String> = self
            .redis
            .clone()
            .get("platform:maintenance_mode")
            .await
            .map_err(|_| Error::backend())?;
        if flag.is_some_and(|v| matches!(v.to_ascii_lowercase().as_str(), "1" | "true" | "yes")) {
            return Err(Error::new(
                StatusCode::SERVICE_UNAVAILABLE,
                "MAINTENANCE_MODE",
                "Platform in maintenance",
            ));
        }
        if let Some(id) = requested {
            crate::require_tenant_match(policy, id)?;
        }
        if !babilus_core::permitted(policy, features) || !babilus_core::granted(policy, features) {
            return Err(Error::new(
                StatusCode::FORBIDDEN,
                "FEATURE_DISABLED",
                "Inference task not allowed",
            ));
        }
        if let Some(limit) = policy["quota"]["daily_requests"]
            .as_i64()
            .filter(|n| *n > 0)
        {
            let unavailable = || {
                Error::new(
                    StatusCode::SERVICE_UNAVAILABLE,
                    "QUOTA_UNAVAILABLE",
                    "Daily quota unavailable",
                )
            };
            let db = self.pg.get().await.map_err(|_| unavailable())?;
            let query = db
                .prepare_cached(
                    "SELECT request_count FROM usage_daily WHERE tenant_id=$1 AND date=current_date",
                )
                .await
                .map_err(|_| unavailable())?;
            if let Some(row) = db
                .query_opt(&query, &[&tenant])
                .await
                .map_err(|_| unavailable())?
                && i64::from(row.try_get::<_, i32>(0).map_err(|_| unavailable())?) >= limit
            {
                return Err(Error::new(
                    StatusCode::TOO_MANY_REQUESTS,
                    "QUOTA_EXCEEDED",
                    "Daily request quota exceeded",
                ));
            }
        }
        Ok(tenant.to_owned())
    }

    pub async fn record_usage(&self, tenant: &str, cloud_tokens: i64) -> Result<(), Error> {
        // Waiting completions never hold a database connection. Cancellation
        // drops the caller's ticket without handing writes to a background task.
        let ticket = self.writers.ticket(tenant);
        let _turn = ticket.enter().await;
        let db = self.pg.get().await.map_err(|_| Error::auth())?;
        let statement = db
            .prepare_cached(
                "INSERT INTO usage_daily (tenant_id,date,request_count,gpu_seconds,cloud_tokens)
            VALUES ($1,current_date,1,0,$2) ON CONFLICT (tenant_id,date)
            DO UPDATE SET request_count=usage_daily.request_count+1,
              cloud_tokens=usage_daily.cloud_tokens+EXCLUDED.cloud_tokens",
            )
            .await
            .map_err(|_| Error::auth())?;
        db.execute(&statement, &[&tenant, &cloud_tokens])
            .await
            .map_err(|_| Error::auth())?;
        Ok(())
    }

    pub async fn circuit_open(&self, tier: &str, id: &str) -> Result<bool, ()> {
        if !self.circuit.enabled {
            return Ok(false);
        }
        // Check and retire an expired marker in one operation. A concurrent
        // failure cannot install a new deadline between this read and delete.
        const CHECK: &str = r#"
            local deadline = tonumber(redis.call('GET',KEYS[1]))
            if not deadline then return 0 end
            if deadline > tonumber(ARGV[1]) then return 1 end
            redis.call('DEL',KEYS[1])
            return 0
        "#;
        redis::cmd("EVAL")
            .arg(CHECK)
            .arg(1)
            .arg(format!("provider_circuit:open_until:{tier}:{id}"))
            .arg(timestamp()?)
            .query_async(&mut self.redis.clone())
            .await
            .map_err(|_| ())
    }

    // A stalled provider can use the entire inference budget. Give the Redis
    // update its own short bound so the next request can skip that provider.
    pub async fn fail_attempt(&self, target: &Target) {
        let _ = tokio::time::timeout(
            Duration::from_millis(100),
            self.finish_attempt(target.tier(), &target.label(), false),
        )
        .await;
    }

    pub async fn finish_attempt(&self, tier: &str, id: &str, ok: bool) -> Result<(), ()> {
        let settings = self.circuit;
        if !settings.enabled {
            return Ok(());
        }
        let mut redis = self.redis.clone();
        let failures = format!("provider_circuit:failures:{tier}:{id}");
        let open = format!("provider_circuit:open_until:{tier}:{id}");
        if ok {
            let _: usize = redis.del(&[failures, open]).await.map_err(|_| ())?;
        } else {
            // Failure count, first-failure expiry and opening the circuit
            // must not interleave with a later success from another replica.
            const FAILURE: &str = r#"
                local failures = redis.call('INCR',KEYS[1])
                if failures == 1 then redis.call('EXPIRE',KEYS[1],ARGV[1]) end
                if failures >= tonumber(ARGV[2]) then
                    redis.call('SET',KEYS[2],ARGV[3],'EX',ARGV[4])
                end
                return failures
            "#;
            redis::cmd("EVAL")
                .arg(FAILURE)
                .arg(2)
                .arg(&failures)
                .arg(&open)
                .arg(settings.window)
                .arg(settings.threshold)
                .arg(timestamp()? + f64::from(settings.open))
                .arg(u64::from(settings.open) + u64::from(settings.window))
                .query_async::<u64>(&mut redis)
                .await
                .map_err(|_| ())?;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn request_replaces_only_model_default() {
        let mut policy = json!({"models":{"llm":"default","vlm":"vision"}});
        prepare_chat(&mut policy, Some("  "));
        assert_eq!(policy["models"]["llm"], "default");
        prepare_chat(&mut policy, Some("  requested  "));
        assert_eq!(policy["models"], json!({"llm":"requested","vlm":"vision"}));
    }

    #[test]
    fn override_takes_precedence_and_null_suppresses_inheritance() {
        let mut policy = json!({"models":{},"task_overrides":{"chat_completions":{
            "primary":{"tier":"local","model":"first"},
            "fallback":{"tier":"local","model":"first:7b"},"max_ms":80}}});
        prepare_chat(&mut policy, Some("ignored"));
        let route = Routing {
            overrides: &policy["task_overrides"]["chat_completions"],
            profile: &Value::Null,
            registry: &Value::Null,
            models: &json!({"first":{"ollama_tag":"first:7b"}}),
            task: &Value::Null,
            production: &Value::Null,
            policy: &policy,
        };
        let targets = route.targets(None);
        assert_eq!(targets.len(), 1);
        assert_eq!(targets[0].model, "first");
        assert_eq!(route.max_ms(), 80);
        let route = Routing {
            overrides: &json!({"primary":null,"fallback":null}),
            ..route
        };
        assert!(route.targets(Some("ignored")).is_empty());
    }
}
