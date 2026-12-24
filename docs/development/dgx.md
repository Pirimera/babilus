# Try a change on a DGX

One command sends the present working tree to a DGX over SSH, builds the changed services there and replaces only their containers. No push, pull request or published image is involved. The [release path](../deployment/README.md) and its digest checks stay as they are.

```bash
python tools/dev/dgx.py up       # build and start this working tree
python tools/dev/dgx.py status   # show what runs
python tools/dev/dgx.py release  # return to the published release
```

The development computer needs Python 3.11 or newer, Git and SSH, but no Docker. Uncommitted and untracked files are included. Ignored files such as `.env` never are. To try another worktree, use `up --worktree PATH`.

## Set up once

Create `~/.babilus/dgx.json` outside the repository. On Windows, `~` is your user folder.

```json
{"host": "user@device.example", "project": "deploy", "stage": "my-stage-folder"}
```

`stage` is the folder of the installed release on the device, relative to the home folder there. Update it after each release. `project` must match its Compose project, so a wrong stage stops the run. Optional keys are `identity` for an SSH key file and `folder` for the working folder on the device (default `babilus-dev`). For a second site, add another file and pass its name, such as `--site test`.

The stage folder holds the release source in `src` and a private `site-operator.py`. When loaded, that file checks the release and defines these names.

| Name | Content |
| --- | --- |
| `cmd`, `runenv` | The site's Compose command and environment |
| `cfg` | The resolved Compose configuration |
| `plan` | The result of `deployment.resolve` |
| `ready` | Optional final check, called after a return to the release |

## What `up` does

1. It compares the source with the installed release and builds only services whose image inputs differ. A repeated run without changes replaces nothing.
2. It builds natively on the device and starts each new gateway or consumer once with `--check` before touching the running one.
3. It replaces the changed containers and waits until they are healthy and the gateway reports ready. If that fails, the previous images start again by themselves.
4. It shows the commit, whether there were local changes, the health of each service and the time used.

A replaced service is briefly unavailable. The consumer first finishes its running job, which can take over two minutes. If the connection drops, the device finishes or undoes the replacement. Check with `status`.

Changed files under `config/` go into a copy of the site's configuration, which then replaces the mounted folder. The site's own files stay unchanged. If the site and the source both changed a file, the run stops. Settings saved in the console during that time stay in the copy, and `release` names them.

Changes to Compose files, PostgreSQL, Valkey, vLLM, training or image generation need a release. `up` lists such files as not applied.

## Database migrations

If the source has migrations that the database lacks, `up` names them and stops. To apply them, run `up --migrate`. It stops the gateway and consumer, copies the whole database inside the same PostgreSQL server, compares the row counts and then applies the migrations. The copy needs as much disk space as the database and does not replace regular backups. If a later step fails, the copy takes over by itself.

The runtime role gets read and write access to the new tables. A release may grant less, so check its grants separately.

A published release refuses a newer database. To go back, run

```bash
python tools/dev/dgx.py release --return-database
```

This puts the copy from before the first development migration in place. **Data written since then is not in that copy.** It stays in the migrated database, which is kept as `babilus_dev_` plus the time. Queued jobs from that time are missing too. No database is ever deleted. Remove old copies yourself once you no longer need them.

## How to recognize a development build

- Its images are named `babilus-dev/...`, have no published digest and carry the label `org.babilus.development=true`.
- `status` marks each such service with `DEVELOPMENT` and its commit.
- The console and the operations console show a fixed note if they were built this way. If only another service changed, use `status`.
- The site's release check rejects the containers, because their images differ from the pinned digests.

Return to the release before installing a new one. Otherwise the new installation starts from a development build, and possibly from a migrated database.

## Measured times

Measured on a DGX Spark with a warm build cache and a separate test site, from the command to the final report.

| Change | Build | Replacement | Total |
| --- | --- | --- | --- |
| Console | 8 s | 13 s | 31 s |
| Shared Rust code, both services | 20 s | 15 s | 41 s |
| First run, three services and a migration | 74 s | 23 s | 102 s |

[The tests](../../tools/ci/test_dgx.py) cover the selection of services, the marks, migrations, configuration and the return after a failure. They use neither SSH nor Docker.
