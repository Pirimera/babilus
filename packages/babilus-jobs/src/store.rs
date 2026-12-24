//! PostgreSQL owns every lease. Queue notifications are hints only, including
//! those emitted by a previous attempt or another consumer.
mod outcome;

use deadpool_postgres::{Pool, Transaction};
use serde_json::Value;
use std::{fmt, future::Future};

// Deliberately discard driver messages. PostgreSQL errors can contain job data.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct StoreError;

impl fmt::Display for StoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Job store operation failed")
    }
}
impl std::error::Error for StoreError {}
impl From<tokio_postgres::Error> for StoreError {
    fn from(_: tokio_postgres::Error) -> Self {
        Self
    }
}
impl From<deadpool_postgres::PoolError> for StoreError {
    fn from(_: deadpool_postgres::PoolError) -> Self {
        Self
    }
}

#[derive(Clone)]
pub struct Claim {
    pub id: String,
    pub run_id: String,
    pub callback_url: Option<String>,
    pub lease_id: String,
    pub tenant_id: String,
    pub job_type: String,
    pub payload: Value,
    pub attempts: i32,
    pub priority: String,
    pub admission_seq: i64,
    pub queue_wait_ms: Option<f64>,
    /// The application record that owns the job and the secret that submitted it.
    /// Both are absent for the tenant key.
    pub access_id: Option<String>,
    pub access_secret_id: Option<String>,
}

pub struct Outcome {
    pub result: Option<Value>,
    /// A public, static message indicates failure, possibly with a partial result.
    pub error: Option<&'static str>,
    pub duration_ms: i64,
    pub cloud_tokens: i64,
    pub ttl_seconds: i32,
}

pub async fn claim(db: &Pool, id: &str, lease_seconds: i32) -> Result<Option<Claim>, StoreError> {
    claim_with_cleanup(db, id, lease_seconds, |_| async {}).await
}

/// Call the consumer's bounded, best-effort index cleanup under the queued row
/// lock. The lease starts after the callback, so cleanup cannot erase a retry.
pub async fn claim_with_cleanup<F, Fut>(
    db: &Pool,
    id: &str,
    lease_seconds: i32,
    cleanup: F,
) -> Result<Option<Claim>, StoreError>
where
    F: FnOnce(String) -> Fut,
    Fut: Future<Output = ()>,
{
    if lease_seconds <= 0 {
        return Err(StoreError);
    }
    let mut db = db.get().await?;
    let tx = db.transaction().await?;
    let Some(row) = tx
        .query_opt(
            "SELECT priority FROM jobs WHERE id=$1 AND status='queued' FOR UPDATE",
            &[&id],
        )
        .await?
    else {
        return Ok(None);
    };
    cleanup(row.try_get("priority")?).await;
    let row=tx.query_one(
        "UPDATE jobs SET status='processing',lease_id=gen_random_uuid(),
            started_at=clock_timestamp(),
            lease_expires_at=clock_timestamp()+make_interval(secs=>$2::int),
            attempts=attempts+1
         WHERE id=$1 AND status='queued'
         RETURNING id,lease_id::text,run_id::text,callback_url,tenant_id,job_type,payload_json,attempts,priority,admission_seq,
            access_id::text,access_secret_id::text,
            CASE WHEN isfinite(queued_at) AND queued_at<=started_at
              THEN (EXTRACT(EPOCH FROM (started_at-queued_at))*1000)::float8
            END AS queue_wait_ms",
        &[&id,&lease_seconds],
    ).await?;
    let claim = Claim {
        id: row.try_get("id")?,
        run_id: row.try_get("run_id")?,
        callback_url: row.try_get("callback_url")?,
        lease_id: row.try_get("lease_id")?,
        tenant_id: row.try_get("tenant_id")?,
        job_type: row.try_get("job_type")?,
        payload: row.try_get("payload_json")?,
        attempts: row.try_get("attempts")?,
        priority: row.try_get("priority")?,
        admission_seq: row.try_get("admission_seq")?,
        queue_wait_ms: row.try_get("queue_wait_ms")?,
        access_id: row.try_get("access_id")?,
        access_secret_id: row.try_get("access_secret_id")?,
    };
    tx.commit().await?;
    Ok(Some(claim))
}

