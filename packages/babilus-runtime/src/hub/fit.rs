//! Decide whether a model file fits this device. Every unknown blocks an install.
use super::server::Server;
use crate::{Error, Gateway, platform::health};
use serde_json::{Value, json};
use std::collections::BTreeSet;

const GIB: u64 = 1 << 30;
/// Space that must remain for the database, logs and updates after a download.
const DISK_RESERVE: u64 = 20 * GIB;
/// Ollama limits a tag to 80 characters. The file name is used as the tag.
const TAG: usize = 80;

/// Files without a SHA-256 are small text files. Anything larger must have one.
pub(super) const METADATA_BYTES: u64 = 16 * 1024 * 1024;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum Engine {
    Ollama,
    Vllm,
}

impl Engine {
    pub(super) fn name(self) -> &'static str {
        match self {
            Self::Ollama => "ollama",
            Self::Vllm => "vllm",
        }
    }

    /// Weights, ten percent for buffers and the context. The vLLM server reserves
    /// a fixed 6 GiB context and needs about 2 GiB for its own runtime.
    pub(super) fn required_memory(self, bytes: u64) -> u64 {
        let context = match self {
            Self::Ollama => GIB + GIB / 2,
            Self::Vllm => 8 * GIB,
        };
        bytes.saturating_add(bytes / 10).saturating_add(context)
    }
}

pub(super) struct Hardware {
    label: String,
    accelerator: &'static str,
    engine: bool,
    memory: Option<u64>,
    measured: bool,
    disk: Option<u64>,
    /// The optional server for safetensors weights.
    pub server: Option<Server>,
}

impl Hardware {
    pub(super) async fn load(app: &Gateway) -> Result<Self, Error> {
        let (profiles, host, server) = tokio::try_join!(
            app.config.shared_yaml("device-profiles.yaml"),
            health::host_report(app),
            async { Ok(Server::probe(app).await) }
        )?;
        let engine = !app.config.cpu_only() && app.workers.url("ollama").is_some();
        let mut hardware = Self::new(
            &profiles["profiles"][&app.config.device_profile],
            &host,
            engine,
        );
        hardware.server = server;
        Ok(hardware)
    }

    fn new(profile: &Value, host: &Value, engine: bool) -> Self {
        let gpu = &profile["gpu"];
        // Container figures describe the gateway, not the device.
        let ram = (host["source"] == "host")
            .then(|| host["memory"]["total_bytes"].as_u64())
            .flatten();
        let declared = gpu["memory_gb"].as_u64().map(|n| n.saturating_mul(GIB));
        let unified = gpu["memory_type"] == "unified";
        let (accelerator, memory, measured) = if gpu["count"].as_u64().unwrap_or(0) == 0 {
            ("cpu", ram, ram.is_some())
        } else if unified {
            // The operating system and all services share this memory.
            let least = match (ram, declared) {
                (Some(a), Some(b)) => Some(a.min(b)),
                (a, b) => a.or(b),
            };
            ("unified", least, ram.is_some())
        } else {
            // One engine instance is bound to one device. Use the smallest one.
            let live = host["gpu_vram"]["devices"]
                .as_array()
                .and_then(|list| list.iter().filter_map(|d| d["total_bytes"].as_u64()).min());
            ("gpu", live.or(declared), live.is_some())
        };
        let disk = host["disks"]
            .as_array()
            .and_then(|list| list.iter().filter_map(|d| d["free_bytes"].as_u64()).min());
        Self {
            label: profile["label"].as_str().unwrap_or("unknown").to_owned(),
            accelerator,
            engine,
            memory,
            measured,
            disk,
            server: None,
        }
    }

    fn usable_memory(&self) -> Option<u64> {
        let share = match self.accelerator {
            "gpu" => 90,
            "unified" => 75,
            _ => 60,
        };
        self.memory.map(|n| n / 100 * share)
    }

    fn usable_disk(&self) -> Option<u64> {
        self.disk.map(|n| n.saturating_sub(DISK_RESERVE))
    }

    pub(super) fn view(&self) -> Value {
        json!({
            "label":self.label,
            "accelerator":self.accelerator,
            "local_engine":self.engine,
            "memory_bytes":self.memory,
            "memory_source":if self.memory.is_none() {"unknown"} else if self.measured {"measured"} else {"profile"},
            "usable_memory_bytes":self.usable_memory(),
            "free_disk_bytes":self.disk,
            "usable_disk_bytes":self.usable_disk(),
        })
    }

