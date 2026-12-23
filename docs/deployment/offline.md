# Install and recover without a public registry

Use signed portable releases that include `offline-info`, `export-images` and `import-images`. The offline setting controls delivery of images and local model weights. It does not grant model access, change tenant policy or block network traffic. For a disconnected site, enforce egress controls independently and test them with the public network unavailable.

| Profile | What the archive supplies | Other requirements |
| --- | --- | --- |
| `cpu-remote` | Four control services and the console by default | Reachable private model and [TLS registration](README.md#cpu-remote). Readiness and switches check that model. |
| `cpu-cloud` | Four control services by default | Control-plane smoke tests work without provider calls. Cloud inference still needs an authorized connection. |
| `nvidia-single` | Twelve GB10 services including Ollama | ARM64 GB10, NVIDIA runtime and two approved models supplied separately. |

Use the [portable prerequisites and trusted launcher](portable.md#before-you-run-the-installer) on both hosts. Set up the `candidate` Bash array on each host using the independently approved revision, signer file and launcher. Use a local Docker socket and the containerd image store on each host. The local rehearsal used Docker Engine 29.1.3 and Compose 2.40.3 on Linux ARM64. An engine that loses the signed index digest during save or load cannot pass verification.

## Prepare the transfer

On a preparation host with registry access, choose a target. The following example uses a private inference endpoint on Linux AMD64. Substitute `linux/arm64` for ARM64 and the appropriate profile throughout. Use the default console selection on fresh installs. For upgrades, add `--console` or `--no-console` to match the site's actual CPU configuration on export and import.

```bash
target=(--profile cpu-remote --platform linux/amd64)
mirror=(--mirror registry.example.org/platform)
"${candidate[@]}" offline-info "${target[@]}" "${mirror[@]}"
```

Review the source commit, roles, platform, license report, model status and each release SBOM before transfer. The report covers the Babilus license, direct components and required local models. Review bundled libraries, OS packages, vendor runtimes and any additional model terms separately. Keep the review and notices with the release. The report grants no redistribution rights.

* Check the repository [license](../../README.md#license), [PostgreSQL license](https://www.postgresql.org/about/licence/), [Valkey license](https://github.com/valkey-io/valkey/blob/8.1/COPYING) (`redis` role; older releases contain Redis under [version-specific terms](https://redis.io/legal/licenses/)) and [Ollama license](https://github.com/ollama/ollama/blob/main/LICENSE) against the pinned build.
* For GB10, check [Qwen3](https://huggingface.co/Qwen/Qwen3-30B-A3B), [Qwen3-VL](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct) and the exact quantized artifacts. Have the institution supply approved weights locally if redistribution is restricted.

For a mirror, provision the reported `sources` using the registry's approved replication process. Keep each original index digest and its platform manifests intact. The mapping uses the last repository component, for example `registry.example.org/platform/brain-gateway@sha256:…` and `registry.example.org/platform/ollama@sha256:…`. Configure registry credentials and CA trust outside Babilus. Use a trusted mirror with internal authentication and blob endpoints. Restrict egress on the preparation host if it must stay internal. A failed mirror request stops export. To explicitly use the upstream registries on a connected preparation host, set `mirror=()`.

```bash
archive="$PWD/babilus-$REVISION.tar"
"${candidate[@]}" export-images "${target[@]}" "${mirror[@]}" "$archive"
```

Only export contacts a registry. It pulls pinned images, saves them locally and writes a new uncompressed OCI archive containing the signed roots and selected platform data. Reserve room for Docker's cache and two copies of the archive. Keep the previous archive, signed package, approval records and backups. Transfer both releases using approved media. Keep credentials, private registration settings, tenant data, job keys and weights out of the image archives.

## Prepare GB10 weights

Skip this section for CPU. Have the institution approve each Ollama manifest and record its lowercase SHA-256 in `digests.json`. Use an absolute directory without symlinks. Under it supply the following files. The names below are the defaults. If the device profile selects other models, use their `ollama_tag` from `config/models/registry.yaml`.

```text
digests.json
models/manifests/registry.ollama.ai/library/qwen3/30b-a3b
models/manifests/registry.ollama.ai/library/qwen3-vl/8b-instruct
models/blobs/sha256-<hash>       # every referenced configuration and layer
```

```json
{
  "qwen3:30b-a3b": "<64 hex digits>",
  "qwen3-vl:8b-instruct": "<64 hex digits>"
}
```

Obtain `WEIGHTS_SHA256`, the digest of the exact approved `digests.json` bytes, through an independent trusted channel. A checksum from the transfer medium alone cannot establish approval. Set `WEIGHTS` to the directory on the target. Check the report for both models.

```bash
target=(--profile nvidia-single --platform linux/arm64)
models=(--weights "$WEIGHTS" --weights-sha256 "$WEIGHTS_SHA256")
"${candidate[@]}" offline-info "${target[@]}" "${models[@]}"
```

Require `verified` for both. Resolve `missing`, `invalid` or `unapproved` entries with the model owner before proceeding. Install copies only approved files to `$SITE/weights`, saves the approval digest in the site profile and checks the copy again. The Ollama model mount is read-only. Allow disk space for the copy and time to read all layers on startup and during the maintenance window.

## Import and install on the disconnected target

Keep the public network unavailable. Recreate the same `target` array and set `archive` to the transferred tar file. Use a private temporary directory on a disk with room for a second archive and allow space for both Docker image sets. Run the following import for each required release with its own signed package and revision.

```bash
"${candidate[@]}" import-images "${target[@]}" "$archive"
```

Import verifies the selected manifests, configuration and layer bytes against the signed image digests. It rebuilds the Docker input with the original repositories and no mutable tags, then checks local image identity and architecture. Extra archive paths and names cannot select an image. If Docker fails partway through loading, correct storage or engine issues and repeat import. No site is selected by import.

Use one matching installation command with an empty destination and existing private parent.

```bash
# Private inference
"${candidate[@]}" install --offline --profile cpu-remote --remote-env "$HOME/private/model.env" "$SITE"
# CPU control plane
"${candidate[@]}" install --offline --profile cpu-cloud "$SITE"
# GB10
"${candidate[@]}" install --offline --profile nvidia-single "${models[@]}" "$SITE"
```

Review `"$SITE/current/tools/release/production-stack-up.sh" plan` for `"offline": true`. Keep this setting throughout the site's lifetime. Run the [approved startup and readiness checks](portable.md#start-only-after-operational-approval). Test a controlled restart using the saved project and repeat `verify-running`. Record the actual platform, running digests and any untested inference paths. Keep the Docker cache intact.

## Upgrade and roll back

Import the candidate before `stage`. Follow the [signed pair procedure](portable.md#upgrade-a-portable-site) with two offline-capable packages. Keep the same profile, schema history, Ollama pin and model approvals. The normal maintenance, backup, store rehearsal and acceptance gates apply. Activation checks both image sets before stopping services. Rollback requires the previous images even if the candidate cache is damaged. All offline Compose starts and schema checks use `--pull never`.

If an image is absent, repeat `import-images` with the matching signed release and retained media. Restore missing model files from the approved copy. Keep ingress closed during failed cutovers and use the [recovery procedure](portable.md#verify-or-recover). Preserve the database, site settings and original job keyring. Rehearse both directions without public connectivity before admitting traffic.
