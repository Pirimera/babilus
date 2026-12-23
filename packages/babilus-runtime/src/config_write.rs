//! Catalog updates compatible with the Python gateway's directory flock and
//! SHA-256 of the exact file bytes. All filesystem work runs off the async loop.
use crate::{Error, Gateway};
use axum::http::StatusCode;
use redis::AsyncCommands;
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::{
    fmt::Write as _,
    fs::{self, File, OpenOptions, Permissions},
    io::{ErrorKind, Read, Write},
    os::unix::fs::{OpenOptionsExt, PermissionsExt},
    path::{Component, Path, PathBuf},
};
use uuid::Uuid;
use yaml_serde::Value as Yaml;

const MAX_BYTES: usize = 4 * 1024 * 1024;

pub(crate) fn unavailable() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "CONFIG_WRITE_UNAVAILABLE",
        "Catalog unavailable",
    )
}

#[derive(Deserialize)]
#[serde(try_from = "String")]
pub(crate) struct Revision(String);

impl TryFrom<String> for Revision {
    type Error = &'static str;
    fn try_from(value: String) -> Result<Self, Self::Error> {
        if value.len() == 64
            && value
                .bytes()
                .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
        {
            Ok(Self(value))
        } else {
            Err("Invalid revision")
        }
    }
}

fn conflict() -> Error {
    Error::new(
        StatusCode::CONFLICT,
        "CONFIG_REVISION_CONFLICT",
        "Catalog changed. Reload before saving.",
    )
}

impl Revision {
    /// Reject a stale draft early. The writer checks again under its lock.
    pub(crate) fn check(&self, current: &str) -> Result<(), Error> {
        if self.0 == current {
            Ok(())
        } else {
            Err(conflict())
        }
    }
}

pub(crate) struct Snapshot {
    pub document: Yaml,
    pub revision: String,
}

fn snapshot(raw: &[u8]) -> Result<Snapshot, Error> {
    if raw.len() > MAX_BYTES {
        return Err(unavailable());
    }
    let document = if raw.is_empty() {
        Yaml::Mapping(Default::default())
    } else {
        yaml_serde::from_slice(raw).map_err(|_| unavailable())?
    };
    if !document.is_mapping() {
        return Err(unavailable());
    }
    let mut revision = String::with_capacity(64);
    for byte in Sha256::digest(raw) {
        write!(revision, "{byte:02x}").unwrap();
    }
    Ok(Snapshot { document, revision })
}

// Platform and tenant previews never mutate a policy or charge for inference.
pub(crate) async fn preview_policy(
    app: &Gateway,
    tenant: Option<&str>,
) -> Result<serde_json::Value, Error> {
    let Some(id) = tenant else {
        return Ok(serde_json::json!({"tenant_id":"__platform__"}));
    };
    crate::tenants::read_policy(app, id, false)
        .await?
        .filter(|policy| policy["tenant_id"] == id)
        .ok_or_else(|| {
            Error::new(
                StatusCode::NOT_FOUND,
                "TENANT_NOT_SYNCED",
                "Tenant policy not found",
            )
        })
}

// Only gateway-owned relative names are allowed. Do not follow a symlink into
// another catalog directory or publish a replacement outside the config tree.
fn catalog_path(mut root: PathBuf, relative: &str) -> Result<PathBuf, Error> {
    if !relative.ends_with(".yaml") {
        return Err(unavailable());
    }
    for part in Path::new(relative).components() {
        let Component::Normal(component) = part else {
            return Err(unavailable());
        };
        root.push(component);
        match fs::symlink_metadata(&root) {
            Ok(info) if !info.is_symlink() => {}
            Err(e) if e.kind() == ErrorKind::NotFound => {}
            _ => return Err(unavailable()),
        }
    }
    Ok(root)
}

fn read_file(path: &Path) -> Result<Snapshot, Error> {
    let file = match File::open(path) {
        Ok(file) => file,
        Err(e) if e.kind() == ErrorKind::NotFound => return snapshot(&[]),
        Err(_) => return Err(unavailable()),
    };
    if !file.metadata().map_err(|_| unavailable())?.is_file() {
        return Err(unavailable());
    }
    let mut data = Vec::new();
    file.take(MAX_BYTES as u64 + 1)
        .read_to_end(&mut data)
        .map_err(|_| unavailable())?;
    snapshot(&data)
}