// PostgreSQL need not reevaluate an UPDATE predicate after waiting on a row
// that was only locked. Always check the clock in a second statement.
async fn lock_lease(tx: &Transaction<'_>, job: &Claim) -> Result<bool, StoreError> {
    Ok(tx
        .query_opt(
            "SELECT 1 FROM jobs WHERE id=$1 AND status='processing'
            AND lease_id=$2::text::uuid FOR UPDATE",
            &[&job.id, &job.lease_id],
        )
        .await?
        .is_some())
}

async fn change_lease(
    db: &Pool,
    job: &Claim,
    sql: &str,
    value: &(dyn tokio_postgres::types::ToSql + Sync),
) -> Result<bool, StoreError> {
    let mut db = db.get().await?;
    let tx = db.transaction().await?;
    if !lock_lease(&tx, job).await? {
        return Ok(false);
    }
    let changed = tx.execute(sql, &[&job.id, &job.lease_id, value]).await?;
    tx.commit().await?;
    Ok(changed == 1)
}

pub async fn heartbeat(db: &Pool, job: &Claim, lease_seconds: i32) -> Result<bool, StoreError> {
    if lease_seconds <= 0 {
        return Err(StoreError);
    }
    change_lease(
        db,
        job,
        "UPDATE jobs SET lease_expires_at=clock_timestamp()+make_interval(secs=>$3::int)
         WHERE id=$1 AND status='processing' AND lease_id=$2::text::uuid
           AND lease_expires_at>clock_timestamp()",
        &lease_seconds,
    )
    .await
}

/// False once the owning record is disabled or revoked, or its submitting secret is revoked.
pub async fn access_allowed(db: &Pool, job: &Claim) -> Result<bool, StoreError> {
    if job.access_id.is_none() {
        return Ok(true);
    }
    Ok(db
        .get()
        .await?
        .query_one(
            "SELECT app_access_allows($1,$2::text::uuid,$3::text::uuid,NULL)",
            &[&job.tenant_id, &job.access_id, &job.access_secret_id],
        )
        .await?
        .try_get(0)?)
}

pub async fn retry(db: &Pool, job: &Claim, cloud_tokens: i64) -> Result<bool, StoreError> {
    if cloud_tokens < 0 {
        return Err(StoreError);
    }
    change_lease(
        db,
        job,
        "UPDATE jobs SET status='queued',queued_at=clock_timestamp(),
                started_at=NULL,lease_expires_at=NULL,lease_id=NULL,
                retry_cloud_tokens=retry_cloud_tokens+$3
         WHERE id=$1 AND status='processing' AND lease_id=$2::text::uuid
           AND lease_expires_at>clock_timestamp()",
        &cloud_tokens,
    )
    .await
}

// Use the locked database record for identity, accounting and the delivery
// envelope. No caller-supplied ownership, routing or signing data is trusted.
const RETURNING: &str = "
    RETURNING j.id,j.tenant_id,j.run_id::text,j.job_type,j.status,j.error_message,
              COALESCE(j.idempotency_key,j.access_idempotency_key) AS idempotency_key,j.retry_cloud_tokens,j.result_json,
              j.payload_json->'processing' AS processing,
              coalesce(j.callback_url,'')<>'' AS has_callback";

