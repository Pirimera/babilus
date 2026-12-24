use super::*;

pub(super) async fn save(
    tx: &Transaction<'_>,
    keys: &Keyring,
    ctx: &Context<'_>,
    secret: &str,
) -> Result<(), Error> {
    let encrypted = keys.encrypt(ctx, secret).map_err(|_| bad_key())?;
    tx.execute(
        "INSERT INTO job_callback_secrets(job_id,key_version,ciphertext)
        VALUES ($1,$2,$3) ON CONFLICT(job_id) DO UPDATE SET key_version=EXCLUDED.key_version,
        ciphertext=EXCLUDED.ciphertext,expires_at=NULL",
        &[&ctx.0, &keys.active(), &encrypted],
    )
    .await
    .map_err(|_| backend())?;
    Ok(())
}

fn replay(
    row: &Row,
    keys: &Keyring,
    body: &validation::Submission,
    digest: &[u8],
) -> Result<(), Error> {
    let conflict = || {
        Error::new(
            StatusCode::CONFLICT,
            "IDEMPOTENCY_CONFLICT",
            "Idempotency key already used for another request",
        )
    };
    let original: Option<&[u8]> = row.get("request_digest");
    let url: Option<&str> = row.get("callback_url");
    if original != Some(digest) || url != Some(&body.callback_url) {
        return Err(conflict());
    }
    let ctx = Context(row.get("id"), &body.tenant_id, &body.callback_url);
    let version = row
        .get::<_, Option<&str>>("admission_key_version")
        .ok_or_else(conflict)?;
    let mac = row
        .get::<_, Option<&[u8]>>("callback_secret_mac")
        .ok_or_else(conflict)?;
    if !keys
        .verify(&ctx, digest, &body.callback_secret, version, mac)
        .map_err(|_| bad_key())?
    {
        return Err(conflict());
    }
    Ok(())
}

pub(super) async fn submit(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<validation::Submission>, JsonRejection>,
) -> Result<(StatusCode, Json<Value>), Error> {
    let policy = app.stores.authenticate_app(&headers).await?;
    let Json(body) = body.map_err(|_| Error::invalid())?;
    body.validate(&app, &policy).await?;
    let kind = body.job_type.trim();
    let payload = body.payload();
    let digest = body
        .idempotency_key
        .as_ref()
        .map(|_| babilus_jobs::request_digest(kind, &body.priority, &payload));
    let id = format!("job_{:.12}", uuid::Uuid::new_v4().simple().to_string());
    let ctx = Context(&id, &body.tenant_id, &body.callback_url);
    let keys = &app.job_keys;
    let mac = digest
        .as_ref()
        .map(|d| keys.mac(&ctx, d, &body.callback_secret));
    let version = digest.as_ref().map(|_| keys.active());
    let (access, secret) = (access::id(&policy), access::secret_id(&policy));
    // Each owner has its own idempotency column and unique index.
    let (tenant_key, access_key) = match access {
        None => (body.idempotency_key.as_deref(), None),
        Some(_) => (None, body.idempotency_key.as_deref()),
    };
    let mut db = app.stores.pg.get().await.map_err(|_| backend())?;
    let tx = db.transaction().await.map_err(|_| backend())?;
    let created = tx
        .query_opt(
            "INSERT INTO jobs(id,tenant_id,job_type,priority,payload_json,callback_url,
        idempotency_key,request_digest,callback_secret_mac,admission_key_version,
        access_id,access_secret_id,access_idempotency_key)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11::text::uuid,$12::text::uuid,$13)
        ON CONFLICT DO NOTHING RETURNING id,status",
            &[
                &id,
                &body.tenant_id,
                &kind,
                &body.priority,
                &payload,
                &body.callback_url,
                &tenant_key,
                &digest,
                &mac,
                &version,
                &access,
                &secret,
                &access_key,
            ],
        )
        .await
        .map_err(|_| backend())?;
    let inserted = created.is_some();
    let row = if let Some(row) = created {
        save(&tx, keys, &ctx, &body.callback_secret).await?;
        if kind == "capability.run" {
            crate::capabilities::pin(&tx, &body.tenant_id, &id, &payload).await?;
        }
        row
    } else {
        // New statement observes the concurrent winner after the unique-index wait.
        let existing=tx.query_one("SELECT id,status,request_digest,callback_url,admission_key_version,callback_secret_mac
            FROM jobs WHERE tenant_id=$1 AND access_id IS NOT DISTINCT FROM $4::text::uuid
              AND (idempotency_key=$2 OR access_idempotency_key=$3)",&[&body.tenant_id,&tenant_key,&access_key,&access]).await.map_err(|_|backend())?;
        replay(
            &existing,
            keys,
            &body,
            digest.as_deref().ok_or_else(backend)?,
        )?;
        existing
    };
    tx.commit().await.map_err(|_| backend())?;
    drop(db);
    if inserted {
        let _ = publish(&app, &id, &body.tenant_id).await;
    }
    Ok((
        StatusCode::ACCEPTED,
        Json(
            json!({"job_id":row.get::<_,&str>("id"),"status":row.get::<_,&str>("status"),"estimated_wait_seconds":30}),
        ),
    ))
}