    pub(super) fn blockers(&self) -> Vec<&'static str> {
        if !self.engine {
            return vec!["no_local_engine"];
        }
        let mut reasons = Vec::new();
        if self.memory.is_none() {
            reasons.push("memory_unknown");
        }
        if self.disk.is_none() {
            reasons.push("disk_unknown");
        }
        reasons
    }

    pub(super) fn capacity(&self, engine: Engine, bytes: u64) -> Vec<&'static str> {
        let mut reasons = Vec::new();
        if self.engine {
            if self
                .usable_memory()
                .is_some_and(|limit| engine.required_memory(bytes) > limit)
            {
                reasons.push("insufficient_memory");
            }
            if self.usable_disk().is_some_and(|limit| bytes > limit) {
                reasons.push("insufficient_disk");
            }
        }
        reasons
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum Role {
    Weights,
    Projector,
}

pub(super) struct File {
    pub name: String,
    pub bytes: u64,
    pub sha256: Option<String>,
    pub role: Role,
}

impl File {
    /// Split and nested files cannot be addressed as one engine tag.
    pub(super) fn blocker(&self) -> Option<&'static str> {
        let part = self.name.rsplit_once("-of-").is_some_and(|(head, tail)| {
            tail.bytes().next().is_some_and(|b| b.is_ascii_digit())
                && head.bytes().last().is_some_and(|b| b.is_ascii_digit())
        });
        (part || !super::segment(&self.name, TAG) || self.sha256.is_none() || self.bytes == 0)
            .then_some("unsupported_file")
    }
}

pub(super) fn files(siblings: &Value) -> Vec<File> {
    siblings
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|item| {
            let name = item["rfilename"].as_str()?;
            let lower = name.to_ascii_lowercase();
            if !lower.ends_with(".gguf") || lower.contains("imatrix") || name.len() > 300 {
                return None;
            }
            let sha256 = item["lfs"]["sha256"]
                .as_str()
                .filter(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit()))
                .map(str::to_ascii_lowercase);
            Some(File {
                name: name.to_owned(),
                bytes: item["size"].as_u64().unwrap_or(0),
                sha256,
                role: if lower.contains("mmproj") {
                    Role::Projector
                } else {
                    Role::Weights
                },
            })
        })
        .collect()
}

/// The hub adds one projector to a vision model. Reserve room for the largest.
pub(super) fn projector(files: &[File]) -> u64 {
    files
        .iter()
        .filter(|f| f.role == Role::Projector)
        .map(|f| f.bytes)
        .max()
        .unwrap_or(0)
}

/// A complete safetensors repository. The digest covers every reviewed file.
pub(super) struct Package {
    pub files: Vec<Value>,
    pub bytes: u64,
    pub weights: BTreeSet<String>,
}

/// Only names the vLLM server accepts. Python code and pickles are never copied.
fn packaged(name: &str) -> bool {
    let known = ["safetensors", "json", "jinja", "model", "txt", "md"];
    let plain = name.len() <= 200
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        && !name.starts_with(['.', '-']);
    // Some publishers repeat all weights in this older layout.
    plain
        && !name.starts_with("consolidated")
        && (matches!(name, "LICENSE" | "NOTICE")
            || name
                .rsplit_once('.')
                .is_some_and(|(_, extension)| known.contains(&extension)))
}

