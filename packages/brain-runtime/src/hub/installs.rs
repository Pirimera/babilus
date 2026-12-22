//! Run one approved download at a time through a local engine. The engine must
//! fetch the exact digests reviewed at admission. A download never changes routing.
use super::{Detail, Engine, Hardware, PACKAGE, fit, load, server, valid_repository};
use crate::{Error, Gateway, platform::audit};
use axum::{
    Json,
    extract::{Path, State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
};
use futures_util::StreamExt;
use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{collections::BTreeSet, time::Duration};
use tokio::time::{Instant, MissedTickBehavior};
use uuid::Uuid;

const HEARTBEAT: Duration = Duration::from_secs(2);
/// Checking the digest of a large file is silent.
const STALL: Duration = Duration::from_secs(20 * 60);
const LINE_BYTES: usize = 64 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Install {
    repository: String,
    file: String,
    accept_license: bool,
}

/// One download after the compatibility check, in the terms of its engine.
struct Reviewed {
    engine: Engine,
    digest: String,
    bytes: u64,
    /// Large content the engine may fetch.
    approved: BTreeSet<String>,
    /// Content that must have been fetched before the download counts.
    required: BTreeSet<String>,
    url: String,
    body: Value,
}

impl Reviewed {
    fn new(app: &Gateway, hardware: &Hardware, detail: &Detail, name: &str) -> Result<Self, Error> {
        let mut reasons = detail.model.blockers(hardware);
        let id = detail.model.row["id"].as_str().ok_or_else(Error::backend)?;
        let result = if detail.model.engine == Some(Engine::Vllm) {
            if name != PACKAGE {
                return Err(super::missing());
            }
            let (Some(package), Some(revision)) = (&detail.package, &detail.revision) else {
                return Err(super::incompatible());
            };
            let base = app
                .workers
                .url(server::SERVICE)
                .ok_or_else(Error::backend)?;
            let mut listing = Sha256::new();
            for file in &package.files {
                let digest = file["sha256"].as_str().or(file["blob"].as_str());
                for part in [file["name"].as_str(), digest] {
                    listing.update(part.unwrap_or_default());
                    listing.update("\n");
                }
            }
            let listing = listing.finalize();
            Self {
                engine: Engine::Vllm,
                digest: listing.iter().map(|b| format!("{b:02x}")).collect(),
                bytes: package.bytes,
                approved: package
                    .files
                    .iter()
                    .filter_map(|f| Some(f["sha256"].as_str()?.to_owned()))
                    .collect(),
                required: package.weights.clone(),
                url: format!("{base}/install"),
                body: json!({"repository":id,"revision":revision,"files":package.files}),
            }
        } else {
            let file = detail
                .files
                .iter()
                .find(|f| f.role == fit::Role::Weights && f.name == name)
                .ok_or_else(super::missing)?;
            reasons.extend(file.blocker());
            let digest = file.sha256.clone().ok_or_else(super::incompatible)?;
            let base = app.workers.url("ollama").ok_or_else(Error::backend)?;
            Self {
                engine: Engine::Ollama,
                bytes: file.bytes + fit::projector(&detail.files),
                approved: detail
                    .files
                    .iter()
                    .filter(|f| f.role == fit::Role::Projector)
                    .filter_map(|f| f.sha256.clone())
                    .chain([digest.clone()])
                    .collect(),
                required: [digest.clone()].into(),
                digest,
                url: format!("{base}/api/pull"),
                body: json!({"model":format!("hf.co/{id}:{name}"),"stream":true}),
            }
        };
        reasons.extend(hardware.capacity(result.engine, result.bytes));
        if reasons.is_empty() {
            Ok(result)
        } else {
            Err(super::incompatible())
        }
    }
}

/// A stopped gateway leaves no writer behind. Release its slot.
async fn sweep(db: &deadpool_postgres::Client) -> Result<(), Error> {
    db.execute(
        "UPDATE model_installs SET state='failed',error='interrupted',updated_at=now()
         WHERE state='downloading' AND updated_at<now()-interval '1 minute'",
        &[],
    )
    .await
    .map(|_| ())
    .map_err(|_| Error::backend())
}

pub(super) async fn create(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Install>, JsonRejection>,
) -> Result<(StatusCode, Json<Value>), Error> {
    app.admin(&headers)?;
    let Json(input) = body.map_err(|_| Error::invalid())?;
    if !input.accept_license || !valid_repository(&input.repository) {
        return Err(Error::invalid());
    }
    let hardware = Hardware::load(&app).await?;
    let detail = load(&app, &input.repository, &hardware).await?;
    let reviewed = Reviewed::new(&app, &hardware, &detail, &input.file)?;
    let engine = reviewed.engine.name();
    let license = detail.model.row["license"].as_str();
    let id = Uuid::new_v4();
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    sweep(&db).await?;
    // The partial unique index admits one active download for the whole site.
    let inserted = db
        .execute(
            "INSERT INTO model_installs (id,repository,file,sha256,license,size_bytes,engine,state)
             VALUES ($1,$2,$3,$4,$5,$6,$7,'downloading') ON CONFLICT DO NOTHING",
            &[
                &id,
                &input.repository,
                &input.file,
                &reviewed.digest,
                &license,
                &i64::try_from(reviewed.bytes).map_err(|_| Error::invalid())?,
                &engine,
            ],
        )
        .await
        .map_err(|_| Error::backend())?;
    if inserted == 0 {
        return Err(Error::new(
            StatusCode::CONFLICT,
            "MODEL_INSTALL_RUNNING",
            "Another model download is running",
        ));
    }
    drop(db);
    let details = json!({"install_id":id.to_string(),"repository":input.repository,"file":input.file,
        "engine":engine,"sha256":reviewed.digest,"license":license,"license_accepted":true});
    // Without an audit record the download must not start.
    if let Err(error) = audit(
        &app,
        &headers,
        "model.install",
        Some("__platform__"),
        details,
    )
    .await
    {
        finish(&app, id, Err("interrupted")).await;
        return Err(error);
    }
    let worker = app.clone();
    tokio::spawn(async move {
        let result = pull(&worker, id, &reviewed).await;
        finish(&worker, id, result).await;
    });
    let row = rows(&app, Some(id))
        .await?
        .pop()
        .ok_or_else(Error::backend)?;
    Ok((StatusCode::ACCEPTED, Json(row)))
}

/// Returns false when an administrator cancelled the download.
async fn progress(app: &Gateway, id: Uuid, completed: u64) -> Result<bool, &'static str> {
    let db = app.stores.pg.get().await.map_err(|_| "interrupted")?;
    db.execute(
        "UPDATE model_installs SET completed_bytes=LEAST($2,size_bytes),updated_at=now()
         WHERE id=$1 AND state='downloading'",
        &[&id, &i64::try_from(completed).unwrap_or(i64::MAX)],
    )
    .await
    .map(|n| n == 1)
    .map_err(|_| "interrupted")
}

