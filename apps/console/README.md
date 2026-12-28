# Console

React successor to the [ops console](../ops-console/). It signs people in with their own [console account](../../docs/operations/runbook.md#console-accounts), sets up new accounts, shows gateway readiness, compares local models and manages workspace glossaries and application access. The ops console remains available for other administration.

The [image](Dockerfile) serves the built files with Nginx and forwards `/v1/admin`, `/v1/console` and `/ready` to the gateway's console listener. It holds no credentials. Follow [Console accounts](../../docs/operations/runbook.md#console-accounts) to run it.

Use Bun 1.5.0. From the repository root, run

```bash
bun install
bun run dev
bun run typecheck && bun run test && bun run build
```

The development server listens on `http://127.0.0.1:5173` and sends `/v1` and `/ready` to the gateway's console listener at `http://127.0.0.1:3082`. Set `CONSOLE_API` to use another address. The gateway needs `CONSOLE_ORIGIN=http://127.0.0.1:5173`, and `http://localhost:5173` counts as a different origin. The session cookie is `Secure`, so use a browser that accepts such cookies on loopback.

A setup link has the form `/#setup=TOKEN`. The page removes the token from the address bar and draws the QR code locally. The CSRF token stays in memory. A 401 from the session check returns the browser to the sign-in form within a minute.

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

Only the synthetic set, the answers and the marks are stored. Own texts cannot be added. The thinking text is never stored. The report names the target that had thinking on and its limits. Reports from before this setting show thinking as off, which was always the case.

## Applications

Only an `admin` can open **Applications**. Choose the workspace and **New application**, enter a display name and list exact task names. The proofreading buttons add one version at a time. A permission works only when workspace policy also allows it. See [Application access](../../docs/operations/runbook.md#application-access) for job ownership and key handling.

Store each new key securely before leaving this page. The list shows key IDs, expiry and last use. Rotation gives the old key 24 hours by default. Revoking a key also stops jobs and callbacks accepted under that key. Disabling an application is reversible. Revoking access permanently retires the entire record.

## Resources

This page holds the [glossary of a workspace](../../docs/development/capability-api.md#kurum-sözlüğü). Choose **Evaluate page of this console** for the separate glossary of Evaluate. A `viewer` sees the versions, the active one and who published it. An `operator` also reads entries, saves drafts, tries a version on a text, and imports and exports files. Only an `admin` publishes and activates.

A draft starts empty, from an existing version or from a file. Every save stores a new version number, because stored versions never change. The page shows errors and conflicts at their entries with a copy of the gateway's rules in [`terms.ts`](src/terms.ts). The gateway checks each draft again and has the last word. A draft with conflicts can be saved but not published.

Publishing and activating are separate steps. Both show what changes against the active version. To go back, activate an earlier published version. Activation keeps the workspace's `required` setting, which only the API can change.

**Try it** runs the term check of one saved version, also of a draft, on up to 4,096 characters. It calls no model and stores nothing.

Import and export use the JSON document of the [glossary API](../../docs/development/capability-api.md#kurum-sözlüğü). An import opens as an unsaved draft and replaces nothing.

Unsaved changes stay in the open page, also when the session ends and the same person signs in again there. The page asks before it discards them, and the browser warns before a reload.

## Interface parts

Import UI parts from `@publikit/ui` and its public entry points. See [Publikit packages](../../packages/publikit/README.md) for updates and the later move to npm.