pub(crate) async fn read(app: &Gateway, relative: &'static str) -> Result<Snapshot, Error> {
    let root = app.config.root.clone();
    tokio::task::spawn_blocking(move || read_file(&catalog_path(root, relative)?))
        .await
        .map_err(|_| unavailable())?
}

fn update_file(
    path: &Path,
    revision: Revision,
    transform: impl FnOnce(&mut Yaml) -> Result<(), Error>,
    validate: impl FnOnce(&Yaml) -> Result<(), Error>,
) -> Result<Snapshot, Error> {
    let parent = path.parent().ok_or_else(unavailable)?;
    fs::create_dir_all(parent).map_err(|_| unavailable())?;
    let directory = File::open(parent).map_err(|_| unavailable())?;
    directory.lock().map_err(|_| unavailable())?;
    let current = || -> Result<Snapshot, Error> {
        let snapshot = read_file(path)?;
        revision.check(&snapshot.revision)?;
        Ok(snapshot)
    };
    let mut document = current()?.document;
    transform(&mut document)?;
    // The JSON subset of YAML quotes every string. PyYAML otherwise interprets
    // unquoted names such as "yes" or "2026-01-01" as booleans or dates.
    let mut bytes = serde_json::to_vec_pretty(&document).map_err(|_| unavailable())?;
    bytes.push(b'\n');
    let candidate = snapshot(&bytes)?;
    if candidate.document != document {
        return Err(unavailable());
    }
    validate(&candidate.document)?;

    let mode = match fs::metadata(path) {
        Ok(meta) => meta.permissions().mode() & 0o777,
        Err(e) if e.kind() == ErrorKind::NotFound => 0o644,
        Err(_) => return Err(unavailable()),
    };
    let tmp = parent.join(format!(".catalog-{}", Uuid::new_v4()));
    let mut file = OpenOptions::new()
        .create_new(true)
        .write(true)
        .mode(0o600)
        .open(&tmp)
        .map_err(|_| unavailable())?;
    let publish = || -> Result<(), Error> {
        file.write_all(&bytes).map_err(|_| unavailable())?;
        file.set_permissions(Permissions::from_mode(mode))
            .map_err(|_| unavailable())?;
        file.sync_all().map_err(|_| unavailable())?;
        drop(file);
        current()?;
        fs::rename(&tmp, path).map_err(|_| unavailable())
    };
    if let Err(err) = publish() {
        let _ = fs::remove_file(&tmp);
        return Err(err);
    }
    // The new inode is already visible. A stale retry would overwrite it.
    if directory.sync_all().is_err() {
        eprintln!("Catalog committed but directory sync failed");
    }
    Ok(candidate)
}

pub(crate) async fn update(
    app: &Gateway,
    relative: &'static str,
    revision: Revision,
    transform: impl FnOnce(&mut Yaml) -> Result<(), Error> + Send + 'static,
    validate: impl FnOnce(&Yaml) -> Result<(), Error> + Send + 'static,
) -> Result<Snapshot, Error> {
    let root = app.config.root.clone();
    tokio::task::spawn_blocking(move || {
        update_file(
            &catalog_path(root, relative)?,
            revision,
            transform,
            validate,
        )
    })
    .await
    .map_err(|_| unavailable())?
}