async fn finish(app: &Gateway, id: Uuid, result: Result<(), &'static str>) {
    let state = if result.is_ok() {
        "installed"
    } else {
        "failed"
    };
    // Keep a cancellation. If the store is down, the next sweep releases the slot.
    if let Ok(db) = app.stores.pg.get().await {
        let _ = db
            .execute(
                "UPDATE model_installs SET state=$2,error=$3,updated_at=now(),
                   completed_bytes=CASE WHEN $2='installed' THEN size_bytes ELSE completed_bytes END
                 WHERE id=$1 AND state='downloading'",
                &[&id, &state, &result.err()],
            )
            .await;
    }
}

#[derive(Default)]
struct Layers {
    seen: BTreeSet<String>,
    done: u64,
    current: (String, u64),
}

impl Layers {
    /// Apply one engine status line. Returns true after the final success line.
    fn apply(&mut self, line: &[u8], approved: &BTreeSet<String>) -> Result<bool, &'static str> {
        let event = crate::worker_json::decode(line).ok_or("engine_error")?;
        if !event["error"].is_null() {
            // Engine messages are free text. Only the fixed words pass.
            let known = [
                "license_approval_required",
                "insufficient_disk",
                "hub_unavailable",
                "unexpected_content",
            ];
            let word = known.into_iter().find(|word| event["error"] == *word);
            return Err(word.unwrap_or("engine_error"));
        }
        if let Some(digest) = event["digest"].as_str() {
            let digest = digest.trim_start_matches("sha256:");
            let total = event["total"].as_u64().unwrap_or(0);
            if approved.contains(digest) {
                self.seen.insert(digest.to_owned());
            } else if total > fit::METADATA_BYTES {
                return Err("unexpected_content");
            }
            if self.current.0 != digest {
                self.done += self.current.1;
                self.current = (digest.to_owned(), 0);
            }
            let completed = event["completed"].as_u64().unwrap_or(0);
            self.current.1 = self.current.1.max(completed);
        }
        Ok(event["status"] == "success")
    }

    fn completed(&self) -> u64 {
        self.done.saturating_add(self.current.1)
    }
}

