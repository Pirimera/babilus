//! Live provider model lists and retirement dates for administrators. Discovery
//! grants no access. A route changes only as its mode allows, after a trial.
use crate::{
    Error, Gateway,
    cloud::{
        listing::{self, Listing},
        notices,
    },
    cloud_routes::{self, retirement},
    platform::audit,
};
use axum::{
    Json, Router,
    extract::State,
    http::{HeaderMap, StatusCode},
    routing::{get, post},
};
use serde_json::{Map, Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    time::Duration,
};

const LOCK: &str = "platform:model_catalog_refresh";
// Longer than the listing budget plus the database writes that follow it.
const LOCK_SECONDS: u64 = 90;
const INTERVAL: Duration = Duration::from_secs(6 * 60 * 60);
const LIBRARY: &str = "models/library.yaml";

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/admin/catalog/models", get(read))
        .route("/v1/admin/catalog/refresh", post(refresh))
}

/// Refresh on startup and periodically. Failures stay visible in the catalog.
pub(crate) fn schedule(app: Gateway) {
    tokio::spawn(async move {
        loop {
            if update(&app).await.is_ok() {
                cloud_routes::follow(app.clone()).await;
            }
            tokio::time::sleep(INTERVAL).await;
        }
    });
}

async fn store(
    app: &Gateway,
    provider: &str,
    result: &Result<Listing, &'static str>,
) -> Result<(), Error> {
    let mut db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    let write = async {
        let tx = db.transaction().await?;
        let Ok(models) = result else {
            tx.execute(
                "INSERT INTO model_catalog_sources (provider,attempted_at,error) VALUES ($1,now(),$2)
                 ON CONFLICT (provider) DO UPDATE SET attempted_at=now(),error=excluded.error",
                &[&provider, &result.as_ref().err()],
            )
            .await?;
            return tx.commit().await;
        };
        tx.execute(
            "INSERT INTO model_catalog_sources AS s (provider,attempted_at,first_refreshed_at,refreshed_at)
             VALUES ($1,now(),now(),now())
             ON CONFLICT (provider) DO UPDATE SET attempted_at=now(),refreshed_at=now(),error=NULL,
               first_refreshed_at=COALESCE(s.first_refreshed_at,now())",
            &[&provider],
        )
        .await?;
        let ids: Vec<&str> = models.keys().map(String::as_str).collect();
        let names: Vec<Option<&str>> = models.values().map(Option::as_deref).collect();
        tx.execute(
            "INSERT INTO model_catalog (provider,model,display_name,first_seen)
             SELECT $1,m,d,now() FROM unnest($2::text[],$3::text[]) AS t(m,d)
             ON CONFLICT (provider,model) DO UPDATE
               SET display_name=excluded.display_name,missing_since=NULL",
            &[&provider, &ids, &names],
        )
        .await?;
        tx.execute(
            "UPDATE model_catalog SET missing_since=now()
             WHERE provider=$1 AND missing_since IS NULL AND NOT model=ANY($2::text[])",
            &[&provider, &ids],
        )
        .await?;
        tx.commit().await
    };
    write.await.map_err(|_| Error::backend())
}

/// Returns the outcome for each provider that has a configured credential.
async fn update(app: &Gateway) -> Result<Map<String, Value>, Error> {
    let providers = app.cloud.vendors();
    let mut outcome = Map::new();
    if providers.is_empty() {
        return Ok(outcome);
    }
    let mut redis = app.stores.redis.clone();
    let acquired: Option<String> = redis::cmd("SET")
        .arg(LOCK)
        .arg("1")
        .arg("NX")
        .arg("EX")
        .arg(LOCK_SECONDS)
        .query_async(&mut redis)
        .await
        .map_err(|_| Error::backend())?;
    if acquired.is_none() {
        return Err(Error::new(
            StatusCode::CONFLICT,
            "CATALOG_REFRESH_RUNNING",
            "A model catalog refresh is already running",
        ));
    }
    let lists = futures_util::future::join_all(providers.iter().map(async |provider| {
        tokio::join!(listing::list(app, provider), notices::read(app, provider))
    }))
    .await;
    let mut saved = Ok(());
    for (provider, (result, dates)) in providers.iter().zip(&lists) {
        saved = saved.and(store(app, provider, result).await);
        if let Some(dates) = dates {
            saved = saved.and(retirement::store(app, provider, dates).await);
        }
        outcome.insert(
            (*provider).to_owned(),
            json!(result.as_ref().err().copied().unwrap_or("ok")),
        );
    }
    // The expiry releases the lock if this command cannot.
    let _: Result<(), _> = redis::cmd("DEL").arg(LOCK).query_async(&mut redis).await;
    saved.map(|()| outcome)
}