pub(super) fn package(siblings: &Value) -> Option<Package> {
    let hex = |value: &Value, len: usize| {
        value
            .as_str()
            .filter(|s| s.len() == len && s.bytes().all(|b| b.is_ascii_hexdigit()))
            .map(str::to_ascii_lowercase)
    };
    let mut result = Package {
        files: Vec::new(),
        bytes: 0,
        weights: BTreeSet::new(),
    };
    let mut configured = false;
    for item in siblings.as_array()? {
        let Some(name) = item["rfilename"].as_str().filter(|name| packaged(name)) else {
            continue;
        };
        let size = item["size"].as_u64()?;
        let sha256 = hex(&item["lfs"]["sha256"], 64);
        let blob = hex(&item["blobId"], 40);
        if sha256.is_none() && (blob.is_none() || size > METADATA_BYTES) {
            return None;
        }
        if name.ends_with(".safetensors") {
            result.weights.insert(sha256.clone()?);
        }
        configured |= name == "config.json";
        result.bytes = result.bytes.checked_add(size)?;
        result
            .files
            .push(json!({"name":name,"size":size,"sha256":sha256,"blob":blob}));
    }
    (configured && !result.weights.is_empty() && result.files.len() <= 500).then_some(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use Engine::{Ollama, Vllm};

    #[test]
    fn packages_need_reviewed_weights_and_skip_code() {
        let (sha, blob) = ("a".repeat(64), "b".repeat(40));
        let weights = |name: &str| json!({"rfilename":name,"size":5,"lfs":{"sha256":sha}});
        let small = |name: &str| json!({"rfilename":name,"size":2,"blobId":blob});
        let found = package(&json!([
            weights("model-00001-of-00002.safetensors"),
            weights("consolidated.safetensors"),
            weights("onnx/model.safetensors"),
            weights("pytorch_model.bin"),
            small("config.json"),
            small("modeling.py"),
            small(".gitattributes"),
            small("LICENSE"),
        ]))
        .unwrap();
        let names: Vec<_> = found
            .files
            .iter()
            .map(|f| f["name"].as_str().unwrap())
            .collect();
        assert_eq!(
            names,
            ["model-00001-of-00002.safetensors", "config.json", "LICENSE"]
        );
        assert_eq!((found.bytes, found.weights.len()), (9, 1));
        for bad in [
            json!([small("config.json")]),
            json!([weights("model.safetensors")]),
            json!([small("model.safetensors"), small("config.json")]),
            json!([weights("model.safetensors"), {"rfilename":"config.json","size":2}]),
        ] {
            assert!(package(&bad).is_none(), "{bad}");
        }
    }

    fn host(ram: u64, vram: Option<u64>, disk: u64) -> Value {
        let devices = vram.map(|n| json!({"devices":[{"total_bytes":n * GIB}]}));
        json!({"source":"host","memory":{"total_bytes":ram * GIB},
            "gpu_vram":devices,"disks":[{"free_bytes":disk * GIB}]})
    }

    #[test]
    fn measured_hardware_overrides_the_profile_and_unknowns_block() {
        let card = json!({"gpu":{"count":1,"memory_gb":24}});
        let small = Hardware::new(&card, &host(64, Some(8), 500), true);
        assert_eq!(small.memory, Some(8 * GIB));
        assert_eq!(small.capacity(Ollama, 18 * GIB), ["insufficient_memory"]);
        let declared = Hardware::new(&card, &host(64, None, 500), true);
        assert!(!declared.measured && declared.capacity(Ollama, 18 * GIB).is_empty());
        let full = Hardware::new(&card, &host(64, None, 30), true);
        assert_eq!(full.capacity(Ollama, 18 * GIB), ["insufficient_disk"]);

        let spark = json!({"gpu":{"count":1,"memory_gb":128,"memory_type":"unified"}});
        let spark = Hardware::new(&spark, &host(120, None, 900), true);
        assert_eq!(spark.memory, Some(120 * GIB));
        assert!(spark.capacity(Ollama, 75 * GIB).is_empty());
        assert_eq!(spark.capacity(Ollama, 90 * GIB), ["insufficient_memory"]);
        // The published 27B Turkish model fits this device, the 24 GiB card does not.
        assert!(spark.capacity(Vllm, 52 * GIB).is_empty());
        assert_eq!(declared.capacity(Vllm, 17 * GIB), ["insufficient_memory"]);

        let blind = json!({"source":"container","memory":{"total_bytes":GIB},"disks":[]});
        let cpu = Hardware::new(&json!({"gpu":{"count":0}}), &blind, true);
        assert_eq!(cpu.blockers(), ["memory_unknown", "disk_unknown"]);
        let none = Hardware::new(&card, &host(64, None, 500), false);
        assert_eq!(none.blockers(), ["no_local_engine"]);
    }

    #[test]
    fn only_single_addressable_files_are_installable() {
        let sha = "A".repeat(64);
        let item = |name: &str| json!({"rfilename":name,"size":5,"lfs":{"sha256":sha}});
        let list = files(&json!([
            item("m-Q4_K_M.gguf"),
            item("mmproj-m-F16.gguf"),
            item("m-Q8_0-00001-of-00002.gguf"),
            item("BF16/m.gguf"),
            item("m.imatrix.gguf"),
            item("model.safetensors"),
            {"rfilename":"plain.gguf","size":5},
        ]));
        let state: Vec<_> = list
            .iter()
            .map(|f| (f.name.as_str(), f.role, f.blocker().is_none()))
            .collect();
        assert_eq!(
            state,
            [
                ("m-Q4_K_M.gguf", Role::Weights, true),
                ("mmproj-m-F16.gguf", Role::Projector, true),
                ("m-Q8_0-00001-of-00002.gguf", Role::Weights, false),
                ("BF16/m.gguf", Role::Weights, false),
                ("plain.gguf", Role::Weights, false),
            ]
        );
        assert_eq!(list[0].sha256.as_deref(), Some("a".repeat(64).as_str()));
        assert_eq!(projector(&list), 5);
    }
}
