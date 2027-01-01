# Install Babilus on a new host

For an online installation with a private Console, use the [guided first run](portable.md#first-run-with-console) in step 3. Leave out `--start` to inspect the site before starting any services.

1. Choose a [deployment profile](../../deploy/profiles/README.md). Check architecture, local storage, permissions and network policy. Verify [GPU eligibility](gpu-qualification.md) for local inference. Confirm independent administrative access and a recovery path with the [device checklist](../operations/device-security.md).
2. Check for an existing deployment, Compose projects and persistent volumes. If any exist, stop the fresh install and use the appropriate [upgrade procedure](README.md). Preserve the database and its original job keyring.
3. Obtain an approved revision, trusted launcher and signer keys through an independent channel. Download the matching signed release or use an [offline archive](offline.md). Follow the [portable installation commands](portable.md) as the site owner. The host needs no GitHub account or Actions runner.
4. Keep the gateway behind an approved TLS endpoint. Keep administrative routes private. Set the tenant policy for the selected provider. Verify both an allowed and a denied request, readiness, accounting and a signed test delivery before enabling traffic.
5. Record only operational evidence in your private site records. Test [backup and recovery](../operations/runbook.md) before accepting production work.

Use the [checkout procedure](README.md#production-release) only for sites that manage their own source layout. Installing a release never authorizes a network change or deletion of persistent data.
