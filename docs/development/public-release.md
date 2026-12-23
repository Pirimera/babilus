# Publishing Babilus

One source tree produces the gateway, consumer, console, workers, training tools and installer used by every site. Site data, credentials, runner registrations, private reports and local backups stay with operators.

## Review the source

- Review the root commit and all refs intended for publication. Use a clean destination. Keep previous private history, Actions logs, artifacts, packages, issues and release assets private. Do not mirror an existing private repository or change its visibility as a shortcut.
- Verify redistribution rights for the entire source, sample inputs, prompts and notices. Review [LICENSE](../../LICENSE), [NOTICE](../../NOTICE), [Cargo dependencies](../../DEPENDENCIES.md) and third-party notices. Check each binary, container base, model and dataset separately.
- Run these commands on the exact candidate after installing the [locked tools](../../tools/README.md#locked-python-environments). The inventory examines committed files and example hashes. Secret scans and a passing inventory still require human review.

```bash
python3 -I tests/distribution.py
tools/.venv/bin/python -I tools/release/public_inventory.py --check
cargo deny --locked check advisories licenses sources
gitleaks git --redact=100 --no-banner --log-opts=--all .
bash tools/ci/validate-config.sh
bash tests/verify.sh
```

## Configure the publishing repository

1. Use hosted runners for [CI](../../.github/workflows/ci.yml). Check repository and organization runner assignments and keep production machines inaccessible to workflows. Review repository secrets, environments, branch and tag rules, and enable private security reporting.
2. The [Release workflow](../../.github/workflows/release.yml) requires the public `Pirimera/babilus` repository. Protect `main`, version tags and workflow changes. Use the protected `portable-signing` environment and [dedicated signing key](../deployment/portable.md). Restrict `portable-publishing` to approved version tags with reviewer approval. Keep signing disabled until the distribution review is complete.
3. Run a manual release from the tip of `main`. Inspect fresh `ghcr.io/pirimera/babilus-*` packages and their provenance before making them public. Review [package visibility](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility) individually. Preserve any older private packages. If anonymous access is denied, native startup will stop. After an approved visibility change rerun failed jobs for the same revision.
4. For a public download enable `BABILUS_SIGN_PORTABLE` and create a reviewed version tag at the current tip of `main`. The workflow scans images, checks public pulls, tests startup on AMD64 and ARM64, signs the tested installer and attaches the three signed-package files and `release.env` to a GitHub Release. A manual run never creates a GitHub Release.
5. Verify anonymous downloads and [install on a disposable host](../deployment/portable.md) using the independently approved public key, launcher and revision. Site operators decide when to install and retain the last verified version for recovery.
