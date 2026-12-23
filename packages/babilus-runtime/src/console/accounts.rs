//! Sign-in, sign-out, password changes and one-time account setup.
use super::{
    Console, Session, accept_json, cookie, csrf_token, find, session_token, settings, valid_token,
};
use crate::{Error, Gateway, now, platform::audit_as};
use axum::{
    Extension, Json, Router,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode, header},
    response::{IntoResponse, Response},
    routing::{post, put},
};
use babilus_core::identity::{
    PasswordIssue, Token, Totp, check_new_password, hash_password, token_digest, valid_username,
    verify_password,
};
use babilus_jobs::Context;
use base64::{Engine, engine::general_purpose::STANDARD};
use deadpool_postgres::GenericClient;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{net::IpAddr, time::Duration};
use tokio::time::timeout;
use uuid::Uuid;

/// Attempts per five minutes. The window is fixed, so further attempts never extend a delay.
const WINDOW: i64 = 300;
const PER_USER: i64 = 10;
const PER_ADDRESS: i64 = 60;

type Body<T> = Result<Json<T>, JsonRejection>;

pub(super) fn routes() -> Router<Gateway> {
    Router::new()
        .route(
            "/v1/console/session",
            post(sign_in).get(current).delete(sign_out),
        )
        .route("/v1/console/password", put(change_password))
        .route("/v1/console/setup", post(start_setup))
        .route("/v1/console/setup/complete", post(complete_setup))
}

fn context(user: &str) -> Context<'_> {
    Context("console_users", user, "totp")
}

pub(super) fn seal(console: &Console, user: Uuid, totp: &Totp) -> Result<Vec<u8>, Error> {
    console
        .keys
        .encrypt(&context(&user.to_string()), &STANDARD.encode(totp.secret()))
        .map_err(|_| Error::auth())
}

fn unseal(console: &Console, user: Uuid, version: &str, sealed: &[u8]) -> Result<Totp, Error> {
    console
        .keys
        .decrypt(&context(&user.to_string()), version, sealed)
        .ok()
        .and_then(|text| STANDARD.decode(text).ok())
        .and_then(|secret| Totp::from_secret(&secret))
        .ok_or_else(Error::auth)
}

fn invalid_credentials() -> Error {
    Error::new(
        StatusCode::UNAUTHORIZED,
        "INVALID_CREDENTIALS",
        "Sign-in failed",
    )
}

fn invalid_setup() -> Error {
    Error::new(
        StatusCode::UNAUTHORIZED,
        "INVALID_SETUP_TOKEN",
        "Ask an administrator for a new setup link",
    )
}

/// Without a session, the browser's Origin header is the only proof of where a form came from.
fn check_origin(app: &Gateway, headers: &HeaderMap) -> Result<(), Error> {
    let mut sent = headers.get_all(header::ORIGIN).iter();
    let known = sent
        .next()
        .and_then(|v| v.to_str().ok())
        .is_some_and(|v| settings(app).is_ok_and(|c| c.origins.iter().any(|o| o == v)));
    if known && sent.next().is_none() {
        Ok(())
    } else {
        Err(Error::new(
            StatusCode::FORBIDDEN,
            "ORIGIN_REJECTED",
            "Request did not come from the console",
        ))
    }
}

/// The console proxy must overwrite X-Real-IP. Only that proxy can reach this listener.
fn address(headers: &HeaderMap) -> String {
    headers
        .get("x-real-ip")
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.trim().parse::<IpAddr>().ok())
        .map_or_else(|| "unknown".into(), |ip| ip.to_canonical().to_string())
}

/// Count before checking, so parallel requests cannot pass together.
async fn limit(app: &Gateway, kind: &str, subject: &str, allowed: i64) -> Result<(), Error> {
    let key = format!("console:attempts:{kind}:{subject}");
    let mut redis = app.stores.redis.clone();
    let (count, ttl): (i64, i64) = redis::pipe()
        .atomic()
        .cmd("SET")
        .arg(&key)
        .arg(0)
        .arg("EX")
        .arg(WINDOW)
        .arg("NX")
        .ignore()
        .cmd("INCR")
        .arg(&key)
        .cmd("TTL")
        .arg(&key)
        .query_async(&mut redis)
        .await
        .map_err(|_| Error::auth())?;
    if count <= allowed {
        return Ok(());
    }
    Err(Error {
        retry_after: Some(ttl.max(1) as u64),
        ..Error::new(
            StatusCode::TOO_MANY_REQUESTS,
            "SIGN_IN_LIMITED",
            "Too many attempts. Try again later",
        )
    })
}

