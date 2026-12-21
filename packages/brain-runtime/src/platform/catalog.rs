//! Read-only catalog views. Manual publication stays blocked until verification exists.
use super::audit;
use crate::{Error, Gateway};
use axum::{
    Json,
    extract::{Path, State},
    http::{HeaderMap, StatusCode},
};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use yaml_serde::Value as Yaml;

const REGISTRY: &str = "models/registry.yaml";

fn entries(value: &Yaml) -> impl Iterator<Item = (&str, &Yaml)> {
    value
        .as_mapping()
        .into_iter()
        .flatten()
        .filter_map(|(key, value)| Some((key.as_str()?, value)))
}

pub(super) async fn models(
    State(app): State<Gateway>,
    headers: HeaderMap,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let (registry, defaults, manifest) = tokio::try_join!(
        app.config.ordered_yaml(REGISTRY),
        app.config.yaml("models/defaults.yaml"),
        app.config.yaml("models/manifest.yaml")
    )?;
    let production: BTreeSet<_> = defaults["models"]
        .as_object()
        .into_iter()
        .flat_map(|map| map.values())
        .filter_map(|spec| spec["production"].as_str())
        .collect();
    let models = &registry["registry"];
    let families: BTreeSet<_> = entries(models)
        .filter_map(|(_, meta)| meta["family"].as_str())
        .collect();
    // The current gateway marks both YAML defaults and Redis selections as production.
    let mut selections = BTreeMap::new();
    if !families.is_empty() {
        let keys: Vec<_> = families
            .iter()
            .map(|f| format!("models:production:{f}"))
            .collect();
        let selected: Vec<Option<String>> = redis::cmd("MGET")
            .arg(&keys)
            .query_async(&mut app.stores.redis.clone())
            .await
            .map_err(|_| Error::backend())?;
        selections.extend(families.into_iter().zip(selected));
    }
    let version = manifest["version"].as_str().unwrap_or("");
    let rows: Vec<_> = entries(models)
        .filter(|(_, meta)| meta.is_mapping())
        .map(|(id, meta)| {
            let family = meta["family"].as_str();
            let selected = family
                .and_then(|f| selections.get(f))
                .and_then(Option::as_deref);
            let active = production.contains(id) || selected == Some(id);
            json!({
                "id":id, "type":family, "version":version,
                "status":if active {"production"} else {"registered"},
                "mutex_group":meta["mutex_group"],
            })
        })
        .collect();
    Ok(Json(json!({"models":rows})))
}

pub(super) async fn promote(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Result<(), Error> {
    app.admin(&headers)?;
    let registry = app.config.yaml(REGISTRY).await?;
    if registry["registry"].get(&id).is_none() {
        return Err(Error::new(
            StatusCode::NOT_FOUND,
            "MODEL_NOT_FOUND",
            "Model not found",
        ));
    }
    const CODE: &str = "MODEL_PROMOTION_UNAVAILABLE";
    // The caller may provide a path or a secret. Only audit the known registry ID.
    audit(
        &app,
        &headers,
        "model.promote_rejected",
        None,
        json!({"model_id": id, "code": CODE}),
    )
    .await?;
    Err(Error::new(
        StatusCode::CONFLICT,
        CODE,
        "Verified weights, independent evaluation and worker activation required",
    ))
}

fn provider(id: &str, spec: &Yaml, cloud_status: &str) -> Option<Value> {
    let tier = spec["tier"]
        .as_str()
        .filter(|tier| matches!(*tier, "local" | "cloud"))?;
    let capabilities = spec["capabilities"]
        .as_sequence()
        .map(Vec::as_slice)
        .unwrap_or_default();
    let mut models = Vec::new();
    let mut tasks = BTreeMap::new();
    for (name, model) in entries(&spec["models"]) {
        models.push(name);
        if let Some(usage) = model["use"].as_sequence() {
            let selected: Vec<_> = capabilities
                .iter()
                .filter(|task| usage.contains(task))
                .collect();
            tasks.insert(name, selected);
        }
    }
    Some(json!({
        "id": id, "tier": tier,
        "display_name": spec["display_name"].as_str().filter(|v|!v.is_empty()).unwrap_or(id),
        "base_url": spec["base_url"].as_str().unwrap_or(""),
        "default_model": spec["default_model"].as_str().unwrap_or(""),
        "key_status": if tier=="local"{"n/a"}else{cloud_status},
        "model_ids": models, "capabilities": capabilities, "model_tasks": tasks,
    }))
}

pub(super) async fn providers(
    State(app): State<Gateway>,
    headers: HeaderMap,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let doc = app.config.ordered_yaml("providers.yaml").await?;
    let ordered: BTreeMap<_, _> = entries(&doc["providers"]).collect();
    let rows: Vec<_> = ordered
        .into_iter()
        .filter_map(|(id, spec)| provider(id, spec, app.cloud.status(id)))
        .collect();
    Ok(Json(json!({"providers":rows})))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn catalog_filters_capabilities_and_keeps_model_order_without_disclosing_settings() {
        let spec: Yaml = yaml_serde::from_str(
            r#"
tier: cloud
api_key_env: PATH
capabilities: [translate, summarize]
models:
  z:
    use: [summarize, other, translate]
  a:
    use: []
"#,
        )
        .unwrap();
        let row = provider("test", &spec, "missing").unwrap();
        assert_eq!(row["model_ids"], json!(["z", "a"]));
        assert_eq!(row["model_tasks"]["z"], json!(["translate", "summarize"]));
        assert_eq!(row["key_status"], "missing");
        assert!(!row.to_string().contains("PATH"));
    }
}
