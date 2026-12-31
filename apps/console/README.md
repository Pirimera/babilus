# Console

The React Console uses [Publikit](../../packages/publikit/README.md) and individual [console accounts](../../docs/operations/runbook.md#console-accounts). It covers model evaluation, Studio, operations, routing, workspaces, application access and user administration.

The [image](Dockerfile) serves the built files with Nginx and forwards `/v1/admin`, `/v1/console` and `/ready` to the gateway's console listener. It holds no credentials. Follow [Console accounts](../../docs/operations/runbook.md#console-accounts) to run it.

## Status and operations

Open [the status page](http://127.0.0.1:3091/status) on the same Console origin. The link also appears on the sign-in screen and in the signed-in navigation. Both `/status` and `/status/` bypass session discovery and read only `GET /v1/console/status` every 30 seconds while visible. Checks omit cookies. The page distinguishes maintenance, disruption and a failed check. It reports gateway reachability, storage and queue availability. It does not measure model quality or worker capacity.

Sign in for detailed readiness, worker and GPU metrics, queue diagnostics, logs, audit records, catalog previews and routing changes. The gateway checks the account role for each management request. See the [migration steps](../../docs/operations/runbook.md#retire-the-old-operations-console) before replacing a two-console installation.

## Development

Use Bun 1.5.0. From the repository root, run

```bash
bun install
bun run dev
bun run typecheck && bun run test && bun run build
```

The development server listens on `http://127.0.0.1:5173` and sends `/v1` and `/ready` to the gateway's console listener at `http://127.0.0.1:3082`. Set `CONSOLE_API` to use another address. The gateway needs `CONSOLE_ORIGIN=http://127.0.0.1:5173`, and `http://localhost:5173` counts as a different origin. The session cookie is `Secure`, so use a browser that accepts such cookies on loopback.

A setup link has the form `/#setup=TOKEN`. The page removes the token from the address bar and draws the QR code locally. The CSRF token stays in memory. A 401 from the session check returns the browser to the sign-in form within a minute.

## Visual identity

The [brand kit](../../brand/) includes the [identity guide](../../brand/babilus-kurumsal-kimlik-kilavuzu.pdf). Use the supplied small wordmark on the full rail and the Sarmal icon on the compact rail. The light theme uses Nar for primary actions and Koyu for text. The white artwork is for dark backgrounds. Keep the original files intact. Theme tokens, layout and interaction styles belong in [workspace.css](src/workspace.css).

Vite bundles the artwork, Figtree and JetBrains Mono locally. The font licenses ship beside the built assets. Only artwork and color definitions used by the app enter the build context. The public inventory checks the exact filenames and content of the kit independently of the examples. Review a replacement kit before updating its fingerprint and file list in [public_inventory.py](../../tools/release/public_inventory.py).

## Navigation and roles

Use **Ctrl K** or **Cmd K** to find a page. On narrow screens, choose **More** for the complete menu. The theme button switches between light and dark. The browser remembers the theme and desktop menu width. Press **Escape** to close the mobile menu or cancel a focused confirmation before submission. The gateway enforces the role on each request.

| Role | Available areas |
| --- | --- |
| Viewer | Overview, registry and model hub, providers, effective routes and prompts, voices, glossary summaries, workspace usage, jobs and system health. Every user manages their own password under Settings. |
| Operator | Viewer tools plus Evaluate, Studio, text and vision Playground, glossary drafts, provider refresh, favorites, queue limits, requeue, maintenance, service logs and audit history. |
| Admin | Operator tools plus user accounts, workspace policies, application keys, glossary publishing and activation, catalog edits, cloud route changes, model downloads, model server controls and audit export. |

### Operations

Overview refreshes every 30 seconds while active. Pause it to inspect a snapshot. **Jobs** filters the recent jobs and failures provided by the gateway, up to 15 of each. Select **Failed jobs** for the failed state. Search both lists by ID, workspace, task or error, then use **Clear filters** to restore both lists. Requeue reuses the saved callback key. Check application delivery history first because another notification may follow. **System** shows resource use, worker probes and maintenance controls. Drain affects all workspaces. Review whether admission should resume afterwards.

**Service logs** lists running services from the [private log relay](../../docs/operations/service-logs.md). Snapshots and live events contain filtered operational summaries. Follow live keeps at most 1,000 lines and closes the stream when you leave. Turn off **Auto-scroll** to read older lines. After an interruption, **Reconnect** starts a new stream with the selected tail. If the source is offline or disabled, refresh the catalog after it is restored.

**Audit trail** and its CSV export use the same applied filters and a limit of 100 events. Apply changed filters or clear them before exporting.

### Intelligence

**Models** separates the registry from local and cloud catalogs. Refreshing provider lists can trigger approved retirement rules. **Providers** manages cloud selections, successors and manual retirement dates. A new cloud target receives a trial request. **Routing**, **Prompts** and **Voices** submit the reviewed catalog revision. Reload and review edits on a version conflict. Save or discard local route edits before switching tasks. Effective previews use saved settings and clear when you change a preview input. Use approved samples in **Playground**, where routing can allow cloud execution.

**Model hub** searches Hugging Face and checks file compatibility. Review the repository and license before accepting a download. Starting a server can interrupt local inference. Installation and startup leave task routing unchanged. Registration remains a separate configuration step. Model promotion remains disabled.

### Access

**Workspaces** shows daily usage. An admin can check a new ID, edit a policy, validate routing and review the proposed change. Existing policies require the exact revision from the latest read. The editor preserves the credential digest without displaying it. The first sync checks the ID again before saving. Coordinate first-time setup because the gateway has no atomic create-only operation.

**Console users** issues setup links, changes roles, disables accounts, resets credentials and ends sessions. Deliver the one-time link privately before leaving the page. Changing your own password requires an authenticator code and revokes other sessions.

## Evaluate

An `operator` or `admin` can run `publishing.proofread` on one Turkish text with one or two local models and mark each finding as correct or false. The page lists the device's own model and the models the operator [approved for capabilities](../../config/README.md#optional-second-local-capability-model). A second model needs `text_generate` in its `tasks`. The operator can also approve the same model again [with thinking](../../config/README.md#the-same-model-with-thinking). The page then shows both targets and marks the second one with "thinking on".

Version 0.1.0 is selected first. 0.2.0 adds the [terminology check](../../docs/development/capability-api.md#terim-denetimi) with the glossary of `__platform_playground__`. A single text uses the active version. The result says when no glossary was active.

A preview calls no model. A run sends the text to each allowed model once, one after the other, without fallback or result cache. A failed model does not hide the result of the other one. The gateway drops an answer when the engine names another model. This check needs an `llm-service` image from the same release as the gateway. A target with thinking also fails when the engine shows no sign of thinking or when the output limit ends the reply. Such a call can take minutes, so it gives way to queued jobs and local text requests and has to be started again.

Texts, answers and marks of this view stay in the open page and are never saved. The gateway counts successful requests and writes an audit record with the capability and model, without the text. A run changes neither tenant policy nor live routing. The examples come from the [capability package](../../capabilities/publishing/proofread/README.md) and are synthetic.

### Comparisons

Choose 0.1.0 for contradictions alone. For 0.2.0, choose a published **Evaluate** glossary in the language of the set. Publish one under [Resources](#resources) if none is available. The plan keeps that version for both models and for **Run the same plan again**, even when another version becomes active. The gateway checks terms locally. The model receives no glossary entries.

The synthetic set labels contradictions. Review terminology separately with **Glossary matches** and the correct and false counts. These counts cover accepted answers only. The same term can appear once per trial. A trial with omitted matches reached the glossary limit and cannot establish that all terms were found.

This view runs a fixed [synthetic set](../../contracts/evaluation-sets/README.md) with one or two approved models and one to three repeats. It shows the number of calls before the start. The gateway then works through the plan in the background, one call at a time, and continues after the tab closes or the gateway restarts. Queued jobs and local text requests go first. The page says why a run waits.

The report shows counts next to rates, and each number opens the texts behind it. People can mark findings, with their name and the time. These marks do not change the automatic result. The address `#evaluate/comparisons/RUN_ID` always opens the same report. An `operator` can start, cancel and mark. Only an `admin` can delete a run, and the audit record of the deletion has no content.

Use **Text length** and **Repeat** to check whether an error appears only in long texts or in one repeat. Both models, the counts and the answers follow the same filters. The median includes only accepted answers with a recorded duration. Open a number to inspect the matching cases. A saved mark belongs to the original trial. Filtering makes no model calls. **Run the same plan again** always repeats the full plan.

Only the synthetic set, the answers and the marks are stored. Own texts cannot be added. The thinking text is never stored. The report names the target that had thinking on and its limits. Reports from before this setting show thinking as off, which was always the case.

## Studio

An `operator` or `admin` can open **Studio** at `#studio` to draft and check a Turkish brief. This first workflow runs in the platform playground. It uses the console session, platform defaults and the playground glossary. Workspace keys and workspace glossaries stay separate.

1. Choose **Load example** for two synthetic notices, or enter one to eight approved sources of up to 4,096 Unicode characters each. References such as `source-1@1` identify the inputs within this run.
2. Choose a local model approved for both steps and select **Run workflow**. The browser calls `publishing.brief` 0.1.0. The gateway copies the selected passages from their sources. Studio checks each claim against its cited source before forwarding it. Review the context and check for later corrections. Insufficient evidence, missing information or an oversized draft stops the workflow before proofreading.
3. For a complete draft, Studio joins the claims in order with a single newline between them. It uses the first run ID as the document revision for `publishing.proofread` 0.2.0. Only the claims enter the body. Source references and missing information stay out. The second step checks the draft for internal consistency. A reviewer must still verify the facts against the sources.
4. Read the check status and any marked passages. A missing glossary leaves terms unchecked. An incomplete report identifies its limits. Mark findings **Correct** or **False** for this view. No action changes the source or publishes a result.

Both steps use the existing [playground capability API](../../contracts/openapi.yaml). The gateway checks the session, CSRF token, model and resource limits for each run. A preview grants no access. Each successful step counts as one request, even when the next step fails. Studio never retries or changes models automatically.

Keep Studio open during a run. **Stop workflow** prevents the next step and stops waiting for the current request. A request already sent can still finish on the gateway. Editing inputs, refreshing models or starting again clears the report and marks. Leaving Studio clears the inputs too. There is no background job or saved workflow.

An application can run the same two steps through [the workflow API](../../docs/development/capability-api.md#uygulama-ile-iş-akışı). Its server sends one request using its own application key. The gateway chooses eligible local models according to workspace policy and uses the workspace glossary. Never enter an application key into Studio.

## Applications

Only an `admin` can open **Applications**. Choose the workspace and **New application**, enter a display name and list exact task names. The proofreading buttons add one version at a time. A permission works only when workspace policy also allows it. See [Application access](../../docs/operations/runbook.md#application-access) for job ownership and key handling.

Under **MCP access**, select incoming metadata access or outgoing tool discovery independently. Save changes to update only the application. The workspace policy and local operator must allow the same direction. See [MCP setup and revocation](../../docs/development/mcp.md).

Choose **Brief and proofread** to add the missing permissions for `publishing.brief` 0.1.0 and `publishing.proofread` 0.2.0. Review the list before saving. These permissions also allow the two individual calls. This shortcut leaves workspace policy unchanged.

**Review agent** adds the pinned review agent and brief permissions. Add proofreading 0.2.0 separately for a two-step review.

Store each new key securely before leaving this page. The list shows key IDs, expiry and last use. Rotation gives the old key 24 hours by default. Revoking a key also stops jobs and callbacks accepted under that key. Disabling an application is reversible. Revoking access permanently retires the entire record.

## Resources

This page holds the [glossary of a workspace](../../docs/development/capability-api.md#kurum-sözlüğü). Choose **Evaluate page of this console** for the separate glossary of Evaluate. A `viewer` sees the versions, the active one and who published it. An `operator` also reads entries, saves drafts, tries a version on a text, and imports and exports files. Only an `admin` publishes and activates.

A draft starts empty, from an existing version or from a file. Every save stores a new version number, because stored versions never change. The page shows errors and conflicts at their entries with a copy of the gateway's rules in [`terms.ts`](src/terms.ts). The gateway checks each draft again and has the last word. A draft with conflicts can be saved but not published.

Publishing and activating are separate steps. Both show what changes against the active version. To go back, activate an earlier published version. Activation keeps the workspace's `required` setting by default. An admin can change it during activation or through **Glossary requirement** on the active version. A required glossary blocks runs without a matching language.

**Try it** runs the term check of one saved version, also of a draft, on up to 4,096 characters. It calls no model and stores nothing.

Import and export use the JSON document of the [glossary API](../../docs/development/capability-api.md#kurum-sözlüğü). An import opens as an unsaved draft and replaces nothing.

Unsaved changes stay in the open page, also when the session ends and the same person signs in again there. The page asks before it discards them, and the browser warns before a reload.

## Interface parts

Import UI parts from `@publikit/ui` and its public entry points. See [Publikit packages](../../packages/publikit/README.md) for updates and the later move to npm.
