//! Read each catalog from a single file descriptor. Atomic replacement changes the cache key.
use crate::{Error, cloud_routes::overlay};
use axum::http::StatusCode;
use serde_json::Value;
use std::{
    collections::HashMap,
    os::unix::fs::MetadataExt,
    path::{Component, PathBuf},
    sync::{Arc, Mutex},
};
use tokio::io::AsyncReadExt;
use yaml_serde::Value as Yaml;

const MAX_BYTES: u64 = 4 * 1024 * 1024;

#[derive(PartialEq, Eq)]
struct Version(u64, i64, i64, u64);

const ROUTING: &str = "models/routing.yaml";

// Preserve source order for catalog lists without changing canonical JSON elsewhere.
struct Catalog {
    ordered: Yaml,
    json: Arc<Value>,
}

// The packaged catalog, the routing file and their combination.
type Extended = (Arc<Catalog>, Arc<Catalog>, Arc<Catalog>);

pub struct Config {
    pub root: PathBuf,
    pub device_profile: String,
    pub embed_model: String,
    pub embed_dimensions: usize,
    pub embed_mock: bool,
    pub playground_daily_requests: i64,
    pub job_consumer_concurrency: i64,
    cache: Mutex<HashMap<String, (Version, Arc<Catalog>)>>,
    extended: Mutex<HashMap<String, Extended>>,
}

fn unavailable() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "CONFIG_WRITE_UNAVAILABLE",
        "Catalog unavailable",
    )
}

impl Config {
    pub(crate) fn cpu_only(&self) -> bool {
        self.device_profile == "vps-cpu"
    }

    pub(crate) fn require_local_engine(&self) -> Result<(), crate::Error> {
        if self.cpu_only() {
            return Err(crate::Error::task_unavailable());
        }
        Ok(())
    }

    pub fn new(root: PathBuf) -> Self {
        Self {
            root,
            device_profile: "dev-local".into(),
            embed_model: std::env::var("EMBED_MODEL")
                .unwrap_or_else(|_| "nomic-embed-text".into())
                .trim()
                .to_owned(),
            embed_dimensions: std::env::var("EMBED_DIMENSIONS")
                .map_or(768, |value| value.parse().unwrap_or(0)),
            embed_mock: ["LLM_MOCK", "EMBED_MOCK"].iter().any(|k| {
                std::env::var(k).is_ok_and(|v| {
                    !matches!(
                        v.to_ascii_lowercase().as_str(),
                        "false" | "no" | "off" | "0"
                    )
                })
            }),
            playground_daily_requests: std::env::var("PLAYGROUND_DAILY_REQUESTS")
                .ok()
                .and_then(|v| v.trim().parse().ok())
                .unwrap_or(0),
            job_consumer_concurrency: std::env::var("JOB_CONSUMER_CONCURRENCY")
                .ok()
                .and_then(|v| v.trim().parse().ok())
                .unwrap_or(1),
            cache: Mutex::default(),
            extended: Mutex::default(),
        }
    }
    pub async fn yaml(&self, relative: &str) -> Result<Value, Error> {
        Ok(self.shared_yaml(relative).await?.as_ref().clone())
    }

    // Request-scoped readers pin a version without deep-copying an entire catalog.
    pub async fn shared_yaml(&self, relative: &str) -> Result<Arc<Value>, Error> {
        Ok(self.catalog(relative).await?.json.clone())
    }

    pub async fn ordered_yaml(&self, relative: &str) -> Result<Yaml, Error> {
        Ok(self.catalog(relative).await?.ordered.clone())
    }

    /// Every reader sees models and device routes added on this site.
    async fn catalog(&self, relative: &str) -> Result<Arc<Catalog>, Error> {
        let extend = match relative {
            "providers.yaml" => overlay::providers,
            "device-profiles.yaml" => overlay::devices,
            _ => return self.file(relative).await,
        };
        let base = self.file(relative).await?;
        if !tokio::fs::try_exists(self.root.join(ROUTING))
            .await
            .map_err(|_| unavailable())?
        {
            return Ok(base);
        }
        let routing = self.file(ROUTING).await?;
        if let Some((from, by, result)) = self
            .extended
            .lock()
            .map_err(|_| unavailable())?
            .get(relative)
            && Arc::ptr_eq(from, &base)
            && Arc::ptr_eq(by, &routing)
        {
            return Ok(result.clone());
        }
        let mut ordered = base.ordered.clone();
        extend(&mut ordered, &routing.ordered);
        let json = Arc::new(serde_json::to_value(&ordered).map_err(|_| unavailable())?);
        let result = Arc::new(Catalog { ordered, json });
        self.extended
            .lock()
            .map_err(|_| unavailable())?
            .insert(relative.to_owned(), (base, routing, result.clone()));
        Ok(result)
    }

