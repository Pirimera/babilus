//! Makes the planned calls one at a time. All progress is in PostgreSQL under a short
//! lease, so another or a restarted gateway continues where this one stopped. Queued
//! jobs and local requests go first. A call given up for them counts as not made.
use super::{
    super::{Behavior, PACKS, REFUSED, Run, Scope, evaluate},
    set,
};
use crate::{
    Gateway, glossary,
    playground::{PLAYGROUND, defaults},
    text::RunTrace,
};
use futures_util::FutureExt;
use serde_json::{Value, json};
use std::{collections::HashMap, panic::AssertUnwindSafe, time::Duration};
use tokio::{
    sync::{Notify, watch},
    time::{Instant, sleep, timeout},
};
use tokio_util::sync::CancellationToken;
use uuid::Uuid;

/// Wakes the runner of this process after a start. Other processes find the run by polling.
pub(super) static WAKE: Notify = Notify::const_new();
const IDLE: Duration = Duration::from_secs(5);
const TICK: Duration = Duration::from_secs(1);
/// How long a run waits for a gateway that vanished without releasing it.
const LEASE: Duration = Duration::from_secs(15);
/// Starts of one call that ended with the process or without reaching the engine.
const ATTEMPTS: i16 = 3;
/// No model answers a document this fast. Such a failure means that the engine is away.
const AWAY: Duration = Duration::from_secs(2);
/// Calls in a row that never reached the engine before the run stops.
const AWAY_LIMIT: u32 = 5;

pub(crate) fn schedule(app: Gateway, stop: CancellationToken) {
    if app.config.require_local_engine().is_err() {
        return;
    }
    // The tracker gives the last call time to release its device at shutdown.
    let tracker = app.gpu_leases.clone();
    tracker.spawn(async move {
        while !stop.is_cancelled() {
            let Ok(Some(mut run)) = Active::claim(&app).await else {
                tokio::select! {
                    _ = stop.cancelled() => (),
                    _ = WAKE.notified() => (),
                    _ = sleep(IDLE) => (),
                }
                continue;
            };
            let ended = tokio::select! {
                _ = stop.cancelled() => false,
                _ = run.work() => true,
            };
            if !ended {
                let _ = timeout(Duration::from_secs(2), run.release()).await;
            }
        }
    });
}

enum Step {
    Next,
    Wait(&'static str),
    End,
}

struct Trial {
    position: i32,
    case_id: String,
    slot: String,
    attempts: i16,
}

/// What a finished call leaves behind.
#[derive(Default)]
struct Outcome {
    state: &'static str,
    code: Option<&'static str>,
    confirmed: Option<String>,
    findings: Option<Value>,
    score: Option<Value>,
    duration_ms: Option<i64>,
}

enum Call {
    Finished(Outcome),
    /// The engine was away. The call can be repeated.
    Away(Outcome),
    Wait(&'static str),
    Lost,
}

struct Active {
    app: Gateway,
    id: Uuid,
    lease: Uuid,
    capability_id: String,
    version: String,
    digest: String,
    targets: Vec<Value>,
    glossary: Option<glossary::Glossary>,
    cases: HashMap<String, Value>,
    demand: watch::Receiver<usize>,
    away: u32,
}

impl Active {
    async fn claim(app: &Gateway) -> Result<Option<Self>, ()> {
        let db = app.stores.pg.get().await.map_err(drop)?;
        let lease = Uuid::new_v4();
        let row = db
            .query_opt(
                "UPDATE evaluation_runs r SET lease_id=$1,lease_until=now()+$2::int*interval '1 second',
                   started_at=coalesce(started_at,now())
                 FROM evaluation_sets s
                 WHERE s.sha256=r.set_sha256 AND r.state='running'
                   AND (r.lease_until IS NULL OR r.lease_until<now())
                 RETURNING r.id,s.capability_id,r.capability_version,r.capability_sha256,r.targets,s.cases",
                &[&lease, &(LEASE.as_secs() as i32)],
            )
            .await
            .map_err(drop)?;
        let Some(row) = row else { return Ok(None) };
        let list = |value: Value| match value {
            Value::Array(items) => items,
            _ => Vec::new(),
        };
        Ok(Some(Self {
            app: app.clone(),
            id: row.get(0),
            lease,
            capability_id: row.get(1),
            version: row.get(2),
            digest: row.get(3),
            targets: list(row.get(4)),
            glossary: None,
            cases: list(row.get(5))
                .into_iter()
                .filter_map(|case| Some((case["id"].as_str()?.to_owned(), case)))
                .collect(),
            demand: app.gpu_shared.demand(),
            away: 0,
        }))
    }

