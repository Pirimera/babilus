//! Service-only Linux host telemetry. Mount paths come from the operator.
//! Never read tunnel files, command lines or process environments.
mod nvidia;

use super::{container_stats, memory};
use crate::Error;
use futures_util::{
    FutureExt,
    future::{BoxFuture, Shared, WeakShared},
};
use serde_json::{Value, json};
use std::{
    env,
    ffi::CString,
    fs,
    io::Read,
    mem::MaybeUninit,
    os::unix::fs::OpenOptionsExt,
    path::{Component, Path, PathBuf},
    sync::Mutex,
    time::Duration,
};

#[derive(Default)]
struct Mounts {
    proc: PathBuf,
    root: PathBuf,
    disks: Vec<PathBuf>,
    config: PathBuf,
    credentials: PathBuf,
    drm: Option<PathBuf>,
    sample: PathBuf,
}

fn path(key: &str, default: &str) -> PathBuf {
    env::var(key)
        .unwrap_or_else(|_| default.to_owned())
        .trim()
        .into()
}

fn absolute(p: &Path) -> bool {
    p.is_absolute() && !p.components().any(|c| c == Component::ParentDir)
}

impl Mounts {
    fn service() -> Self {
        Self {
            proc: path("HOST_PROC_PATH", ""),
            root: path("HOST_ROOT_PATH", ""),
            disks: env::var("HOST_DISK_PATHS")
                .unwrap_or_else(|_| "/".into())
                .split(',')
                .map(|s| PathBuf::from(s.trim()))
                .filter(|p| absolute(p))
                .take(32)
                .collect(),
            config: path(
                "CLOUDFLARED_CONFIG_PATH",
                "opt/babilus/cloudflared/config.yml",
            ),
            credentials: path(
                "CLOUDFLARED_CREDENTIALS_PATH",
                "opt/babilus/cloudflared/credentials.json",
            ),
            sample: path("HOST_GPU_SAMPLE_PATH", ""),
            drm: env::var("HOST_GPU_METRICS")
                .ok()
                .filter(|v| {
                    matches!(
                        v.trim().to_ascii_lowercase().as_str(),
                        "1" | "true" | "yes" | "on"
                    )
                })
                .map(|_| PathBuf::from("/host/sys/class/drm")),
        }
    }
}

fn text(path: PathBuf, limit: u64) -> Option<String> {
    let file = fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .ok()?;
    if !file.metadata().ok()?.is_file() {
        return None;
    }
    let mut data = String::new();
    file.take(limit + 1).read_to_string(&mut data).ok()?;
    (data.len() as u64 <= limit).then_some(data)
}

fn stats(proc: &Path) -> Option<Value> {
    let info = text(proc.join("meminfo"), 65536)?;
    let uptime = text(proc.join("uptime"), 256)?;
    let seconds = uptime.split_whitespace().next()?.parse::<f64>().ok()?;
    if !seconds.is_finite() || seconds < 0.0 {
        return None;
    }
    Some(json!({"source":"host","memory": memory(&info).ok()?,
        "uptime_seconds": format!("{seconds:.1}").parse::<f64>().ok()?}))
}

fn statvfs(path: &Path) -> Option<libc::statvfs> {
    let path = CString::new(path.as_os_str().as_encoded_bytes()).ok()?;
    let mut out = MaybeUninit::zeroed();
    // SAFETY: path is a live NUL-terminated CString, out is writable and aligned,
    // and statvfs fully initializes the structure only on a zero return code.
    unsafe {
        if libc::statvfs(path.as_ptr(), out.as_mut_ptr()) != 0 {
            return None;
        }
        Some(out.assume_init())
    }
}

fn percent(used: u64, total: u64) -> f64 {
    if total == 0 {
        return 0.0;
    }
    (1000.0 * used as f64 / total as f64).round() / 10.0
}

