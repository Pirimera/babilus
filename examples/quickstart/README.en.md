# Verify a source correction offline

[Turkish guide](README.md) · Run from the checkout root on Linux or WSL as
a non-root user. Install Rust 1.100.1, Python 3.11, PostgreSQL 19 server tools and Valkey (or Valkey).
The first command may download locked dependencies. The demo uses temporary
stores and keys, and closes its loopback listener on exit.

```bash
python3 tools/dev/sync-python.py tools --dev
cargo build --locked --workspace --release
tools/.venv/bin/python -I tools/dev/demo.py --json
```

Expect `simulation: true`, a denied HTTP 404, a match only in `notice@2`
and `insufficient_evidence` after removing the correction. The job should
complete with `callback_verified: true`. If startup fails, check that
`pg_config --bindir` contains initdb and pg_ctl. Set PG_BIN to that directory
and VALKEY_SERVER to the valkey-server executable if necessary.

## Review a task package offline

After preparing the tools environment, run `tools/.venv/bin/python -I tools/dev/pack_hub.py catalog`.
Check the version, license, package digest and bundle digest. The
[offline Hub guide](../../docs/capabilities/HUB.md) covers submission, both review
decisions and verification after installation. Run
`tools/.venv/bin/python -m unittest tools.ci.test_pack_hub -v` for an offline exercise.

## Try the same quote on a development gateway

Use a tenant token with the explicit `capability.evidence.quote@1.0.0` grant.
Expect HTTP 200 with a different run ID each time.

```http
POST /v1/capabilities/evidence.quote/run HTTP/1.1
Authorization: Bearer <tenant-key>
Content-Type: application/json

{"version":"1.0.0","locale":"tr","input":{"quote":"10 Mayıs"},"sources":[{"ref":"notice@2","text":"Açılış 10 Mayıs."}]}
```

```json
{"run_id":"5c02f817-b385-4c12-a6ab-483522b46c45","capability_id":"evidence.quote","version":"1.0.0","locale":"tr","output":{"status":"matched","source_refs":["notice@2"]},"review_status":"required","decision":{"code":"EXACT_QUOTE_FOUND","execution":"local","external_actions":false}}
```

For 401 check your tenant key. For 404 check the exact version and grant.
For 422 check nonblank text and distinct versioned refs. Check quota for 429
and readiness and schema version for 503. Never use an admin token in the client.

One clean virtual environment on WSL Linux ARM64 took 0.274 s to prepare with
cached dependencies and 3.135 s to run the simulation. Tool installation and
downloads are excluded. Quote matching is deterministic. The summary and job
use fixed replies. Real local inference latency and quality remain unmeasured.

## Offline review screen

Run `tools/.venv/bin/python -I tools/dev/review.py build/review.html`
and open the new file in a browser. Expand the task catalog, follow the source
correction and compare two simulated reviews. Labels are in Turkish. The page
requires no credentials or network access. Use a fresh output filename.
