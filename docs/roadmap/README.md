# Babilus roadmap

This page shows the approved order of work. It is a plan and promises no dates. The [HTTP contract](../../contracts/openapi.yaml) and the [service tests](../../tests/README.md) describe current behavior. This page is updated with every group of changes.

| Order | Block | Status |
| --- | --- | --- |
| 1 | [First focus: one task](#1-first-focus-one-task) | In progress |
| 2 | [Core](#2-core) | Done |
| 3 | [Evaluate](#3-evaluate) | In progress. The tools are done, proofreading quality is open |
| 4 | [Connect](#4-connect) | Planned, next |
| 5 | [Studio and workflows](#5-studio-and-workflows) | Planned |
| 6 | [Hub, MCP and agents](#6-hub-mcp-and-agents) | Planned |
| Alongside | [Contributions and task quality](#alongside) | In progress |

## 1. First focus: one task

**In progress.** Teams that adopt Babilus prove quality on one task before anything broader. The first task is proofreading with `publishing.proofread`. The other blocks open one after another around it.

**Today.** [Version 0.1.0](../../capabilities/publishing/proofread/README.md) marks contradictions inside one document. [Version 0.2.0](../../capabilities/publishing/proofread-0.2.0/README.md) adds a terminology check. Both are experimental, run [directly or as a job](../development/capability-api.md#metin-içi-tutarlılık-denetimi) and leave every decision to an editor.

**Done when**

- One team has tried the task on its own texts, and its editor has accepted the results for regular use against limits set before the trial.

## 2. Core

**Done.** A workspace is the only management level for now. The contract calls it a tenant and identifies it by `tenant_id`.

**Today**

- Each application can have its own [access record](../decisions/0007-application-access.md) with its own keys and permissions. Administrators manage records through the [console](../../apps/console/README.md#applications) or the [API](../operations/runbook.md#application-access). Limits and usage are shared by the workspace.
- Capabilities that need a model run on the local model of the device or on another [approved local model](../../config/README.md#optional-second-local-capability-model).
- [Jobs](../architecture/overview.md#delivery) are stored in PostgreSQL and survive a restart. Results arrive as [signed callbacks](../../contracts/test-vectors/callback-vectors.json). Every new `Job rejected` result has the same reason code in the callback and in job status.

**Done when**

- An application key reaches only its own jobs and permitted tasks. The [application access check](../../tests/e2e/check_app_access.py) covers this.
- An interrupted job or callback finishes after a restart, and the receiver can verify its signature. The [consumer](../../tests/e2e/check_consumer.py) and [restart](../../tests/e2e/check_rollback.py) checks cover this.

## 3. Evaluate

**In progress.** The comparison tools are done. Proofreading quality is not yet good enough for editors.

**Today**

- The console compares one or two approved local models [on one text](../../apps/console/README.md#evaluate) or [on a stored set](../../apps/console/README.md#comparisons). There is one [synthetic Turkish set](../../contracts/evaluation-sets/README.md).
- People can mark findings as correct or false. Marks on a stored comparison are kept. Marks on a single text are not.
- One model can be compared [with and without thinking](../../config/README.md#the-same-model-with-thinking). Live requests keep thinking off.
- Each workspace has its own [versioned glossary](../development/capability-api.md#kurum-sözlüğü). Stored comparisons offer 0.1.0 for contradictions and 0.2.0 with a published glossary from Evaluate. Editors review terminology separately from the automatic scores for contradictions.

**Done when**

- Limits for false warnings and missed contradictions are agreed with an editor before the run, and one approved local model stays within them on a stored set in every repeat.
- An editor has marked every finding of that comparison.

## 4. Connect

**Planned, next.** The next step is the first use by a real application. An application uses a capability through its access record. Babilus knows no particular application, so mapping its data stays in the application. Read-only integrations come first.

**Today.** The [capability API](../development/capability-api.md#keşif-ve-çalıştırma) and [access records](../operations/runbook.md#application-access) are available. This repository contains no integration with a particular application.

**Done when**

- One application runs `publishing.proofread` with its own key and shows the findings to an editor without changing the source text.
- That use needs no code, setting or contract field in Babilus that names the application.

## 5. Studio and workflows

**Planned.** Single and combined tasks use the same capability contract. Limited agent use is considered later.

**Today.** A capability request or a `capability.run` job runs one capability. An application that needs several steps combines them itself.

**Done when**

- Two capabilities run as one workflow, and each step uses the same contract as a single call.
- Permissions are checked at every step, and a denied step starts no model call or later step.

## 6. Hub, MCP and agents

**Planned**, in this order.

**Today.** None of the three exists. The [package format](../capabilities/PACK.md) describes experimental task packages. The `/v1/admin/hub` operations in the contract search and download models and are separate from this plan.

| Part | Plan | Done when |
| --- | --- | --- |
| Hub | Packages, community and contributions | A contributed package shows its version, license and digest and passes the offline checks. Installing it grants no permission. |
| MCP | Separate permissions for each direction | Incoming and outgoing access are off by default, and tests show that allowing one does not open the other. |
| Agents | Limited use after workflows | An agent can use only the capabilities it was granted, stops at a set limit, and tests cover both. |

## Alongside

These two run next to every block.

| Work | Today | Done when |
| --- | --- | --- |
| Contributions without a server | [Offline examples, package checks and a simulated demo](../../examples/quickstart/README.md) and a [contributor guide](../../CONTRIBUTING.md) | Two people have independently completed the [first run](../../CONTRIBUTING.md#independent-first-runs-and-translation-review), and one outside package change has been reviewed with the offline checks alone. |
| Quality on a single task | [Stored comparisons](../../apps/console/README.md#comparisons) for proofreading | Each new prompt or model for the task is compared with the current one on the same set before it replaces it. |

## Current limits

- **Deployment.** The [profiles](../../deploy/profiles/README.md) support CPU hosts and one NVIDIA system, also with [offline installation](../deployment/offline.md). Every other GPU target needs [qualification](../deployment/gpu-qualification.md) on its own hardware and a tested recovery before it counts as supported. Before a site upgrade, check real provider behavior, receiver compatibility, queue recovery and representative traffic.
- **Training** prepares datasets. Model promotion remains disabled.
- **Image generation and voice cloning** remain disabled. Activation requires an explicit contract, isolated tests and acceptance criteria.