fn disk(path: &Path, root: &Path) -> Option<Value> {
    let vfs = statvfs(path)?;
    let bytes = |blocks: libc::fsblkcnt_t| {
        u64::try_from(u128::from(blocks) * u128::from(vfs.f_frsize)).ok()
    };
    let total = bytes(vfs.f_blocks)?;
    let used = total.checked_sub(bytes(vfs.f_bfree)?)?;
    let free = bytes(vfs.f_bavail)?;
    let label = path
        .strip_prefix(root)
        .map(|p| Path::new("/").join(p))
        .unwrap_or_else(|_| path.to_owned());
    Some(
        json!({"path":path,"label":label,"total_bytes":total,"used_bytes":used,
        "free_bytes":free,"percent":percent(used,total)}),
    )
}

// Only publish complete native DRM counters. No subprocess or dynamic GPU library.
fn gpu(drm: &Path) -> Option<Value> {
    let devices: Vec<_> = (0..32)
        .filter_map(|index| {
            let card = format!("card{index}");
            let device = drm.join(&card).join("device");
            let read = |field: &str| text(device.join(field), 64)?.trim().parse::<u64>().ok();
            let total = read("mem_info_vram_total")?;
            let used = read("mem_info_vram_used")?;
            let busy = read("gpu_busy_percent")?;
            let free = total.checked_sub(used)?;
            if busy > 100 || total == 0 {
                return None;
            }
            Some(json!({"name":card,"total_bytes":total,"used_bytes":used,
            "free_bytes":free,"percent":percent(used,total),"utilization_percent":busy}))
        })
        .collect();
    (!devices.is_empty()).then(|| json!({"count":devices.len(),"devices":devices}))
}

fn unavailable() -> Value {
    json!({"available":false,"source":"unavailable","process_running":false,
        "config_present":false,"credentials_present":false})
}

fn relative(root: &Path, path: &Path) -> Option<PathBuf> {
    let rel = path.strip_prefix("/").unwrap_or(path);
    if rel.as_os_str().is_empty() || rel.components().any(|c| !matches!(c, Component::Normal(_))) {
        return None;
    }
    Some(root.join(rel))
}

fn tunnel(m: &Mounts) -> Value {
    if !absolute(&m.root) || !m.root.is_dir() || !absolute(&m.proc) {
        return unavailable();
    }
    let (Ok(entries), Some(config)) = (fs::read_dir(&m.proc), relative(&m.root, &m.config)) else {
        return unavailable();
    };
    let running = entries.flatten().any(|e| {
        e.file_name()
            .as_encoded_bytes()
            .iter()
            .all(u8::is_ascii_digit)
            && e.file_type().is_ok_and(|kind| kind.is_dir())
            && text(e.path().join("comm"), 64).is_some_and(|s| s.trim() == "cloudflared")
    });
    let present = |path: &Path| fs::symlink_metadata(path).is_ok_and(|s| s.is_file());
    let configured = present(&config);
    let credentials = relative(&m.root, &m.credentials).is_some_and(|p| present(&p));
    let status = match (running, configured) {
        (true, true) => "ok",
        (false, false) => "down",
        _ => "degraded",
    };
    json!({"available":true,"source":"host","process_running":running,
        "config_present":configured,"credentials_present":credentials,
        "status":status,"config_path":config})
}

#[derive(Clone)]
struct Sample {
    host: Option<Value>,
    disks: Vec<Value>,
    gpu: Option<Value>,
    activity: Option<Value>,
    tunnel: Value,
}

async fn measure() -> Option<Sample> {
    // A slow filesystem can outlive the HTTP deadline. Keep the permit
    // inside the task until the actual statvfs call returns.
    static PROBES: tokio::sync::Semaphore = tokio::sync::Semaphore::const_new(2);
    let permit = PROBES.try_acquire().ok()?;
    tokio::task::spawn_blocking(move || {
        let _permit = permit;
        let m = Mounts::service();
        let host = if absolute(&m.proc) {
            stats(&m.proc)
        } else {
            None
        };
        let disks: Vec<_> = m.disks.iter().filter_map(|p| disk(p, &m.root)).collect();
        let (gpu, activity) = nvidia::read(&m);
        Sample {
            host,
            disks,
            gpu,
            activity,
            tunnel: tunnel(&m),
        }
    })
    .await
    .ok()
}

type Probe = BoxFuture<'static, Option<Sample>>;

