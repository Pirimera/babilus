//! Console sessions and role checks. These routes exist only on the console listener.
mod accounts;
mod users;

use crate::{Error, Gateway, platform::audit_as};
use axum::{
    Json, Router,
    body::Body,
    extract::{MatchedPath, Request, State},
    http::{HeaderMap, HeaderValue, Method, StatusCode, header},
    middleware::{self, Next},
    response::{IntoResponse, Response},
};
use babilus_core::identity::{Role, token_digest};
use babilus_jobs::Keyring;
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use deadpool_postgres::GenericClient;
use futures_util::StreamExt;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{net::SocketAddr, sync::Arc, time::Duration};
use subtle::ConstantTimeEq;
use tokio::{sync::Semaphore, time::timeout};
use uuid::Uuid;

pub(crate) use users::issue_from_server;

const COOKIE: &str = "__Host-babilus_session";
const WAIT: Duration = Duration::from_secs(5);
/// How long an open log stream can outlive its session.
const STREAM_CHECK: Duration = Duration::from_secs(5);
/// Each hash uses about 19 MiB.
const PARALLEL_HASHES: usize = 2;

/// Generated for every contracted operation by the build script.
#[derive(Clone, Copy)]
pub(crate) enum Access {
    Public,
    Session(Role),
    Unserved,
}

pub(crate) struct Console {
    pub bind: SocketAddr,
    pub keys: Keyring,
    origins: Vec<String>,
    hashing: Arc<Semaphore>,
}

impl Console {
    pub fn new(bind: SocketAddr, origins: Vec<String>, keys: Keyring) -> Self {
        Self {
            bind,
            keys,
            origins,
            hashing: Arc::new(Semaphore::new(PARALLEL_HASHES)),
        }
    }
}

#[derive(Clone)]
struct Session {
    user_id: Uuid,
    username: String,
    role: Role,
    digest: [u8; 32],
    document: Value,
}

tokio::task_local! {
    // Set by the listener after its checks. No request header can produce it.
    static ACTOR: String;
}

/// The signed-in console user of the current request, in the form used by audit records.
pub(crate) fn actor() -> Option<String> {
    ACTOR.try_with(Clone::clone).ok()
}

fn settings(app: &Gateway) -> Result<&Console, Error> {
    app.console.as_deref().ok_or_else(Error::auth)
}

fn unauthorized() -> Error {
    Error::new(
        StatusCode::UNAUTHORIZED,
        "UNAUTHORIZED",
        "Sign in to continue",
    )
}

pub(crate) fn routes() -> Router<Gateway> {
    accounts::routes().merge(users::routes()).route(
        "/v1/console/status",
        axum::routing::get(crate::operations::console_status),
    )
}

pub(crate) fn protect(router: Router<Gateway>, app: &Gateway) -> Router<Gateway> {
    router.layer(middleware::from_fn_with_state(app.clone(), gate))
}

/// Two cookies with the same name are ambiguous, so neither counts.
fn session_token(headers: &HeaderMap) -> Option<&str> {
    let mut found = headers
        .get_all(header::COOKIE)
        .iter()
        .filter_map(|v| v.to_str().ok())
        .flat_map(|v| v.split(';'))
        .filter_map(|pair| pair.trim().split_once('='))
        .filter(|(name, _)| *name == COOKIE)
        .map(|(_, token)| token);
    let token = found.next().filter(|token| valid_token(token))?;
    found.next().is_none().then_some(token)
}

fn valid_token(token: &str) -> bool {
    token.len() == 43
        && token
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
}

/// Derived from the random session token, so nothing else needs storing.
fn csrf_token(token: &str) -> String {
    let digest = Sha256::new()
        .chain_update(b"babilus-console-csrf\0")
        .chain_update(token)
        .finalize();
    URL_SAFE_NO_PAD.encode(digest)
}

fn check_csrf(headers: &HeaderMap, token: &str) -> Result<(), Error> {
    let sent = headers.get("x-csrf-token").map(HeaderValue::as_bytes);
    if sent.is_some_and(|sent| sent.ct_eq(csrf_token(token).as_bytes()).into()) {
        Ok(())
    } else {
        Err(Error::new(
            StatusCode::FORBIDDEN,
            "CSRF_REJECTED",
            "Reload the console and try again",
        ))
    }
}

