//! Replace the model behind an existing cloud route. The provider must list the
//! model and answer a trial request first. A failed trial leaves routing as it was.
//! Tenant consent, quotas and overrides are never changed here.
pub(crate) mod overlay;
pub(crate) mod retirement;

use crate::{
    Error, Gateway,
    cloud::{
        series,
        trial::{self, Kind},
    },
    config_write::{self, Revision},
    platform::{actor, audit_as},
    routing_catalog::{self, FILE, TEXT_TASKS},
};
use axum::{
    Json, Router,
    extract::{Path, State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    routing::{get, put},
};
use retirement::Retirements;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use yaml_serde::Value as Yaml;

const AUTOMATIC: &str = "automatic-update";

pub fn routes() -> Router<Gateway> {
    Router::new()
        .route("/v1/admin/cloud/routes", get(read))
        .route("/v1/admin/cloud/routes/{route_id}", put(update))
        .route("/v1/admin/cloud/retirements", put(retirement::update))
}

/// What the platform may do without an administrator.
#[derive(Clone, Copy, Default, PartialEq, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
enum Mode {
    Notify,
    /// Change to the approved successor when the current model retires.
    #[default]
    Successor,
    /// Also follow newer versions of the same series.
    Newest,
}

#[derive(Clone, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Model {
    provider: String,
    model: String,
}

struct Route {
    id: String,
    /// `None` is the device profile's own text route.
    task: Option<(&'static str, String)>,
    slot: &'static str,
    provider: String,
    model: String,
    overridden: bool,
}

impl Route {
    fn state_key(&self, profile: &str) -> String {
        match self.task {
            Some(_) => self.id.clone(),
            None => format!("device.{profile}.{}", self.slot),
        }
    }

    fn task(&self) -> Option<&str> {
        self.task.as_ref().map(|(_, task)| task.as_str())
    }

    /// Every task a replacement must be registered for.
    fn uses(&self) -> Vec<&str> {
        match self.task() {
            None => TEXT_TASKS.to_vec(),
            Some("vision_analyze") => vec!["labels", "moderation"],
            Some(task) => vec![task],
        }
    }