// Share only an in-flight filesystem read. A weak reference cannot retain a
// completed sample, extend its freshness or keep cancelled readers alive.
fn pending(slot: &Mutex<Option<WeakShared<Probe>>>) -> Shared<Probe> {
    let mut current = slot.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(active) = current.as_ref().and_then(WeakShared::upgrade)
        && active.peek().is_none()
    {
        return active;
    }
    let next = measure().boxed().shared();
    *current = next.downgrade();
    next
}

pub(super) async fn read(service: bool) -> Result<(Value, Value), Error> {
    if !service {
        return Ok((container_stats().await?, unavailable()));
    }
    static ACTIVE: Mutex<Option<WeakShared<Probe>>> = Mutex::new(None);
    let Ok(Some(Sample {
        host,
        disks,
        gpu,
        activity,
        tunnel,
    })) = tokio::time::timeout(Duration::from_secs(3), pending(&ACTIVE)).await
    else {
        return Ok((container_stats().await?, unavailable()));
    };
    let mut host = match host {
        Some(host) => host,
        None => container_stats().await?,
    };
    host["disks"] = Value::Array(disks);
    host["gpu_vram"] = gpu.unwrap_or(Value::Null);
    if let Some(activity) = activity {
        host["gpu_activity"] = activity;
    }
    Ok((host, tunnel))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn concurrent_readers_share_only_the_pending_measurement() {
        let slot = Mutex::new(None);
        let readers = (0..12).map(|_| pending(&slot)).collect::<Vec<_>>();
        assert!(readers.iter().all(|r| r.ptr_eq(&readers[0])));
        drop(readers);
        assert!(slot.lock().unwrap().as_ref().unwrap().upgrade().is_none());
    }

    #[test]
    fn synthetic_host_reports_only_expected_metadata() {
        let root = env::temp_dir().join(format!("babilus-host-{}", uuid::Uuid::new_v4()));
        let proc = root.join("proc");
        fs::create_dir_all(proc.join("42")).unwrap();
        let m = Mounts {
            proc: proc.clone(),
            root: root.clone(),
            config: "/config.yml".into(),
            credentials: "marker".into(),
            ..Default::default()
        };
        fs::write(
            proc.join("meminfo"),
            "MemTotal: 100 kB\nMemAvailable: 20 kB\n",
        )
        .unwrap();
        fs::write(proc.join("uptime"), "123.47 21.00\n").unwrap();
        let info = stats(&proc).unwrap();
        assert_eq!(info["source"], "host");
        assert_eq!(info["uptime_seconds"], 123.5);
        assert_eq!(info["memory"]["used_bytes"], 80 * 1024);
        fs::write(proc.join("uptime"), "NaN\n").unwrap();
        assert!(stats(&proc).is_none());
        let volume = disk(&proc, &root).unwrap();
        assert_eq!(volume["label"], "/proc");
        assert!(volume["total_bytes"].as_u64().unwrap() >= volume["used_bytes"].as_u64().unwrap());
        assert!(disk(&root.join("missing"), &root).is_none());
        assert!(relative(&root, Path::new("../outside")).is_none());

        fs::write(proc.join("42/comm"), "other\n").unwrap();
        fs::write(proc.join("42/cmdline"), "cloudflared").unwrap();
        assert_eq!(tunnel(&m)["status"], "down");
        fs::write(proc.join("42/comm"), "cloudflared\n").unwrap();
        assert_eq!(tunnel(&m)["status"], "degraded");
        fs::File::create(root.join("config.yml")).unwrap();
        fs::File::create(root.join("marker")).unwrap();
        let state = tunnel(&m);
        assert_eq!(state["status"], "ok");
        assert_eq!(state["credentials_present"], true);
        assert!(!state.to_string().contains("marker"));

        let device = root.join("card0/device");
        fs::create_dir_all(&device).unwrap();
        fs::write(device.join("mem_info_vram_total"), "1024").unwrap();
        fs::write(device.join("mem_info_vram_used"), "512").unwrap();
        assert!(gpu(&root).is_none());
        fs::write(device.join("gpu_busy_percent"), "12\n").unwrap();
        let gpu = gpu(&root).unwrap();
        assert_eq!(gpu["devices"][0]["percent"], 50.0);
        assert_eq!(gpu["devices"][0]["free_bytes"], 512);
        fs::remove_dir_all(root).unwrap();
    }
}
