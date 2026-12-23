//! User management for administrators and the server command that creates the first one.
use super::{Session, USER, accept_json, accounts::seal, settings};
use crate::{Error, Gateway, StartupError, platform::audit_as};
use axum::{
    Extension, Json, Router,
    extract::{Path, State, rejection::JsonRejection},
    http::StatusCode,
    routing::{delete, get, patch, post},
};
use babilus_core::identity::{Role, Token, Totp, valid_username};
use deadpool_postgres::{GenericClient, Transaction};
use serde::Deserialize;
use serde_json::{Value, json};
use uuid::Uuid;

pub(super) fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/console/users", get(list).post(create))
        .route("/v1/console/users/{user_id}", patch(update))
        .route("/v1/console/users/{user_id}/reset", post(reset))
        .route("/v1/console/users/{user_id}/sessions", delete(revoke))
}

fn not_found() -> Error {
    Error::new(StatusCode::NOT_FOUND, "USER_NOT_FOUND", "User not found")
}

struct Target {
    id: Uuid,
    username: String,
    role: Role,
    disabled: bool,
    has_password: bool,
}

/// Every change takes the same lock, so two administrators cannot remove each other.
async fn lock(tx: &Transaction<'_>) -> Result<(), Error> {
    tx.execute(
        "SELECT pg_advisory_xact_lock(hashtext('console_users'))",
        &[],
    )
    .await
    .map(|_| ())
    .map_err(|_| Error::auth())
}

/// `column` is a fixed name from this file.
async fn target(
    tx: &Transaction<'_>,
    column: &str,
    value: &(dyn tokio_postgres::types::ToSql + Sync),
) -> Result<Option<Target>, Error> {
    let row = tx
        .query_opt(
            &format!(
                "SELECT id,username,role,disabled_at IS NOT NULL,password_hash IS NOT NULL
                 FROM console_users WHERE {column}=$1 FOR UPDATE"
            ),
            &[value],
        )
        .await
        .map_err(|_| Error::auth())?;
    row.map(|row| {
        Ok(Target {
            id: row.get(0),
            username: row.get(1),
            role: Role::parse(row.get(2)).ok_or_else(Error::auth)?,
            disabled: row.get(3),
            has_password: row.get(4),
        })
    })
    .transpose()
}

async fn by_id(tx: &Transaction<'_>, raw: &str) -> Result<Target, Error> {
    let id = Uuid::parse_str(raw).map_err(|_| not_found())?;
    target(tx, "id", &id).await?.ok_or_else(not_found)
}

async fn keep_an_admin(tx: &Transaction<'_>, user: &Target) -> Result<(), Error> {
    if user.role != Role::Admin || user.disabled || !user.has_password {
        return Ok(());
    }
    let others: bool = tx
        .query_one(
            "SELECT EXISTS(SELECT FROM console_users WHERE role='admin' AND id<>$1
                AND password_hash IS NOT NULL AND disabled_at IS NULL)",
            &[&user.id],
        )
        .await
        .map_err(|_| Error::auth())?
        .get(0);
    if others {
        Ok(())
    } else {
        Err(Error::new(
            StatusCode::CONFLICT,
            "LAST_ADMIN",
            "At least one active administrator must remain",
        ))
    }
}

async fn end_sessions(db: &impl GenericClient, user: Uuid) -> Result<u64, Error> {
    db.execute("DELETE FROM console_sessions WHERE user_id=$1", &[&user])
        .await
        .map_err(|_| Error::auth())
}

async fn document(db: &impl GenericClient, user: Uuid) -> Result<Value, Error> {
    let sql = format!("SELECT {USER} FROM console_users u WHERE u.id=$1");
    db.query_one(&sql, &[&user])
        .await
        .map(|row| row.get(0))
        .map_err(|_| Error::auth())
}

async fn audit(
    tx: &Transaction<'_>,
    actor: &str,
    action: &str,
    details: Value,
) -> Result<(), Error> {
    audit_as(tx, actor, action, None, details)
        .await
        .map_err(|_| Error::auth())
}

