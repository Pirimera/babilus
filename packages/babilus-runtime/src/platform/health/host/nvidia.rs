//! Read only numeric NVIDIA counters and public model names. A host sample can
//! supply utilization even when the device has no dedicated VRAM counters.
use super::{Mounts, absolute, percent};
use serde_json::{Value, json};
use std::{
    fs,
    io::Read,
    os::{fd::AsRawFd, unix::fs::OpenOptionsExt},
    path::{Component, Path, PathBuf},
    time::Duration,
};

const MAX_DEVICES: usize = 32;
const MAX_BYTES: u64 = 8192;
const MAX_AGE: Duration = Duration::from_secs(60);
const MIB: u64 = 1024 * 1024;

fn fd_path(file: &fs::File) -> PathBuf {
    PathBuf::from(format!("/proc/self/fd/{}", file.as_raw_fd()))
}

// Open one component at a time, relative to the still-open parent directory.
// This prevents a replaced directory or a leaf symlink redirecting the read.
fn open(path: &Path, directory: bool) -> Option<fs::File> {
    if !absolute(path) {
        return None;
    }
    let mut parent = fs::File::open("/").ok()?;
    let mut parts = path.components().skip(1).peekable();
    while let Some(part) = parts.next() {
        let Component::Normal(name) = part else {
            return None;
        };
        let mut flags = libc::O_NONBLOCK | libc::O_NOFOLLOW;
        if parts.peek().is_some() || directory {
            flags |= libc::O_DIRECTORY;
        }
        parent = fs::OpenOptions::new()
            .read(true)
            .custom_flags(flags)
            .open(fd_path(&parent).join(name))
            .ok()?;
    }
    Some(parent)
}

fn model(raw: &str) -> Option<&str> {
    let name = raw.trim();
    (name.len() <= 96
        && ["NVIDIA ", "Quadro ", "Tesla ", "GeForce ", "TITAN ", "NVS "]
            .iter()
            .any(|prefix| name.starts_with(prefix))
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b" .()+/_-".contains(&b)))
    .then_some(name)
}

fn counter(raw: &str) -> Option<Option<u64>> {
    let value = raw.trim();
    match value {
        "N/A" | "[N/A]" | "Not Supported" | "[Not Supported]" => Some(None),
        _ if value.bytes().all(|b| b.is_ascii_digit()) => Some(Some(value.parse().ok()?)),
        _ => None,
    }
}

fn parse(data: &str) -> Option<(Option<Value>, Value)> {
    let mut memory = Vec::new();
    let mut activity = Vec::new();
    for row in data.lines() {
        if activity.len() >= MAX_DEVICES {
            return None;
        }
        let mut fields = row.split(',');
        let name = model(fields.next()?)?;
        let mut bytes =
            || counter(fields.next()?)?.map_or(Some(None), |n| n.checked_mul(MIB).map(Some));
        let memory_fields = (bytes()?, bytes()?, bytes()?);
        let busy = counter(fields.next()?)?;
        if busy.is_some_and(|n| n > 100) || fields.next().is_some() {
            return None;
        }
        if let (Some(total), Some(used), Some(free)) = memory_fields {
            if total == 0 || used.checked_add(free)? > total {
                return None;
            }
            memory.push(json!({"name":name, "total_bytes":total, "used_bytes":used,
                "free_bytes":free, "percent":percent(used,total), "utilization_percent":busy}));
        }
        activity.push(json!({"name":name, "utilization_percent":busy}));
    }
    let memory = (!memory.is_empty()).then(|| json!({"count":memory.len(),"devices":memory}));
    (!activity.is_empty()).then(|| (memory, json!({"source":"nvidia-smi","devices":activity})))
}

fn sample(m: &Mounts) -> Option<(Option<Value>, Value)> {
    if m.sample.as_os_str().is_empty() || m.sample.is_absolute() {
        return None;
    }
    let file = open(&m.root.join(&m.sample), false)?;
    let metadata = file.metadata().ok()?;
    if !metadata.is_file()
        || !(1..=MAX_BYTES).contains(&metadata.len())
        || metadata.modified().ok()?.elapsed().ok()? > MAX_AGE
    {
        return None;
    }
    let mut data = String::new();
    file.take(MAX_BYTES + 1).read_to_string(&mut data).ok()?;
    if data.len() as u64 != metadata.len() || !data.ends_with('\n') {
        return None;
    }
    parse(&data)
}

