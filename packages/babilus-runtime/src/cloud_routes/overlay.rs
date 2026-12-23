//! Site additions stored beside task routing. They extend the packaged catalogs
//! in memory, so a release update cannot separate a route from its registration.
use serde_json::Value as Json;
use yaml_serde::Value as Yaml;

pub(crate) const MODELS: &str = "cloud_models";
pub(crate) const DEVICES: &str = "device_text_routing";
pub(crate) const STATE: &str = "cloud_routes";

fn entries(value: Option<&Yaml>) -> impl Iterator<Item = (&str, &Yaml)> {
    value
        .and_then(Yaml::as_mapping)
        .into_iter()
        .flatten()
        .filter_map(|(key, value)| Some((key.as_str()?, value)))
}

/// Register additional models of known cloud providers. Provider addresses,
/// credentials and capabilities stay in the packaged catalog.
pub(crate) fn providers(catalog: &mut Yaml, routing: &Yaml) {
    for (provider, models) in entries(routing.get(MODELS)) {
        let Some(spec) = catalog
            .get_mut("providers")
            .and_then(|all| all.get_mut(provider))
            .filter(|spec| spec.get("tier").and_then(Yaml::as_str) == Some("cloud"))
            .and_then(Yaml::as_mapping_mut)
        else {
            continue;
        };
        let Some(known) = spec
            .entry(Yaml::from("models"))
            .or_insert(Yaml::Mapping(Default::default()))
            .as_mapping_mut()
        else {
            continue;
        };
        for (model, added) in entries(Some(models)) {
            let Some(entry) = known
                .entry(Yaml::from(model))
                .or_insert(Yaml::Mapping(Default::default()))
                .as_mapping_mut()
            else {
                continue;
            };
            let mut tasks = entry
                .get("use")
                .and_then(Yaml::as_sequence)
                .cloned()
                .unwrap_or_default();
            for task in added
                .get("use")
                .and_then(Yaml::as_sequence)
                .into_iter()
                .flatten()
            {
                if !tasks.contains(task) {
                    tasks.push(task.clone());
                }
            }
            entry.insert(Yaml::from("use"), Yaml::Sequence(tasks));
            // The latest trial decides. Its absence means the provider default.
            match added.get("effort") {
                Some(effort) => entry.insert(Yaml::from("effort"), effort.clone()),
                None => entry.remove("effort"),
            };
        }
    }
}

/// Replace a cloud slot the device profile already has.
pub(crate) fn devices(catalog: &mut Yaml, routing: &Yaml) {
    for (profile, slots) in entries(routing.get(DEVICES)) {
        for (slot, value) in entries(Some(slots)) {
            if let Some(target) = catalog
                .get_mut("profiles")
                .and_then(|all| all.get_mut(profile))
                .and_then(|device| device.get_mut("text_routing"))
                .and_then(|route| route.get_mut(slot))
                .filter(|current| current.get("tier").and_then(Yaml::as_str) == Some("cloud"))
            {
                *target = value.clone();
            }
        }
    }
}

pub(crate) fn valid(routing: &Json) -> bool {
    let object = |key: &str| routing[key].is_null() || routing[key].is_object();
    object(MODELS)
        && object(DEVICES)
        && object(STATE)
        && routing[STATE]
            .as_object()
            .into_iter()
            .flat_map(|routes| routes.values())
            .all(|state| {
                (state["mode"].is_null()
                    || ["notify", "successor", "newest"]
                        .iter()
                        .any(|mode| state["mode"] == *mode))
                    && (state["successor"].is_null()
                        || ["provider", "model"]
                            .iter()
                            .all(|key| state["successor"][key].is_string()))
            })
        && routing[MODELS]
            .as_object()
            .into_iter()
            .flat_map(|providers| providers.values())
            .all(|models| {
                models.as_object().is_some_and(|models| {
                    models.values().all(|spec| {
                        spec["use"]
                            .as_array()
                            .is_some_and(|tasks| tasks.iter().all(Json::is_string))
                            && spec.get("effort").is_none_or(|effort| {
                                ["none", "minimal", "low"].iter().any(|v| effort == v)
                            })
                    })
                })
            })
}

pub(crate) fn json(value: &Json) -> Result<Yaml, crate::Error> {
    yaml_serde::to_value(value).map_err(|_| crate::config_write::unavailable())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn apply(change: fn(&mut Yaml, &Yaml), catalog: Json, routing: Json) -> Json {
        let mut catalog = json(&catalog).ok().unwrap();
        change(&mut catalog, &json(&routing).ok().unwrap());
        serde_json::to_value(catalog).unwrap()
    }

    #[test]
    fn additions_cannot_create_providers_or_change_their_endpoint() {
        let catalog = json!({"providers":{
            "p":{"tier":"cloud","base_url":"https://p.invalid","models":{"old":{"use":["a"],"effort":"low"}}},
            "local":{"tier":"local"}}});
        let routing = json!({"cloud_models":{
            "p":{"new":{"use":["a"],"effort":"none"},"old":{"use":["a","b"]},"base_url":{"use":[]}},
            "local":{"x":{"use":["a"]}},"unknown":{"x":{"use":["a"]}}}});
        let result = apply(providers, catalog.clone(), routing);
        assert_eq!(result["providers"]["p"]["base_url"], "https://p.invalid");
        assert_eq!(
            result["providers"]["p"]["models"]["old"],
            json!({"use":["a","b"]})
        );
        assert_eq!(result["providers"]["p"]["models"]["new"]["effort"], "none");
        assert_eq!(result["providers"]["local"], json!({"tier":"local"}));
        assert!(result["providers"].get("unknown").is_none());
        for ignored in [
            json!({}),
            json!({"cloud_models":[]}),
            json!({"cloud_models":{"p":1}}),
        ] {
            assert_eq!(apply(providers, catalog.clone(), ignored), catalog);
        }
    }

    #[test]
    fn device_changes_replace_existing_cloud_slots_only() {
        let slot = |model: &str| json!({"tier":"cloud","provider":"p","model":model});
        let catalog = json!({"profiles":{
            "cpu":{"text_routing":{"primary":slot("a"),"fallback":{"tier":"local","model":"l"}}},
            "gpu":{"models":{}}}});
        let change = json!({"device_text_routing":{
            "cpu":{"primary":slot("b"),"fallback":slot("b")},"gpu":{"primary":slot("b")}}});
        let result = apply(devices, catalog, change);
        assert_eq!(
            result["profiles"]["cpu"]["text_routing"]["primary"]["model"],
            "b"
        );
        assert_eq!(
            result["profiles"]["cpu"]["text_routing"]["fallback"]["model"],
            "l"
        );
        assert_eq!(result["profiles"]["gpu"], json!({"models":{}}));
    }

    #[test]
    fn malformed_additions_are_rejected() {
        assert!(valid(&json!({})));
        assert!(valid(
            &json!({"cloud_models":{"p":{"m":{"use":["a"],"effort":"low"}}}})
        ));
        for bad in [
            json!({"cloud_models":[]}),
            json!({"cloud_models":{"p":{"m":{}}}}),
            json!({"cloud_models":{"p":{"m":{"use":[1]}}}}),
            json!({"cloud_models":{"p":{"m":{"use":[],"effort":"max"}}}}),
            json!({"device_text_routing":1}),
            json!({"cloud_routes":"x"}),
            json!({"cloud_routes":{"a.primary":{"mode":"always"}}}),
            json!({"cloud_routes":{"a.primary":{"successor":{"model":"m"}}}}),
        ] {
            assert!(!valid(&bad), "{bad}");
        }
    }
}
