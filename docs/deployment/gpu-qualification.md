# Qualify a dedicated AMD64 NVIDIA host

D07 tests one local text engine with Babilus's LLM worker. The six candidates below have **no production approval**. Qualify a single local GPU and a rented GPU first. Test four H100s separately. Keep production traffic, site data, tenants and deployment keys off the host.

| Device | Physical GPUs | Ollama tag |
| --- | --- | --- |
| `rtx-4090-24gb` | 1 × RTX 4090, 24 GB | `qwen3:30b-a3b` |
| `a100-80gb` | 1 × A100, 80 GB | `qwen3:32b` |
| `h100-80gb` | 1 × H100, 80 GB | `qwen3:32b` |
| `cloud-gpu-l40s-48gb` | 1 × L40S, 48 GB | `qwen3:30b-a3b` |
| `cloud-gpu-a10-24gb` | 1 × A10, 24 GB | `qwen3:30b-a3b` |
| `h100-80gb-x4` | 4 × H100, 80 GB each | `qwen3:30b-a3b` |

These trials use the existing pinned Ollama image and the signed release's LLM worker. The device catalog's vLLM targets remain separate experiments. The four-card test reserves the whole device set for one engine. No independent engine can share that set during the trial. The gateway's existing group-to-device mapping stays unchanged.

## Check without starting containers

Run from a checkout to preview the two-service plan. The launcher accepts the [workstation](../../deploy/profiles/nvidia-workstation.json), [rented GPU](../../deploy/profiles/nvidia-rented.json) and [multi-GPU](../../deploy/profiles/nvidia-multi.json) examples. Use the matching single-GPU template and replace only `device_profile` for the other boards.

```bash
./tools/release/production-stack-up.sh plan --profile deploy/profiles/nvidia-rented.json
```

Prepare the trusted launcher, signed package, signers, revision and Bash `candidate` array using the [portable release instructions](portable.md#before-you-run-the-installer). With Compose installed, validate the packaged plan on either CPU architecture.

```bash
DEVICE=cloud-gpu-l40s-48gb
"${candidate[@]}" check-gpu --device "$DEVICE"
```

This resolves the service definitions with placeholder GPU IDs. It needs no Docker daemon, model files or site settings. A successful check confirms the plan only.

## Run after hardware approval

Use a dedicated Linux AMD64 test host with a local Docker Engine on the default Unix socket, Compose, NVIDIA Container Toolkit and `nvidia-smi`. Confirm the rental window and cost separately. The command never rents a host, installs a driver or downloads an image. Prepare the two images by the exact digests printed by `check-gpu`. Keep the local deployment site untouched.

Prepare a separate, immutable Ollama model directory containing only `manifests/` and `blobs/` for the selected tag. Supply the expected 64-character lowercase manifest SHA-256 and quantization label from the independently approved model inventory. Set `MODELS` to its absolute path, `WEIGHT_SHA256` to the approved digest and `QUANTIZATION` to the exact label. Store the report in a private directory.

```bash
umask 077
"${candidate[@]}" qualify-gpu --device "$DEVICE" \
  --models "$MODELS" --model-sha256 "$WEIGHT_SHA256" \
  --quantization "$QUANTIZATION" > "$DEVICE-$REVISION.json"
```

A nonzero exit invalidates the report. The command checks the model manifest and every referenced blob before starting an isolated Compose project with no published ports. It requires an exact board count, a matching driver across boards, no active compute processes and no enabled MIG partitions. The memory check allows up to 10% reserved capacity. Each board is assigned by UUID. The sole bind mount exposes the weight store read-only to Ollama.

The [worker probe](../../tools/diagnostics/gpu_probe.py) compares the [installed model](https://docs.ollama.com/api/tags) with the [loaded model](https://docs.ollama.com/api/ps), including digest and quantization. It rejects partial GPU residency. The [host checks](../../tools/lib/gpu_qualification.py) match the container's visible UUIDs to the host and map [NVIDIA compute process IDs](https://kir-rescomp.github.io/training-gpu-profiling/2.srun_overlap/) to the engine container. Every assigned device must have a positive allocation and show activity during the workload. The report includes sampled peak utilization per device. On four cards the test requests [Ollama scheduling across GPUs](https://github.com/ollama/ollama/blob/main/envconfig/config.go) and verifies the observed placement.

## Review the evidence and recover

- Check the report's source revision, image digests, model digest, quantization, driver and memory per device. `driver_cuda_max` records the compatibility level reported by the driver. Record the actual runtime and host OS versions separately.
- Review warmup, two streams with overlapping token delivery, a disconnect after the first delta, the next successful request and inference after an observed Ollama restart. The measurements describe a short workload. For sustained load, measure throughput, peak memory, queue latency and cancellation under representative concurrency separately.
- The command tears down its temporary project after success or failure. On interruption inspect only the specific `babilus-qualify-*` project created for this run. Verify ownership and the two service names before removing any leftovers. Check for remaining compute processes and release the rental through the approved operator procedure. Never prune the host or remove site volumes.
- Retain the report privately. Keep a candidate gated until the full gateway, job queue, signed callback, GPU locks, cancellation, failure recovery and [D05 rollback](portable.md#upgrade-a-portable-site) pass on that hardware. A successful worker trial never promotes a profile or authorizes cutover.
