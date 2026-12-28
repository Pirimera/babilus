//! Stored comparisons over a fixed synthetic set. The runner makes the calls in the
//! background. These routes start, read, mark, cancel and delete runs.
mod runner;
mod set;

use super::{Behavior, Error, Gateway, PACKS, evaluate};
use crate::{
    glossary,
    platform::{actor, audit_on},
    playground::PLAYGROUND,
};
use axum::{
    Json, Router,
    extract::{Path, State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    routing::{get, post, put},
};
use deadpool_postgres::{Client, GenericClient};
use serde::Deserialize;
use serde_json::{Value, json};
use set::{SETS, Set, expected_errors};
use uuid::Uuid;

pub(crate) use runner::schedule;

const SLOTS: [&str; 2] = ["A", "B"];

pub(super) fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/admin/evaluations/sets", get(sets))
        .route("/v1/admin/evaluations/runs", get(list).post(start))
        .route(
            "/v1/admin/evaluations/runs/{run_id}",
            get(report).delete(delete),
        )
        .route("/v1/admin/evaluations/runs/{run_id}/cancel", post(cancel))
        .route(
            "/v1/admin/evaluations/runs/{run_id}/cases/{case_id}",
            get(case),
        )
        .route(
            "/v1/admin/evaluations/runs/{run_id}/trials/{position}/findings/{finding}/mark",
            put(mark),
        )
}

