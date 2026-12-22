//! Validate the complete routing candidate before the shared file is replaced.
use super::{Settings, TEXT_TASKS, entries, invalid, local_provider};
use crate::{
    Error,
    cloud_routes::overlay,
    tenants::policy::{valid_override, valid_slot},
};
use serde_json::{Value, json};
use yaml_serde::Value as Yaml;

impl Settings {
    fn model(&self, id: &Value, family: &str) -> bool {
        id.as_str()
            .is_some_and(|name| self.registry[name]["family"] == family)
    }

    fn valid_task(&self, task: &str, config: &Value) -> bool {
        let text = TEXT_TASKS.contains(&task);
        if !config.is_object()
            || (text && config["primary"].is_null())
            || config
                .get("stream")
                .is_some_and(|v| !v.is_boolean() || (v == true && task != "chat_completions"))
            || config
                .get("default_max_ms")
                .is_some_and(|ms| ms.as_u64().is_none_or(|ms| ms == 0))
        {
            return false;
        }
        for slot in ["primary", "fallback"] {
            if !config[slot].is_null()
                && (!(text || (task == "vision_analyze" && slot == "fallback"))
                    || !valid_slot(task, &config[slot], &self.registry, &self.providers))
            {
                return false;
            }
        }
        let model = &config["model"];
        let quality = &config["quality_override"];
        let models_ok = match task {
            "image_generate" => {
                self.model(model, "image_gen")
                    && (quality.is_null() || self.model(quality, "image_gen"))
            }
            "voice_clone" => self.model(model, "tts") && quality.is_null(),
            _ => model.is_null() && quality.is_null(),
        };
        if !models_ok {
            return false;
        }
        let pipeline = &config["pipeline"];
        let schema: &[(&str, &str)] = match task {
            "vision_analyze" | "recognize" => &[
                ("labels", "vlm"),
                ("moderation", "vlm"),
                ("faces", "face"),
                ("text", "ocr"),
            ],
            "video_keyframe" => &[("extract", "ffmpeg"), ("analyze", "vlm")],
            _ => return !pipeline.is_object(),
        };
        pipeline
            .as_object()
            .is_some_and(|fields| fields.len() == schema.len())
            && schema.iter().all(|&(step, family)| {
                if family == "ffmpeg" {
                    return pipeline[step] == "ffmpeg";
                }
                self.model(&pipeline[step], family)
                    && (task != "vision_analyze" || local_provider(&self.providers, step).is_some())
            })
    }

    fn valid_worker(&self, def: &Value) -> bool {
        if def["tier"] == "cloud" {
            return true;
        }
        let Some(worker) = def["worker_service"].as_str() else {
            return false;
        };
        if def["tier"] != "local"
            || !matches!(
                worker,
                "llm-service"
                    | "vlm-service"
                    | "face-service"
                    | "ocr-service"
                    | "image-gen-service"
                    | "tts-service"
                    | "video-service"
                    | "transform-service"
            )
        {
            return false;
        }
        let mut groups = entries(&self.groups).filter(|(_, group)| {
            group
                .as_array()
                .is_some_and(|members| members.iter().any(|name| name == worker))
        });
        matches!(groups.next(), Some(("A" | "B" | "C" | "light", _))) && groups.next().is_none()
    }

    fn valid_device(&self, device: &Value) -> bool {
        crate::gpu::validate_profile(device).is_ok()
            && entries(&device["models"]).all(|(key, model)| {
                let family = match key {
                    "llm_fast" => "llm",
                    "image_gen_quality" => "image_gen",
                    _ => key,
                };
                model.is_null() || self.model(model, family)
            })
            && device.get("text_routing").is_none_or(|route| {
                TEXT_TASKS
                    .iter()
                    .all(|name| valid_override(name, route, &self.registry, &self.providers))
            })
    }

    /// Apply the site additions of the candidate itself, not those on disk.
    fn extended(&self, doc: &Yaml) -> Result<Self, Error> {
        let mut providers = overlay::json(&json!({"providers":self.providers}))?;
        let mut devices = overlay::json(&json!({"profiles":self.profiles}))?;
        overlay::providers(&mut providers, doc);
        overlay::devices(&mut devices, doc);
        let plain = |yaml| serde_json::to_value::<Yaml>(yaml).map_err(|_| invalid());
        Ok(Self {
            providers: plain(providers)?["providers"].take(),
            profiles: plain(devices)?["profiles"].take(),
            ..self.clone()
        })
    }

    pub(crate) fn validate(&self, doc: &Yaml) -> Result<(), Error> {
        self.extended(doc)?.check(doc)
    }

    fn check(&self, doc: &Yaml) -> Result<(), Error> {
        let doc = serde_json::to_value(doc).map_err(|_| invalid())?;
        if !overlay::valid(&doc) {
            return Err(invalid());
        }
        let valid_routes = ["sync", "async"].iter().all(|kind| {
            let routes = &doc["task_routing"][*kind];
            routes.as_object().is_some_and(|m| !m.is_empty())
                && entries(routes).all(|(name, config)| self.valid_task(name, config))
        });
        let job_ok = |id: &str| id == "vision_pipeline" || self.providers[id]["tier"] == "local";
        if valid_routes
            && self.speech().is_some_and(|(_, model)| model == "espeak-ng")
            && entries(&self.providers).all(|(_, def)| self.valid_worker(def))
            && entries(&self.profiles).all(|(_, device)| self.valid_device(device))
            && entries(&self.defaults).all(|(family, models)| {
                entries(models).all(|(_, model)| model.is_null() || self.model(model, family))
            })
            && entries(&self.jobs).all(|(_, target)| match target {
                Value::String(id) => job_ok(id),
                Value::Object(ids) => ids.keys().all(|id| job_ok(id)),
                _ => false,
            })
        {
            Ok(())
        } else {
            Err(invalid())
        }
    }
}
