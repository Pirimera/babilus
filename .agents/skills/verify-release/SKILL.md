---
name: verify-release
description: Investigate Babilus CI failures, verify multi-platform images or release manifests, and review packaging, Compose profiles or deployment changes.
---

# Verify a release

## Establish scope

Identify the exact commit, event, run and failing job. Separate [read-only CI](../../../.github/workflows/ci.yml) from [Release](../../../.github/workflows/release.yml) on manual dispatch or a version tag. A main push runs scoped checks. Use the [release guide](../../../docs/development/public-release.md) for anonymous pull checks and signed downloads. Installation is initiated locally by the operator. Check the requested scope before taking an external action.

## Reproduce and fix

- Trace a build from [worker metadata](../../../workers/worker-images.yaml) through [matrix generation](../../../tools/ci/python_images.py), the relevant Dockerfile, Compose layers and [release roles](../../../tools/lib/release.py). Match service names, build contexts, profiles, architecture, UID and volume permissions.
- For scan failures, record platform, image digest, package, installed version, severity, fix availability and database date. Consult the distribution advisory. Rebuild with fixes or remove an unnecessary dependency. Preserve package metadata. Keep the HIGH/CRITICAL gate, including unfixed findings. Avoid blanket exceptions and keep registry credentials and the Docker socket away from the scanner.
- Use the [local OCI procedure](../../../tools/README.md#image-security-checks) to run [the scanner](../../../tools/ci/scan-images.sh). Require one Linux AMD64 and one Linux ARM64 image. Verify that the published index matches the scanned index. Rebuilding between validation and publication invalidates the evidence.
- Keep CI [test stores](../../../tools/ci/stores/compose.yml) separate from persistent stores. Check the [shared recipes](../../../deploy/images/), scan both release indexes and verify the PostgreSQL and Valkey digests in the manifest. Follow the [store rehearsal](../../../docs/operations/runbook.md#postgresql-and-valkey-image-upgrades) for existing data. Assess third-party images separately.
- Preserve loopback defaults, private admin access, worker isolation, and Docker DNS re-resolution in [Nginx](../../../apps/console/nginx.conf). Verify anonymous status, session checks, denied routes and gateway recreation when relevant. Keep credentials out of the proxy.

## Verify without deploying

For [portable releases](../../../docs/deployment/portable.md), use independently provisioned `babilusctl.py` and allowed signers. The native CI signer is disposable. Release signing requires both native checks and a protected signing environment, or an authorized offline signing procedure. Keep the previous signed artifact. Staging does not authorize activation or rollback.

Run `bash tools/ci/validate-config.sh` for catalog or release changes. Use `actionlint` for workflows when available. For a release file from the successful run matching the current checkout, run

```bash
python3 tools/lib/release.py verify "$(git rev-parse HEAD)" /path/to/release.env
```

This checks the manifest and commit. Confirm real startup separately. On an authorized installed bundle, `./tools/release/production-stack-up.sh check` validates Compose configuration. The no-argument command starts services. Keep resolved configuration private. Use [the release guide](../../../docs/deployment/README.md) for native checks, rollback and staged transitions. Report what passed, what was skipped and what remains unverified on hardware.
