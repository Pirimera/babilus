---
name: fresh-install
description: Plan or perform an explicitly authorized new Babilus host installation or reinstall. Check backup, release, device and recovery prerequisites before provisioning.
---

# Prepare an installation

Use [fresh install](../../../docs/deployment/fresh-install.md) for the reference host and [production release](../../../docs/deployment/README.md#production-release) for the checkout bundle. For a [portable site](../../../docs/deployment/portable.md), use the independently trusted `babilusctl.py` launcher with approved signers and revision. Never execute the archive directly. Preserve the saved profile and project. Staging leaves the current selection unchanged. Separate a new installation, reinstall, upgrade and Rust handoff. Check [hardware qualification](../../../docs/deployment/gpu-qualification.md) before claiming support.

**One approved step at a time.** For each device change state the target, prerequisites, expected result and recovery path. Wait for approval before executing it, verify it, then pause. A setup request does not authorize a reset, account change, tunnel, runner registration or external communication.

1. Identify architecture, OS, device profile, driver and GPU requirements, storage, Compose project and volumes. Check independent admin access and recovery with the [device workflow](../device-security/SKILL.md).
2. If data exists, verify recoverable PostgreSQL backups, original job keys, private configuration, model volumes and the previous release. Follow the [runbook](../../../docs/operations/runbook.md) for schema and job protocol upgrades. Stop if keys or ownership are uncertain.
3. For the checkout layout, obtain the exact matching checkout and successful CI release artifact. [Verify the manifest](../verify-release/SKILL.md) before provisioning. Review [bootstrap](../../../deploy/install/bootstrap.sh) for target ownership and initialization effects. For a fresh host the script takes the path to `release.env` and invokes privileged operations itself.
4. Check the installed bundle, private environment, credentials, model availability and Compose configuration before starting services. Preserve the existing project name on a reinstall. Never substitute a floating tag for an approved digest.
5. Verify readiness and an authorized synthetic job on the intended route. On a local Ollama fallback, distinguish upstream credit errors from job orchestration failures. A mock response or healthy process alone cannot establish real inference.

Leave optional public endpoints, unattended deployment and further host hardening as separate decisions. Report the verified release, health evidence and any untested recovery step without disclosing host details.