/// A success clears only the user's own counter. The database already holds the result.
async fn forgive(app: &Gateway, kind: &str, subject: &str) {
    let mut redis = app.stores.redis.clone();
    let _: Result<(), _> = redis::cmd("DEL")
        .arg(format!("console:attempts:{kind}:{subject}"))
        .query_async(&mut redis)
        .await;
}

/// Keep Argon2 off the async thread. The permit stays with the work if the client disconnects.
async fn hashing<T: Send + 'static>(
    app: &Gateway,
    work: impl FnOnce() -> T + Send + 'static,
) -> Result<T, Error> {
    let slots = settings(app)?.hashing.clone();
    let permit = timeout(Duration::from_secs(5), slots.acquire_owned())
        .await
        .map_err(|_| Error::auth())?
        .map_err(|_| Error::auth())?;
    tokio::task::spawn_blocking(move || {
        let _permit = permit;
        work()
    })
    .await
    .map_err(|_| Error::auth())
}

struct Account {
    id: Uuid,
    username: String,
    password_hash: String,
    totp_secret: Vec<u8>,
    key_version: String,
    last_step: Option<i64>,
}

async fn active(app: &Gateway, username: &str) -> Result<Option<Account>, Error> {
    let db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let row = db
        .query_opt(
            "SELECT id,username,password_hash,totp_secret,totp_key_version,totp_last_step
             FROM console_users
             WHERE username=$1 AND password_hash IS NOT NULL AND disabled_at IS NULL",
            &[&username],
        )
        .await
        .map_err(|_| Error::auth())?;
    Ok(row.map(|row| Account {
        id: row.get(0),
        username: row.get(1),
        password_hash: row.get(2),
        totp_secret: row.get(3),
        key_version: row.get(4),
        last_step: row.get(5),
    }))
}

/// Check both factors and return the time step to save. Unknown users cost the same hash.
async fn check_factors(
    app: &Gateway,
    account: Option<&Account>,
    password: String,
    code: &str,
) -> Result<Option<i64>, Error> {
    let stored = account.map(|a| a.password_hash.clone());
    let matches = hashing(app, move || verify_password(stored.as_deref(), &password)).await?;
    let Some(account) = account.filter(|_| matches) else {
        return Ok(None);
    };
    let totp = unseal(
        settings(app)?,
        account.id,
        &account.key_version,
        &account.totp_secret,
    )?;
    Ok(totp
        .verify(code, now(), account.last_step.map(|n| n as u64))
        .map(|n| n as i64))
}

/// Save the used step. Zero rows mean that a parallel request used the code or changed the user.
async fn use_step(
    db: &impl GenericClient,
    account: &Account,
    step: i64,
    signed_in: bool,
) -> Result<bool, Error> {
    db.execute(
        "UPDATE console_users SET totp_last_step=$2,
            last_sign_in_at=CASE WHEN $4 THEN now() ELSE last_sign_in_at END
         WHERE id=$1 AND coalesce(totp_last_step,-1)<$2 AND password_hash=$3
           AND disabled_at IS NULL",
        &[&account.id, &step, &account.password_hash, &signed_in],
    )
    .await
    .map(|n| n == 1)
    .map_err(|_| Error::auth())
}

async fn refuse(app: &Gateway, actor: &str, action: &str, details: Value) -> Result<Error, Error> {
    let db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    audit_as(&db, actor, action, None, details)
        .await
        .map_err(|_| Error::auth())?;
    Ok(invalid_credentials())
}

fn valid_code(code: &str) -> bool {
    code.len() == 6 && code.bytes().all(|b| b.is_ascii_digit())
}

fn valid_password_input(password: &str) -> bool {
    (1..=256).contains(&password.chars().count())
}

