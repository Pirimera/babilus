# Contributing to Babilus

Start with the [repository map](README.md) and [project boundaries](AGENTS.md). The [roadmap](docs/roadmap/README.md) describes proposed work. The [HTTP contract](contracts/openapi.yaml) defines the current public interface.

## Choose a starting point

| Change | First stop | Verification |
| --- | --- | --- |
| HTTP behavior | [API workflow](.agents/skills/add-api-endpoint/SKILL.md) | Contract and integration tests for both database setup paths, including denials |
| Routing and policy | [Rust runtime](packages/babilus-runtime/src/) | [Parity checks](tests/README.md) against disposable stores |
| Inference | [Worker catalog](workers/worker-images.yaml) and [worker workflow](.agents/skills/add-worker/SKILL.md) | Locked environment, wheel and [clean image tests](tools/README.md#clean-image-tests) |
| A task package | [Package guide](docs/capabilities/PACK.md) | [Offline example validation](examples/quickstart/README.md) and domain review |
| Release packaging | [Deployment profiles](deploy/profiles/README.md) and [bundle inventory](deploy/releases/runtime-bundle.txt) | Both CPU architectures and a rollback check |

Use Linux or WSL for shell scripts. Prepare isolated dependencies using [the development guide](.agents/skills/local-dev/SKILL.md). For a focused check of a checkout with Docker Compose and jq installed, run the following from the repository root.

```bash
bash tools/ci/validate-config.sh
cargo test --locked --workspace
```

Use the [full comparison procedure](tests/README.md) for changes shared between runtimes. It also exercises the database lease test excluded from a standalone Cargo run.

## Before every push

This repository is public, and CI scans for secrets only after a branch is visible. Enable the [pre-push hook](.githooks/pre-push) once per clone. It needs Python 3.11 or newer. On Windows with Git for Windows, use `python` instead of `python3`.

```bash
python3 tools/ci/prepush.py --enable
python3 tools/dev/sync-python.py tools --dev
```

The first command downloads the gitleaks version used by CI into the clone's Git directory, verifies its checksum and sets `core.hooksPath` for this clone only. The second prepares the fast checks and is needed in each worktree. To run the same checks without pushing, use `python3 tools/ci/prepush.py`.

The hook scans the commits that the remote does not have yet. A finding, a missing scanner or an incomplete scan blocks the push. It then runs the [fast checks](tools/ci/fast_checks.py) that fit the change and names each skipped check. If it finds a secret, remove it from every outgoing commit and rotate it if it was shared anywhere.

The hook does not replace CI. `git push --no-verify` bypasses it, and each clone must enable it. All worktrees of a clone share the setting, but a branch without the hook files pushes unchecked until it includes them. The fast checks read the checked-out files, including uncommitted changes. Undo with `git config --local --unset core.hooksPath`.

## Before review

Keep the change focused. Include the affected contract, a failing example, the fix and reproducible checks. For storage or rollout changes describe the upgrade and rollback. Use synthetic inputs and record where mocks or hardware were used. Keep private infrastructure settings, access tokens and customer data out of examples and commits.

Read [security reporting](SECURITY.md) before sharing a sensitive finding. The [current license](README.md#license) still applies.

For a task package, follow the [offline Hub review](docs/capabilities/HUB.md). Supply the package ID, version, license, notices, synthetic cases and bundle digest. The recipient creates a fresh review and records separate technical and domain decisions before installation. A package contribution leaves runtime selection and tenant permissions unchanged.

## Independent first runs and translation review

Two people should independently follow the [Turkish](examples/quickstart/README.md)
or [English](examples/quickstart/README.en.md) guide from a clean checkout.
Record the revision, guide language, OS and architecture, time spent installing
prerequisites, downloads, unclear instructions, failures and workarounds.
After installing prerequisites, run this from the root on Linux or WSL.

```bash
git rev-parse HEAD
python3 -I tools/dev/first_run.py
```

The second command times a new temporary Python environment, the Rust build and a simulated
demo. It prints only step names, durations, exit status and machine architecture.
Cache hits can shorten setup. If a step fails, rerun its documented quickstart
command locally. Redact any error excerpt before sharing privately. An automated
run alone cannot establish that another person completed the guide.

A contribution review should identify the changed task, version, locale,
synthetic evidence, rights and reviewer. Check that a translation preserves
negation, exceptions, dates, time units and abstention conditions. Changing
a prompt requires a new pack version. Run the offline checks and confirm
the existing registry digest stays unchanged before a new selection is approved.
Record approval, requested changes or rejection with the exact revision.
Keep operator settings and unapproved content out of the patch.

## Licensing

Submit only material you have the right to contribute. Unless explicitly stated otherwise, contributions intentionally submitted for inclusion in Babilus are licensed under the [Apache License 2.0](LICENSE) in accordance with section 5. Identify third-party material, its source and its license. Review the [dependency inventory](DEPENDENCIES.md) after each Cargo lockfile change. Keep deployment credentials, local configuration, tenant data and operator records outside Git.