async fn refresh(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let outcome = update(&app).await?;
    // Trials can outlast this request.
    tokio::spawn(cloud_routes::follow(app.clone()));
    audit(
        &app,
        &headers,
        "model_catalog.refresh",
        Some("__platform__"),
        json!({"providers":outcome}),
    )
    .await?;
    view(&app).await
}

async fn read(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    view(&app).await
}

#[derive(Default)]
struct Usage {
    platform: BTreeSet<String>,
    device: bool,
    tenants: i64,
}

type UsageMap = BTreeMap<(String, String), Usage>;

fn slots(route: &Value) -> impl Iterator<Item = (String, String)> {
    ["primary", "fallback"].into_iter().filter_map(|slot| {
        let slot = &route[slot];
        (slot["tier"] == "cloud").then_some(())?;
        Some((
            slot["provider"].as_str()?.to_owned(),
            slot["model"].as_str()?.to_owned(),
        ))
    })
}

fn configured_usage(routing: &Value, device: &Value) -> UsageMap {
    let mut usage = UsageMap::new();
    for kind in ["sync", "async"] {
        for (task, route) in routing["task_routing"][kind]
            .as_object()
            .into_iter()
            .flatten()
        {
            for key in slots(route) {
                usage.entry(key).or_default().platform.insert(task.clone());
            }
        }
    }
    for key in slots(&device["text_routing"]) {
        usage.entry(key).or_default().device = true;
    }
    usage
}

pub(crate) async fn library(app: &Gateway, registry: &Value) -> Result<Vec<Value>, Error> {
    // Sites installed before this file existed keep their own catalog directory.
    if !tokio::fs::try_exists(app.config.root.join(LIBRARY))
        .await
        .map_err(|_| Error::backend())?
    {
        return Ok(Vec::new());
    }
    let doc = app.config.shared_yaml(LIBRARY).await?;
    let registered: BTreeSet<_> = registry["registry"]
        .as_object()
        .into_iter()
        .flat_map(|models| models.values())
        .filter_map(|model| model["huggingface"].as_str())
        .collect();
    Ok(doc["library"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|item| item["id"].is_string() && item["source"].is_string())
        .map(|item| {
            let mut row =
                json!({"registered":registered.contains(item["source"].as_str().unwrap_or(""))});
            for field in [
                "id",
                "name",
                "publisher",
                "source",
                "repository",
                "kind",
                "parameters_b",
                "license",
                "license_url",
                "requires_acceptance",
                "notes",
            ] {
                row[field] = item[field].clone();
            }
            row
        })
        .collect())
}

