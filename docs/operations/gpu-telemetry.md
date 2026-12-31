# GPU activity and memory

The administrator health report separates `host.gpu_activity` from `host.gpu_vram`. The first describes utilization and the second reports dedicated memory. For example, the GB10 on a shared-memory host may return `[N/A]` for all three memory counters and `0` for utilization. In that case the report has `gpu_vram: null` and the measured utilization is `0`. A GPU detected without a current sample has `utilization_percent: null`. Neither gateway estimates VRAM from system RAM, the device profile or the size of loaded models.

| Input | Report |
|---|---|
| `HOST_GPU_METRICS` off | `gpu_vram` is null and `gpu_activity` is omitted |
| Fresh NVIDIA sample | `gpu_activity.source` is `nvidia-smi`. Complete memory rows populate `gpu_vram`. |
| No usable NVIDIA sample, model present in the mounted NVIDIA driver inventory | `gpu_activity.source` is `nvidia-proc`. The public model name is available and utilization is null. |
| Neither source available | `gpu_activity` is omitted |
| Complete DRM counters | The Rust gateway can also report dedicated memory and utilization in `gpu_vram`. |

Only public GPU model names and counters are included. The gateway does not expose UUIDs, serial numbers or bus addresses. Host telemetry is optional and does not determine readiness or GPU admission. The Rust service reads files without invoking vendor tools.

## Optional NVIDIA sampler

Concurrent health requests share the in-progress host measurement. Each caller
has a three-second deadline. A new request after completion reads the device
again. A timed-out filesystem call retains its safety permit until it finishes.
If both permits remain occupied or the deadline expires, the response reports
container metrics without inventing host counters.

The [sampler](../../tools/diagnostics/sample-gpu.py) is a one-shot host command. It queries `/usr/bin/nvidia-smi` for model, memory total, used and free in MiB, and utilization. It writes a validated `nvidia-gpu.csv` using an atomic replacement. A failed query leaves the previous sample in place until it expires.

For an approved device setup, choose an existing absolute directory inside the installation's read-only host mount. The sampler account must own the directory. Group and other users must not have write access. The gateway user must be able to traverse the path and read the sample, created with mode `0640` subject to the sampler's umask. Mount the directory so the gateway sees atomic replacements. The existing [production layout](../../deploy/compose/prod.yaml) already mounts the installation tree read-only.

With `INSTALL_ROOT` set to the installation directory and a `metrics` subdirectory prepared there, these commands illustrate the host invocation and the matching gateway settings.

```bash
python3 "$INSTALL_ROOT/tools/diagnostics/sample-gpu.py" "$INSTALL_ROOT/metrics"
printf 'HOST_GPU_METRICS=true\nHOST_GPU_SAMPLE_PATH=%s/metrics/nvidia-gpu.csv\n' "${INSTALL_ROOT#/}"
```

The sample path is relative to `HOST_ROOT_PATH`, which represents the host filesystem root in the gateway. Use the printed settings in the gateway environment only when enabling sampling. The example prints them without changing the installation. A 15-second sampling interval keeps measurements within the 60-second freshness window. No scheduler is installed by the script.

The gateway rejects absolute sample paths, parent traversal, symbolic links, non-regular files, missing final newlines, future timestamps, files older than 60 seconds, files larger than 8 KiB, more than 32 rows, and invalid counters. It falls back to public model inventory if available.

## Isolated checks

The [service test](../../tests/e2e/check_service.py) exercises absent, current and stale samples through the protected endpoint. It uses a private host tree and requires no GPU. The sampler tests run with a synthetic subprocess.

```bash
python3 -m unittest tools.lib.test_gpu_sample
bash tests/verify.sh
```
