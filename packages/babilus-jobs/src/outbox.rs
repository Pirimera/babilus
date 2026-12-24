//! Durable signed callback delivery. Each attempt uses the current outbound
//! policy and sends only the original immutable body.
use crate::{Context, Keyring, outbound::Policy};
use deadpool_postgres::{Pool, Transaction};
use reqwest::header::HeaderValue;
use ring::hmac;
use std::{
    fmt::Write as _,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use tokio_postgres::Row;
use uuid::Uuid;

const RETRY_SECONDS: [u32; 3] = [1, 3, 10];

/// Do not include SQL errors, URLs, bodies or key material in diagnostics.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DeliveryError;

impl From<tokio_postgres::Error> for DeliveryError {
    fn from(_: tokio_postgres::Error) -> Self {
        Self
    }
}

struct Claim {
    id: Uuid,
    job: String,
    run: Uuid,
    tenant: String,
    lease: Uuid,
    attempts: i32,
    allowed: bool,
    callback: String,
    version: Option<String>,
    ciphertext: Option<Vec<u8>>,
    body: Vec<u8>,
}

impl Claim {
    fn from_row(row: Row) -> Result<Self, DeliveryError> {
        Ok(Self {
            id: row.try_get("delivery_id")?,
            job: row.try_get("job_id")?,
            run: row.try_get("run_id")?,
            tenant: row.try_get("tenant_id")?,
            lease: row.try_get("claim_id")?,
            attempts: row.try_get("attempts")?,
            allowed: row.try_get("allowed")?,
            callback: row.try_get("callback_url")?,
            version: row.try_get("key_version")?,
            ciphertext: row.try_get("ciphertext")?,
            body: row.try_get("body")?,
        })
    }
}

async fn claim(db: &Pool) -> Result<Option<Claim>, DeliveryError> {
    let conn = db.get().await.map_err(|_| DeliveryError)?;
    // A claimed earlier run remains pending until its last attempt settles.
    // delivery_allowed only knows the evidence.quote grant. Every other queued
    // capability needs the grant, task switch and active version of its own job.
    // An application job also needs its record, checked again for every attempt.
    conn.query_opt(
        "WITH due AS (
            SELECT d.delivery_id,u.tenant_id FROM job_deliveries d
            JOIN job_usage_events u ON u.run_id=d.run_id AND u.job_id=d.job_id
            WHERE d.state='pending' AND d.next_attempt_at<=now()
              AND NOT EXISTS (
                SELECT FROM job_deliveries prev WHERE prev.job_id=d.job_id AND prev.state='pending'
                  AND (prev.created_at,prev.delivery_id)<(d.created_at,d.delivery_id)
              )
            ORDER BY d.next_attempt_at,d.delivery_id LIMIT 1 FOR UPDATE OF d SKIP LOCKED
        )
        UPDATE job_deliveries d SET claim_id=gen_random_uuid(),
               next_attempt_at=clock_timestamp()+interval '60 seconds'
        FROM due WHERE due.delivery_id=d.delivery_id
        RETURNING d.delivery_id,d.job_id,d.run_id,due.tenant_id,d.claim_id,d.attempts,
                  COALESCE((
                    SELECT app_access_allows(j.tenant_id,j.access_id,j.access_secret_id,
                      CASE WHEN j.job_type='capability.run' THEN 'capability.'||c.id||'@'||c.version END)
                    AND CASE WHEN j.job_type='capability.run' AND c.id<>'evidence.quote' THEN
                      j.callback_url=d.callback_url AND p.policy_json->>'tenant_id'=j.tenant_id
                      AND COALESCE(p.policy_json->'enabled','true')='true'::jsonb
                      AND NOT EXISTS (
                        SELECT FROM unnest(ARRAY['text','capability.run','capability_run','text_generate']) f
                        WHERE COALESCE(p.policy_json->'features'->f,'true')<>'true'::jsonb)
                      AND p.policy_json->'features'->('capability.'||c.id||'@'||c.version)='true'::jsonb
                      AND COALESCE(p.policy_json->'models'->>('active.'||c.id),c.version)=c.version
                      AND p.policy_json->'features'->('capability.callback.'||
                          encode(sha256(convert_to(d.callback_url,'UTF8')),'hex'))='true'::jsonb
                    ELSE delivery_allowed(j.id,due.tenant_id,d.callback_url) END
                    FROM jobs j
                    CROSS JOIN LATERAL (SELECT j.payload_json#>>'{options,capability_id}' AS id,
                                               j.payload_json#>>'{options,run,version}' AS version) c
                    LEFT JOIN tenant_policies p ON p.tenant_id=j.tenant_id
                    WHERE j.id=d.job_id AND j.tenant_id=due.tenant_id
                  ),false) AS allowed,
                  d.callback_url,d.key_version,d.ciphertext,d.body",
        &[],
    )
    .await?
    .map(Claim::from_row)
    .transpose()
}

// The body is immutable. Sign the stored bytes directly, including exact
// whitespace and UTF-8, using a fresh Unix timestamp for every attempt.
fn signature(secret: &str, timestamp: &str, body: &[u8]) -> Option<String> {
    if secret.trim().is_empty() {
        return None;
    }
    let key = hmac::Key::new(hmac::HMAC_SHA256, secret.as_bytes());
    let mut signing = hmac::Context::with_key(&key);
    signing.update(timestamp.as_bytes());
    signing.update(b".");
    signing.update(body);
    let mut hex = String::with_capacity(64);
    for byte in signing.sign().as_ref() {
        write!(hex, "{byte:02x}").ok()?;
    }
    Some(hex)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Status {
    Success,
    Failed,
    MissingSecret,
}

#[derive(Debug, Clone, Copy)]
pub struct Attempt {
    pub status: Status,
    pub exhausted: bool,
}

fn signing_secret(event: &Claim, keys: &Keyring) -> Option<String> {
    let context = Context(&event.job, &event.tenant, &event.callback);
    let secret = keys
        .decrypt(
            &context,
            event.version.as_deref()?,
            event.ciphertext.as_deref()?,
        )
        .ok()?;
    (!secret.trim().is_empty()).then_some(secret)
}

async fn attempt(event: &mut Claim, keys: &Keyring, policy: &Policy) -> Status {
    let Some(secret) = signing_secret(event, keys) else {
        return Status::MissingSecret;
    };
    match tokio::time::timeout(Duration::from_secs(25), send(event, secret, policy)).await {
        Ok(Some(true)) => Status::Success,
        _ => Status::Failed,
    }
}

async fn send(event: &mut Claim, secret: String, policy: &Policy) -> Option<bool> {
    let post = policy.post_callback(&event.callback).await.ok()?;
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .ok()?
        .as_secs()
        .to_string();
    let mut signed = HeaderValue::from_str(&signature(&secret, &now, &event.body)?).ok()?;
    signed.set_sensitive(true);
    drop(secret);
    let response = post
        .header("Content-Type", "application/json")
        .header("X-Babilus-Timestamp", now)
        .header("X-Babilus-Signature", signed)
        .body(std::mem::take(&mut event.body))
        .send()
        .await
        .ok()?;
    // Ignore the response body, which could contain sensitive echoed content.
    Some(response.status().is_success())
}

// Preserve job -> delivery lock order for both delivery and operator retry.
// All expiry and run checks must be performed after both waits.
async fn lock(tx: &Transaction<'_>, id: Uuid) -> Result<(), DeliveryError> {
    tx.query_opt(
        "SELECT j.id FROM jobs j JOIN job_deliveries d ON d.job_id=j.id
                 WHERE d.delivery_id=$1 FOR UPDATE OF j",
        &[&id],
    )
    .await?;
    tx.query_opt(
        "SELECT 1 FROM job_deliveries WHERE delivery_id=$1 FOR UPDATE",
        &[&id],
    )
    .await?;
    Ok(())
}

async fn publish(
    tx: &Transaction<'_>,
    job: &str,
    run: Uuid,
    id: Uuid,
    state: &str,
    attempts: i32,
) -> Result<(), DeliveryError> {
    let details = serde_json::json!({"_delivery":{
        "callback_delivered":state=="delivered","callback_attempts":attempts,
        "delivery_id":id.to_string(),"state":state,
    }});
    let updated = tx
        .query_opt(
            "UPDATE jobs SET result_json=COALESCE(result_json,'{}'::jsonb)||$3::jsonb
         WHERE id=$1 AND run_id=$2 AND status IN ('completed','failed') RETURNING status",
            &[&job, &run, &details],
        )
        .await?;
    if state == "delivered"
        && let Some(row) = updated
        && row.try_get::<_, &str>(0)? == "completed"
    {
        tx.execute("DELETE FROM job_callback_secrets WHERE job_id=$1", &[&job])
            .await?;
    }
    Ok(())
}

fn outcome(attempts: i32, delivered: bool) -> (&'static str, f64) {
    if delivered {
        return ("delivered", 0.0);
    }
    match RETRY_SECONDS.get(attempts as usize) {
        Some(delay) => ("pending", f64::from(*delay)),
        None => ("exhausted", 0.0),
    }
}

async fn settle(db: &Pool, event: Claim, delivered: bool) -> Result<bool, DeliveryError> {
    let attempts = event.attempts.checked_add(1).ok_or(DeliveryError)?;
    let (state, delay) = outcome(event.attempts, delivered);
    let mut conn = db.get().await.map_err(|_| DeliveryError)?;
    let tx = conn.transaction().await?;
    lock(&tx, event.id).await?;
    let won = tx
        .execute(
            "UPDATE job_deliveries SET state=$3,attempts=attempts+1,claim_id=NULL,
                next_attempt_at=clock_timestamp()+make_interval(secs=>$4),
                finished_at=CASE WHEN $3<>'pending' THEN clock_timestamp() END,
                key_version=CASE WHEN $3<>'delivered' THEN key_version END,
                ciphertext=CASE WHEN $3<>'delivered' THEN ciphertext END
         WHERE delivery_id=$1 AND claim_id=$2 AND state='pending'
               AND next_attempt_at>clock_timestamp()",
            &[&event.id, &event.lease, &state, &delay],
        )
        .await?;
    if won == 1 {
        publish(&tx, &event.job, event.run, event.id, state, attempts).await?;
    }
    tx.commit().await?;
    Ok(won == 1 && state == "exhausted")
}

/// Report each claimed attempt, even when its lease expires or settlement fails.
/// Exhaustion is an additional event only after a committed terminal transition.
pub async fn deliver_next(
    db: &Pool,
    keys: &Keyring,
    policy: &Policy,
    observe: impl FnOnce(Attempt),
) -> Result<bool, DeliveryError> {
    let Some(mut event) = claim(db).await? else {
        return Ok(false);
    };
    let status = if event.allowed {
        attempt(&mut event, keys, policy).await
    } else {
        Status::Failed
    };
    let result = settle(db, event, status == Status::Success).await;
    observe(Attempt {
        status,
        exhausted: matches!(result, Ok(true)),
    });
    result.map(|_| true)
}

/// Requeue only the current exhausted delivery, without starting inference.
pub async fn retry_delivery(db: &Pool, delivery_id: Uuid) -> Result<bool, DeliveryError> {
    let mut conn = db.get().await.map_err(|_| DeliveryError)?;
    let tx = conn.transaction().await?;
    lock(&tx, delivery_id).await?;
    let event = tx
        .query_opt(
            "UPDATE job_deliveries d SET state='pending',attempts=0,
              next_attempt_at=clock_timestamp(),finished_at=NULL
         FROM jobs j WHERE j.id=d.job_id AND j.run_id=d.run_id
              AND d.delivery_id=$1 AND d.state='exhausted' AND d.ciphertext IS NOT NULL
              AND EXISTS (SELECT FROM job_callback_secrets s
                          WHERE s.job_id=j.id AND s.expires_at>clock_timestamp())
         RETURNING d.job_id,d.run_id",
            &[&delivery_id],
        )
        .await?;
    if let Some(row) = &event {
        publish(
            &tx,
            row.try_get("job_id")?,
            row.try_get("run_id")?,
            delivery_id,
            "pending",
            0,
        )
        .await?;
    }
    tx.commit().await?;
    Ok(event.is_some())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    #[test]
    fn exact_callback_bytes_match_shared_receiver_vectors() {
        let vectors: Vec<Value> = serde_json::from_str(include_str!(
            "../../../contracts/test-vectors/callback-vectors.json"
        ))
        .unwrap();
        assert!(!vectors.is_empty());
        for vector in vectors {
            let timestamp = vector["timestamp"].as_str().unwrap();
            let actual = signature(
                vector["secret"].as_str().unwrap(),
                timestamp,
                vector["body"].as_str().unwrap().as_bytes(),
            )
            .unwrap();
            let fresh = timestamp
                .parse::<u64>()
                .unwrap()
                .abs_diff(vector["now"].as_u64().unwrap())
                <= 300;
            assert_eq!(
                fresh && vector["signature"] == actual,
                vector["valid"],
                "{}",
                vector["name"]
            );
        }
        assert!(signature(" \n", "123", b"{}").is_none());
    }

    #[tokio::test]
    async fn service_sends_the_signed_stored_body_once_and_rejects_redirects() {
        use base64::{Engine, engine::general_purpose::STANDARD};
        use tokio::{
            io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
            net::TcpListener,
            time::timeout,
        };

        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let callback = format!("http://{}/callback?run=2", listener.local_addr().unwrap());
        let body = r#"{"job": "şehir", "status":"completed"}"#.as_bytes();
        let keys = Keyring::parse(
            &serde_json::json!({"v1":STANDARD.encode([42u8;32])}).to_string(),
            "v1".into(),
        )
        .unwrap();
        let secret = "test-only";
        let ciphertext = keys
            .encrypt(&Context("job", "tenant", &callback), secret)
            .unwrap();
        let mut event = Claim {
            allowed: true,
            id: Uuid::new_v4(),
            job: "job".into(),
            run: Uuid::new_v4(),
            tenant: "tenant".into(),
            lease: Uuid::new_v4(),
            attempts: 0,
            callback,
            version: Some("v1".into()),
            ciphertext: Some(ciphertext),
            body: body.to_vec(),
        };
        let policy = Policy::service("127.0.0.1").unwrap();
        let receive = async {
            let (stream, _) = listener.accept().await.unwrap();
            let mut lines = BufReader::new(stream).lines();
            assert_eq!(
                lines.next_line().await.unwrap().unwrap(),
                "POST /callback?run=2 HTTP/1.1"
            );
            let mut headers = std::collections::HashMap::new();
            while let Some(line) = lines.next_line().await.unwrap() {
                if line.is_empty() {
                    break;
                }
                let (name, value) = line.split_once(": ").unwrap();
                headers.insert(name.to_ascii_lowercase(), value.to_string());
            }
            assert_eq!(headers["content-type"], "application/json");
            let mut stream = lines.into_inner();
            let mut delivered = vec![0; body.len()];
            stream.read_exact(&mut delivered).await.unwrap();
            assert_eq!(delivered, body);
            assert_eq!(
                headers["x-babilus-signature"],
                signature(secret, &headers["x-babilus-timestamp"], body).unwrap()
            );
            stream.get_mut().write_all(
                b"HTTP/1.1 307 Temporary Redirect\r\nLocation: /other\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            ).await.unwrap();
        };
        let (result, ()) = timeout(Duration::from_secs(5), async {
            tokio::join!(attempt(&mut event, &keys, &policy), receive)
        })
        .await
        .unwrap();
        assert_eq!(result, Status::Failed);
        event.ciphertext = None;
        assert_eq!(
            attempt(&mut event, &keys, &policy).await,
            Status::MissingSecret
        );
        event.ciphertext = Some(vec![0; 32]);
        assert_eq!(
            attempt(&mut event, &keys, &policy).await,
            Status::MissingSecret
        );
    }

    #[test]
    fn fourth_failed_attempt_is_terminal() {
        assert_eq!(outcome(0, false), ("pending", 1.));
        assert_eq!(outcome(1, false), ("pending", 3.));
        assert_eq!(outcome(2, false), ("pending", 10.));
        assert_eq!(outcome(3, false), ("exhausted", 0.));
        for attempt in 0..4 {
            assert_eq!(outcome(attempt, true), ("delivered", 0.));
        }
    }
}
