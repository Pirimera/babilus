use super::*;

#[derive(Deserialize)]
pub(super) struct Retry {
    callback_secret: Option<String>,
}

async fn reuse(tx: &Transaction<'_>, keys: &Keyring, ctx: &Context<'_>) -> Result<(), Error> {
    // Lock before checking the clock so waiting does not extend the retry window.
    let saved=tx.query_opt("WITH locked AS MATERIALIZED (
            SELECT job_id,expires_at FROM job_callback_secrets WHERE job_id=$1 FOR UPDATE
        ) UPDATE job_callback_secrets s SET expires_at=NULL FROM locked
          WHERE s.job_id=locked.job_id AND (locked.expires_at IS NULL OR locked.expires_at>clock_timestamp())
          RETURNING s.key_version,s.ciphertext",&[&ctx.0]).await.map_err(|_|backend())?
        .ok_or_else(||Error::new(StatusCode::CONFLICT,"CALLBACK_SECRET_EXPIRED","Callback secret no longer available. Pass callback_secret in the request body to requeue this job"))?;
    keys.decrypt(ctx, saved.get("key_version"), saved.get("ciphertext"))
        .map_err(|_| bad_key())?;
    Ok(())
}

pub(super) async fn requeue(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(id): Path<String>,
    body: Result<Option<Json<Option<Retry>>>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let replacement = body
        .map_err(|_| Error::invalid())?
        .and_then(|Json(v)| v)
        .and_then(|r| r.callback_secret);
    let mut db = app.stores.pg.get().await.map_err(|_| backend())?;
    let tx = db.transaction().await.map_err(|_| backend())?;
    let existing = tx
        .query_opt(
            "SELECT tenant_id,job_type,callback_url,status FROM jobs WHERE id=$1 FOR UPDATE",
            &[&id],
        )
        .await
        .map_err(|_| backend())?
        .ok_or_else(missing)?;
    let tenant: &str = existing.get("tenant_id");
    let kind: &str = existing.get("job_type");
    validation::available(kind)?;
    if existing.get::<_, &str>("status") != "failed" {
        return Err(Error::new(
            StatusCode::CONFLICT,
            "JOB_NOT_REQUEUEABLE",
            "Only failed jobs can be requeued",
        ));
    }
    validation::republishable(&app, &tx, tenant, kind).await?;
    let mut replaced = false;
    if let Some(url) = existing
        .get::<_, Option<&str>>("callback_url")
        .filter(|s| !s.is_empty())
    {
        let ctx = Context(&id, tenant, url);
        if let Some(secret) = replacement {
            validation::secret(&secret)?;
            admission::save(&tx, &app.job_keys, &ctx, &secret).await?;
            replaced = true;
        } else {
            reuse(&tx, &app.job_keys, &ctx).await?;
        }
    }
    // This request is the review of a job held by a revoked secret. The record itself must
    // still allow the job when it is claimed.
    let row=tx.query_one("UPDATE jobs SET status='queued',queued_at=now(),error_message=NULL,
        access_secret_id=CASE WHEN EXISTS(SELECT FROM app_access_secrets s
            WHERE s.id=jobs.access_secret_id AND s.revoked_at IS NOT NULL) THEN NULL ELSE access_secret_id END,
        run_id=gen_random_uuid(),retry_cloud_tokens=0,result_json=NULL,started_at=NULL,completed_at=NULL,
        lease_id=NULL,lease_expires_at=NULL,attempts=0 WHERE id=$1 AND status='failed'
        RETURNING id,tenant_id,job_type,status,result_json,error_message",&[&id]).await.map_err(|_|backend())?;
    platform::audit_on(
        &tx,
        &headers,
        "job.requeue",
        Some(tenant),
        json!({"job_id":id,"job_type":kind,"callback_secret_replaced":replaced}),
    )
    .await?;
    tx.commit().await.map_err(|_| backend())?;
    drop(db);
    let _ = publish(&app, &id, tenant).await;
    Ok(Json(view(&row)))
}