async fn pull(app: &Gateway, id: Uuid, reviewed: &Reviewed) -> Result<(), &'static str> {
    let request = app.http.post(&reviewed.url).json(&reviewed.body).send();
    let response = tokio::time::timeout(Duration::from_secs(50), request)
        .await
        .map_err(|_| "engine_unavailable")?
        .map_err(|_| "engine_unavailable")?;
    if !response.status().is_success() {
        return Err("engine_error");
    }
    let mut stream = response.bytes_stream();
    let mut tick = tokio::time::interval(HEARTBEAT);
    tick.set_missed_tick_behavior(MissedTickBehavior::Delay);
    let mut layers = Layers::default();
    let mut buffer = Vec::new();
    let mut active = Instant::now();
    loop {
        tokio::select! {
            _ = tick.tick() => {
                // Dropping the response stops the engine's download.
                if !progress(app, id, layers.completed()).await? {
                    return Err("interrupted");
                }
                if active.elapsed() > STALL {
                    return Err("engine_stalled");
                }
            }
            chunk = stream.next() => {
                let chunk = chunk.ok_or("engine_error")?.map_err(|_| "engine_error")?;
                active = Instant::now();
                buffer.extend_from_slice(&chunk);
                while let Some(end) = buffer.iter().position(|b| *b == b'\n') {
                    let line: Vec<u8> = buffer.drain(..=end).collect();
                    if line.trim_ascii().is_empty() {
                        continue;
                    }
                    if layers.apply(&line, &reviewed.approved)? {
                        return if layers.seen.is_superset(&reviewed.required) {
                            Ok(())
                        } else {
                            Err("unexpected_content")
                        };
                    }
                }
                if buffer.len() > LINE_BYTES {
                    return Err("engine_error");
                }
            }
        }
    }
}

async fn rows(app: &Gateway, only: Option<Uuid>) -> Result<Vec<Value>, Error> {
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    sweep(&db).await?;
    Ok(db
        .query(
            "SELECT jsonb_build_object('id',id,'engine',engine,'repository',repository,'file',file,'sha256',sha256,
               'license',license,'size_bytes',size_bytes,'completed_bytes',completed_bytes,
               'state',state,'error',error,
               'created_at',to_char(created_at AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'),
               'updated_at',to_char(updated_at AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'))
             FROM model_installs WHERE $1::uuid IS NULL OR id=$1
             ORDER BY created_at DESC,id LIMIT 50",
            &[&only],
        )
        .await
        .map_err(|_| Error::backend())?
        .iter()
        .map(|row| row.get(0))
        .collect())
}

pub(super) async fn list(
    State(app): State<Gateway>,
    headers: HeaderMap,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    Ok(Json(json!({"installs":rows(&app, None).await?})))
}

pub(super) async fn cancel(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Result<StatusCode, Error> {
    app.admin(&headers)?;
    let id = Uuid::parse_str(&id).map_err(|_| Error::invalid())?;
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    let changed = db
        .execute(
            "UPDATE model_installs SET state='cancelled',updated_at=now()
             WHERE id=$1 AND state='downloading'",
            &[&id],
        )
        .await
        .map_err(|_| Error::backend())?;
    drop(db);
    if changed == 0 {
        return Err(Error::new(
            StatusCode::NOT_FOUND,
            "MODEL_INSTALL_NOT_FOUND",
            "No running download has this ID",
        ));
    }
    audit(
        &app,
        &headers,
        "model.install_cancel",
        Some("__platform__"),
        json!({"install_id":id.to_string()}),
    )
    .await?;
    Ok(StatusCode::NO_CONTENT)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_reviewed_layers_may_be_large() {
        let approved: BTreeSet<_> = ["good".to_owned()].into();
        let mut layers = Layers::default();
        let line = |digest: &str, total: u64, completed: u64| {
            json!({"status":"pulling","digest":format!("sha256:{digest}"),
                "total":total,"completed":completed})
            .to_string()
            .into_bytes()
        };
        for (total, completed) in [(1 << 34, 5), (1 << 34, 9)] {
            assert_eq!(
                layers.apply(&line("good", total, completed), &approved),
                Ok(false)
            );
        }
        assert_eq!(
            layers.apply(&line("template", 100, 1), &approved),
            Ok(false)
        );
        assert_eq!(layers.completed(), 10);
        assert_eq!(
            layers.apply(br#"{"status":"success"}"#, &approved),
            Ok(true)
        );
        assert!(layers.seen.contains("good"));
        assert_eq!(
            layers.apply(&line("other", 1 << 30, 0), &approved),
            Err("unexpected_content")
        );
        assert_eq!(
            layers.apply(br#"{"error":"insufficient_disk"}"#, &approved),
            Err("insufficient_disk")
        );
        for bad in [&br#"{"error":"x"}"#[..], b"not json"] {
            assert_eq!(layers.apply(bad, &approved), Err("engine_error"));
        }
    }
}