/// One user as JSON. The alias `u` must name the user row.
const USER: &str = r#"jsonb_build_object('id',u.id,'username',u.username,'role',u.role,
    'status',CASE WHEN u.disabled_at IS NOT NULL THEN 'disabled'
                  WHEN u.password_hash IS NULL THEN 'setup_pending' ELSE 'active' END,
    'created_at',to_char(u.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),
    'last_sign_in_at',to_char(u.last_sign_in_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'))"#;

async fn find(db: &impl GenericClient, digest: &[u8; 32]) -> Result<Option<Session>, Error> {
    let sql = format!(
        r#"SELECT u.id,u.username,u.role,jsonb_build_object('user',{USER},
             'idle_expires_at',to_char(least(s.last_seen_at+interval '30 minutes',s.expires_at)
                 AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),
             'expires_at',to_char(s.expires_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'))
           FROM console_sessions s JOIN console_users u ON u.id=s.user_id
           WHERE s.token_digest=$1 AND s.expires_at>now()
             AND s.last_seen_at>now()-interval '30 minutes' AND u.disabled_at IS NULL"#
    );
    let Some(row) = db
        .query_opt(&sql, &[&digest.as_slice()])
        .await
        .map_err(|_| Error::auth())?
    else {
        return Ok(None);
    };
    Ok(Some(Session {
        user_id: row.get(0),
        username: row.get(1),
        role: Role::parse(row.get(2)).ok_or_else(Error::auth)?,
        digest: *digest,
        document: row.get(3),
    }))
}

async fn authorize(
    app: &Gateway,
    method: &Method,
    headers: &HeaderMap,
    operation: &str,
    required: Role,
) -> Result<Session, Error> {
    let token = session_token(headers).ok_or_else(unauthorized)?;
    let db = app.stores.pg.get().await.map_err(|_| Error::auth())?;
    let mut session = find(&db, &token_digest(token))
        .await?
        .ok_or_else(unauthorized)?;
    if method != Method::GET {
        check_csrf(headers, token)?;
    }
    if !session.role.permits(required) {
        audit_as(
            &db,
            &format!("user:{}", session.username),
            "console.access.refused",
            None,
            json!({"operation":operation,"role":session.role.name()}),
        )
        .await?;
        return Err(Error::new(
            StatusCode::FORBIDDEN,
            "ROLE_FORBIDDEN",
            "Your role does not allow this action",
        ));
    }
    // Session and health checks run in the background even on an idle tab.
    if operation == "getConsoleSession" {
        session.document["csrf_token"] = csrf_token(token).into();
    } else if !matches!(operation, "getReady" | "getHealthDetail") {
        db.execute(
            "UPDATE console_sessions SET last_seen_at=now() WHERE token_digest=$1",
            &[&session.digest.as_slice()],
        )
        .await
        .map_err(|_| Error::auth())?;
    }
    Ok(session)
}

async fn gate(State(app): State<Gateway>, request: Request, next: Next) -> Response {
    let (mut parts, body) = request.into_parts();
    let operation = parts
        .extensions
        .get::<MatchedPath>()
        .and_then(|path| crate::operation_id(parts.method.as_str(), path.as_str()));
    let mut response = match operation.map(|id| (id, crate::access(id))) {
        Some((_, Access::Public)) => next.run(Request::from_parts(parts, body)).await,
        Some((id, Access::Session(required))) => {
            let checked = timeout(
                WAIT,
                authorize(&app, &parts.method, &parts.headers, id, required),
            )
            .await
            .unwrap_or_else(|_| Err(Error::auth()));
            match checked {
                Err(error) => error.into_response(),
                Ok(session) => {
                    let (user, digest) = (format!("user:{}", session.username), session.digest);
                    parts.extensions.insert(session);
                    let request = Request::from_parts(parts, body);
                    let response = ACTOR.scope(user, next.run(request)).await;
                    end_with_session(app, response, digest, required)
                }
            }
        }
        None | Some((_, Access::Unserved)) => {
            Error::new(StatusCode::NOT_FOUND, "NOT_FOUND", "Not found").into_response()
        }
    };
    response
        .headers_mut()
        .entry(header::CACHE_CONTROL)
        .or_insert(HeaderValue::from_static("no-store"));
    response
}

/// Close a live event stream after sign-out, expiry, a lower role or a lost database.
fn end_with_session(
    app: Gateway,
    response: Response,
    digest: [u8; 32],
    required: Role,
) -> Response {
    let live = response
        .headers()
        .get(header::CONTENT_TYPE)
        .is_some_and(|v| v.as_bytes().starts_with(b"text/event-stream"));
    if !live {
        return response;
    }
    response.map(|body| {
        let mut data = body.into_data_stream();
        Body::from_stream(async_stream::stream! {
            let mut check = tokio::time::interval(STREAM_CHECK);
            loop {
                tokio::select! {
                    _ = check.tick() => {
                        let allowed = timeout(WAIT, async {
                            let db = app.stores.pg.get().await.ok()?;
                            find(&db, &digest).await.ok()?
                        })
                        .await;
                        if !allowed.is_ok_and(|s| s.is_some_and(|s| s.role.permits(required))) {
                            break;
                        }
                    }
                    item = data.next() => match item {
                        Some(item) => yield item,
                        None => break,
                    },
                }
            }
        })
    })
}

fn cookie(token: &str, clear: bool) -> [(header::HeaderName, String); 1] {
    let age = if clear { "; Max-Age=0" } else { "" };
    [(
        header::SET_COOKIE,
        format!("{COOKIE}={token}; Path=/; Secure; HttpOnly; SameSite=Strict{age}"),
    )]
}

fn accept_json<T>(
    body: Result<Json<T>, axum::extract::rejection::JsonRejection>,
) -> Result<T, Error> {
    body.map(|Json(value)| value).map_err(|_| Error::invalid())
}

#[cfg(test)]
mod tests {
    use super::*;

    const TOKEN: &str = "0123456789abcdefghijABCDEFGHIJ-_0123456789a";

    fn headers(cookies: &[&str]) -> HeaderMap {
        let mut map = HeaderMap::new();
        for value in cookies {
            map.append(header::COOKIE, value.parse().unwrap());
        }
        map
    }

    #[test]
    fn exactly_one_well_formed_session_cookie_counts() {
        let good = format!("{COOKIE}={TOKEN}");
        for cookies in [
            &[good.as_str()][..],
            &["theme=dark", &good],
            &[format!("a=b; {good}; c=d").as_str()],
        ] {
            assert_eq!(session_token(&headers(cookies)), Some(TOKEN));
        }
        for cookies in [
            &[][..],
            &[good.as_str(), &good],
            &[format!("{good}; {COOKIE}=short").as_str()],
            &[format!("{COOKIE}=").as_str()],
            &[format!("babilus_session={TOKEN}").as_str()],
            &[format!("{COOKIE}={}", TOKEN.replace('-', "+")).as_str()],
        ] {
            assert_eq!(session_token(&headers(cookies)), None, "{cookies:?}");
        }
    }

    #[test]
    fn csrf_token_belongs_to_one_session_and_is_not_its_cookie() {
        let csrf = csrf_token(TOKEN);
        assert!(valid_token(&csrf) && csrf != TOKEN);
        let mut map = HeaderMap::new();
        assert!(check_csrf(&map, TOKEN).is_err());
        map.insert("x-csrf-token", csrf.parse().unwrap());
        assert!(check_csrf(&map, TOKEN).is_ok());
        assert!(check_csrf(&map, &TOKEN.replace('0', "1")).is_err());
    }

    #[test]
    fn unlisted_and_tenant_operations_stay_off_the_console_listener() {
        for id in ["getMetrics", "chatCompletions", "submitJob", "unknown"] {
            assert!(matches!(crate::access(id), Access::Unserved), "{id}");
        }
        for (id, role) in [
            ("listTenants", Role::Viewer),
            ("streamServiceLogs", Role::Operator),
            ("getTenantPolicy", Role::Admin),
            ("createConsoleUser", Role::Admin),
            ("getConsoleSession", Role::Viewer),
        ] {
            assert!(
                matches!(crate::access(id), Access::Session(found) if found == role),
                "{id}"
            );
        }
    }
}
