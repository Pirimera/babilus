//! Terminology of one workspace. Versions are numbered and a published version never changes.
//! Entries leave this module only in administrator responses and as single findings.
mod matching;

pub(crate) use matching::find;

use crate::{Error, Gateway, findings, platform::audit_on, playground::PLAYGROUND};
use axum::{
    Json, Router,
    extract::{Path, State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    routing::{get, post, put},
};
use deadpool_postgres::{GenericClient, Transaction};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeSet, HashMap, HashSet};
use tokio_postgres::Row;

const MAX_ENTRIES: usize = 500;
const MAX_FORMS: usize = 20;
const MAX_TERM: usize = 200;
const MAX_REASON: usize = 512;
/// Code points of a text that someone tries a version on.
const MAX_SAMPLE: usize = 4096;

pub(crate) fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/admin/tenants/{tenant_id}/glossary", get(list))
        .route(
            "/v1/admin/tenants/{tenant_id}/glossary/active",
            put(activate),
        )
        .route(
            "/v1/admin/tenants/{tenant_id}/glossary/versions",
            post(create),
        )
        .route(
            "/v1/admin/tenants/{tenant_id}/glossary/versions/{glossary}",
            get(read),
        )
        .route(
            "/v1/admin/tenants/{tenant_id}/glossary/versions/{glossary}/publish",
            post(publish),
        )
        .route(
            "/v1/admin/tenants/{tenant_id}/glossary/versions/{glossary}/check",
            post(check),
        )
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Entry {
    pub(crate) id: String,
    /// Unwanted forms, matched as whole words.
    pub(crate) variants: Vec<String>,
    pub(crate) preferred: String,
    pub(crate) reason: String,
    /// Names and phrases that stay as they are, compared with their exact case.
    #[serde(default)]
    pub(crate) exceptions: Vec<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Draft {
    glossary_id: String,
    language: String,
    entries: Vec<Entry>,
}

/// A name in references such as `yayin-tr@4/T01`.
fn slug(text: &str, limit: usize) -> bool {
    (1..=limit).contains(&text.len())
        && text
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"_-".contains(&c))
}

fn line(text: &str, limit: usize) -> bool {
    text.trim() == text
        && !text.is_empty()
        && text.chars().count() <= limit
        && !text.chars().any(char::is_control)
}

impl Entry {
    fn valid(&self, language: &str) -> bool {
        let term = |text: &String| {
            line(text, MAX_TERM) && !text.contains("  ") && matching::searchable(text)
        };
        let preferred = matching::key(&self.preferred, language);
        let mut variants = HashSet::new();
        let mut exceptions = HashSet::new();
        slug(&self.id, 32)
            && (1..=MAX_FORMS).contains(&self.variants.len())
            && self.exceptions.len() <= MAX_FORMS
            && term(&self.preferred)
            && line(&self.reason, MAX_REASON)
            && self.variants.iter().all(|text| {
                let key = matching::key(text, language);
                term(text) && key != preferred && variants.insert(key)
            })
            && self
                .exceptions
                .iter()
                .all(|text| term(text) && exceptions.insert(text))
    }
}

impl Draft {
    fn valid(&self) -> bool {
        let mut ids = HashSet::new();
        slug(&self.glossary_id, 48)
            && matches!(self.language.as_str(), "tr" | "en")
            && (1..=MAX_ENTRIES).contains(&self.entries.len())
            && self
                .entries
                .iter()
                .all(|entry| entry.valid(&self.language) && ids.insert(&entry.id))
    }
}

/// Pairs of entries that would give one text two answers. Only IDs, never terms.
fn conflicts(entries: &[Entry], language: &str) -> Vec<Value> {
    let key = |text: &String| matching::key(text, language);
    let mut owner: HashMap<String, &str> = HashMap::new();
    let mut found = BTreeSet::new();
    for entry in entries {
        for variant in &entry.variants {
            if let Some(other) = owner.insert(key(variant), &entry.id) {
                found.insert((other, entry.id.as_str(), "SAME_VARIANT"));
            }
        }
    }
    for entry in entries {
        if let Some(other) = owner.get(&key(&entry.preferred)) {
            found.insert((*other, &entry.id, "PREFERRED_IS_VARIANT"));
        }
        for exception in &entry.exceptions {
            for other in entries.iter().filter(|e| e.variants.contains(exception)) {
                found.insert((&other.id, &entry.id, "EXCEPTION_IS_VARIANT"));
            }
        }
    }
    found
        .into_iter()
        .map(|(first, second, reason)| json!({"entry_ids":[first,second],"reason":reason}))
        .collect()
}