    fn kind(&self) -> Kind {
        match self.task() {
            Some("vision_analyze") => Kind::Vision,
            task => Kind::Text {
                stream: task.is_none_or(|t| t == "chat_completions"),
            },
        }
    }
}

fn cloud_slot(value: &Value) -> Option<(String, String)> {
    (value["tier"] == "cloud").then_some(())?;
    Some((
        value["provider"].as_str()?.to_owned(),
        value["model"].as_str()?.to_owned(),
    ))
}

fn configured(routing: &Value, device: &Value) -> Vec<Route> {
    let mut found = Vec::new();
    let device = &device["text_routing"];
    for slot in ["primary", "fallback"] {
        if let Some((provider, model)) = cloud_slot(&device[slot]) {
            found.push(Route {
                id: format!("device.{slot}"),
                task: None,
                slot,
                provider,
                model,
                overridden: false,
            });
        }
    }
    for kind in ["sync", "async"] {
        for (task, config) in routing["task_routing"][kind]
            .as_object()
            .into_iter()
            .flatten()
        {
            for slot in ["primary", "fallback"] {
                if let Some((provider, model)) = cloud_slot(&config[slot]) {
                    found.push(Route {
                        id: format!("{task}.{slot}"),
                        overridden: TEXT_TASKS.contains(&task.as_str())
                            && device.get(slot).is_some(),
                        task: Some((kind, task.clone())),
                        slot,
                        provider,
                        model,
                    });
                }
            }
        }
    }
    found
}

struct Snapshot {
    revision: String,
    routing: Value,
    routes: Vec<Route>,
    providers: std::sync::Arc<Value>,
    listed: BTreeMap<String, BTreeMap<String, Option<String>>>,
    attempts: BTreeMap<String, Value>,
    retirements: Retirements,
}

impl Snapshot {
    async fn load(app: &Gateway) -> Result<Self, Error> {
        let cfg = &app.config;
        let (file, providers, devices) = tokio::try_join!(
            config_write::read(app, FILE),
            cfg.shared_yaml("providers.yaml"),
            cfg.shared_yaml("device-profiles.yaml"),
        )?;
        let routing =
            serde_json::to_value(file.document).map_err(|_| config_write::unavailable())?;
        let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
        let retirements = retirement::load(&db).await?;
        let (rows, attempts) = tokio::try_join!(
            db.query(
                "SELECT provider,model,display_name FROM model_catalog WHERE missing_since IS NULL",
                &[],
            ),
            db.query(
                "SELECT route,jsonb_build_object('model',model,'error',error,'attempted_at',
                   to_char(attempted_at AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'))
                 FROM cloud_route_attempts",
                &[],
            ),
        )
        .map_err(|_| Error::backend())?;
        let mut listed = BTreeMap::<String, BTreeMap<_, _>>::new();
        for row in rows {
            listed
                .entry(row.get(0))
                .or_default()
                .insert(row.get(1), row.get(2));
        }
        Ok(Self {
            routes: configured(&routing, &devices["profiles"][&cfg.device_profile]),
            revision: file.revision,
            routing,
            providers,
            listed,
            attempts: attempts.iter().map(|r| (r.get(0), r.get(1))).collect(),
            retirements,
        })
    }

    fn state(&self, app: &Gateway, route: &Route) -> &Value {
        &self.routing[overlay::STATE][&route.state_key(&app.config.device_profile)]
    }

    fn mode(&self, app: &Gateway, route: &Route) -> Mode {
        Mode::deserialize(&self.state(app, route)["mode"]).unwrap_or_default()
    }

    fn successor(&self, app: &Gateway, route: &Route) -> Option<Model> {
        Model::deserialize(&self.state(app, route)["successor"])
            .ok()
            .filter(|next| !next.is(&route.provider, &route.model))
    }

    fn retiring(&self, provider: &str, model: &str) -> bool {
        self.retirements
            .get(&(provider.to_owned(), model.to_owned()))
            .is_some_and(|entry| entry.due)
    }

    fn listed(&self, provider: &str, model: &str) -> Option<bool> {
        Some(self.listed.get(provider)?.contains_key(model))
    }

    /// Whether the model may serve the route. A trial still has to pass.
    fn eligible(&self, app: &Gateway, route: &Route, provider: &str, model: &str) -> bool {
        let spec = &self.providers["providers"][provider];
        spec["tier"] == "cloud"
            && app.cloud.configured(provider)
            && self.listed(provider, model) == Some(true)
            && route.uses().iter().all(|task| {
                spec["capabilities"]
                    .as_array()
                    .is_some_and(|list| list.iter().any(|item| item == task))
            })
    }

    fn newer(&self, route: &Route) -> Option<&str> {
        series::newer(&route.model, self.listed.get(&route.provider)?.keys())
    }

    fn view(&self, app: &Gateway) -> Value {
        let routes: Vec<_> = self
            .routes
            .iter()
            .map(|route| {
                let state = self.state(app, route);
                let mode = self.mode(app, route);
                let successor = self.successor(app, route).map(|next| {
                    json!({"provider":next.provider,"model":next.model,
                        "eligible":self.eligible(app, route, &next.provider, &next.model)
                            && !self.retiring(&next.provider, &next.model)})
                });
                let retirement = self
                    .retirements
                    .get(&(route.provider.clone(), route.model.clone()));
                // A manual catalog edit makes the recorded predecessor obsolete.
                let current = state["provider"] == route.provider && state["model"] == route.model;
                json!({
                    "id":route.id,
                    "task":route.task(),
                    "slot":route.slot,
                    "provider":route.provider,
                    "model":route.model,
                    "listed":self.listed(&route.provider, &route.model),
                    "key_status":app.cloud.status(&route.provider),
                    "overridden_by_device":route.overridden,
                    "mode":mode,
                    "switch_on":retirement
                        .filter(|_| mode != Mode::Notify && successor.is_some())
                        .and_then(|entry| entry.switch_on.as_deref()),
                    "successor":successor,
                    "retirement":retirement.map(|entry| &entry.view),
                    "newer":self.newer(route),
                    "previous":if current {state["previous"].clone()} else {Value::Null},
                    "last_failure":self.attempts.get(&route.state_key(&app.config.device_profile)),
                })
            })
            .collect();
        json!({"revision":self.revision,"device_profile":app.config.device_profile,"routes":routes})
    }
}

async fn read(State(app): State<Gateway>, headers: HeaderMap) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    Ok(Json(Snapshot::load(&app).await?.view(&app)))
}

impl Model {
    fn is(&self, provider: &str, model: &str) -> bool {
        self.provider == provider && self.model == model
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Update {
    revision: Revision,
    provider: String,
    model: String,
    mode: Mode,
    // An absent field must not silently remove an approved successor.
    #[serde(deserialize_with = "Option::deserialize")]
    successor: Option<Model>,
}

enum Refused {
    Ineligible,
    Trial(&'static str),
    Other(Error),
}

impl From<Error> for Refused {
    fn from(error: Error) -> Self {
        Self::Other(error)
    }
}

impl From<Refused> for Error {
    fn from(refused: Refused) -> Self {
        let message = match refused {
            Refused::Other(error) => return error,
            Refused::Ineligible => {
                return Self::new(
                    StatusCode::CONFLICT,
                    "CLOUD_MODEL_UNAVAILABLE",
                    "The provider has no key, does not support this task, does not list this model or retires it soon",
                );
            }
            Refused::Trial("rejected") => "The provider rejected a trial request for this model",
            Refused::Trial("unauthorized") => "The provider key has no access to this model",
            Refused::Trial("not_found") => "The provider does not serve this model for this task",
            Refused::Trial("invalid_response") => "The model returned no usable trial answer",
            Refused::Trial(_) => "The provider did not answer the trial request",
        };
        Self::new(StatusCode::CONFLICT, "MODEL_TRIAL_FAILED", message)
    }
}

fn set(doc: &mut Yaml, path: &[&str], value: &Value) -> Result<(), Error> {
    let mut node = doc;
    for key in path {
        node = node
            .as_mapping_mut()
            .ok_or_else(config_write::unavailable)?
            .entry(Yaml::from(*key))
            .or_insert(Yaml::Mapping(Default::default()));
    }
    *node = overlay::json(value)?;
    Ok(())
}

async fn switch(
    app: &Gateway,
    snapshot: &Snapshot,
    route: &Route,
    edit: Update,
    who: &str,
    reason: &str,
) -> Result<(), Refused> {
    let Update {
        revision,
        provider,
        model,
        mode,
        successor,
    } = edit;
    // A model cannot succeed itself. This also clears a successor once it is used.
    let successor = successor.filter(|next| !next.is(&provider, &model));
    let changed = (&provider, &model) != (&route.provider, &route.model);
    let approved = successor
        .as_ref()
        .filter(|next| snapshot.successor(app, route).as_ref() != Some(next));
    let mut registration = None;
    let usable = |provider: &str, model: &str| snapshot.eligible(app, route, provider, model);
    if (changed && !usable(&provider, &model))
        || approved.is_some_and(|next| {
            !usable(&next.provider, &next.model) || snapshot.retiring(&next.provider, &next.model)
        })
    {
        return Err(Refused::Ineligible);
    }
    // Both trials share one time budget, below the console proxy's limit.
    let (effort, checked) = tokio::join!(
        async {
            match changed {
                true => trial::run(app, &provider, &model, route.kind()).await,
                false => Ok(None),
            }
        },
        async {
            match approved {
                Some(next) => trial::run(app, &next.provider, &next.model, route.kind()).await,
                None => Ok(None),
            }
        }
    );
    let effort = effort.map_err(Refused::Trial)?;
    checked.map_err(Refused::Trial)?;
    if changed {
        // Keep tasks registered by an earlier change of another route.
        let mut uses: Vec<_> = snapshot.routing[overlay::MODELS][&provider][&model]["use"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .collect();
        for task in route.uses() {
            if !uses.contains(&task) {
                uses.push(task);
            }
        }
        let mut entry = json!({"use":uses});
        if let Some(effort) = effort {
            entry["effort"] = json!(effort);
        }
        registration = Some(entry);
    }
    let profile = app.config.device_profile.clone();
    let key = route.state_key(&profile);
    let previous = if changed {
        json!({"provider":route.provider,"model":route.model})
    } else {
        snapshot.state(app, route)["previous"].clone()
    };
    let state = json!({"provider":provider,"model":model,"mode":mode,"successor":successor,
        "previous":previous});
    let target = json!({"tier":"cloud","provider":provider,"model":model});
    let (task, slot) = (route.task.clone(), route.slot);
    let details = json!({"route":key,"mode":mode,"successor":successor,"reason":reason,
        "from":{"provider":route.provider,"model":route.model},"to":{"provider":provider,"model":model}});
    let references = routing_catalog::references(app).await?;
    let state_key = key.clone();
    config_write::update(
        app,
        FILE,
        revision,
        move |doc| {
            if let Some(entry) = &registration {
                set(doc, &[overlay::MODELS, &provider, &model], entry)?;
                match &task {
                    Some((kind, task)) => set(doc, &["task_routing", kind, task, slot], &target)?,
                    None => set(doc, &[overlay::DEVICES, &profile, slot], &target)?,
                }
            }
            set(doc, &[overlay::STATE, &state_key], &state)
        },
        move |doc| references.validate(doc),
    )
    .await?;
    config_write::invalidate(app, "routing").await;
    let db = app.stores.pg.get().await.map_err(|_| Error::backend())?;
    db.execute("DELETE FROM cloud_route_attempts WHERE route=$1", &[&key])
        .await
        .map_err(|_| Error::backend())?;
    audit_as(
        &db,
        who,
        "cloud_route.update",
        Some("__platform__"),
        details,
    )
    .await?;
    Ok(())
}

async fn update(
    State(app): State<Gateway>,
    headers: HeaderMap,
    Path(id): Path<String>,
    body: Result<Json<Update>, JsonRejection>,
) -> Result<Json<Value>, Error> {
    app.admin(&headers)?;
    let Json(edit) = body.map_err(|_| Error::invalid())?;
    let snapshot = Snapshot::load(&app).await?;
    let route = snapshot
        .routes
        .iter()
        .find(|route| route.id == id)
        .ok_or_else(|| {
            Error::new(
                StatusCode::NOT_FOUND,
                "CLOUD_ROUTE_NOT_FOUND",
                "No cloud model is configured for this route",
            )
        })?;
    // Check before the trial, which is a paid provider request.
    edit.revision.check(&snapshot.revision)?;
    switch(&app, &snapshot, route, edit, &actor(&headers), "manual").await?;
    Ok(Json(Snapshot::load(&app).await?.view(&app)))
}

/// Try one automatic change. A failure stays visible until the next change.
async fn replace(
    app: &Gateway,
    snapshot: &Snapshot,
    route: &Route,
    target: Model,
    reason: &str,
) -> bool {
    let Ok(revision) = Revision::try_from(snapshot.revision.clone()) else {
        return false;
    };
    let edit = Update {
        revision,
        provider: target.provider,
        model: target.model.clone(),
        mode: snapshot.mode(app, route),
        successor: snapshot.successor(app, route),
    };
    let error = match switch(app, snapshot, route, edit, AUTOMATIC, reason).await {
        Ok(()) => return true,
        Err(Refused::Trial(error)) => error,
        Err(Refused::Ineligible) => "not_eligible",
        // Another writer won or a store failed. The next refresh tries again.
        Err(Refused::Other(_)) => return false,
    };
    if let Ok(db) = app.stores.pg.get().await {
        let _ = db
            .execute(
                "INSERT INTO cloud_route_attempts (route,model,error,attempted_at)
                 VALUES ($1,$2,$3,now()) ON CONFLICT (route) DO UPDATE
                 SET model=excluded.model,error=excluded.error,attempted_at=now()",
                &[
                    &route.state_key(&app.config.device_profile),
                    &target.model,
                    &error,
                ],
            )
            .await;
    }
    false
}

/// Why the current model needs its successor now. An earliest possible date is no
/// reason, and an unlisted alias can still answer.
async fn retired(app: &Gateway, snapshot: &Snapshot, route: &Route) -> Option<&'static str> {
    if snapshot.retiring(&route.provider, &route.model) {
        return Some("retirement");
    }
    if snapshot.listed(&route.provider, &route.model) != Some(false) {
        return None;
    }
    matches!(
        trial::run(app, &route.provider, &route.model, route.kind()).await,
        Err("not_found" | "rejected")
    )
    .then_some("not_served")
}

/// Apply each route's mode after a list refresh. Every change passes the same
/// trial as a manual one.
pub(crate) async fn follow(app: Gateway) {
    let Ok(first) = Snapshot::load(&app).await else {
        return;
    };
    for route in &first.routes {
        // Each write changes the revision and may register the next model.
        let Ok(snapshot) = Snapshot::load(&app).await else {
            return;
        };
        let Some(route) = snapshot.routes.iter().find(|r| r.id == route.id) else {
            continue;
        };
        let mode = snapshot.mode(&app, route);
        if mode == Mode::Newest
            && let Some(model) = snapshot
                .newer(route)
                .filter(|model| !snapshot.retiring(&route.provider, model))
        {
            let target = Model {
                provider: route.provider.clone(),
                model: model.to_owned(),
            };
            if replace(&app, &snapshot, route, target, "newer_version").await {
                continue;
            }
        }
        if mode != Mode::Notify
            && let Some(target) = snapshot.successor(&app, route)
            && let Some(reason) = retired(&app, &snapshot, route).await
        {
            if snapshot.retiring(&target.provider, &target.model) {
                continue;
            }
            replace(&app, &snapshot, route, target, reason).await;
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_configured_cloud_slots_are_routes() {
        let cloud = json!({"tier":"cloud","provider":"p","model":"m"});
        let local = json!({"tier":"local","model":"l"});
        let routing = json!({"task_routing":{
            "sync":{"text_translate":{"primary":local,"fallback":cloud},"vision_analyze":{"fallback":cloud}},
            "async":{"content_enrich":{"primary":cloud,"fallback":null}}}});
        let ids = |device: &Value| -> Vec<_> {
            configured(&routing, device)
                .into_iter()
                .map(|r| (r.id.clone(), r.overridden, r.state_key("cpu")))
                .collect()
        };
        let row = |id: &str, hidden, key: &str| (id.to_owned(), hidden, key.to_owned());
        assert_eq!(
            ids(&Value::Null),
            [
                row("text_translate.fallback", false, "text_translate.fallback"),
                row("vision_analyze.fallback", false, "vision_analyze.fallback"),
                row("content_enrich.primary", false, "content_enrich.primary"),
            ]
        );
        // A device slot wins over text tasks but not over vision.
        let device = json!({"text_routing":{"primary":cloud,"fallback":null}});
        assert_eq!(
            ids(&device),
            [
                row("device.primary", false, "device.cpu.primary"),
                row("text_translate.fallback", true, "text_translate.fallback"),
                row("vision_analyze.fallback", false, "vision_analyze.fallback"),
                row("content_enrich.primary", true, "content_enrich.primary"),
            ]
        );
    }
}