    async fn work(&mut self) {
        loop {
            match self.step().await {
                Step::Next => (),
                Step::End => return,
                Step::Wait(reason) => {
                    let _ = self.wait(reason).await;
                    sleep(if reason == "normal_work" { TICK } else { IDLE }).await;
                }
            }
        }
    }

    async fn step(&mut self) -> Step {
        const STORE: Step = Step::Wait("store_unavailable");
        match self.beat().await {
            Err(()) => return STORE,
            Ok(None) => return Step::End,
            Ok(Some(busy)) if busy || *self.demand.borrow_and_update() > 0 => {
                return Step::Wait("normal_work");
            }
            Ok(Some(_)) => (),
        }
        let trial = match self.next().await {
            Err(()) => return STORE,
            Ok(None) => return self.finish(None).await,
            Ok(Some(trial)) => trial,
        };
        let key = format!("capability.{}@{}", self.capability_id, self.version);
        let Some(pack) = PACKS
            .0
            .get(&key)
            .filter(|pack| pack.digest() == self.digest)
        else {
            return self.finish(Some("capability_unavailable")).await;
        };
        let Some(case) = self.cases.get(&trial.case_id).cloned() else {
            return self.finish(Some("capability_unavailable")).await;
        };
        let target = self
            .targets
            .iter()
            .find(|t| t["slot"] == trial.slot)
            .cloned()
            .unwrap_or_default();
        // Reload the immutable version once per lease. A missing reference must not
        // block all later runs or silently switch this run to the active glossary.
        if matches!(pack.behavior, Behavior::GlossaryFindings(_)) {
            let Some(reference) = target["glossary"].as_str() else {
                return self.finish(Some("glossary_unavailable")).await;
            };
            if self.targets.iter().any(|t| t["glossary"] != reference) {
                return self.finish(Some("glossary_unavailable")).await;
            }
            if self.glossary.is_none() {
                let Ok(db) = self.app.stores.pg.get().await else {
                    return STORE;
                };
                let language = case["input"]["language"].as_str().unwrap_or_default();
                match glossary::evaluation(&db, reference, language).await {
                    Ok(version) => self.glossary = Some(version),
                    Err(e) if e.code == "GLOSSARY_NOT_FOUND" => {
                        drop(db);
                        return self.finish(Some("glossary_unavailable")).await;
                    }
                    Err(_) => return STORE,
                }
            }
        }
        let model = target["model"].as_str().unwrap_or_default();
        // The operator may have withdrawn or replaced the model since the start.
        let Ok(candidates) = evaluate::candidates(&self.app).await else {
            return Step::Wait("store_unavailable");
        };
        let found = candidates
            .into_iter()
            .find(|c| c.model == model && c.refusal.is_none())
            .ok_or("TARGET_NOT_ALLOWED")
            .and_then(|found| {
                let same = target["engine_model"] == found.engine_model
                    && target["thinking"] == json!(found.thinking);
                same.then_some(found).ok_or("TARGET_CHANGED")
            });
        let outcome = match found {
            Err(code) => Outcome {
                state: "blocked",
                code: Some(code),
                ..Outcome::default()
            },
            Ok(_) if trial.attempts >= ATTEMPTS => Outcome {
                state: "failed",
                code: Some("INTERRUPTED"),
                ..Outcome::default()
            },
            Ok(found) => {
                match self.begin(&trial).await {
                    Err(()) => return STORE,
                    Ok(false) => return Step::End,
                    Ok(true) => (),
                }

                match self.call(&case, &found).await {
                    Call::Lost => return Step::End,
                    Call::Wait(reason) => {
                        // Not made, so it does not count as an attempt either.
                        let _ = self.reset(&trial).await;
                        return Step::Wait(reason);
                    }
                    Call::Away(_) if trial.attempts + 1 < ATTEMPTS => {
                        return Step::Wait("engine_unavailable");
                    }
                    Call::Away(outcome) => {
                        self.away += 1;
                        outcome
                    }
                    Call::Finished(outcome) => {
                        self.away = 0;
                        outcome
                    }
                }
            }
        };
        match self.record(&trial, outcome).await {
            Err(()) => STORE,
            Ok(false) => Step::End,
            Ok(true) if self.away >= AWAY_LIMIT => self.finish(Some("engine_failing")).await,
            Ok(true) => Step::Next,
        }
    }

