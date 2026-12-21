---
name: device-security
description: Review a Babilus host's security, private admin access, tunnel, SSH, firewall or secret rotation. Use for device operations and audits, including recovery planning.
---

# Review a device safely

Follow the [shared operating boundaries](../../../AGENTS.md#operational-boundaries). A request to review configuration authorizes no device changes. For device setup, secret rotation or network changes, propose one step, explain impact and recovery, wait for approval, verify the result and pause again.

- Establish the target installation and current access path. Treat site facts as private, unverified inputs until confirmed. Consult [device security](../../../docs/operations/device-security.md) and the [runbook](../../../docs/operations/runbook.md). For an authorized audit, inspect [the audit script](../../../tools/diagnostics/audit-device-security.sh) before use. It can invoke privileged checks. Keep reports local and redact identifiers.
- Keep the existing SSH session open. Verify a second independent administrator login over the intended private route and a recovery route before changing SSH or firewall rules. Stop if either is unavailable. Preserve the private [admin path](../../../deploy/networking/tailscale/README.md). A [gateway tunnel](../../../deploy/networking/cloudflared/README.md) does not authorize exposing the ops console or workers.
- For a rotation, identify affected services, outstanding jobs, overlapping key versions and the rollback path. Keep original keys recoverable. Never print secret material or run fresh-key initialization against existing data.
- If external coordination is needed, prepare a redacted draft from the [IT template](../../../docs/operations/it-request.md). Sending it requires explicit authorization.

Record the approved action, observed effect and remaining uncertainty. Avoid committing inventories, public addresses, keys, raw audit output or a machine's pending operations.