fn unavailable() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "GLOSSARY_STORE_UNAVAILABLE",
        "Glossary store unavailable",
    )
}

fn missing() -> Error {
    Error::new(
        StatusCode::NOT_FOUND,
        "GLOSSARY_NOT_FOUND",
        "Glossary version not found",
    )
}

/// The version that one run uses from start to end.
pub(crate) struct Glossary {
    reference: String,
    language: String,
    pub(crate) entries: Vec<Entry>,
}

impl Glossary {
    /// For example `yayin-tr@4`.
    pub(crate) fn reference(&self) -> &str {
        &self.reference
    }

    pub(crate) fn language(&self) -> &str {
        &self.language
    }

    #[cfg(test)]
    pub(crate) fn synthetic(reference: &str, language: &str, entries: Value) -> Self {
        Self {
            reference: reference.into(),
            language: language.into(),
            entries: serde_json::from_value(entries).unwrap(),
        }
    }
}

/// `required`, then the version columns, which are null when nothing is selected.
fn usable(row: &Row, language: &str) -> Result<Option<Glossary>, Error> {
    let read = || -> Result<_, tokio_postgres::Error> {
        let id: Option<String> = row.try_get(1)?;
        let version: Option<i32> = row.try_get(2)?;
        let own: Option<String> = row.try_get(3)?;
        let entries: Option<Value> = row.try_get(4)?;
        Ok((row.try_get::<_, bool>(0)?, id, version, own, entries))
    };
    let (required, id, version, own, entries) = read().map_err(|_| unavailable())?;
    // A glossary in another language has no rules for this document.
    if let (Some(id), Some(version), Some(own), Some(entries)) = (id, version, own, entries)
        && own == language
    {
        return Ok(Some(Glossary {
            reference: format!("{id}@{version}"),
            language: own,
            entries: serde_json::from_value(entries).map_err(|_| unavailable())?,
        }));
    }
    if required {
        return Err(Error::new(
            StatusCode::CONFLICT,
            "GLOSSARY_REQUIRED",
            "The workspace requires a glossary and none is active for this language",
        ));
    }
    Ok(None)
}

/// The active version of the workspace. Fails when the workspace requires one and has none.
pub(crate) async fn active(
    db: &impl GenericClient,
    tenant: &str,
    language: &str,
) -> Result<Option<Glossary>, Error> {
    let row = db
        .query_one(
            "SELECT COALESCE(s.required,false),v.glossary_id,v.version,v.language,v.entries
             FROM (SELECT $1::text AS tenant_id) t
             LEFT JOIN glossary_selection s USING (tenant_id)
             LEFT JOIN glossary_versions v ON v.tenant_id=s.tenant_id AND v.published_at IS NOT NULL
               AND v.glossary_id=s.glossary_id AND v.version=s.version",
            &[&tenant],
        )
        .await
        .map_err(|_| unavailable())?;
    usable(&row, language)
}

/// Keep the version that is active while a job is accepted. Later versions do not reach it.
pub(crate) async fn pin(
    tx: &Transaction<'_>,
    tenant: &str,
    job: &str,
    language: &str,
) -> Result<(), Error> {
    let Some(glossary) = active(tx, tenant, language).await? else {
        return Ok(());
    };
    let (id, version) = parse(&glossary.reference)?;
    tx.execute(
        "INSERT INTO job_glossaries(job_id,tenant_id,glossary_id,version) VALUES ($1,$2,$3,$4)",
        &[&job, &tenant, &id, &version],
    )
    .await
    .map_err(|_| unavailable())?;
    Ok(())
}

/// The version a job was accepted with. A requirement added since then still applies.
pub(crate) async fn pinned(
    db: &impl GenericClient,
    tenant: &str,
    job: &str,
    language: &str,
) -> Result<Option<Glossary>, Error> {
    let row = db
        .query_one(
            "SELECT COALESCE(s.required,false),v.glossary_id,v.version,v.language,v.entries
             FROM (SELECT $1::text AS tenant_id,$2::text AS job_id) t
             LEFT JOIN glossary_selection s USING (tenant_id)
             LEFT JOIN job_glossaries j USING (tenant_id,job_id)
             LEFT JOIN glossary_versions v ON v.tenant_id=j.tenant_id AND v.published_at IS NOT NULL
               AND v.glossary_id=j.glossary_id AND v.version=j.version",
            &[&tenant, &job],
        )
        .await
        .map_err(|_| unavailable())?;
    usable(&row, language)
}