/// One run as JSON. The aliases `r` and `s` must name the run and its set. A run stored
/// before the thinking setting existed gets null, because thinking was always off then.
const RUN: &str = r#"jsonb_build_object('id',r.id,
    'set',jsonb_build_object('id',s.set_id,'version',s.version,'title',s.title,'sha256',s.sha256),
    'capability_id',s.capability_id,'capability_version',r.capability_version,
    'capability_sha256',r.capability_sha256,'repeats',r.repeats,
    'targets',(SELECT jsonb_agg((t-'glossary')||jsonb_build_object('thinking',t->'thinking','confirmed_models',
        (SELECT coalesce(jsonb_agg(DISTINCT e.confirmed_model),'[]') FROM evaluation_trials e
         WHERE e.run_id=r.id AND e.slot=t->>'slot' AND e.confirmed_model IS NOT NULL))
        ORDER BY t->>'slot') FROM jsonb_array_elements(r.targets) t),
    'planned',(SELECT count(*) FROM evaluation_trials e WHERE e.run_id=r.id),
    'finished',(SELECT count(*) FROM evaluation_trials e WHERE e.run_id=r.id AND e.state<>'pending'),
    'state',r.state,'waiting',CASE WHEN r.state='running' THEN r.waiting END,
    'stop_reason',r.stop_reason,'created_by',r.created_by,'cancelled_by',r.cancelled_by,
    'created_at',to_char(r.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),
    'started_at',to_char(r.started_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),
    'finished_at',to_char(r.finished_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'))
    || jsonb_strip_nulls(jsonb_build_object('glossary',r.targets->0->'glossary'))"#;

/// One planned call as JSON without its findings. The alias `e` must name the trial.
const TRIAL: &str = r#"jsonb_build_object('position',e.position,'case_id',e.case_id,'slot',e.slot,
    'repeat',e.repeat,'state',e.state,'code',e.code,'confirmed_model',e.confirmed_model,
    'duration_ms',e.duration_ms,'marks',coalesce(e.score->'marks','[]'),
    'conflicts',coalesce(e.score->'conflicts','[]'),
    'reviews',(SELECT coalesce(jsonb_agg(jsonb_build_object('finding',m.finding,'verdict',m.verdict,
        'marked_by',m.marked_by,'marked_at',
        to_char(m.marked_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"')) ORDER BY m.finding),'[]')
      FROM evaluation_marks m WHERE m.run_id=e.run_id AND m.position=e.position))
    || jsonb_strip_nulls(jsonb_build_object('terminology',e.score->'terminology'))"#;

fn failed<E>(_: E) -> Error {
    Error::backend()
}

fn not_found() -> Error {
    Error::new(
        StatusCode::NOT_FOUND,
        "EVALUATION_NOT_FOUND",
        "Evaluation not found",
    )
}

fn running(message: &'static str) -> Error {
    Error::new(StatusCode::CONFLICT, "EVALUATION_RUNNING", message)
}

fn id(raw: &str) -> Result<Uuid, Error> {
    Uuid::parse_str(raw).map_err(|_| Error::invalid())
}

async fn connect(app: &Gateway) -> Result<Client, Error> {
    app.stores.pg.get().await.map_err(failed)
}

async fn load(db: &impl GenericClient, run: Uuid) -> Result<Value, Error> {
    let sql = format!(
        "SELECT {RUN} FROM evaluation_runs r JOIN evaluation_sets s ON s.sha256=r.set_sha256 WHERE r.id=$1"
    );
    let row = db.query_opt(&sql, &[&run]).await.map_err(failed)?;
    Ok(row.ok_or_else(not_found)?.get(0))
}

async fn sets(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let sets: Vec<_> = SETS
        .iter()
        .map(|set| {
            let prefix = format!("capability.{}@", set.capability_id);
            let versions: Vec<_> = PACKS
                .0
                .iter()
                .filter(|(_, pack)| {
                    matches!(
                        pack.behavior,
                        Behavior::DocumentFindings(_) | Behavior::GlossaryFindings(_)
                    )
                })
                .filter_map(|(key, _)| key.strip_prefix(&prefix))
                .collect();
            set.summary(&versions)
        })
        .collect();
    Ok(Json(json!({ "sets": sets })))
}

async fn list(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let sql = format!(
        "SELECT {RUN} FROM evaluation_runs r JOIN evaluation_sets s ON s.sha256=r.set_sha256
         ORDER BY r.created_at DESC,r.id LIMIT 100"
    );
    let rows = connect(&app)
        .await?
        .query(&sql, &[])
        .await
        .map_err(failed)?;
    let runs: Vec<Value> = rows.iter().map(|row| row.get(0)).collect();
    Ok(Json(json!({ "runs": runs })))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Plan {
    set_id: String,
    set_version: String,
    capability_version: String,
    #[serde(default, deserialize_with = "reference")]
    glossary: Option<String>,
    models: Vec<String>,
    repeats: i16,
}

// An omitted reference is valid on the original version. An explicit null is not.
fn reference<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Option<String>, D::Error> {
    String::deserialize(input).map(Some)
}

async fn start(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Plan>, JsonRejection>,
) -> Result<(StatusCode, Json<Value>), Error> {
    app.admin(&headers)?;
    let Json(plan) = body.map_err(|_| Error::invalid())?;
    let distinct =
        plan.models.len() == 1 || plan.models.len() == 2 && plan.models[0] != plan.models[1];
    if !distinct || !(1..=3).contains(&plan.repeats) {
        return Err(Error::invalid());
    }
    let set = Set::find(&plan.set_id, &plan.set_version).ok_or_else(|| {
        Error::new(
            StatusCode::NOT_FOUND,
            "EVALUATION_SET_NOT_FOUND",
            "Evaluation set not found",
        )
    })?;
    let capability = format!(
        "capability.{}@{}",
        set.capability_id, plan.capability_version
    );
    let pack = PACKS
        .0
        .get(&capability)
        .filter(|pack| {
            matches!(
                pack.behavior,
                Behavior::DocumentFindings(_) | Behavior::GlossaryFindings(_)
            )
        })
        .ok_or_else(evaluate::missing)?;
    if matches!(pack.behavior, Behavior::GlossaryFindings(_)) != plan.glossary.is_some() {
        return Err(Error::invalid());
    }
    let candidates = evaluate::candidates(&app).await?;
    let targets = plan
        .models
        .iter()
        .zip(SLOTS)
        .map(|(model, slot)| {
            let found = candidates
                .iter()
                .find(|c| c.model == *model && c.refusal.is_none())?;
            let mut target = json!({"slot":slot,"model":model,"engine_model":found.engine_model,
                "thinking":found.thinking});
            // Each slot persists the same immutable reference alongside its model settings.
            if let Some(reference) = &plan.glossary {
                target["glossary"] = json!(reference);
            }
            Some(target)
        })
        .collect::<Option<Vec<_>>>()
        .ok_or_else(evaluate::not_allowed)?;

    let run = Uuid::new_v4();
    let cases: Vec<_> = set.cases.iter().filter_map(|c| c["id"].as_str()).collect();
    let planned = cases.len() * targets.len() * plan.repeats as usize;
    let mut db = connect(&app).await?;
    let tx = db.transaction().await.map_err(failed)?;
    if let Some(reference) = &plan.glossary {
        glossary::evaluation(&tx, reference, &set.locale).await?;
    }
    tx.execute(
        "INSERT INTO evaluation_sets (sha256,set_id,version,title,capability_id,synthetic,cases)
         VALUES ($1,$2,$3,$4,$5,true,$6) ON CONFLICT DO NOTHING",
        &[
            &set.sha256,
            &set.id,
            &set.version,
            &set.title,
            &set.capability_id,
            &json!(set.cases),
        ],
    )
    .await
    .map_err(failed)?;
    // The partial unique index admits one active run for the whole site.
    let inserted = tx
        .execute(
            "INSERT INTO evaluation_runs
               (id,set_sha256,capability_version,capability_sha256,targets,repeats,created_by)
             VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT DO NOTHING",
            &[
                &run,
                &set.sha256,
                &plan.capability_version,
                &pack.digest(),
                &json!(targets),
                &plan.repeats,
                &actor(&headers),
            ],
        )
        .await
        .map_err(failed)?;
    if inserted == 0 {
        return Err(running("Another evaluation is running"));
    }
    // One model answers its whole share before the other, so the engine loads each once.
    tx.execute(
        "INSERT INTO evaluation_trials (run_id,position,case_id,slot,repeat)
         SELECT $1,(row_number() OVER (ORDER BY slot,repeat,c.n))::int,c.id,slot,repeat::smallint
         FROM unnest($2::text[]) WITH ORDINALITY c(id,n),unnest($3::text[]) slot,
              generate_series(1,$4::smallint::int) repeat",
        &[&run, &cases, &&SLOTS[..targets.len()], &plan.repeats],
    )
    .await
    .map_err(failed)?;
    audit_on(
        &tx,
        &headers,
        "evaluation.start",
        Some(PLAYGROUND),
        json!({"run_id":run.to_string(),"set":format!("{}@{}", set.id, set.version),"capability":capability,
            "models":plan.models,"repeats":plan.repeats,"planned_calls":planned,"glossary":plan.glossary}),
    )
    .await?;
    let row = load(&tx, run).await?;
    tx.commit().await.map_err(failed)?;
    runner::WAKE.notify_one();
    Ok((StatusCode::ACCEPTED, Json(row)))
}

async fn trials(
    db: &Client,
    run: Uuid,
    case: Option<&str>,
    extra: &str,
) -> Result<Vec<Value>, Error> {
    let sql = format!(
        "SELECT {TRIAL}{extra} FROM evaluation_trials e
         WHERE e.run_id=$1 AND ($2::text IS NULL OR e.case_id=$2) ORDER BY e.position"
    );
    let rows = db.query(&sql, &[&run, &case]).await.map_err(failed)?;
    Ok(rows.iter().map(|row| row.get(0)).collect())
}

fn outline(case: &Value) -> Value {
    json!({"id":case["id"],"group":case["group"],"words":case["words"],"verdict":case["verdict"],
        "expected_errors":expected_errors(case)})
}

async fn report(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(run): Path<String>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let run = id(&run)?;
    let db = connect(&app).await?;
    let row = load(&db, run).await?;
    // Only what the outline needs leaves the store. A poll must not carry every text.
    let cases = db
        .query(
            "SELECT c-'input'-'note' FROM evaluation_runs r JOIN evaluation_sets s ON s.sha256=r.set_sha256,
               jsonb_array_elements(s.cases) WITH ORDINALITY x(c,n) WHERE r.id=$1 ORDER BY n",
            &[&run],
        )
        .await
        .map_err(failed)?;
    let cases: Vec<_> = cases.iter().map(|row| outline(&row.get(0))).collect();
    let trials = trials(&db, run, None, "").await?;
    Ok(Json(json!({"run":row,"cases":cases,"trials":trials})))
}

async fn case(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path((run, case)): Path<(String, String)>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let run = id(&run)?;
    let db = connect(&app).await?;
    let row = db
        .query_opt(
            "SELECT c FROM evaluation_runs r JOIN evaluation_sets s ON s.sha256=r.set_sha256,
               jsonb_array_elements(s.cases) c WHERE r.id=$1 AND c->>'id'=$2",
            &[&run, &case],
        )
        .await
        .map_err(failed)?
        .ok_or_else(not_found)?;
    let found: Value = row.get(0);
    let findings = "||jsonb_build_object('findings',coalesce(e.findings,'[]'))";
    let trials = trials(&db, run, Some(&case), findings).await?;
    Ok(Json(json!({
        "case":outline(&found),"expected":found["expected"],"note":found["note"],
        "input":{"title":found["input"]["title"],"body":found["input"]["body"]},"trials":trials
    })))
}

async fn cancel(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(run): Path<String>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let run = id(&run)?;
    let mut db = connect(&app).await?;
    let tx = db.transaction().await.map_err(failed)?;
    let changed = tx
        .execute(
            "UPDATE evaluation_runs SET state='cancelled',finished_at=now(),waiting=NULL,cancelled_by=$2
             WHERE id=$1 AND state='running'",
            &[&run, &actor(&headers)],
        )
        .await
        .map_err(failed)?;
    if changed == 1 {
        let details = json!({"run_id":run.to_string()});
        audit_on(
            &tx,
            &headers,
            "evaluation.cancel",
            Some(PLAYGROUND),
            details,
        )
        .await?;
    }
    let row = load(&tx, run).await?;
    tx.commit().await.map_err(failed)?;
    Ok(Json(row))
}

async fn delete(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(run): Path<String>,
) -> Result<StatusCode, Error> {
    app.admin(&headers)?;
    let run = id(&run)?;
    let mut db = connect(&app).await?;
    let tx = db.transaction().await.map_err(failed)?;
    let state: String = tx
        .query_opt(
            "SELECT state FROM evaluation_runs WHERE id=$1 FOR UPDATE",
            &[&run],
        )
        .await
        .map_err(failed)?
        .ok_or_else(not_found)?
        .get(0);
    if state == "running" {
        return Err(running("Cancel the evaluation before deleting it"));
    }
    // Results and marks go with the run.
    tx.execute("DELETE FROM evaluation_runs WHERE id=$1", &[&run])
        .await
        .map_err(failed)?;
    audit_on(
        &tx,
        &headers,
        "evaluation.delete",
        Some(PLAYGROUND),
        json!({"run_id":run.to_string(),"state":state}),
    )
    .await?;
    tx.commit().await.map_err(failed)?;
    Ok(StatusCode::NO_CONTENT)
}

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
enum Verdict {
    Correct,
    False,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Mark {
    // Null removes a mark. An absent field is an error.
    #[serde(deserialize_with = "Option::deserialize")]
    verdict: Option<Verdict>,
}

async fn mark(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path((run, position, finding)): Path<(String, String, String)>,
    body: Result<Json<Mark>, JsonRejection>,
) -> Result<StatusCode, Error> {
    app.admin(&headers)?;
    let run = id(&run)?;
    let position: i32 = position.parse().map_err(|_| Error::invalid())?;
    let finding: i16 = finding.parse().map_err(|_| Error::invalid())?;
    let Json(Mark { verdict }) = body.map_err(|_| Error::invalid())?;
    let verdict = verdict.map(|v| match v {
        Verdict::Correct => "correct",
        Verdict::False => "false",
    });
    let mut db = connect(&app).await?;
    let tx = db.transaction().await.map_err(failed)?;
    let known: i32 = tx
        .query_opt(
            "SELECT jsonb_array_length(findings) FROM evaluation_trials
             WHERE run_id=$1 AND position=$2 AND state='answered' FOR UPDATE",
            &[&run, &position],
        )
        .await
        .map_err(failed)?
        .ok_or_else(not_found)?
        .get(0);
    if !(1..=known).contains(&i32::from(finding)) {
        return Err(not_found());
    }
    if let Some(verdict) = verdict {
        tx.execute(
            "INSERT INTO evaluation_marks (run_id,position,finding,verdict,marked_by)
             VALUES ($1,$2,$3,$4,$5) ON CONFLICT (run_id,position,finding)
             DO UPDATE SET verdict=excluded.verdict,marked_by=excluded.marked_by,marked_at=now()",
            &[&run, &position, &finding, &verdict, &actor(&headers)],
        )
        .await
    } else {
        tx.execute(
            "DELETE FROM evaluation_marks WHERE run_id=$1 AND position=$2 AND finding=$3",
            &[&run, &position, &finding],
        )
        .await
    }
    .map_err(failed)?;
    audit_on(
        &tx,
        &headers,
        "evaluation.mark",
        Some(PLAYGROUND),
        json!({"run_id":run.to_string(),"position":position,"finding":finding,"verdict":verdict}),
    )
    .await?;
    tx.commit().await.map_err(failed)?;
    Ok(StatusCode::NO_CONTENT)
}
