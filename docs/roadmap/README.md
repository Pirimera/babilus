# Babilus roadmap

Verify signed distribution and first installation before resuming model optimization and task acceptance. Keep measuring quality throughout development. The [HTTP contract](../../contracts/openapi.yaml) and the [service tests](../../tests/README.md) describe current behavior. Update this page with each group of changes.

| Order | Block | Status |
| --- | --- | --- |
| 1 | [Core](#1-core) | Done |
| 2 | [Evaluate](#2-evaluate) | Tools complete |
| 3 | [Connect](#3-connect) | First read-only pilot running |
| 4 | [Studio and workflows](#4-studio-and-workflows) | First read-only workflow verified |
| 5 | [Hub](#5-hub) | Offline workflow verified |
| 6 | [MCP](#6-mcp) | Incoming catalog pilot verified |
| 7 | [Agents](#7-agents) | Read-only application pilot verified |
| Before 8 | [Console](#console) | Operations and administration unified |
| Before 8 | [Signed distribution and first run](#signed-distribution-and-first-run) | Current focus |
| 8 | [Model and task optimization](#8-model-and-task-optimization) | Paused for installation |
| 9 | [Product acceptance and stability](#9-product-acceptance-and-stability) | Before regular use |
| Alongside | [Contributions and quality measurement](#alongside) | Ongoing |

## Working rule

Fix access and isolation failures, data loss, outages, GPU contention, contract violations and blocked workflows as they arise. Record individual false warnings, missed contradictions and other task errors for the optimization phase. Use synthetic or approved, de-identified regression cases. Keep private pilot material outside the repository.

Experimental tasks can inform platform work while quality remains open. Keep human review in place. A successful integration alone cannot establish accuracy or authorize publication.

## 1. Core

**Done.** A workspace is the only management level for now. The contract calls it a tenant and identifies it by `tenant_id`.

**Today**

- Each application can have its own [access record](../decisions/0007-application-access.md) with its own keys and permissions. Administrators manage records through the [console](../../apps/console/README.md#applications) or the [API](../operations/runbook.md#application-access). Limits and usage are shared by the workspace.
- Capabilities that need a model run on the local model of the device or on another [approved local model](../../config/README.md#optional-second-local-capability-model).
- [Jobs](../architecture/overview.md#delivery) are stored in PostgreSQL and survive a restart. Results arrive as [signed callbacks](../../contracts/test-vectors/callback-vectors.json). Every new `Job rejected` result has the same reason code in the callback and in job status.

**Done when**

- An application key reaches only its own jobs and permitted tasks. The [application access check](../../tests/e2e/check_app_access.py) covers this.
- An interrupted job or callback finishes after a restart, and the receiver can verify its signature. The [consumer](../../tests/e2e/check_consumer.py) and [restart](../../tests/e2e/check_rollback.py) checks cover this.

## 2. Evaluate

**Tools complete.** The team can measure proofreading quality and review the results. Editorial acceptance remains open in [phase 9](#9-product-acceptance-and-stability).

**Today**

- The console compares one or two approved local models [on one text](../../apps/console/README.md#evaluate) or [on a stored set](../../apps/console/README.md#comparisons). There is one [synthetic Turkish set](../../contracts/evaluation-sets/README.md).
- People can mark findings as correct or false. Marks on a stored comparison are kept. Marks on a single text are not.
- One model can be compared [with and without thinking](../../config/README.md#the-same-model-with-thinking). Live requests keep thinking off.
- Each workspace has its own [versioned glossary](../development/capability-api.md#kurum-sözlüğü). Stored comparisons offer 0.1.0 for contradictions and 0.2.0 with a published glossary from Evaluate. Editors review terminology separately from the automatic scores for contradictions.

**Done when**

- A reviewer can repeat a stored comparison on the same set, inspect individual answers and record a verdict for each finding.
- The report distinguishes automatic contradiction scores, terminology findings and unfinished checks.

## 3. Connect

**Pilot running.** One application has used its own access record to check real articles and display findings to an editor without changing the source. The pilot is local to that integration. Its mapping and operational details stay outside this repository.

**Today.** The application uses the [capability API](../development/capability-api.md#keşif-ve-çalıştırma) and [access records](../operations/runbook.md#application-access). [Proofreading 0.1.0](../../capabilities/publishing/proofread/README.md) checks a document for contradictions. [0.2.0](../../capabilities/publishing/proofread-0.2.0/README.md) adds a terminology check when a glossary is active. Both versions remain experimental.

**Done when**

- One application runs `publishing.proofread` with its own key and shows the findings to an editor without changing the source text.
- That use needs no code, setting or contract field in Babilus that names the application.

## 4. Studio and workflows

**First workflow verified.** [Console Studio](../../apps/console/README.md#studio) turns sources into a draft with `publishing.brief@0.1.0`, then checks the draft with `publishing.proofread@0.2.0`. It shows sources, claims and findings together for review.

**First implementation.** The console sequences two ordinary playground requests. This lets operators test the handoff with existing model checks and usage counts. The browser must stay open. Each public capability request or `capability.run` job still runs one capability.

**Application access.** The [workflow API](../development/capability-api.md#uygulama-ile-iş-akışı) runs the same handoff in the gateway using the calling application's key. Both steps require exact grants from that application and its workspace. The [regression test](../../tests/parity/check_workflow.py) changes access between steps and checks usage and content-free audit records.

**Application verification.** A signed-in editor ran synthetic cases with an approved application key and a local model. A corrected date reached proofreading and linked back to the correction. Conflicting sources and a withdrawn announcement stopped before the second step. The editor left the original unchanged. Access was denied before and after the temporary grants. Task quality and editorial acceptance remain open in phases 8 and 9.

**Done when**

- Two capabilities run in order with the same contracts as individual calls. Only a valid draft can reach the second step.
- A denied step starts no model call or later step. Failures and partial checks remain visible. Completed work is counted once per successful step.
- Reviewers can trace a finding to the draft and its sources. No step publishes or edits the original.

## 5. Hub

**Offline workflow verified.** The [offline Hub](../capabilities/HUB.md) checks versioned [task packages](../capabilities/PACK.md) and their licenses. A recipient saves a contribution, records technical and domain decisions, verifies both, installs the chosen version and compares the installed files with the reviewed copy. The existing `/v1/admin/hub` operations search and download models separately.

**Evidence.** A synthetic contribution from outside the checkout passed the offline flow with simulated reviewer identities. The installed version, digests, license and attribution matched. The [regressions](../../tools/ci/test_pack_hub.py) cover incomplete and rejected reviews, changed files, reused decisions and an unchanged runtime registry.

**Open.** A first third-party contribution still needs independent technical and domain reviewers. Confirm their identities outside the tool and keep decisions in recipient-controlled storage. Offline review grants no runtime access.

**Done when** a contributed package shows its version, license and digest and passes the offline checks. Installing it grants no permission.

## 6. MCP

**Read-only access implemented.** The [local stdio adapter](../development/mcp.md) requires matching workspace and application grants plus explicit local permission. Incoming clients see metadata only for granted, active package versions with matching digests. Outgoing discovery lists tool names on a locally approved server.

**Verified locally.** [Adapter checks](../../tools/ci/test_mcp_stdio.py) cover the closed defaults and invalid decisions. [Gateway comparisons](../../tests/parity/check_mcp.py) cover both database histories, application isolation, permission removal during a session, credential revocation and content-free audit events.

**Application verification.** A signed-in editor used the incoming catalog with a temporary grant on one workspace and application. Only the granted proofreading version and its languages were listed. The same editor was denied before and after the test. Both original grant sets were restored. Outgoing discovery remains covered by isolated tests only. The adapter cannot execute external tools or call models.

**Done when** both directions are off by default and tests show that allowing one leaves the other closed.

## 7. Agents

**First local implementation.** The [review agent](../development/capability-api.md#sınırlandırılmış-inceleme-ajanı) uses the existing workflow controls. Both the workspace and the application must explicitly grant the agent and every reachable task. One step produces a source-backed brief. Two steps allow proofreading only after a supported draft and a fresh permission check. Human review is always required.

**Verified locally.** [Gateway tests](../../tests/parity/check_agent.py) check the step limit, missing grants, permission withdrawal between steps, usage and audit records on fresh and upgraded databases with synthetic model replies.

**Real model verification.** In an isolated run, the four synthetic brief cases produced the expected decisions with both step limits on fresh and upgraded databases, three times each. The agent stopped before proofreading on conflicting or insufficient evidence, an oversized draft, loss of permission or exhausted quota. These checks cover the selected examples. Editorial quality remains open.

**Application verification.** A signed-in editor tested both step limits with synthetic sources and a local model. The corrected date linked to its source. Conflicting sources and a withdrawn announcement stopped the agent before proofreading. The panel kept results separate from the original article and left the decision to the editor. Requests were denied before and after the temporary grants. Both grants were removed. Routine access and editorial acceptance remain open.

**Done when** an agent can use only the capabilities it was granted, stops at a set limit, and tests cover both.

## Console

The [React Console](../../apps/console/README.md#navigation-and-roles) includes operations and administration alongside Evaluate and Studio. Its status page works without signing in.

**Done when** the three roles can complete their permitted workflows against an installed gateway, denied actions have no effect, and workspace changes, operational confirmations, credential handling and responsive navigation have been verified. Track deployment and live verification separately from component tests.

## Signed distribution and first run

Verify the [guided installation](../deployment/portable.md#first-run-with-console) on both native CPU architectures, sign the tested archive with protected approval and verify it with independently distributed trust files. On a clean staging host, check Console enrollment, anonymous status, blocked administration and an authorized synthetic job before accepting the installation. Keep migration of existing data separate.

## 8. Model and task optimization

**Paused for installation.** Resume with proofreading. Keep false warnings, misplaced evidence, missed contradictions and unfinished answers separate. Keep ambiguous texts outside automatic scoring. The [stored report](../../apps/console/README.md#comparisons) can isolate a repeat and a text length for both models. Check the cases behind each count, including earlier failures that now pass.

**Baseline.** The [fixed Turkish set](../../contracts/evaluation-sets/README.md) contains 52 synthetic examples. An archived three-repeat regression run located all 57 expected contradictions and raised no false warnings in 93 clean trials. Nine ambiguous trials were excluded from scoring. The set has been used during development. A separate, independently labelled sample is needed to estimate quality on new texts.

**Next.** Agree on limits for false warnings and missed contradictions with reviewers before comparing candidates. Record the model, prompt and task versions. Vary one at a time on the same inputs. Check every repeat and compare short and long texts separately. Record latency, missing answers and resource use alongside quality. Keep source attribution and stop decisions for the brief and agent separate from proofreading scores.

**Done when** the chosen configuration meets the agreed limits in every repeat on the stored set. Report unfinished checks, latency and resource use separately. Retain the previous configuration for rollback.

## 9. Product acceptance and stability

**Planned.** Repeat the full workflow with representative traffic and a team using its own approved inputs. Verify access boundaries, recovery and operation under load on supported profiles.

**Done when** the team accepts the results for regular use against the agreed limits. For proofreading, an editor reviews every finding in the stored comparison and checks for missed contradictions. Record acceptance separately for each task and keep unaccepted tasks experimental.

## Alongside

These two run next to every block.

| Work | Today | Done when |
| --- | --- | --- |
| Contributions without a server | [Offline examples, package checks and a simulated demo](../../examples/quickstart/README.md) and a [contributor guide](../../CONTRIBUTING.md) | Two people have independently completed the [first run](../../CONTRIBUTING.md#independent-first-runs-and-translation-review), and one outside package change has been reviewed with the offline checks alone. |
| Quality measurement | [Stored comparisons](../../apps/console/README.md#comparisons) and reviewer feedback | Keep a baseline and regression cases throughout. Compare any replacement prompt or model with the current one on the same set before switching. |

## Current limits

- **Deployment.** The [profiles](../../deploy/profiles/README.md) support CPU hosts and one NVIDIA system, also with [offline installation](../deployment/offline.md). Every other GPU target needs [qualification](../deployment/gpu-qualification.md) on its own hardware and a tested recovery before it counts as supported. Before a site upgrade, check real provider behavior, receiver compatibility, queue recovery and representative traffic.
- **Training** prepares datasets. Model promotion remains disabled.
- **Image generation and voice cloning** remain disabled. Activation requires an explicit contract, isolated tests and acceptance criteria.