/// The Evaluate page runs without a tenant and has its own glossary.
async fn known(db: &impl GenericClient, tenant: &str) -> Result<(), Error> {
    if tenant != PLAYGROUND {
        db.query_opt(
            "SELECT 1 FROM tenant_policies WHERE tenant_id=$1",
            &[&tenant],
        )
        .await
        .map_err(|_| unavailable())?
        .ok_or_else(|| {
            Error::new(
                StatusCode::NOT_FOUND,
                "TENANT_NOT_SYNCED",
                "Tenant not synced",
            )
        })?;
    }
    Ok(())
}

fn parse(reference: &str) -> Result<(&str, i32), Error> {
    let (id, version) = reference.split_once('@').ok_or_else(missing)?;
    let number = version.parse().map_err(|_| missing())?;
    // One version has one spelling, so "@04" and "@+4" name nothing.
    if format!("{number}") != version {
        return Err(missing());
    }
    Ok((id, number))
}

async fn overview(db: &impl GenericClient, tenant: &str) -> Result<Json<Value>, Error> {
    let row = db
        .query_one(
            r#"SELECT jsonb_build_object('tenant_id',$1::text,
                'active',(SELECT glossary_id||'@'||version FROM glossary_selection WHERE tenant_id=$1),
                'required',COALESCE((SELECT required FROM glossary_selection WHERE tenant_id=$1),false),
                'versions',COALESCE((SELECT jsonb_agg(jsonb_build_object(
                    'glossary',glossary_id||'@'||version,'language',language,
                    'status',CASE WHEN published_at IS NULL THEN 'draft' ELSE 'published' END,
                    'entry_count',jsonb_array_length(entries),
                    'created_at',created_at,'published_at',published_at,'published_by',
                    CASE WHEN published_at IS NOT NULL THEN p.actor END)
                    ORDER BY glossary_id,version DESC)
                  FROM glossary_versions LEFT JOIN (
                    SELECT details_json->>'glossary' AS reference,min(actor) AS actor FROM audit_log
                    WHERE tenant_id=$1 AND action='glossary.publish' AND actor NOT LIKE 'client:%'
                    GROUP BY 1) p ON p.reference=glossary_id||'@'||version
                  WHERE tenant_id=$1),'[]'))"#,
            &[&tenant],
        )
        .await
        .map_err(|_| unavailable())?;
    Ok(Json(row.try_get(0).map_err(|_| unavailable())?))
}

/// One version with its entries. `published` reports whether it can still change state.
struct Version {
    published: bool,
    document: Value,
    glossary: Glossary,
}

async fn version(
    db: &impl GenericClient,
    tenant: &str,
    reference: &str,
    lock: bool,
) -> Result<Version, Error> {
    let (id, number) = parse(reference)?;
    let query = format!(
        "SELECT language,entries,to_jsonb(created_at),to_jsonb(published_at)
         FROM glossary_versions WHERE tenant_id=$1 AND glossary_id=$2 AND version=$3{}",
        if lock { " FOR UPDATE" } else { "" }
    );
    let row = db
        .query_opt(&query, &[&tenant, &id, &number])
        .await
        .map_err(|_| unavailable())?
        .ok_or_else(missing)?;
    let language: String = row.try_get(0).map_err(|_| unavailable())?;
    let entries: Vec<Entry> = row
        .try_get(1)
        .ok()
        .and_then(|raw| serde_json::from_value(raw).ok())
        .ok_or_else(unavailable)?;
    let created: Value = row.try_get(2).map_err(|_| unavailable())?;
    let published: Option<Value> = row.try_get(3).map_err(|_| unavailable())?;
    Ok(Version {
        published: published.is_some(),
        document: json!({
            "tenant_id":tenant,"glossary":reference,"language":language,
            "status":if published.is_some() {"published"} else {"draft"},
            "created_at":created,"published_at":published,
            "conflicts":conflicts(&entries,&language),"entries":entries,
        }),
        glossary: Glossary {
            reference: reference.into(),
            language,
            entries,
        },
    })
}

/// Stored comparisons can use only published versions from Evaluate's own workspace.
pub(crate) async fn evaluation(
    db: &impl GenericClient,
    reference: &str,
    language: &str,
) -> Result<Glossary, Error> {
    let found = version(db, PLAYGROUND, reference, false).await?;
    if !found.published || found.glossary.language() != language {
        return Err(missing());
    }
    Ok(found.glossary)
}

async fn list(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(tenant): Path<String>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    known(&db, &tenant).await?;
    overview(&db, &tenant).await
}