    async fn file(&self, relative: &str) -> Result<Arc<Catalog>, Error> {
        // Callers pass catalog names defined by the service.
        let path = std::path::Path::new(relative);
        if !path.components().all(|c| matches!(c, Component::Normal(_)))
            || !relative.ends_with(".yaml")
        {
            return Err(unavailable());
        }
        // Preserve site catalogs on upgrades. Only a missing file permits fallback.
        let file = match tokio::fs::File::open(self.root.join(path)).await {
            Ok(file) => file,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                let modern = match relative {
                    "providers.yaml" => "providers/registry.yaml",
                    "device-profiles.yaml" => "devices/profiles.yaml",
                    _ => return Err(unavailable()),
                };
                tokio::fs::File::open(self.root.join(modern))
                    .await
                    .map_err(|_| unavailable())?
            }
            Err(_) => return Err(unavailable()),
        };
        let meta = file.metadata().await.map_err(|_| unavailable())?;
        if !meta.is_file() || meta.len() > MAX_BYTES {
            return Err(unavailable());
        }
        let version = Version(meta.ino(), meta.ctime(), meta.ctime_nsec(), meta.len());
        if let Some((old, value)) = self.cache.lock().map_err(|_| unavailable())?.get(relative)
            && *old == version
        {
            return Ok(value.clone());
        }
        let mut data = Vec::with_capacity(meta.len() as usize);
        file.take(MAX_BYTES + 1)
            .read_to_end(&mut data)
            .await
            .map_err(|_| unavailable())?;
        if data.len() as u64 != meta.len() {
            return Err(unavailable());
        }
        let value = tokio::task::spawn_blocking(move || {
            let ordered = yaml_serde::from_slice::<Yaml>(&data).map_err(|_| unavailable())?;
            if !ordered.is_mapping() {
                return Err(unavailable());
            }
            let json = serde_json::to_value(&ordered).map_err(|_| unavailable())?;
            Ok(Arc::new(Catalog {
                ordered,
                json: Arc::new(json),
            }))
        })
        .await
        .map_err(|_| unavailable())??;
        self.cache
            .lock()
            .map_err(|_| unavailable())?
            .insert(relative.to_owned(), (version, value.clone()));
        Ok(value)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[tokio::test]
    async fn existing_installation_catalogs_take_priority() {
        let root = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        let config = Config::new(root.clone());
        for (key, path) in [
            ("providers.yaml", "providers/registry.yaml"),
            ("device-profiles.yaml", "devices/profiles.yaml"),
        ] {
            let nested = root.join(path);
            std::fs::create_dir_all(nested.parent().unwrap()).unwrap();
            std::fs::write(nested, "version: packaged").unwrap();
            assert_eq!(config.yaml(key).await.ok().unwrap()["version"], "packaged");
            std::fs::write(root.join(key), "version: site").unwrap();
            assert_eq!(config.yaml(key).await.ok().unwrap()["version"], "site");
            std::fs::write(root.join(key), "[").unwrap();
            assert!(config.yaml(key).await.is_err());
        }
        std::fs::remove_dir_all(root).unwrap();
    }

    #[tokio::test]
    async fn routing_changes_refresh_the_extended_catalog() {
        let root = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        std::fs::create_dir_all(root.join("models")).unwrap();
        let config = Config::new(root.clone());
        std::fs::write(
            root.join("providers.yaml"),
            "providers: {p: {tier: cloud, models: {a: {use: [t]}}}}",
        )
        .unwrap();
        let names = async || {
            let doc = config.yaml("providers.yaml").await.ok().unwrap();
            let models = doc["providers"]["p"]["models"].as_object().unwrap().clone();
            models.into_iter().map(|(name, _)| name).collect::<Vec<_>>()
        };
        assert_eq!(names().await, ["a"]);
        for added in ["b", "c"] {
            let text = format!("cloud_models: {{p: {{{added}: {{use: [t]}}}}}}");
            std::fs::write(root.join("tmp"), text).unwrap();
            std::fs::rename(root.join("tmp"), root.join(ROUTING)).unwrap();
            assert_eq!(names().await, ["a", added]);
        }
        std::fs::remove_dir_all(root).unwrap();
    }

    #[tokio::test]
    async fn detects_replaced_catalog_and_rejects_malformed_update() {
        let root = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        std::fs::create_dir(&root).unwrap();
        let config = Config::new(root.clone());
        let doc = root.join("test.yaml");
        for locale in ["tr", "en"] {
            std::fs::write(root.join("tmp"), format!("locale: {locale}\nactive: true")).unwrap();
            std::fs::rename(root.join("tmp"), &doc).unwrap();
            for _ in 0..2 {
                let value = config.yaml("test.yaml").await.ok().unwrap();
                assert_eq!(value["locale"], locale);
                assert_eq!(value["active"], true);
                let ordered = config.ordered_yaml("test.yaml").await.ok().unwrap();
                let keys: Vec<_> = ordered
                    .as_mapping()
                    .unwrap()
                    .keys()
                    .map(|k| k.as_str().unwrap())
                    .collect();
                assert_eq!(keys, ["locale", "active"]);
            }
        }
        std::fs::write(&doc, "invalid: [").unwrap();
        assert!(config.yaml("test.yaml").await.is_err());
        assert!(config.yaml("../outside.yaml").await.is_err());
        std::fs::remove_file(doc).unwrap();
        std::fs::remove_dir(root).unwrap();
    }
}
