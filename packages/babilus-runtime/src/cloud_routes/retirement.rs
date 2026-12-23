//! Stored retirement dates. A date entered by an administrator takes precedence
//! over the provider's page and counts as confirmed.
use super::Snapshot;
use crate::{Error, Gateway, cloud::notices::Notices, platform::audit_on};
use axum::{
    Json,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
};
use deadpool_postgres::GenericClient;
use serde::{Deserialize, Deserializer};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use time::{Date, Month};

/// Days between the change to an approved successor and the confirmed date. The
/// margin leaves time to repeat a failed trial and to return to the old model.
const LEAD_DAYS: i32 = 14;

pub(crate) struct Retirement {
    pub view: Value,
    /// First day of an automatic change. Only a confirmed date has one.
    pub switch_on: Option<String>,
    pub due: bool,
}

pub(crate) type Retirements = BTreeMap<(String, String), Retirement>;

pub(crate) async fn load(db: &impl GenericClient) -> Result<Retirements, Error> {
    let rows = db
        .query(
            "SELECT provider,model,
               jsonb_build_object('retires_on',to_char(day,'YYYY-MM-DD'),'days_left',day-today,
                 'confirmed',sure,'source',CASE WHEN manual_date IS NULL THEN 'provider' ELSE 'manual' END,
                 'replacement',replacement),
               CASE WHEN sure THEN to_char(day-$1::int4,'YYYY-MM-DD') END,
               COALESCE(sure AND day-today<=$1::int4,false)
             FROM model_retirements,
               LATERAL (SELECT COALESCE(manual_date,retires_on) AS day,
                 (manual_date IS NOT NULL OR confirmed) AS sure,
                 (now() AT TIME ZONE 'UTC')::date AS today) AS d
             WHERE day IS NOT NULL OR replacement IS NOT NULL",
            &[&LEAD_DAYS],
        )
        .await
        .map_err(|_| Error::backend())?;
    Ok(rows
        .iter()
        .map(|row| {
            let entry = Retirement {
                view: row.get(2),
                switch_on: row.get(3),
                due: row.get(4),
            };
            ((row.get(0), row.get(1)), entry)
        })
        .collect())
}

/// Save one page. Models missing from the page keep their last known date.
pub(crate) async fn store(
    app: &Gateway,
    provider: &str,
    result: &Result<Notices, &'static str>,
) -> Result<(), Error> {
    let mut db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    let write = async {
        let tx = db.transaction().await?;
        if let Ok(notices) = result {
            let ids: Vec<&str> = notices.keys().map(String::as_str).collect();
            let days: Vec<_> = notices
                .values()
                .map(|n| n.retires_on.map(|date| date.to_string()))
                .collect();
            let sure: Vec<_> = notices.values().map(|n| n.confirmed).collect();
            let next: Vec<_> = notices.values().map(|n| n.replacement.as_deref()).collect();
            tx.execute(
                "INSERT INTO model_retirements (provider,model,retires_on,confirmed,replacement)
                 SELECT $1,m,d::date,c,r
                 FROM unnest($2::text[],$3::text[],$4::bool[],$5::text[]) AS t(m,d,c,r)
                 ON CONFLICT (provider,model) DO UPDATE SET retires_on=excluded.retires_on,
                   confirmed=excluded.confirmed,replacement=excluded.replacement",
                &[&provider, &ids, &days, &sure, &next],
            )
            .await?;
        }
        tx.execute(
            "UPDATE model_catalog_sources SET retirements_error=$2,
               retirements_read_at=CASE WHEN $2::text IS NULL THEN now() ELSE retirements_read_at END
             WHERE provider=$1",
            &[&provider, &result.as_ref().err()],
        )
        .await?;
        tx.commit().await
    };
    write.await.map_err(|_| Error::backend())
}

/// Accepts null or `YYYY-MM-DD`. An absent field is an error.
fn day<'de, D: Deserializer<'de>>(deserializer: D) -> Result<Option<Date>, D::Error> {
    let Some(text) = Option::<String>::deserialize(deserializer)? else {
        return Ok(None);
    };
    let parse = || {
        let part = |range: std::ops::Range<usize>| text.get(range)?.parse::<u8>().ok();
        let year = text.get(..4)?.parse::<i32>().ok()?;
        let month = Month::try_from(part(5..7)?).ok()?;
        Date::from_calendar_date(year, month, part(8..10)?).ok()
    };
    parse()
        .filter(|date| (2020..2100).contains(&date.year()) && date.to_string() == text)
        .map(Some)
        .ok_or_else(|| serde::de::Error::custom("date"))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Entry {
    provider: String,
    model: String,
    #[serde(deserialize_with = "day")]
    retires_on: Option<Date>,
}

pub(super) async fn update(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Entry>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let Json(entry) = body.map_err(|_| Error::invalid())?;
    let snapshot = Snapshot::load(&app).await?;
    let spec = &snapshot.providers["providers"][&entry.provider];
    let known = spec["tier"] == "cloud"
        && (spec["models"].get(&entry.model).is_some()
            || snapshot
                .listed
                .get(&entry.provider)
                .is_some_and(|models| models.contains_key(&entry.model))
            || snapshot
                .routes
                .iter()
                .any(|r| r.provider == entry.provider && r.model == entry.model));
    if !known {
        return Err(Error::new(
            StatusCode::NOT_FOUND,
            "CLOUD_MODEL_NOT_FOUND",
            "The provider has no listed or registered model with this ID",
        ));
    }
    let date = entry.retires_on.map(|date| date.to_string());
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    db.execute(
        "INSERT INTO model_retirements (provider,model,manual_date) VALUES ($1,$2,$3::text::date)
         ON CONFLICT (provider,model) DO UPDATE SET manual_date=excluded.manual_date",
        &[&entry.provider, &entry.model, &date],
    )
    .await
    .map_err(|_| Error::backend())?;
    audit_on(
        &db,
        &headers,
        "model_retirement.update",
        Some("__platform__"),
        json!({"provider":entry.provider,"model":entry.model,"retires_on":date}),
    )
    .await?;
    drop(db);
    Ok(Json(Snapshot::load(&app).await?.view(&app)))
}