fn inventory(proc: &Path) -> Option<Value> {
    let base = proc.join("driver/nvidia/gpus");
    let dir = open(&base, true)?;
    let mut names = Vec::new();
    for entry in fs::read_dir(fd_path(&dir)).ok()?.take(MAX_DEVICES + 1) {
        let entry = entry.ok()?;
        if !entry.file_type().ok()?.is_dir() {
            continue;
        }
        let file = open(&base.join(entry.file_name()).join("information"), false)?;
        if !file.metadata().ok()?.is_file() {
            return None;
        }
        // Only the first Model line is public. Never expose UUID, serial or bus location.
        let mut prefix = String::new();
        file.take(128).read_to_string(&mut prefix).ok()?;
        let (line, _) = prefix.split_once('\n')?;
        names.push(model(line.strip_prefix("Model:")?)?.to_owned());
    }
    names.sort();
    let devices: Vec<_> = names
        .into_iter()
        .map(|name| json!({"name":name,"utilization_percent":null}))
        .collect();
    (1..=MAX_DEVICES)
        .contains(&devices.len())
        .then(|| json!({"source":"nvidia-proc","devices":devices}))
}

pub(super) fn read(m: &Mounts) -> (Option<Value>, Option<Value>) {
    let Some(drm) = &m.drm else {
        return (None, None);
    };
    if let Some((memory, activity)) = sample(m) {
        return (memory.or_else(|| super::gpu(drm)), Some(activity));
    }
    (super::gpu(drm), inventory(&m.proc))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{env, os::unix::fs::symlink, time::SystemTime};

    const GB10: &str = "NVIDIA GB10, [N/A], [N/A], [N/A], 0\n";

    #[test]
    fn unavailable_memory_is_distinct_from_zero_utilization() {
        let (memory, activity) = parse(GB10).unwrap();
        assert!(memory.is_none());
        assert_eq!(
            activity["devices"][0],
            json!({"name":"NVIDIA GB10","utilization_percent":0})
        );
        let raw = format!("{GB10}NVIDIA A10, 24000, 6000, 17900, 75\n");
        let (memory, activity) = parse(&raw).unwrap();
        let memory = memory.unwrap();
        assert_eq!(memory["count"], 1);
        assert_eq!(memory["devices"][0]["percent"], 25.0);
        assert_eq!(memory["devices"][0]["free_bytes"], 17900 * MIB);
        assert_eq!(activity["devices"][1]["utilization_percent"], 75);
        for bad in [
            "GPU-SECRET, 1, 0, 1, 1",
            "NVIDIA A10, 1, 0, 1, 101",
            "NVIDIA A10, 1, 1, 1, 0",
            "NVIDIA A10, 18446744073709551615, 0, 1, 0",
            "NVIDIA A10, 1, 0, 1, NaN",
            "NVIDIA A10, 1, 0, 1, 10, secret",
            "NVIDIA <img>, 1, 0, 1, 0",
            "",
        ] {
            assert!(parse(bad).is_none());
        }
        assert!(parse(&GB10.repeat(33)).is_none());
    }

    #[test]
    fn stale_or_unsafe_samples_only_report_the_model_from_proc() {
        let root = env::temp_dir().join(format!("babilus-gpu-{}", uuid::Uuid::new_v4()));
        let proc = root.join("proc");
        let dir = proc.join("driver/nvidia/gpus/pci-id");
        fs::create_dir_all(&dir).unwrap();
        fs::write(
            dir.join("information"),
            "Model: NVIDIA GB10\nGPU UUID: secret\n",
        )
        .unwrap();
        let sample = PathBuf::from("metrics/gpu.csv");
        let target = root.join(&sample);
        fs::create_dir(root.join("metrics")).unwrap();
        fs::write(&target, GB10).unwrap();
        let mut m = Mounts {
            root: root.clone(),
            proc,
            sample,
            ..Default::default()
        };
        assert_eq!(read(&m), (None, None));
        m.drm = Some(root.join("drm"));
        let (memory, activity) = read(&m);
        assert!(memory.is_none());
        assert_eq!(activity.unwrap()["devices"][0]["utilization_percent"], 0);
        let fallback = json!({"source":"nvidia-proc", "devices":[{"name":"NVIDIA GB10","utilization_percent":null}]});
        symlink(&target, root.join("fake.csv")).unwrap();
        symlink(root.join("metrics"), root.join("fake")).unwrap();
        for name in ["fake.csv", "fake/gpu.csv", "../gpu.csv", "/etc/passwd"] {
            m.sample = name.into();
            assert_eq!(read(&m).1.as_ref(), Some(&fallback));
        }
        m.sample = "metrics/gpu.csv".into();
        for time in [SystemTime::UNIX_EPOCH, SystemTime::now() + MAX_AGE] {
            fs::File::open(&target).unwrap().set_modified(time).unwrap();
            assert_eq!(read(&m).1.as_ref(), Some(&fallback));
        }
        for invalid in [GB10.trim().to_owned(), GB10.repeat(300), "bad".to_owned()] {
            fs::write(&target, invalid).unwrap();
            assert_eq!(read(&m).1.as_ref(), Some(&fallback));
        }
        fs::remove_dir_all(root).unwrap();
    }
}