    /// Runs one call and gives it up as soon as normal work needs the device.
    async fn call(&mut self, case: &Value, target: &evaluate::Candidate) -> Call {
        let request = json!({"version":self.version,"locale":case["input"]["language"],
            "input":case["input"]});
        let Ok(request) = serde_json::from_value::<Run>(request) else {
            return Call::Finished(Outcome {
                state: "blocked",
                code: Some("INVALID_REQUEST"),
                ..Outcome::default()
            });
        };
        let (app, id) = (self.app.clone(), self.capability_id.clone());
        let started = Instant::now();
        let work = Box::pin(crate::gpu::background(async {
            let mut trace = RunTrace::default();
            let answer = evaluate::run_pinned(
                &app,
                defaults(&app),
                &id,
                &request,
                target,
                Scope::Comparison(self.glossary.as_ref()),
                &mut trace,
            );
            // A panic must not end the runner while the run still looks active.
            let result = AssertUnwindSafe(answer).catch_unwind().await;
            let counted = match &result {
                Ok(Ok(_)) => app.stores.record_usage(PLAYGROUND, 0).await.is_ok(),
                _ => true,
            };
            (result, trace, counted)
        }));
        let mut demand = self.demand.clone();
        let (result, trace, counted) = tokio::select! {
            done = work => done,
            Ok(_) = demand.wait_for(|waiting| *waiting > 0) => return Call::Wait("normal_work"),
            reason = self.watch() => return reason.map_or(Call::Lost, Call::Wait),
        };
        if !counted {
            return Call::Wait("store_unavailable");
        }
        let elapsed = started.elapsed();
        let last = trace.attempts.last();
        let mut outcome = Outcome {
            confirmed: last
                .and_then(|a| a["engine_model"].as_str())
                .map(str::to_owned),
            duration_ms: i64::try_from(elapsed.as_millis()).ok(),
            ..Outcome::default()
        };
        let code = match result {
            Ok(Ok((mut output, _, _))) => {
                let findings = output["findings"].take();
                outcome.state = "answered";
                outcome.score = set::score(case, &findings);
                if let Some(score) = &mut outcome.score
                    && let Some(status) = output["checks"]["terminology"]["status"].as_str()
                {
                    score["terminology"] = json!(status);
                }
                outcome.findings = Some(findings);
                return Call::Finished(outcome);
            }
            Ok(Err(error)) => error.code,
            Err(_) => "INTERNAL_ERROR",
        };
        // The public code names no rule. The stored trial does, without the answer.
        outcome.code = trace.refusal.filter(|_| code == REFUSED).or(Some(code));
        outcome.state = match code {
            REFUSED | "MODEL_MISMATCH" => "refused",
            "TASK_UNAVAILABLE" | "CAPABILITY_NOT_FOUND" | "INVALID_REQUEST" => "blocked",
            "MODEL_UNAVAILABLE" => return Call::Wait("model_paused"),
            "MAINTENANCE_MODE" => return Call::Wait("maintenance"),
            "QUOTA_EXCEEDED" => return Call::Wait("quota"),
            "BACKEND_UNAVAILABLE" | "AUTH_BACKEND_UNAVAILABLE" | "QUOTA_UNAVAILABLE" => {
                return Call::Wait("store_unavailable");
            }
            // The attempt ended before the engine was asked, so another holder has the device.
            "INFERENCE_FAILED"
                if last.is_some_and(|a| a["status"] == "failed" && a["latency_ms"].is_null()) =>
            {
                return Call::Wait("device_busy");
            }
            _ => "failed",
        };
        if code == "INFERENCE_FAILED" && elapsed < AWAY {
            Call::Away(outcome)
        } else {
            Call::Finished(outcome)
        }
    }

    /// Returns when the call must stop. None means that the run is no longer ours.
    async fn watch(&self) -> Option<&'static str> {
        let mut confirmed = Instant::now();
        loop {
            sleep(TICK).await;
            match self.beat().await {
                Ok(None) => return None,
                Ok(Some(true)) => return Some("normal_work"),
                Ok(Some(false)) => confirmed = Instant::now(),
                // Another gateway may take over once the lease has run out.
                Err(()) if confirmed.elapsed() >= LEASE => return None,
                Err(()) => (),
            }
        }
    }

    async fn write(
        &self,
        sql: &str,
        values: &[&(dyn tokio_postgres::types::ToSql + Sync)],
    ) -> Result<bool, ()> {
        let db = self.app.stores.pg.get().await.map_err(drop)?;
        db.execute(sql, values).await.map(|n| n > 0).map_err(drop)
    }