struct Issued {
    user: Uuid,
    token: Token,
    expires_at: String,
}

impl Issued {
    async fn json(&self, tx: &Transaction<'_>) -> Result<Json<Value>, Error> {
        Ok(Json(json!({
            "user":document(tx, self.user).await?,
            "setup_token":self.token.expose(),
            "expires_at":self.expires_at,
        })))
    }
}

/// Write a new TOTP secret and setup token, then record who asked for them.
async fn issue(
    app: &Gateway,
    tx: &Transaction<'_>,
    actor: &str,
    existing: Option<&Target>,
    username: &str,
    role: Role,
) -> Result<Issued, Error> {
    let console = settings(app)?;
    let user = existing.map_or_else(Uuid::new_v4, |t| t.id);
    let token = Token::generate().map_err(|_| Error::auth())?;
    let totp = Totp::generate().map_err(|_| Error::auth())?;
    let secret = seal(console, user, &totp)?;
    let (action, sql) = if existing.is_some() {
        (
            "console.user.reset",
            "UPDATE console_users SET password_hash=NULL,totp_secret=$4,totp_key_version=$5,
                totp_last_step=NULL,setup_digest=$6,setup_expires_at=now()+interval '24 hours'
             WHERE id=$1 AND username=$2 AND role=$3",
        )
    } else {
        (
            "console.user.create",
            "INSERT INTO console_users
                (id,username,role,totp_secret,totp_key_version,setup_digest,setup_expires_at)
             VALUES ($1,$2,$3,$4,$5,$6,now()+interval '24 hours')",
        )
    };
    let expires_at = tx
        .query_one(
            &format!(
                r#"{sql} RETURNING
                   to_char(setup_expires_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"')"#
            ),
            &[
                &user,
                &username,
                &role.name(),
                &secret,
                &console.keys.active(),
                &token.digest().as_slice(),
            ],
        )
        .await
        .map_err(|_| Error::auth())?
        .get(0);
    end_sessions(tx, user).await?;
    let details = json!({"user_id":user.to_string(),"username":username,"role":role.name()});
    audit(tx, actor, action, details).await?;
    Ok(Issued {
        user,
        token,
        expires_at,
    })
}

fn by(session: &Session) -> String {
    format!("user:{}", session.username)
}

async fn list(State(app): State<Gateway>) -> Result<Json<Value>, Error> {
    let db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let sql =
        format!("SELECT coalesce(jsonb_agg({USER} ORDER BY u.username),'[]') FROM console_users u");
    let users: Value = db
        .query_one(&sql, &[])
        .await
        .map_err(|_| Error::auth())?
        .get(0);
    Ok(Json(json!({"users":users})))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct NewUser {
    username: String,
    role: String,
}

async fn create(
    State(app): State<Gateway>,
    Extension(session): Extension<Session>,
    body: Result<Json<NewUser>, JsonRejection>,
) -> Result<(StatusCode, Json<Value>), Error> {
    let body = accept_json(body)?;
    let role = Role::parse(&body.role).ok_or_else(Error::invalid)?;
    if !valid_username(&body.username) {
        return Err(Error::invalid());
    }
    let mut db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let tx = db.transaction().await.map_err(|_| Error::auth())?;
    lock(&tx).await?;
    if target(&tx, "username", &body.username).await?.is_some() {
        return Err(Error::new(
            StatusCode::CONFLICT,
            "USERNAME_TAKEN",
            "Username is already in use",
        ));
    }
    let issued = issue(&app, &tx, &by(&session), None, &body.username, role).await?;
    let result = issued.json(&tx).await?;
    tx.commit().await.map_err(|_| Error::auth())?;
    Ok((StatusCode::CREATED, result))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Change {
    role: Option<String>,
    disabled: Option<bool>,
}

async fn update(
    State(app): State<Gateway>,
    Extension(session): Extension<Session>,
    Path(user_id): Path<String>,
    body: Result<Json<Change>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    let body = accept_json(body)?;
    if body.role.is_none() && body.disabled.is_none() {
        return Err(Error::invalid());
    }
    let role = body
        .role
        .map(|name| Role::parse(&name).ok_or_else(Error::invalid))
        .transpose()?;
    let mut db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let tx = db.transaction().await.map_err(|_| Error::auth())?;
    lock(&tx).await?;
    let user = by_id(&tx, &user_id).await?;
    let role = role.unwrap_or(user.role);
    let disabled = body.disabled.unwrap_or(user.disabled);
    if role != user.role || disabled != user.disabled {
        if role != Role::Admin || disabled {
            keep_an_admin(&tx, &user).await?;
        }
        tx.execute(
            "UPDATE console_users SET role=$2,
                disabled_at=CASE WHEN $3 THEN coalesce(disabled_at,now()) END WHERE id=$1",
            &[&user.id, &role.name(), &disabled],
        )
        .await
        .map_err(|_| Error::auth())?;
        if disabled {
            end_sessions(&tx, user.id).await?;
        }
        let details = json!({"user_id":user.id.to_string(),"username":user.username,
            "role":{"from":user.role.name(),"to":role.name()},
            "disabled":{"from":user.disabled,"to":disabled}});
        audit(&tx, &by(&session), "console.user.update", details).await?;
    }
    let result = document(&tx, user.id).await?;
    tx.commit().await.map_err(|_| Error::auth())?;
    Ok(Json(result))
}

async fn reset(
    State(app): State<Gateway>,
    Extension(session): Extension<Session>,
    Path(user_id): Path<String>,
) -> Result<(StatusCode, Json<Value>), Error> {
    let mut db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let tx = db.transaction().await.map_err(|_| Error::auth())?;
    lock(&tx).await?;
    let user = by_id(&tx, &user_id).await?;
    keep_an_admin(&tx, &user).await?;
    let actor = by(&session);
    let issued = issue(&app, &tx, &actor, Some(&user), &user.username, user.role).await?;
    let result = issued.json(&tx).await?;
    tx.commit().await.map_err(|_| Error::auth())?;
    Ok((StatusCode::CREATED, result))
}

async fn revoke(
    State(app): State<Gateway>,
    Extension(session): Extension<Session>,
    Path(user_id): Path<String>,
) -> Result<StatusCode, Error> {
    let mut db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let tx = db.transaction().await.map_err(|_| Error::auth())?;
    let user = by_id(&tx, &user_id).await?;
    let ended = end_sessions(&tx, user.id).await?;
    let details =
        json!({"user_id":user.id.to_string(),"username":user.username,"revoked_sessions":ended});
    audit(&tx, &by(&session), "console.user.sign_out", details).await?;
    tx.commit().await.map_err(|_| Error::auth())?;
    Ok(StatusCode::NO_CONTENT)
}

/// Create an administrator, or replace the credentials of an existing user without changing
/// their role. Whoever can run this already controls the installation.
pub(crate) async fn issue_from_server(app: &Gateway, username: &str) -> Result<(), StartupError> {
    if app.console.is_none() {
        return Err(StartupError("CONSOLE_ORIGIN"));
    }
    if !valid_username(username) {
        return Err(StartupError("console username"));
    }
    let failed = |_| StartupError("console setup");
    let mut db = app
        .stores
        .pg
        .get()
        .await
        .map_err(|_| StartupError("postgres"))?;
    let tx = db
        .transaction()
        .await
        .map_err(|_| StartupError("postgres"))?;
    lock(&tx).await.map_err(failed)?;
    let existing = target(&tx, "username", &username).await.map_err(failed)?;
    if existing.as_ref().is_some_and(|user| user.disabled) {
        return Err(StartupError("disabled console user"));
    }
    let role = existing.as_ref().map_or(Role::Admin, |user| user.role);
    let actor = "server-command";
    let issued = issue(app, &tx, actor, existing.as_ref(), username, role)
        .await
        .map_err(failed)?;
    tx.commit()
        .await
        .map_err(|_| StartupError("console setup"))?;
    println!(
        "Setup token for {username} ({}), valid once until {}:\n{}",
        role.name(),
        issued.expires_at,
        issued.token.expose()
    );
    Ok(())
}