pub async fn finish(db: &Pool, job: &Claim, outcome: Outcome) -> Result<bool, StoreError> {
    if outcome.ttl_seconds <= 0
        || outcome.cloud_tokens < 0
        || outcome.duration_ms < 0
        || outcome.result.as_ref().is_some_and(|v| !v.is_object())
    {
        return Err(StoreError);
    }
    let status = if outcome.error.is_some() {
        "failed"
    } else {
        "completed"
    };
    let mut db = db.get().await?;
    let tx = db.transaction().await?;
    if !lock_lease(&tx, job).await? {
        return Ok(false);
    }
    let sql = format!(
        "UPDATE jobs j SET status=$3,result_json=$4,error_message=$5,
            lease_expires_at=NULL,lease_id=NULL,completed_at=clock_timestamp()
         WHERE id=$1 AND status='processing' AND lease_id=$2::text::uuid
           AND lease_expires_at>clock_timestamp(){RETURNING}"
    );
    let Some(row) = tx
        .query_opt(
            &sql,
            &[
                &job.id,
                &job.lease_id,
                &status,
                &outcome.result,
                &outcome.error,
            ],
        )
        .await?
    else {
        return Ok(false);
    };
    outcome::record(
        &tx,
        &row,
        outcome.duration_ms,
        outcome.cloud_tokens,
        outcome.ttl_seconds,
    )
    .await?;
    tx.commit().await?;
    Ok(true)
}

/// Recover at most 500 expired leases without waiting for claims or live writers.
/// The caller may republish the first set of IDs only after this transaction commits.
pub async fn recover(
    db: &Pool,
    max_attempts: i32,
    ttl_seconds: i32,
) -> Result<(Vec<String>, Vec<String>), StoreError> {
    if ttl_seconds <= 0 {
        return Err(StoreError);
    }
    let mut db = db.get().await?;
    let tx = db.transaction().await?;
    tx.batch_execute("SET LOCAL lock_timeout='2s'; SET LOCAL statement_timeout='10s'")
        .await?;
    let sql = format!(
        "WITH expired AS (
            SELECT id FROM jobs WHERE status='processing'
              AND lease_expires_at<=clock_timestamp()
            ORDER BY lease_expires_at,id LIMIT 500 FOR UPDATE SKIP LOCKED
         )
         UPDATE jobs j SET
            status=CASE WHEN attempts<$1 THEN 'queued' ELSE 'failed' END,
            queued_at=CASE WHEN attempts<$1 THEN clock_timestamp() ELSE queued_at END,
            started_at=CASE WHEN attempts>=$1 THEN started_at END,
            lease_id=NULL,lease_expires_at=NULL,
            error_message=CASE WHEN attempts>=$1 THEN
                'stale processing lease expired (max attempts reached)' END,
            completed_at=CASE WHEN attempts>=$1 THEN clock_timestamp() END
         FROM expired WHERE j.id=expired.id AND j.status='processing'
            AND j.lease_expires_at<=clock_timestamp(){RETURNING}"
    );
    let rows = tx.query(&sql, &[&max_attempts]).await?;
    let (mut requeued, mut failed) = (Vec::new(), Vec::new());
    for row in rows {
        let id = row.try_get("id")?;
        if row.try_get::<_, &str>("status")? == "queued" {
            requeued.push(id);
        } else {
            outcome::record(&tx, &row, 0, 0, ttl_seconds).await?;
            failed.push(id);
        }
    }
    // Only ephemeral signing material may expire. Pending deliveries keep
    // their frozen copies even if the administrative retry window elapsed.
    tx.execute(
        "UPDATE job_deliveries d SET key_version=NULL,ciphertext=NULL
         WHERE d.state='exhausted' AND d.key_version IS NOT NULL AND NOT EXISTS(
            SELECT FROM job_callback_secrets s JOIN jobs j ON j.id=s.job_id
            WHERE s.job_id=d.job_id AND j.run_id=d.run_id AND s.expires_at>now()
         )",
        &[],
    )
    .await?;
    tx.execute(
        "DELETE FROM job_callback_secrets WHERE expires_at<=now()",
        &[],
    )
    .await?;
    tx.commit().await?;
    Ok((requeued, failed))
}
