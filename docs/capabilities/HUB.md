# Review and share a task package offline

[Roadmap](../roadmap/README.md#5-hub) · [Pack format](PACK.md) · [Contributing](../../CONTRIBUTING.md)

The first Hub workflow lets contributors and reviewers exchange a directory of data. It uses the existing [pack reader](../../tools/lib/capability_packs.py). The gateway never scans an installation directory. The HTTP operations under `/v1/admin/hub` still manage models.

## Inspect the incoming directory

Work from your own trusted checkout on Linux or WSL. The first command prepares the locked Python 3.11 environment and may download dependencies. The Hub commands run offline without credentials, a provider or a database.

```bash
python3 tools/dev/sync-python.py tools --dev
tools/.venv/bin/python -I tools/dev/pack_hub.py catalog
```

The default source is the checkout. For an outside submission, keep it separate and pass its root to `catalog --source /path/to/contribution`. Run only the tool from your trusted checkout. A submission has this layout.

```text
contribution/
  LICENSE
  NOTICE
  capabilities/
    publishing/
      brief/
        capability.yaml
        ... other required v1 files
```

The first version accepts the project's full Apache-2.0 license text and a nonempty attribution file. Preserve applicable notices and add attribution for your contribution. The tool cannot establish ownership. Check redistribution rights, maintainer identity and any third-party terms before sharing.

A successful catalog lists the exact task version, languages, license and two digests. The pack's `sha256` remains compatible with the runtime inventory. The `bundle_sha256` also binds the license and notices. It is the SHA-256 of three concatenated binary digests in order, for the pack, LICENSE and NOTICE. Text uses UTF-8 with CRLF normalized to LF.

Review prompts, schemas, examples, synthetic cases and expected outcomes. Check each claim against its cited source revision. Record the accepted bundle digest through a trusted review channel. A digest only checks the content against that recorded value. A sender can supply a new digest alongside a modified package.

## Open a local submission

Work in a recipient-controlled directory outside the checkout and the incoming tree. Never accept a review directory from the contributor. Use a trusted channel to identify the contributor and verify the exact version and bundle digest. The following Bash commands use an example ID. Substitute your own paths, reviewed package ID and pin.

```bash
hub=(tools/.venv/bin/python -I tools/dev/pack_hub.py)
source_dir=/path/to/contribution
"${hub[@]}" catalog --source "$source_dir"
work=$(mktemp -d)
read -r -p 'Reviewed bundle SHA-256: ' pin
request=(support.incident_update@0.1.0 --bundle-sha256 "$pin" --review-dir "$work/review")
"${hub[@]}" submit "${request[@]}" --source "$source_dir" --contributor example-author
"${hub[@]}" catalog --source "$work/review/bundle"
```

The recipient runs `submit`. It validates the source, checks the pin and creates a fresh submission ID, a time-stamped `submission.json` and a copy of just the selected data under `bundle/`. Review files and other top-level files sent by the contributor are excluded. Inspect this copy. Keep the original directory available until installation.

## Record independent decisions

Use the contributor's and reviewers' distinct, stable account IDs in lowercase. A custodian records each decision after confirming the person's identity through the team's normal review channel. The CLI checks for different IDs. It cannot authenticate people or stop the owner of a writable review directory from editing records. Protect that directory and retain the original review evidence separately.

| Role | What to check |
| --- | --- |
| Technical | License and attribution, exact version and both digests, local schemas, source revisions, data-only files and no new authority |
| Domain | The task, supported languages, claim-to-source alignment, missing or conflicting evidence, corrections, embedded instructions and when to stop for human review |

Record actual decisions only. The following examples assume both reviewers approved. Use `--decision reject` and a short reason when the package fails. Do not put personal information or source text in reasons. The command line can appear in shell history.

```bash
"${hub[@]}" review "${request[@]}" --role technical --reviewer example-engineer \
  --decision approve --reason 'License, notices, schemas and reference checks passed'
"${hub[@]}" review "${request[@]}" --role domain --reviewer example-editor \
  --decision approve --reason 'Checked claims and abstentions against the source revisions'
"${hub[@]}" verify "${request[@]}"
```

Each role gets one decision file tied to the submission, contributor and exact package metadata. A rejection closes the submission. A missing approval, repeated identity, changed bundle or decision from another submission blocks installation. Preserve the old review and use a new directory after a rejection or change. A prompt or behavior change also requires a new package version.

## Install and compare an external copy

```bash
"${hub[@]}" install "${request[@]}" --source "$source_dir" --into "$work/installed"
"${hub[@]}" verify "${request[@]}" --installed "$work/installed" > "$work/receipt.json"
cat "$work/receipt.json"
```

External `install --source` now requires `--review-dir` as well as the digest. The installer rechecks the original, the saved copy and both local decisions before it writes. The final check reads the actual installed files. Look for `installed` equal to `verified`, both approvals and the same version, license and digests. Retain the receipt with the local review. An offline exercise with synthetic reviewer IDs only tests the process. It cannot establish independent human acceptance or model quality.

## Copy a bundled example

This example pins the included `publishing.brief` 0.1.0. Compare its digest with the reviewed version first. If it changes, review the difference before updating the pin.

```bash
work=$(mktemp -d)
tools/.venv/bin/python -I tools/dev/pack_hub.py install publishing.brief@0.1.0 \
  --bundle-sha256 72e775dd1767effc1d59fdfe6702034577077a45abaaa4a67e4c39415eb450a0 \
  --into "$work/brief"
tools/.venv/bin/python -I tools/dev/pack_hub.py catalog --source "$work/brief"
```

The trusted checkout supports a direct copy with a reviewed digest. The new directory contains only LICENSE, NOTICE and the selected pack's fixed files. The recipient of this directory follows the external submission steps above. An invalid package or duplicate version stops the whole catalog. A wrong digest, an existing destination or a failed write stops installation.

Installation verifies the staged copy before publishing it under the chosen name. Use a new directory outside the checkout and source for every version. Keep the previous copy while reviewing an update. To undo an installation, discard only the new directory. There are no service or policy changes to reverse.

## Verify the boundary

```bash
tools/.venv/bin/python -m unittest tools.ci.test_capabilities tools.ci.test_pack_hub -v
```

These checks exercise source references, input and output validation, attribution, changes after review, failed copies and an unchanged runtime registry. They do not evaluate model quality. Runtime inclusion still requires [separate review](PACK.md#yeni-bir-paketi-çalıştırılabilir-yapma) and execution still requires explicit grants.
