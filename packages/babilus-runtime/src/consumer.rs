//! Job consumer. Admission, claim and callback each use separate durable boundaries.
use crate::{
    Gateway, dispatch, jobs,
    operations::{Category, Rejection},
    platform, tenants,
};
use babilus_jobs::{
    outbox,
    store::{self, Claim, Outcome},
};
use serde_json::Value;
use std::{env, time::Duration};
use tokio::{
    signal::unix::{SignalKind, signal},
    task::JoinSet,
    time::{Instant, sleep, timeout},
};

#[derive(Clone, Copy)]
struct Limits {
    lease: i32,
    attempts: i32,
    ttl: i32,
    recovery: Duration,
    age: i32,
    shutdown: Duration,
}

fn number(key: &str, default: i32, min: i32) -> Result<i32, ()> {
    match env::var(key) {
        Ok(raw) => raw.parse::<i32>().ok().filter(|&n| n >= min).ok_or(()),
        Err(env::VarError::NotPresent) => Ok(default),
        _ => Err(()),
    }
}
impl Limits {
    fn read() -> Result<Self, ()> {
        let duration =
            |key, default| number(key, default, 1).map(|v| Duration::from_secs(v as u64));
        Ok(Self {
            lease: number("JOB_LEASE_SECONDS", 900, 1)?,
            attempts: number("JOB_MAX_ATTEMPTS", 3, 1)?,
            ttl: number("CALLBACK_SECRET_TTL_SECONDS", 604800, 1)?,
            recovery: duration("JOB_RECOVERY_INTERVAL_SECONDS", 60)?,
            age: number("JOB_ORPHAN_RECOVERY_MIN_AGE_SECONDS", 300, 0)?,
            shutdown: duration("JOB_SHUTDOWN_SECONDS", 120)?,
        })
    }
}

async fn dead_letter(app: &Gateway, ids: &[String]) {
    if ids.is_empty() {
        return;
    }
    let _ = redis::pipe()
        .atomic()
        .cmd("RPUSH")
        .arg("queue:jobs:dlq")
        .arg(ids)
        .ignore()
        .cmd("LTRIM")
        .arg("queue:jobs:dlq")
        .arg(-1000)
        .arg(-1)
        .ignore()
        .query_async::<()>(&mut app.stores.redis.clone())
        .await;
}