pub(crate) async fn invalidate(app: &Gateway, reason: &str) {
    // The local cache is versioned by inode. Other processes listen on Redis.
    let published: redis::RedisResult<usize> = app
        .stores
        .redis
        .clone()
        .publish("babilus:config_invalidate", reason)
        .await;
    if published.is_err() {
        eprintln!("Catalog committed but cache invalidation failed");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        os::unix::fs::{DirBuilderExt, symlink},
        thread,
    };

    struct Catalog(PathBuf);

    impl Catalog {
        fn new() -> Self {
            let root = std::env::temp_dir().join(format!("babilus-test-{}", Uuid::new_v4()));
            fs::DirBuilder::new().mode(0o700).create(&root).unwrap();
            Self(root)
        }
        fn path(&self) -> PathBuf {
            self.0.join("prompts.yaml")
        }
    }
    impl Drop for Catalog {
        fn drop(&mut self) {
            fs::remove_dir_all(&self.0).unwrap();
        }
    }

    fn read_revision(path: &Path) -> Revision {
        read_file(path).ok().unwrap().revision.try_into().unwrap()
    }

    fn save(path: &Path, revision: Revision, name: &str) -> Result<Snapshot, Error> {
        update_file(
            path,
            revision,
            |value| {
                value["name"] = Yaml::String(name.to_owned());
                Ok(())
            },
            |value| {
                assert_eq!(value["name"].as_str(), Some(name));
                Ok(())
            },
        )
    }

    #[test]
    fn bootstrap_and_concurrent_writes_preserve_one_revision_and_file_mode() {
        let root = Catalog::new();
        let path = root.path();
        let initial = read_revision(&path);
        assert!(!path.exists());
        save(&path, initial, "yes").ok().unwrap();
        fs::set_permissions(&path, Permissions::from_mode(0o640)).unwrap();
        let prior = read_revision(&path);
        let other = read_revision(&path);
        let (left, right) = thread::scope(|s| {
            let left = s.spawn(|| save(&path, prior, "2026-01-01"));
            let right = save(&path, other, "güncelleme");
            (left.join().unwrap(), right)
        });
        let (winner, error) = match (left, right) {
            (Ok(snapshot), Err(e)) | (Err(e), Ok(snapshot)) => (snapshot, e),
            _ => panic!("expected exactly one commit"),
        };
        assert_eq!(error.code, "CONFIG_REVISION_CONFLICT");
        let stored = read_file(&path).ok().unwrap();
        assert_eq!(stored.revision, winner.revision);
        assert_eq!(stored.document, winner.document);
        assert_eq!(
            fs::metadata(path).unwrap().permissions().mode() & 0o777,
            0o640
        );
        assert_eq!(fs::read_dir(&root.0).unwrap().count(), 1);
    }

    #[test]
    fn recheck_stale_revisions_before_transform_and_after_validation() {
        let root = Catalog::new();
        let path = root.path();
        let stale = read_revision(&path);
        fs::write(&path, "key: original\n").unwrap();
        let err = update_file(
            &path,
            stale,
            |_| panic!("stale transform"),
            |_| panic!("stale validation"),
        )
        .err()
        .unwrap();
        assert_eq!(err.code, "CONFIG_REVISION_CONFLICT");
        let rejected = update_file(
            &path,
            read_revision(&path),
            |v| {
                v["key"] = Yaml::Null;
                Ok(())
            },
            |v| {
                assert!(v["key"].is_null());
                Err(unavailable())
            },
        );
        assert!(rejected.is_err());
        assert_eq!(fs::read_to_string(&path).unwrap(), "key: original\n");
        let raced = update_file(
            &path,
            read_revision(&path),
            |_| Ok(()),
            |_| {
                fs::write(&path, "key: external\n").unwrap();
                Ok(())
            },
        );
        assert_eq!(raced.err().unwrap().code, "CONFIG_REVISION_CONFLICT");
        assert_eq!(fs::read_to_string(&path).unwrap(), "key: external\n");
        assert_eq!(fs::read_dir(&root.0).unwrap().count(), 1);
    }

    #[test]
    fn reject_malformed_catalogs_revisions_and_indirect_paths() {
        let root = Catalog::new();
        for doc in ["[", "null", "not-a-map", "[]", "x: 1\nx: 2"] {
            fs::write(root.path(), doc).unwrap();
            assert!(save(&root.path(), Revision("0".repeat(64)), "invalid").is_err());
            assert!(read_file(&root.path()).is_err());
            assert_eq!(fs::read_to_string(root.path()).unwrap(), doc);
        }
        assert!(snapshot(&vec![b' '; MAX_BYTES + 1]).is_err());
        for revision in [
            "0".repeat(63),
            "f".repeat(65),
            "A".repeat(64),
            "g".repeat(64),
        ] {
            assert!(Revision::try_from(revision).is_err());
        }
        symlink(root.path(), root.0.join("link.yaml")).unwrap();
        symlink(&root.0, root.0.join("nested")).unwrap();
        for name in [
            "link.yaml",
            "nested/prompts.yaml",
            "../other.yaml",
            "/tmp/file.yaml",
            "file.json",
        ] {
            assert!(catalog_path(root.0.clone(), name).is_err());
        }
    }
}