    /// Extends the lease. Some(true) means that a job is queued or running.
    async fn beat(&self) -> Result<Option<bool>, ()> {
        let db = timeout(LEASE / 3, self.app.stores.pg.get())
            .await
            .map_err(drop)?
            .map_err(drop)?;
        let seconds = LEASE.as_secs() as i32;
        let values: [&(dyn tokio_postgres::types::ToSql + Sync); 3] =
            [&self.id, &self.lease, &seconds];
        let sql = format!(
            "UPDATE evaluation_runs SET lease_until=now()+$3::int*interval '1 second'
             WHERE id=$1 AND lease_id=$2 AND state='running' RETURNING {}",
            evaluate::JOBS
        );
        let query = db.query_opt(&sql, &values);
        let row = timeout(LEASE / 3, query)
            .await
            .map_err(drop)?
            .map_err(drop)?;
        Ok(row.map(|row| row.get(0)))
    }

    async fn wait(&self, reason: &str) -> Result<bool, ()> {
        self.write(
            "UPDATE evaluation_runs SET waiting=$3 WHERE id=$1 AND lease_id=$2 AND state='running'",
            &[&self.id, &self.lease, &reason],
        )
        .await
    }

    async fn next(&self) -> Result<Option<Trial>, ()> {
        let db = self.app.stores.pg.get().await.map_err(drop)?;
        let row = db
            .query_opt(
                "SELECT position,case_id,slot,attempts FROM evaluation_trials
                 WHERE run_id=$1 AND state='pending' ORDER BY position LIMIT 1",
                &[&self.id],
            )
            .await
            .map_err(drop)?;
        Ok(row.map(|row| Trial {
            position: row.get(0),
            case_id: row.get(1),
            slot: row.get(2),
            attempts: row.get(3),
        }))
    }

    async fn begin(&self, trial: &Trial) -> Result<bool, ()> {
        self.write(
            "WITH owner AS (UPDATE evaluation_runs SET waiting=NULL
               WHERE id=$1 AND lease_id=$2 AND state='running' RETURNING id)
             UPDATE evaluation_trials e SET attempts=attempts+1 FROM owner
             WHERE e.run_id=owner.id AND e.position=$3 AND e.state='pending'",
            &[&self.id, &self.lease, &trial.position],
        )
        .await
    }

    async fn reset(&self, trial: &Trial) -> Result<bool, ()> {
        self.write(
            "UPDATE evaluation_trials SET attempts=$3
             WHERE run_id=$1 AND position=$2 AND state='pending'",
            &[&self.id, &trial.position, &trial.attempts],
        )
        .await
    }

    /// Locks the run first, so a cancelled run never receives a late result.
    async fn record(&self, trial: &Trial, outcome: Outcome) -> Result<bool, ()> {
        self.write(
            "WITH owner AS (SELECT id FROM evaluation_runs
               WHERE id=$1 AND lease_id=$2 AND state='running' FOR UPDATE)
             UPDATE evaluation_trials e SET state=$4,code=$5,confirmed_model=$6,findings=$7,score=$8,
               duration_ms=$9,finished_at=now()
             FROM owner WHERE e.run_id=owner.id AND e.position=$3 AND e.state='pending'",
            &[
                &self.id,
                &self.lease,
                &trial.position,
                &outcome.state,
                &outcome.code,
                &outcome.confirmed,
                &outcome.findings,
                &outcome.score,
                &outcome.duration_ms,
            ],
        )
        .await
    }

    async fn finish(&self, reason: Option<&'static str>) -> Step {
        let done = self
            .write(
                "UPDATE evaluation_runs r SET finished_at=now(),waiting=NULL,
                   state=CASE WHEN x.reason IS NULL THEN 'completed' ELSE 'incomplete' END,
                   stop_reason=x.reason
                 FROM (SELECT coalesce($3::text,(SELECT 'calls_blocked' FROM evaluation_trials
                         WHERE run_id=$1 AND state='blocked' LIMIT 1)) AS reason) x
                 WHERE r.id=$1 AND r.lease_id=$2 AND r.state='running'",
                &[&self.id, &self.lease, &reason],
            )
            .await;
        if done.is_ok() {
            Step::End
        } else {
            Step::Wait("store_unavailable")
        }
    }

    /// A planned stop is no failure of the call, and the next gateway may start at once.
    async fn release(&self) -> Result<(), ()> {
        self.write(
            "WITH owner AS (UPDATE evaluation_runs SET lease_until=NULL,lease_id=NULL
               WHERE id=$1 AND lease_id=$2 AND state='running' RETURNING id)
             UPDATE evaluation_trials e SET attempts=0 FROM owner
             WHERE e.run_id=owner.id AND e.state='pending' AND e.attempts>0",
            &[&self.id, &self.lease],
        )
        .await
        .map(drop)
    }
}