async fn view(app: &Gateway) -> Result<Json<Value>, Error> {
    let cfg = &app.config;
    let (catalog, routing, devices, registry) = tokio::try_join!(
        cfg.shared_yaml("providers.yaml"),
        cfg.shared_yaml("models/routing.yaml"),
        cfg.shared_yaml("device-profiles.yaml"),
        cfg.shared_yaml("models/registry.yaml"),
    )?;
    let local = library(app, &registry).await?;
    let mut usage = configured_usage(&routing, &devices["profiles"][&cfg.device_profile]);
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    let (sources, models, tenants) = tokio::try_join!(
        db.query(
            "SELECT provider,jsonb_build_object(
               'attempted_at',to_char(attempted_at AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'),
               'refreshed_at',to_char(refreshed_at AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'),
               'error',error,'retirements_error',retirements_error,'retirements_read_at',
               to_char(retirements_read_at AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'))
             FROM model_catalog_sources",
            &[],
        ),
        db.query(
            "SELECT provider,model,jsonb_build_object(
               'display_name',display_name,'listed',missing_since IS NULL,
               'new',missing_since IS NULL AND first_seen>s.first_refreshed_at
                 AND first_seen>now()-interval '14 days',
               'first_seen',to_char(first_seen AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'),
               'missing_since',to_char(missing_since AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'))
             FROM model_catalog JOIN model_catalog_sources s USING (provider)",
            &[],
        ),
        db.query(
            "SELECT slot.value->>'provider',slot.value->>'model',count(DISTINCT tenant_id)
             FROM tenant_policies,
               jsonb_each(CASE jsonb_typeof(policy_json->'task_overrides')
                 WHEN 'object' THEN policy_json->'task_overrides' ELSE '{}' END) task,
               jsonb_each(CASE jsonb_typeof(task.value) WHEN 'object' THEN task.value ELSE '{}' END) slot
             WHERE slot.key IN ('primary','fallback') AND slot.value->>'tier'='cloud'
               AND slot.value->>'provider' IS NOT NULL AND slot.value->>'model' IS NOT NULL
             GROUP BY 1,2",
            &[],
        ),
    )
    .map_err(|_| Error::backend())?;
    let mut retirements = retirement::load(&db).await?;
    for row in tenants {
        usage.entry((row.get(0), row.get(1))).or_default().tenants = row.get(2);
    }
    let sources: BTreeMap<String, Value> =
        sources.iter().map(|row| (row.get(0), row.get(1))).collect();
    let mut discovered: BTreeMap<String, BTreeMap<String, Value>> = BTreeMap::new();
    for row in &models {
        discovered
            .entry(row.get(0))
            .or_default()
            .insert(row.get(1), row.get(2));
    }
    let mut providers = Vec::new();
    for (id, spec) in catalog["providers"].as_object().into_iter().flatten() {
        if spec["tier"] != "cloud" {
            continue;
        }
        let source = sources.get(id).cloned().unwrap_or(Value::Null);
        let live = !source["refreshed_at"].is_null();
        let mut rows = discovered.remove(id).unwrap_or_default();
        // Packaged IDs remain visible before the first refresh and after withdrawal.
        for model in spec["models"].as_object().into_iter().flat_map(Map::keys) {
            rows.entry(model.clone()).or_insert_with(|| {
                json!({"display_name":null,"listed":if live {json!(false)} else {Value::Null},
                    "new":false,"first_seen":null,"missing_since":null})
            });
        }
        let rows: Vec<_> = rows
            .into_iter()
            .map(|(model, mut row)| {
                let used = usage
                    .remove(&(id.clone(), model.clone()))
                    .unwrap_or_default();
                row["retirement"] = retirements
                    .remove(&(id.clone(), model.clone()))
                    .map_or(Value::Null, |entry| entry.view);
                row["registered"] = json!(spec["models"].get(&model).is_some());
                row["in_use"] = json!({"platform_tasks":used.platform,"device":used.device,"tenants":used.tenants});
                row["id"] = json!(model);
                row
            })
            .collect();
        providers.push(json!({
            "id":id,
            "display_name":spec["display_name"].as_str().unwrap_or(id),
            "key_status":app.cloud.status(id),
            "source":if live {"live"} else {"packaged"},
            "attempted_at":source["attempted_at"],
            "refreshed_at":source["refreshed_at"],
            "error":source["error"],
            "retirements_read_at":source["retirements_read_at"],
            "retirements_error":source["retirements_error"],
            "models":rows,
        }));
    }
    Ok(Json(json!({"providers":providers,"local":local})))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn usage_covers_platform_and_device_cloud_slots_only() {
        let cloud = |model: &str| json!({"tier":"cloud","provider":"p","model":model});
        let routing = json!({"task_routing":{
            "sync":{"chat":{"primary":{"tier":"local","model":"l"},"fallback":cloud("a")}},
            "async":{"enrich":{"primary":cloud("a")},"other":{"primary":null}}
        }});
        let usage = configured_usage(&routing, &json!({"text_routing":{"primary":cloud("b")}}));
        assert_eq!(usage.len(), 2);
        let used = &usage[&("p".to_owned(), "a".to_owned())];
        assert_eq!(used.platform, ["chat", "enrich"].map(str::to_owned).into());
        assert!(!used.device && usage[&("p".to_owned(), "b".to_owned())].device);
        assert!(configured_usage(&Value::Null, &Value::Null).is_empty());
    }
}