// Serialize only one page at a time with concurrent claims and cancellation.
async fn repair(app: &Gateway, age: i32) -> Result<(), ()> {
    let mut cursor = 0_i64;
    loop {
        let mut db = app.stores.pg.get().await.map_err(|_| ())?;
        let tx = db.transaction().await.map_err(|_| ())?;
        let rows=tx.query("SELECT id,priority,admission_seq FROM jobs
            WHERE status='queued' AND admission_seq>$1 AND ($2::int=0 OR created_at<now()-make_interval(secs=>$2::int))
            ORDER BY admission_seq LIMIT 500 FOR SHARE SKIP LOCKED",&[&cursor,&age]).await.map_err(|_|())?;
        if rows.is_empty() {
            return Ok(());
        }
        let mut batch = redis::pipe();
        batch.atomic();
        for row in &rows {
            cursor = row.get("admission_seq");
            batch
                .cmd("ZADD")
                .arg(jobs::lane(row.get("priority")))
                .arg("NX")
                .arg(cursor)
                .arg(row.get::<_, &str>("id"))
                .ignore();
        }
        batch
            .query_async::<()>(&mut app.stores.redis.clone())
            .await
            .map_err(|_| ())?;
        tx.commit().await.map_err(|_| ())?;
        if rows.len() < 500 {
            return Ok(());
        }
    }
}

async fn recover(app: &Gateway, limits: Limits, initial: bool) -> Result<(), ()> {
    let (queued, failed) = store::recover(&app.stores.pg, limits.attempts, limits.ttl)
        .await
        .map_err(|_| ())?;
    dead_letter(app, &failed).await;
    if initial || !queued.is_empty() {
        repair(app, 0).await?;
    } else if limits.age > 0 {
        repair(app, limits.age).await?;
    }
    Ok(())
}

// Keep one blocking connection separate from the shared policy and repair connection.
// Stop taking entries while the authoritative store is unreachable.
async fn pop(
    db: deadpool_postgres::Pool,
    mut queue: redis::aio::ConnectionManager,
) -> Result<Option<String>, ()> {
    timeout(Duration::from_secs(2), async {
        let client = db.get().await.map_err(|_| ())?;
        client.simple_query("SELECT 1").await.map_err(|_| ())?;
        Ok::<(), ()>(())
    })
    .await
    .map_err(|_| ())??;
    let mut cmd = redis::cmd("BZPOPMIN");
    for priority in ["critical", "high", "normal", "low"] {
        cmd.arg(jobs::lane(priority));
    }
    let entry: Option<(String, String, f64)> =
        cmd.arg(1).query_async(&mut queue).await.map_err(|_| ())?;
    Ok(entry.map(|(_, id, _)| id))
}

// Only correlate server-generated IDs after the fenced transition succeeds.
fn record_failure(
    app: &Gateway,
    job: &Claim,
    phase: &'static str,
    (category, rejection): (Category, Option<Rejection>),
) {
    if let Some(metrics) = &app.consumer_metrics {
        metrics.failure(phase, category, rejection);
    }
    let id = if job.id.strip_prefix("job_").is_some_and(|s| {
        s.len() == 12
            && s.bytes()
                .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
    }) {
        &job.id
    } else {
        "unknown"
    };
    let code = rejection.map_or_else(String::new, |reason| {
        format!(" error_code={}", reason.code())
    });
    eprintln!(
        "job_failure job={id} attempt={} phase={phase} category={}{code}",
        job.attempts,
        category.label()
    );
}

async fn execute(app: &Gateway, job: &Claim, last: bool) -> dispatch::JobResult {
    let unavailable = || dispatch::Failure::retry("Provider unavailable", Category::Admission);
    let denied = || dispatch::Failure::refused(Rejection::AccessDenied);
    let invalid = || dispatch::Failure::refused(Rejection::InputInvalid);
    let (mut policy, revision) = timeout(
        Duration::from_secs(5),
        tenants::versioned(app, &job.tenant_id, true),
    )
    .await
    .map_err(|_| unavailable())?
    .map_err(|_| unavailable())?
    .ok_or_else(unavailable)?;
    policy["_revision"] = Value::from(revision);
    if policy["tenant_id"] != job.tenant_id {
        return Err(denied());
    }
    if job.access_id.is_some() {
        policy["_access"] = timeout(Duration::from_secs(5), tenants::access::for_job(app, job))
            .await
            .map_err(|_| unavailable())?
            .map_err(|()| unavailable())?
            .ok_or_else(denied)?;
    }
    let kind = job.job_type.as_str();
    let parents = jobs::validation::parents(kind).map_err(|_| invalid())?;
    let mut payload = job.payload.clone();
    if !payload.is_object() {
        return Err(invalid());
    }
    let empty = serde_json::Map::default();
    let options = payload["options"].as_object().unwrap_or(&empty);
    // The permission checks and worker selection share one catalog revision.
    let providers = jobs::validation::providers(app, kind)
        .await
        .map_err(|_| unavailable())?;
    let features = jobs::validation::expand(&providers, kind, options, parents).map_err(|e| {
        if e.status.is_server_error() {
            unavailable()
        } else {
            invalid()
        }
    })?;
    let features = features.iter().map(String::as_str).collect::<Vec<_>>();
    if !babilus_core::permitted(&policy, &features) || !babilus_core::granted(&policy, &features) {
        return Err(denied());
    }
    if kind == "capability.run" {
        if app.config.cpu_only() {
            return Err(denied());
        }
        let run = crate::capabilities::Job::authorize(
            &payload,
            &policy,
            job.callback_url.as_deref().ok_or_else(invalid)?,
        )
        .map_err(|e| {
            if e.code == "FEATURE_DISABLED" {
                denied()
            } else {
                invalid()
            }
        })?;
        // An unusable reply is final. Repeating it would spend a second inference.
        return run
            .run(app, &policy, &job.id, &job.run_id, last)
            .await
            .map_err(|e| match e.code {
                "SCHEMA_VALIDATION_FAILED" => {
                    dispatch::Failure::permanent(e.code, Category::Schema)
                }
                "TASK_UNAVAILABLE" | "GLOSSARY_REQUIRED" => {
                    dispatch::Failure::permanent(e.code, Category::Admission)
                }
                "INFERENCE_FAILED" => dispatch::Failure::retry(e.code, Category::Model),
                _ => unavailable(),
            });
    }
    payload["job_id"] = Value::String(job.id.clone());
    dispatch::execute(app, kind, &payload, &policy, providers).await
}

async fn handle(app: Gateway, id: String, limits: Limits) -> Result<(), ()> {
    let db = &app.stores.pg;
    let Some(job) = store::claim_with_cleanup(db, &id, limits.lease, |priority| {
        let app = &app;
        let id = &id;
        async move {
            let _ = redis::cmd("ZREM")
                .arg(jobs::lane(&priority))
                .arg(id)
                .query_async::<i64>(&mut app.stores.redis.clone())
                .await;
        }
    })
    .await
    .map_err(|_| ())?
    else {
        return Ok(());
    };
    let start = Instant::now();
    if let Some(metrics) = &app.consumer_metrics {
        metrics.queue(&job.job_type, job.queue_wait_ms);
    }
    // Each provider stage enforces its own deadline. A composite job can have
    // several sequential stages, all protected by the same renewable lease.
    // Queued text jobs must not compete as interactive requests on the device.
    let computation = crate::gpu::background(execute(&app, &job, job.attempts >= limits.attempts));
    tokio::pin!(computation);
    let interval = Duration::from_secs_f64((f64::from(limits.lease) / 3.0).clamp(0.1, 30.0));
    let result = loop {
        tokio::select! {
            result=&mut computation=>break result,
            _=sleep(interval)=>{
                if !store::heartbeat(db,&job,limits.lease).await.map_err(|_|())?{return Ok(());}
                // Leaving the loop drops the computation and closes its provider request.
                if !store::access_allowed(db,&job).await.map_err(|_|())?{
                    break Err(dispatch::Failure::refused(Rejection::AccessDenied));
                }
            }
        }
    };
    let cause = result
        .as_ref()
        .err()
        .map(|error| (error.category, error.rejection));
    let (result, error, cloud_tokens, cache) = match result {
        Ok((output, cache)) => (Some(output), None, 0, cache),
        Err(err) if err.retryable && job.attempts < limits.attempts => {
            if store::retry(db, &job, err.measured_cloud_tokens)
                .await
                .map_err(|_| ())?
            {
                record_failure(&app, &job, "retry", (err.category, err.rejection));
                if let Some(metrics) = &app.consumer_metrics {
                    metrics.processed(&job.job_type, "retry", start.elapsed());
                }
                jobs::publish(&app, &id, &job.tenant_id)
                    .await
                    .map_err(|_| ())?;
            }
            return Ok(());
        }
        Err(err) => (err.result, Some(err.error), err.measured_cloud_tokens, None),
    };
    let outcome = Outcome {
        result,
        error,
        duration_ms: start.elapsed().as_millis() as i64,
        cloud_tokens,
        ttl_seconds: limits.ttl,
    };
    if store::finish(db, &job, outcome).await.map_err(|_| ())? {
        if let Some(write) = cache {
            write.publish(&app).await;
        }
        if let Some(metrics) = &app.consumer_metrics {
            metrics.processed(
                &job.job_type,
                if error.is_some() {
                    "failed"
                } else {
                    "completed"
                },
                start.elapsed(),
            );
        }
        if let Some(cause) = cause {
            record_failure(&app, &job, "failed", cause);
            dead_letter(&app, std::slice::from_ref(&id)).await;
        }
    }
    Ok(())
}

// A blocking pop can finish after capacity drops or shutdown starts. Publish
// under the original owner and queue score. publish() rechecks the job under
// a row lock so a concurrent cancellation cannot be put back on the queue.
async fn restore_unclaimed(app: &Gateway, id: &str) -> Result<(), ()> {
    let db = app.stores.pg.get().await.map_err(|_| ())?;
    let row = db
        .query_opt(
            "SELECT tenant_id FROM jobs WHERE id=$1 AND status='queued'",
            &[&id],
        )
        .await
        .map_err(|_| ())?;
    drop(db);
    if let Some(row) = row {
        jobs::publish(app, id, row.get("tenant_id"))
            .await
            .map_err(|_| ())?;
    }
    Ok(())
}

async fn run(app: Gateway) -> Result<(), ()> {
    let limits = Limits::read()?;
    let mut term = signal(SignalKind::terminate()).map_err(|_| ())?;
    let mut interrupt = signal(SignalKind::interrupt()).map_err(|_| ())?;
    tokio::select! {
        _=term.recv()=>return Ok(()),
        _=interrupt.recv()=>return Ok(()),
        result=timeout(Duration::from_secs(30),recover(&app,limits,true))=>result.map_err(|_|())??,
    }
    let mut server = JoinSet::new();
    if let Some(addr) = app.bind {
        let listener = tokio::net::TcpListener::bind(addr).await.map_err(|_| ())?;
        let router = crate::operations::routes().with_state(app.clone());
        server.spawn(async move { axum::serve(listener, router).await });
    }
    let mut recovery = JoinSet::new();
    let connection = app.stores.blocking_queue().await?;
    let mut pending = JoinSet::new();
    let mut jobs = JoinSet::new();
    let mut delivery = JoinSet::new();
    let mut next_pop = Instant::now();
    let mut next_delivery = Instant::now();
    let mut next_repair = Instant::now() + limits.recovery;
    let mut next_settings = Instant::now();
    let mut concurrency = 1;
    println!("ready");
    loop {
        if Instant::now() >= next_settings {
            if let Ok(settings) = platform::read_consumer(&app).await {
                concurrency = settings.0["concurrency"].as_u64().unwrap_or(1).clamp(1, 16) as usize;
            }
            next_settings = Instant::now() + Duration::from_secs(5);
        }
        if Instant::now() >= next_repair {
            if recovery.is_empty() {
                let client = app.clone();
                recovery.spawn(async move {
                    timeout(Duration::from_secs(30), recover(&client, limits, false)).await
                });
            }
            next_repair = Instant::now() + limits.recovery;
        }
        let mut wake = next_settings.min(next_repair);
        if pending.is_empty() && jobs.len() < concurrency {
            if Instant::now() >= next_pop {
                pending.spawn(pop(app.stores.pg.clone(), connection.clone()));
            } else {
                wake = wake.min(next_pop);
            }
        }
        if delivery.is_empty() {
            if Instant::now() >= next_delivery {
                let client = app.clone();
                delivery.spawn(async move {
                    let started = Instant::now();
                    outbox::deliver_next(
                        &client.stores.pg,
                        &client.job_keys,
                        &client.outbound,
                        |attempt| {
                            if let Some(metrics) = &client.consumer_metrics {
                                metrics.delivery(attempt, started.elapsed());
                            }
                        },
                    )
                    .await
                });
            } else {
                wake = wake.min(next_delivery);
            }
        }
        tokio::select! {
            biased;
            _=term.recv()=>break,
            Some(_)=server.join_next(), if !server.is_empty()=>return Err(()),
            _=interrupt.recv()=>break,
            Some(done)=recovery.join_next(),if !recovery.is_empty()=>{
                if !matches!(done,Ok(Ok(Ok(())))){eprintln!("Queue recovery deferred.");}
            }
            Some(done)=jobs.join_next(),if !jobs.is_empty()=>{
                if !matches!(done,Ok(Ok(()))){eprintln!("Worker operation failed. Durable recovery remains enabled.");}
                next_delivery=Instant::now();
            }
            Some(done)=delivery.join_next(),if !delivery.is_empty()=>{
                next_delivery=Instant::now()+match done{
                    Ok(Ok(true))=>Duration::ZERO,
                    Ok(Ok(false))=>Duration::from_millis(250),
                    _=>Duration::from_secs(1)
                };
            }
            Some(item)=pending.join_next(),if !pending.is_empty()=>{
                match item{
                    Ok(Ok(Some(id))) if jobs.len() < concurrency => {
                        jobs.spawn(handle(app.clone(), id, limits));
                    }
                    Ok(Ok(Some(id))) => {
                        let client = app.clone();
                        recovery.spawn(async move {
                            timeout(Duration::from_secs(3), restore_unclaimed(&client, &id)).await
                        });
                    }
                    Ok(Ok(None))=>{}
                    _=>next_pop=Instant::now()+Duration::from_secs(1)
                }
            }
            _=tokio::time::sleep_until(wake)=>{}
        }
    }
    recovery.abort_all();
    let _ = timeout(limits.shutdown, async {
        // An outstanding pop is bounded. Restore an entry received during shutdown
        // without acquiring a new lease. Any connection failure is repairable at boot.
        if let Some(Ok(Ok(Some(id)))) = pending.join_next().await {
            let _ = restore_unclaimed(&app, &id).await;
        }
        // Dropping a task after the grace period leaves its fenced lease for recovery.
        while jobs.join_next().await.is_some() {}
        while delivery.join_next().await.is_some() {}
    })
    .await;
    Ok(())
}

pub async fn start(app: Gateway) -> Result<(), ()> {
    let args: Vec<_> = env::args().skip(1).collect();
    match args.as_slice() {
        [] => run(app).await,
        [flag] if flag == "--check" && app.bind.is_some() => Limits::read().map(drop),
        [flag, id] if flag == "--retry-delivery" => {
            let id = uuid::Uuid::parse_str(id).map_err(|_| ())?;
            let changed = outbox::retry_delivery(&app.stores.pg, id)
                .await
                .map_err(|_| ())?;
            println!("{changed}");
            Ok(())
        }
        _ => Err(()),
    }
}