fn accept_new_password(username: &str, password: &str) -> Result<(), Error> {
    check_new_password(username, password).map_err(|issue| match issue {
        PasswordIssue::Length => Error::invalid(),
        PasswordIssue::Guessable => Error::new(
            StatusCode::UNPROCESSABLE_ENTITY,
            "PASSWORD_REJECTED",
            "Choose a password that is harder to guess",
        ),
    })
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SignIn {
    username: String,
    password: String,
    code: String,
}

async fn sign_in(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Body<SignIn>,
) -> Result<Response, Error> {
    check_origin(&app, &headers)?;
    let SignIn {
        username,
        password,
        code,
    } = accept_json(body)?;
    if !valid_username(&username) || !valid_password_input(&password) || !valid_code(&code) {
        return Err(Error::invalid());
    }
    let address = address(&headers);
    limit(&app, "address", &address, PER_ADDRESS).await?;
    limit(&app, "user", &username, PER_USER).await?;

    let account = active(&app, &username).await?;
    let step = check_factors(&app, account.as_ref(), password, &code).await?;
    let client = format!("client:{address}");
    let refused = "console.sign_in.refused";
    let (Some(account), Some(step)) = (&account, step) else {
        // People type passwords into the wrong field. Record only names that exist.
        let details = account
            .as_ref()
            .map_or_else(|| json!({}), |a| json!({"username":a.username}));
        return Err(refuse(&app, &client, refused, details).await?);
    };

    let token = Token::generate().map_err(|_| Error::auth())?;
    let mut db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let tx = db.transaction().await.map_err(|_| Error::auth())?;
    if !use_step(&tx, account, step, true).await? {
        tx.rollback().await.map_err(|_| Error::auth())?;
        drop(db);
        let details = json!({"username":account.username});
        return Err(refuse(&app, &client, refused, details).await?);
    }
    let previous = session_token(&headers).map(|t| token_digest(t).to_vec());
    tx.execute(
        "DELETE FROM console_sessions WHERE expires_at<=now()
            OR last_seen_at<=now()-interval '30 minutes' OR token_digest=$1",
        &[&previous],
    )
    .await
    .map_err(|_| Error::auth())?;
    tx.execute(
        "INSERT INTO console_sessions(token_digest,user_id,expires_at)
         VALUES ($1,$2,now()+interval '12 hours')",
        &[&token.digest().as_slice(), &account.id],
    )
    .await
    .map_err(|_| Error::auth())?;
    audit_as(
        &tx,
        &format!("user:{}", account.username),
        "console.sign_in",
        None,
        json!({"address":address}),
    )
    .await
    .map_err(|_| Error::auth())?;
    let mut document = find(&tx, &token.digest())
        .await?
        .ok_or_else(Error::auth)?
        .document;
    tx.commit().await.map_err(|_| Error::auth())?;
    forgive(&app, "user", &username).await;
    document["csrf_token"] = csrf_token(token.expose()).into();
    Ok((
        StatusCode::CREATED,
        cookie(token.expose(), false),
        Json(document),
    )
        .into_response())
}

async fn current(Extension(session): Extension<Session>) -> Json<Value> {
    Json(session.document)
}

async fn sign_out(
    State(app): State<Gateway>,
    Extension(session): Extension<Session>,
) -> Result<Response, Error> {
    let db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    db.execute(
        "DELETE FROM console_sessions WHERE token_digest=$1",
        &[&session.digest.as_slice()],
    )
    .await
    .map_err(|_| Error::auth())?;
    let actor = format!("user:{}", session.username);
    audit_as(&db, &actor, "console.sign_out", None, json!({}))
        .await
        .map_err(|_| Error::auth())?;
    Ok((StatusCode::NO_CONTENT, cookie("", true)).into_response())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PasswordChange {
    current_password: String,
    new_password: String,
    code: String,
}

async fn change_password(
    State(app): State<Gateway>,
    Extension(session): Extension<Session>,
    body: Body<PasswordChange>,
) -> Result<StatusCode, Error> {
    let body = accept_json(body)?;
    if !valid_password_input(&body.current_password) || !valid_code(&body.code) {
        return Err(Error::invalid());
    }
    accept_new_password(&session.username, &body.new_password)?;
    let subject = session.user_id.to_string();
    limit(&app, "password", &subject, PER_USER).await?;

    let actor = format!("user:{}", session.username);
    let refused = "console.password.refused";
    let account = active(&app, &session.username).await?;
    let step = check_factors(&app, account.as_ref(), body.current_password, &body.code).await?;
    let (Some(account), Some(step)) = (account, step) else {
        return Err(refuse(&app, &actor, refused, json!({})).await?);
    };
    let hash = new_hash(&app, body.new_password).await?;
    let mut db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let tx = db.transaction().await.map_err(|_| Error::auth())?;
    if !use_step(&tx, &account, step, false).await? {
        tx.rollback().await.map_err(|_| Error::auth())?;
        drop(db);
        return Err(refuse(&app, &actor, refused, json!({})).await?);
    }
    tx.execute(
        "UPDATE console_users SET password_hash=$2 WHERE id=$1",
        &[&account.id, &hash],
    )
    .await
    .map_err(|_| Error::auth())?;
    let revoked = tx
        .execute(
            "DELETE FROM console_sessions WHERE user_id=$1 AND token_digest<>$2",
            &[&account.id, &session.digest.as_slice()],
        )
        .await
        .map_err(|_| Error::auth())?;
    audit_as(
        &tx,
        &actor,
        "console.password.change",
        None,
        json!({"revoked_sessions":revoked}),
    )
    .await
    .map_err(|_| Error::auth())?;
    tx.commit().await.map_err(|_| Error::auth())?;
    forgive(&app, "password", &subject).await;
    Ok(StatusCode::NO_CONTENT)
}

async fn new_hash(app: &Gateway, password: String) -> Result<String, Error> {
    hashing(app, move || hash_password(&password))
        .await?
        .map_err(|_| Error::auth())
}

struct Enrollment {
    id: Uuid,
    username: String,
    totp: Totp,
    expires_at: String,
}

async fn enrollment(app: &Gateway, headers: &HeaderMap, token: &str) -> Result<Enrollment, Error> {
    if !valid_token(token) {
        return Err(Error::invalid());
    }
    limit(app, "address", &address(headers), PER_ADDRESS).await?;
    let db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let row = db
        .query_opt(
            r#"SELECT id,username,totp_secret,totp_key_version,
                 to_char(setup_expires_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"')
               FROM console_users
               WHERE setup_digest=$1 AND setup_expires_at>now() AND disabled_at IS NULL"#,
            &[&token_digest(token).as_slice()],
        )
        .await
        .map_err(|_| Error::auth())?
        .ok_or_else(invalid_setup)?;
    let id = row.get(0);
    Ok(Enrollment {
        id,
        username: row.get(1),
        totp: unseal(settings(app)?, id, row.get(3), row.get(2))?,
        expires_at: row.get(4),
    })
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SetupStart {
    setup_token: String,
}

async fn start_setup(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Body<SetupStart>,
) -> Result<Json<Value>, Error> {
    check_origin(&app, &headers)?;
    let body = accept_json(body)?;
    let pending = enrollment(&app, &headers, &body.setup_token).await?;
    Ok(Json(json!({
        "username":pending.username,
        "totp_secret":pending.totp.base32(),
        "otpauth_uri":pending.totp.uri(&pending.username),
        "expires_at":pending.expires_at,
    })))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SetupComplete {
    setup_token: String,
    password: String,
    code: String,
}

async fn complete_setup(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Body<SetupComplete>,
) -> Result<StatusCode, Error> {
    check_origin(&app, &headers)?;
    let body = accept_json(body)?;
    if !valid_code(&body.code) {
        return Err(Error::invalid());
    }
    let pending = enrollment(&app, &headers, &body.setup_token).await?;
    accept_new_password(&pending.username, &body.password)?;
    let step = pending
        .totp
        .verify(&body.code, now(), None)
        .ok_or_else(invalid_credentials)? as i64;
    let hash = new_hash(&app, body.password).await?;
    let mut db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let tx = db.transaction().await.map_err(|_| Error::auth())?;
    let used = tx
        .execute(
            "UPDATE console_users SET password_hash=$3,totp_last_step=$4,
                setup_digest=NULL,setup_expires_at=NULL
             WHERE id=$1 AND setup_digest=$2 AND setup_expires_at>now() AND disabled_at IS NULL",
            &[
                &pending.id,
                &token_digest(&body.setup_token).as_slice(),
                &hash,
                &step,
            ],
        )
        .await
        .map_err(|_| Error::auth())?;
    if used != 1 {
        return Err(invalid_setup());
    }
    let actor = format!("user:{}", pending.username);
    audit_as(&tx, &actor, "console.setup.complete", None, json!({}))
        .await
        .map_err(|_| Error::auth())?;
    tx.commit().await.map_err(|_| Error::auth())?;
    Ok(StatusCode::NO_CONTENT)
}