async fn read(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path((tenant, glossary)): Path<(String, String)>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    known(&db, &tenant).await?;
    Ok(Json(
        version(&db, &tenant, &glossary, false).await?.document,
    ))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Sample {
    text: String,
}

/// Find the terms of one stored version, also of a draft, in a short text. Nothing is kept.
async fn check(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path((tenant, glossary)): Path<(String, String)>,
    body: Result<Json<Sample>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let Json(Sample { text }) = body.map_err(|_| Error::invalid())?;
    if !findings::text(&text, MAX_SAMPLE) {
        return Err(Error::invalid());
    }
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    known(&db, &tenant).await?;
    let found = version(&db, &tenant, &glossary, false).await?;
    Ok(Json(findings::sample(text, &found.glossary)))
}

/// A draft is stored as it was sent. A correction is a new draft with the next number.
async fn create(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(tenant): Path<String>,
    body: Result<Json<Draft>, JsonRejection>,
) -> Result<(StatusCode, Json<Value>), Error> {
    app.admin(&headers)?;
    let Json(draft) = body.map_err(|_| Error::invalid())?;
    if !draft.valid() {
        return Err(Error::invalid());
    }
    let entries = serde_json::to_value(&draft.entries).map_err(|_| Error::invalid())?;
    let mut db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let tx = db.transaction().await.map_err(|_| unavailable())?;
    known(&tx, &tenant).await?;
    // Two drafts at the same time get two numbers.
    tx.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('glossary:'||$1::text||':'||$2::text,0))",
        &[&tenant, &draft.glossary_id],
    )
    .await
    .map_err(|_| unavailable())?;
    let number: i32 = tx
        .query_one(
            "INSERT INTO glossary_versions(tenant_id,glossary_id,version,language,entries)
             SELECT $1,$2,COALESCE(max(version),0)+1,$3,$4 FROM glossary_versions
             WHERE tenant_id=$1 AND glossary_id=$2 RETURNING version",
            &[&tenant, &draft.glossary_id, &draft.language, &entries],
        )
        .await
        .and_then(|row| row.try_get(0))
        .map_err(|_| unavailable())?;
    let reference = format!("{}@{number}", draft.glossary_id);
    audit_on(
        &tx,
        &headers,
        "glossary.draft",
        Some(&tenant),
        json!({"glossary":reference}),
    )
    .await
    .map_err(|_| unavailable())?;
    let created = version(&tx, &tenant, &reference, false).await?.document;
    tx.commit().await.map_err(|_| unavailable())?;
    Ok((StatusCode::CREATED, Json(created)))
}

