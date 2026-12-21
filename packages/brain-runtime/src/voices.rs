//! Profile metadata only. Audio references are opaque values and are never fetched here.
use crate::{Error, Gateway, require_tenant_match};
use axum::{
    Json, Router,
    extract::{Path, State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    routing::{delete, get},
};
use serde::Deserialize;
use serde_json::{Map, Value, json};
use uuid::Uuid;

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/voice/profiles", get(list).post(create))
        .route("/v1/voice/profiles/{profile_id}", delete(remove))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Profile {
    tenant_id: String,
    name: String,
    #[serde(default = "default_locale")]
    locale: String,
    reference_audio_path: Option<String>,
    #[serde(default)]
    metadata: Map<String, Value>,
}

pub(crate) fn default_locale() -> String {
    "tr".into()
}

impl Profile {
    fn valid(&self) -> bool {
        !self.name.trim().is_empty()
            && !self.locale.trim().is_empty()
            && self
                .reference_audio_path
                .as_ref()
                .is_none_or(|s| !s.trim().is_empty())
    }
}

fn unavailable() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "STORE_UNAVAILABLE",
        "Voice profile store down",
    )
}

// Only the owner may select a saved locale. Never load the reference or
// fall back to a different voice if a saved preference cannot be honored.
pub(crate) async fn speech_locale(app: &Gateway, tenant: &str, id: &str) -> Result<String, Error> {
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let row = db
        .query_opt(
            "SELECT locale, reference_audio_path IS NOT NULL FROM voice_profiles WHERE tenant_id=$1 AND id=$2",
            &[&tenant, &id],
        )
        .await
        .map_err(|_| unavailable())?
        .ok_or_else(|| Error::new(
            StatusCode::NOT_FOUND, "VOICE_PROFILE_NOT_FOUND", "Voice profile not found"
        ))?;
    let locale: String = row.try_get(0).map_err(|_| unavailable())?;
    let has_reference: bool = row.try_get(1).map_err(|_| unavailable())?;
    let language = locale
        .trim()
        .split('-')
        .next()
        .unwrap_or_default()
        .to_ascii_lowercase();
    if has_reference || !matches!(language.as_str(), "tr" | "en" | "ar" | "de" | "fr" | "es") {
        return Err(Error::new(
            StatusCode::SERVICE_UNAVAILABLE,
            "VOICE_PROFILE_UNAVAILABLE",
            "Voice profile cannot be synthesized by this engine",
        ));
    }
    Ok(locale)
}

// Reuse an explicit projection for list and create. Python's datetime.isoformat()
// retains all six microsecond digits when any are present.
const PROFILE: &str = r#"jsonb_build_object(
    'id', id, 'tenant_id', tenant_id, 'name', name, 'locale', locale,
    'reference_audio_path', reference_audio_path, 'metadata', metadata_json,
    'created_at', replace(to_char(created_at AT TIME ZONE 'UTC',
                   'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"'), '.000000+', '+'))"#;

async fn list(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    let policy = app.stores.authenticate(&headers).await?;
    let tenant = policy["tenant_id"].as_str().ok_or_else(Error::auth)?;
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let rows = db
        .query(
            &format!(
                "SELECT {PROFILE} FROM voice_profiles WHERE tenant_id=$1 ORDER BY created_at DESC"
            ),
            &[&tenant],
        )
        .await
        .map_err(|_| unavailable())?;
    let profiles = rows
        .iter()
        .map(|r| r.try_get::<_, Value>(0))
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| unavailable())?;
    Ok(Json(json!({"profiles":profiles})))
}

async fn create(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Profile>, JsonRejection>,
) -> Result<(StatusCode, Json<Value>), Error> {
    let policy = app.stores.authenticate(&headers).await?;
    let Json(profile) = body.map_err(|_| Error::invalid())?;
    if !profile.valid() {
        return Err(Error::invalid());
    }
    require_tenant_match(&policy, &profile.tenant_id)?;
    let id = format!("vp_{}", &Uuid::new_v4().simple().to_string()[..12]);
    let audit_id = format!("aud_{}", &Uuid::new_v4().simple().to_string()[..12]);
    let metadata = Value::Object(profile.metadata);
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let row = db
        .query_one(
            &format!(
                "WITH saved AS (
                    INSERT INTO voice_profiles (id, tenant_id, name, locale, reference_audio_path, metadata_json)
                    VALUES ($1,$2,$3,$4,$5,$6)
                    RETURNING id,tenant_id,name,locale,reference_audio_path,metadata_json,created_at
                 ), logged AS (
                    INSERT INTO audit_log (id, tenant_id, action, actor, details_json)
                    SELECT $7, tenant_id, 'voice.create', 'tenant:' || tenant_id,
                           jsonb_build_object('profile_id', id, 'name', name)
                    FROM saved
                 )
                 SELECT {PROFILE} FROM saved"
            ),
            &[
                &id,
                &profile.tenant_id,
                &profile.name.trim(),
                &profile.locale,
                &profile.reference_audio_path,
                &metadata,
                &audit_id,
            ],
        )
        .await
        .map_err(|_| unavailable())?;
    let stored: Value = row.try_get(0).map_err(|_| unavailable())?;
    if stored["id"] != id || stored["tenant_id"] != profile.tenant_id {
        return Err(unavailable());
    }
    Ok((StatusCode::CREATED, Json(stored)))
}

async fn remove(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Result<StatusCode, Error> {
    let policy = app.stores.authenticate(&headers).await?;
    let tenant = policy["tenant_id"].as_str().ok_or_else(Error::auth)?;
    let audit_id = format!("aud_{}", &Uuid::new_v4().simple().to_string()[..12]);
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let count = db
        .execute(
            "WITH removed AS (
                DELETE FROM voice_profiles WHERE id=$1 AND tenant_id=$2 RETURNING id,tenant_id
             )
             INSERT INTO audit_log (id, tenant_id, action, actor, details_json)
             SELECT $3, tenant_id, 'voice.delete', 'tenant:' || tenant_id,
                    jsonb_build_object('profile_id', id)
             FROM removed",
            &[&id, &tenant, &audit_id],
        )
        .await
        .map_err(|_| unavailable())?;
    if count == 0 {
        return Err(Error::new(
            StatusCode::NOT_FOUND,
            "PROFILE_NOT_FOUND",
            "Voice profile not found",
        ));
    }
    Ok(StatusCode::NO_CONTENT)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn metadata_defaults_and_rejections() {
        let minimal = json!({"tenant_id":"demo", "name":" Örnek "});
        let profile: Profile = serde_json::from_value(minimal.clone()).unwrap();
        assert!(profile.valid());
        assert_eq!(profile.locale, "tr");
        assert!(profile.metadata.is_empty());
        assert_eq!(profile.reference_audio_path, None);
        for bad in [
            json!({"name":" "}),
            json!({"locale":" "}),
            json!({"reference_audio_path":"\t"}),
            json!({"metadata":null}),
            json!({"metadata":[]}),
            json!({"sample_urls":[]}),
        ] {
            let mut body = minimal.clone();
            body.as_object_mut()
                .unwrap()
                .extend(bad.as_object().unwrap().clone());
            assert!(!serde_json::from_value::<Profile>(body).is_ok_and(|v| v.valid()));
        }
    }
}