/// Publishing does not select the version. Repeating it changes nothing.
async fn publish(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path((tenant, glossary)): Path<(String, String)>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let mut db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let tx = db.transaction().await.map_err(|_| unavailable())?;
    known(&tx, &tenant).await?;
    let mut found = version(&tx, &tenant, &glossary, true).await?;
    if !found.published {
        if found.document["conflicts"] != json!([]) {
            return Err(Error::new(
                StatusCode::CONFLICT,
                "GLOSSARY_CONFLICT",
                "Entries contradict each other. Read the draft for the entry IDs",
            ));
        }
        let (id, number) = parse(&glossary)?;
        tx.execute(
            "UPDATE glossary_versions SET published_at=now()
             WHERE tenant_id=$1 AND glossary_id=$2 AND version=$3",
            &[&tenant, &id, &number],
        )
        .await
        .map_err(|_| unavailable())?;
        audit_on(
            &tx,
            &headers,
            "glossary.publish",
            Some(&tenant),
            json!({"glossary":glossary}),
        )
        .await
        .map_err(|_| unavailable())?;
        found = version(&tx, &tenant, &glossary, false).await?;
    }
    tx.commit().await.map_err(|_| unavailable())?;
    Ok(Json(found.document))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Selection {
    /// Null removes the selection. The field itself is mandatory.
    #[serde(deserialize_with = "Option::deserialize")]
    glossary: Option<String>,
    required: bool,
}

/// Select a published version, including an earlier one. New runs use it at once.
async fn activate(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(tenant): Path<String>,
    body: Result<Json<Selection>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let Json(selection) = body.map_err(|_| Error::invalid())?;
    let mut db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let tx = db.transaction().await.map_err(|_| unavailable())?;
    known(&tx, &tenant).await?;
    let chosen = match &selection.glossary {
        Some(reference) => {
            if !version(&tx, &tenant, reference, false).await?.published {
                return Err(Error::new(
                    StatusCode::CONFLICT,
                    "GLOSSARY_NOT_PUBLISHED",
                    "Publish the version before selecting it",
                ));
            }
            Some(parse(reference)?)
        }
        None => None,
    };
    // The lock keeps the recorded previous version correct when two changes race.
    tx.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('glossary-selection:'||$1::text,0))",
        &[&tenant],
    )
    .await
    .map_err(|_| unavailable())?;
    let before = overview(&tx, &tenant).await?.0;
    let (id, number) = chosen.unzip();
    tx.execute(
        "INSERT INTO glossary_selection(tenant_id,glossary_id,version,required) VALUES ($1,$2,$3,$4)
         ON CONFLICT (tenant_id) DO UPDATE SET glossary_id=EXCLUDED.glossary_id,
           version=EXCLUDED.version,required=EXCLUDED.required,updated_at=now()",
        &[&tenant, &id, &number, &selection.required],
    )
    .await
    .map_err(|_| unavailable())?;
    audit_on(
        &tx,
        &headers,
        "glossary.activate",
        Some(&tenant),
        json!({"glossary":selection.glossary,"previous":before["active"],
               "required":selection.required}),
    )
    .await
    .map_err(|_| unavailable())?;
    let after = overview(&tx, &tenant).await?;
    tx.commit().await.map_err(|_| unavailable())?;
    Ok(after)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn draft(change: impl FnOnce(&mut Value)) -> Option<Draft> {
        let mut value = json!({"glossary_id":"yayin-tr","language":"tr","entries":[{
            "id":"T01","variants":["link"],"preferred":"bağlantı","reason":"Örnek gerekçe.",
            "exceptions":["Link Teknoloji AŞ"]}]});
        change(&mut value);
        serde_json::from_value(value)
            .ok()
            .filter(|draft: &Draft| draft.valid())
    }

    #[test]
    fn a_draft_needs_complete_and_searchable_entries() {
        assert!(draft(|_| {}).is_some());
        for (field, bad) in [
            ("id", json!("T 01")),
            ("variants", json!([])),
            ("variants", json!(["link", "Link"])),
            ("variants", json!(["Bağlantı"])),
            ("variants", json!([" link"])),
            ("variants", json!(["link."])),
            ("variants", json!(["web  site"])),
            ("variants", json!(["a".repeat(201)])),
            ("preferred", json!("")),
            ("preferred", json!("bağ\nlantı")),
            ("reason", json!(" ")),
            ("exceptions", json!(["Link", "Link"])),
            ("note", json!("x")),
        ] {
            assert!(
                draft(|value| value["entries"][0][field] = bad.clone()).is_none(),
                "{field} {bad}"
            );
        }
        assert!(draft(|value| value["glossary_id"] = json!("a@1")).is_none());
        assert!(draft(|value| value["language"] = json!("de")).is_none());
        assert!(draft(|value| value["entries"] = json!([])).is_none());
        assert!(
            draft(|value| {
                let entry = value["entries"][0].clone();
                value["entries"].as_array_mut().unwrap().push(entry);
            })
            .is_none()
        );
    }

    #[test]
    fn conflicts_name_both_entries() {
        let entries = |second: Value| {
            let mut list =
                json!([{"id":"T01","variants":["link"],"preferred":"bağlantı","reason":"a"}]);
            list.as_array_mut().unwrap().push(second);
            serde_json::from_value::<Vec<Entry>>(list).unwrap()
        };
        let check = |second| conflicts(&entries(second), "tr");
        assert!(
            check(json!({"id":"T02","variants":["LINK"],"preferred":"köprü","reason":"a"}))
                .is_empty()
        );
        for (second, reason) in [
            (
                json!({"id":"T02","variants":["LİNK"],"preferred":"köprü","reason":"a"}),
                "SAME_VARIANT",
            ),
            (
                json!({"id":"T02","variants":["köprü"],"preferred":"Link","reason":"a"}),
                "PREFERRED_IS_VARIANT",
            ),
            (
                json!({"id":"T02","variants":["url"],"preferred":"adres","reason":"a","exceptions":["link"]}),
                "EXCEPTION_IS_VARIANT",
            ),
        ] {
            assert_eq!(
                check(second),
                [json!({"entry_ids":["T01","T02"],"reason":reason})]
            );
        }
    }

    #[test]
    fn a_reference_has_one_spelling() {
        assert!(parse("yayin-tr@4").is_ok_and(|found| found == ("yayin-tr", 4)));
        for bad in [
            "yayin-tr",
            "yayin-tr@",
            "yayin-tr@04",
            "yayin-tr@+4",
            "a@4/T01",
        ] {
            assert!(parse(bad).is_err(), "{bad}");
        }
    }
}
