"""Device side of tools/dev/dgx.py, which sends this file over SSH. Never prints secrets.

A development build is an extra Compose file on top of the installed release. The release
files, its digest checks and the store containers stay as they are.
"""

import base64
import fcntl
import hashlib
import json
import os
import platform
import re
import runpy
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

HOME = Path.home()
MARK = "org.babilus.development"
CONFIG = "/app/config"
WRITERS = ("job-consumer", "gateway")
STORES = ("postgres", "valkey")
PAGES = {
    "console": "/usr/share/nginx/console/index.html",
    "ops-console": "/usr/share/nginx/html/index.html",
}
MIGRATION = re.compile(r"database/migrations/(\d{3})_[a-z0-9_]+\.sql")
# Changes here need a release. A development build would silently ignore them.
RELEASE_ONLY = (
    "deploy/compose/",
    "deploy/images/",
    "deploy/vllm/",
    "apps/training/",
    "workers/image-gen/",
)


class DevError(RuntimeError):
    """A message that is safe to show."""


def mask(text):
    return re.sub(r"\S+://\S+", "***", text)


def say(*words):
    """A lost connection must not stop a replacement halfway."""
    try:
        print(*words, flush=True)
    except OSError:
        sys.stdout = open(os.devnull, "w")  # noqa: SIM115


def run(command, what, *, text=None, limit=300, **options):
    done = subprocess.run(
        command,
        check=False,
        text=True,
        capture_output=True,
        timeout=limit,
        **({"input": text} if text is not None else {"stdin": subprocess.DEVNULL}),
        **options,
    )
    if done.returncode:
        lines = mask(done.stderr).strip().splitlines()
        # Compose reports the progress of every container before the actual error.
        lines = [line for line in lines if not line.lstrip().startswith("Container ")]
        text = "\n".join(lines)[-600:]
        raise DevError(f"{what} failed: {text}")
    return done.stdout.strip()


def docker(*args, limit=300):
    return run(["docker", *args], "docker " + args[0], limit=limit)


def inspect(kind, name):
    return json.loads(docker("inspect", "--type", kind, name))[0]


def write(path, value):
    """Replace a private JSON file in one step."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=1))
    os.replace(temporary, path)


class Site:
    """The installed release, as its private operator file describes it."""

    def __init__(self, request):
        stage = HOME / request["stage"]
        operator = stage / "site-operator.py"
        if not operator.is_file():
            raise DevError(
                "The stage folder has no site-operator.py. Check the site file"
            )
        try:
            self.operator = runpy.run_path(str(operator), run_name="site_operator")
        except Exception as error:  # noqa: BLE001
            raise DevError(
                f"The installed release does not pass its own checks ({type(error).__name__})"
            ) from None
        self.stage = str(stage)
        self.source = stage / "src"
        self.command = list(self.operator["cmd"])
        self.env = dict(self.operator["runenv"])
        self.config = self.operator["cfg"]
        self.services = self.config["services"]
        self.plan = self.operator["plan"]
        self.project = self.config["name"]
        if self.project != request["project"]:
            raise DevError(
                "The stage belongs to another Compose project. Nothing changed"
            )
        self.commit = (self.source / ".release-source").read_text().strip()
        self.folder = HOME / request["folder"] / self.project
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.file = self.folder / "state.json"
        self.state = json.loads(self.file.read_text()) if self.file.exists() else {}
        url = urlsplit(self.services["gateway"]["environment"]["DATABASE_URL"])
        self.database, self.role = url.path.lstrip("/"), url.username
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", self.database):
            raise DevError("Unsupported database name")

    def save(self):
        write(self.file, self.state)

    def compose(self, *args, override=None, limit=300):
        command = [*self.command]
        if override and override["services"]:
            file = self.folder / "override.json"
            write(file, override)
            command += ["-f", str(file)]
        return run(
            [*command, *args],
            "compose " + args[0],
            limit=limit,
            cwd=self.source,
            env=self.env,
        )

    def container(self, service):
        names = docker(
            "ps",
            "--all",
            "--quiet",
            "--filter",
            f"label=com.docker.compose.project={self.project}",
            "--filter",
            f"label=com.docker.compose.service={service}",
            "--filter",
            "label=com.docker.compose.oneoff=False",
        ).split()
        if len(names) != 1:
            raise DevError(f"Expected one container for {service}, found {len(names)}")
        return inspect("container", names[0])

    def running(self):
        """Image, configuration folder and health of every service of the release."""
        result = {}
        for service in sorted(self.plan.images):
            item = self.container(service)
            state = item["State"]
            labels = item["Config"]["Labels"]
            result[service] = {
                "image": item["Config"]["Image"],
                "id": item["Image"],
                "development": labels.get(MARK) == "true",
                "source": labels.get(MARK + ".source"),
                "config": next(
                    (m["Source"] for m in item["Mounts"] if m["Destination"] == CONFIG),
                    None,
                ),
                "health": state.get("Health", {}).get("Status", state["Status"]),
                "restarts": item["RestartCount"],
            }
        return result

    def released(self, service):
        """The same two values as running() for the untouched release."""
        mounts = self.services[service].get("volumes", [])
        source = next((m["source"] for m in mounts if m["target"] == CONFIG), None)
        return self.plan.images[service], source

    def expected(self, service, override):
        image, source = self.released(service)
        entry = override["services"].get(service, {})
        for mount in entry.get("volumes", []):
            source = mount["source"]
        return entry.get("image", image), source

    def verify(self, now):
        """Refuse a site that runs neither this release nor a build of this tool."""
        previous = self.state.get("stage")
        for service, item in now.items():
            if item["development"]:
                if previous and previous != self.stage:
                    raise DevError(
                        "A development build of another release is still running. "
                        "Run the release command with the former stage first"
                    )
            elif item["image"] != self.plan.images[service]:
                raise DevError(
                    f"{service} runs neither the installed release nor a development "
                    "build. Check the stage in the site file. Nothing changed"
                )

    def port(self):
        port = self.services["gateway"]["ports"][0]
        return f"http://{port.get('host_ip', '127.0.0.1')}:{port['published']}/ready"

    def ready(self):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(self.port(), timeout=4) as answer:
                return json.load(answer).get("ready") is True
        except (OSError, ValueError):
            return False

    # Database

    def sql(self, statement, database=None, *, change=False):
        options = "" if change else "-c default_transaction_read_only=on"
        return run(
            [
                *("docker", "exec", "-i", "-e", "PGOPTIONS=" + options),
                self.container("postgres")["Id"],
                *(
                    "sh",
                    "-c",
                    'exec psql -XqAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$0"',
                ),
                database or self.database,
            ],
            "Database command",
            text=statement,
            limit=1800,
        )

    def ledger(self):
        rows = self.sql(
            "SELECT version, filename, checksum FROM schema_migrations ORDER BY version"
        )
        return [tuple(row.split("|")) for row in rows.splitlines()]

    def rows(self, database):
        counts = self.sql(
            "SELECT format('SELECT %L, count(*) FROM %I.%I', tablename, schemaname, tablename)"
            " FROM pg_tables WHERE schemaname = 'public' ORDER BY 1",
            database,
        ).splitlines()
        return self.sql(" UNION ALL ".join(counts) + " ORDER BY 1", database)

    def tables(self):
        return set(
            self.sql(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            ).splitlines()
        )

    def stop_writers(self):
        """The consumer finishes its job first. Compose uses its stop grace period."""
        self.compose("stop", *WRITERS, limit=240)
        for _ in range(10):
            clients = self.sql(
                "SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend'"
                f" AND datname = '{self.database}' AND pid <> pg_backend_pid()"
            )
            if clients == "0":
                return
            time.sleep(1)
        raise DevError("Another program is connected to the database")

    def copy_database(self, name):
        """A complete second database in the same server. It is the way back."""
        source = self.database
        if (
            self.sql(
                "SELECT count(*) FROM pg_db_role_setting s JOIN pg_database d"
                f" ON d.oid = s.setdatabase WHERE d.datname = '{source}'"
            )
            != "0"
        ):
            raise DevError("The database has its own settings, which a copy would lose")
        self.sql(
            f'CREATE DATABASE "{name}" TEMPLATE "{source}" STRATEGY FILE_COPY',
            "postgres",
            change=True,
        )
        # A template copy has no database grants.
        grants = self.sql(
            "SELECT format('GRANT %s ON DATABASE %I TO %s;', a.privilege_type,"
            f" '{name}', CASE a.grantee WHEN 0 THEN 'PUBLIC'"
            " ELSE quote_ident(pg_get_userbyid(a.grantee)) END)"
            f" FROM pg_database d, aclexplode(d.datacl) a WHERE d.datname = '{source}'"
        )
        if grants:
            self.sql(
                f'REVOKE ALL ON DATABASE "{name}" FROM PUBLIC;\n{grants}',
                "postgres",
                change=True,
            )
        if self.rows(source) != self.rows(name):
            raise DevError("The database copy is incomplete")

    def swap_database(self, copy, aside):
        """Put the copy in place. The present database stays under another name."""
        self.sql(
            f'BEGIN; ALTER DATABASE "{self.database}" RENAME TO "{aside}";'
            f' ALTER DATABASE "{copy}" RENAME TO "{self.database}"; COMMIT;',
            "postgres",
            change=True,
        )


# Source tree


def ignore_rules(text):
    """The subset of .dockerignore that this repository uses."""
    rules = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        include = line.startswith("!")
        pattern = re.escape(line.lstrip("!").strip("/"))
        pattern = pattern.replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*")
        pattern = pattern.replace(r"\*", "[^/]*")
        rules.append((include, re.compile(pattern + "(?:/.*)?")))
    return rules


def image_input(role, recipe, root):
    """Tell whether a path of the repository reaches the image of this role."""
    dockerfile = recipe["dockerfile"]
    own = dockerfile + ".dockerignore"
    ignore = own if (root / own).exists() else ".dockerignore"
    rules = ignore_rules((root / ignore).read_text())
    if role == "gateway":
        unused = re.compile("apps/job-consumer/src/")
    elif role == "job-consumer":
        unused = re.compile("apps/gateway/src/")
    elif dockerfile == "workers/Dockerfile":
        unused = re.compile(
            f"workers/(?!{role}/)|workers/{role}/tests/|apps/|config/|contracts/|database/"
            "|tools/(ci|models)/"
        )
    else:
        unused = re.compile("(?!)")

    def matches(path):
        if path in (dockerfile, ignore):
            return True
        kept = True
        for include, rule in rules:
            if rule.fullmatch(path):
                kept = include
        return kept and not unused.match(path)

    return matches


def fingerprint(root, matches):
    digest = hashlib.sha256()
    for path in sorted(
        p for p in root.rglob("*") if p.is_file() and not p.is_symlink()
    ):
        name = path.relative_to(root).as_posix()
        if matches(name):
            content = hashlib.sha256(path.read_bytes()).hexdigest()
            digest.update(
                f"{name}\0{path.stat().st_mode & 0o111}\0{content}\n".encode()
            )
    return digest.hexdigest()


def pending_migrations(site, root):
    """Versions the database lacks. A different history always stops the run."""
    files = []
    for path in sorted((root / "database/migrations").glob("*.sql")):
        match = MIGRATION.fullmatch(f"database/migrations/{path.name}")
        if match:
            checksum = hashlib.sha256(path.read_bytes()).hexdigest()
            files.append((str(int(match[1])), path.name, checksum))
    present = site.ledger()
    if present != files[: len(present)]:
        raise DevError(
            "The database has other migrations than this source. Update the branch, or "
            "return to the release first. Nothing changed"
        )
    return [name for _, name, _ in files[len(present) :]]


def blob(content):
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def config_folder(site, root, changes):
    """Copy the site's configuration and add the changed files of the source tree."""
    plain = [
        c
        for c in changes
        if c["path"].startswith("config/")
        and not c["path"].startswith("config/tenants/")
        and not c["path"].endswith(".md")
    ]
    if not plain:
        return None, []
    live = Path(site.released("gateway")[1])
    edits = []
    for change in plain:
        name = change["path"].removeprefix("config/")
        target = live / name
        present = blob(target.read_bytes()) if target.is_file() else None
        if present not in (change["old"], change["new"]):
            raise DevError(
                f"The site has its own version of config/{name}, and this source changes "
                "the same file. Merge them first. Nothing changed"
            )
        edits.append((name, change["new"]))
    key = hashlib.sha256(json.dumps(edits).encode()).hexdigest()[:12]
    folder = site.folder / "config" / key
    if not folder.exists():
        partial = folder.with_suffix(".part")
        shutil.rmtree(partial, ignore_errors=True)
        shutil.copytree(live, partial)
        for name, new in edits:
            target = partial / name
            if new is None:
                target.unlink(missing_ok=True)
                continue
            target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            target.write_bytes((root / "config" / name).read_bytes())
            target.chmod(0o644)
        write(folder.with_suffix(".json"), contents(partial))
        partial.rename(folder)
    return str(folder), [name for name, _ in edits]


def contents(folder):
    return {
        p.relative_to(folder).as_posix(): blob(p.read_bytes())
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def edited_config(folder):
    """Settings saved through the console while a development folder was mounted."""
    record = Path(folder).with_suffix(".json")
    if not record.exists():
        return []
    before, after = json.loads(record.read_text()), contents(Path(folder))
    return sorted(
        k for k in before.keys() | after.keys() if before.get(k) != after.get(k)
    )


# Images


def banner(source):
    text = f"Development build {source}. Not a release."
    return (
        '<div role="note" style="position:fixed;z-index:2147483647;left:8px;bottom:8px;'
        "padding:4px 10px;border-radius:4px;background:#b45309;color:#fff;"
        f'font:600 12px system-ui;pointer-events:none">{text}</div>'
    )


def bake(root, builds, tags, source, project, target_platform):
    """One BuildKit solve. Both Rust images share their build stage."""
    targets, selected = {}, []
    for role, (tag, inputs) in tags.items():
        recipe = builds[role]
        target = {
            "context": str(root),
            "dockerfile": recipe["dockerfile"],
            "args": dict(a.split("=", 1) for a in recipe["build_args"].splitlines()),
            "platforms": [target_platform],
        }
        if "target" in recipe:
            target["target"] = recipe["target"]
        if page := PAGES.get(role):
            # The mark is a layer on top, so the shipped Dockerfile needs no switch.
            mark = base64.b64encode(banner(source).encode()).decode()
            targets[role + "-plain"] = target
            target = {
                "contexts": {"plain": f"target:{role}-plain"},
                "dockerfile-inline": "FROM plain\nUSER root\n"
                f"RUN mark=$(echo {mark} | base64 -d)"
                f" && sed -i \"s|</body>|$mark</body>|\" {page} && grep -q 'Not a release' {page}\n"
                "USER www-data\n",
                "platforms": [target_platform],
            }
        target |= {
            "tags": [tag],
            "output": ["type=docker"],
            "labels": {
                MARK: "true",
                MARK + ".source": source,
                MARK + ".inputs": inputs,
                MARK + ".project": project,
                "org.opencontainers.image.revision": source,
                "org.opencontainers.image.version": "development",
            },
        }
        targets[role] = target
        selected.append(role)
    return {"group": {"default": {"targets": selected}}, "target": targets}


def migration_target(root, tag, project, target_platform):
    """The migration tool of the source tree, on the bases that the workers pin."""
    recipe = (root / "workers/Dockerfile").read_text()
    bases = re.findall(
        r"^FROM \S+@sha256:[0-9a-f]{64} AS (?:uv|runtime)$", recipe, re.MULTILINE
    )
    if len(bases) != 2:
        raise DevError("Expected two pinned bases in workers/Dockerfile")
    lines = [
        *bases,
        "ENV UV_PYTHON_INSTALL_DIR=/opt/python",
        (
            "RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv"
            " --mount=type=bind,source=tools/lib/python-runtime.sh,target=/runtime.sh"
            " sh /runtime.sh 10001 10001"
        ),
        (
            "RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv"
            " --mount=type=bind,target=/source --mount=type=cache,target=/root/.cache/uv"
            " UV_LINK_MODE=copy python /source/tools/dev/sync-python.py"
            " --environment /opt/venv tools"
        ),
        "USER appuser",
        'ENTRYPOINT ["/opt/venv/bin/python", "-B", "-m", "tools.database.migrations"]',
    ]
    return {
        "context": str(root),
        "dockerfile-inline": "\n".join(lines) + "\n",
        "platforms": [target_platform],
        "tags": [tag],
        "output": ["type=docker"],
        "labels": {MARK: "true", MARK + ".project": project},
    }


def build(site, spec):
    log = site.folder / "build.log"
    file = site.folder / "bake.json"
    write(file, spec)
    with log.open("w") as output:
        done = subprocess.run(
            ["docker", "buildx", "bake", "--progress=plain", "--file", str(file)],
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            timeout=3600,
        )
    if done.returncode:
        tail = mask(log.read_text(errors="replace")).splitlines()[-40:]
        raise DevError("The build failed. Nothing changed\n" + "\n".join(tail))


def image_exists(name):
    return (
        subprocess.run(
            ["docker", "image", "inspect", name],
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )


def prune(site, override):
    """Remove older images and sources of this tool only."""
    used = {entry.get("image") for entry in override["services"].values()}
    names = docker(
        "image",
        "ls",
        "--filter",
        f"label={MARK}.project={site.project}",
        "--format",
        "{{.Repository}}:{{.Tag}}",
    ).split()
    for name in set(names) - used:
        if name.startswith("babilus-dev/"):
            try:
                docker("image", "rm", name)
            except DevError:
                pass
    sources = sorted((site.folder / "src").glob("20*"))
    for old in sources[:-1]:
        shutil.rmtree(old, ignore_errors=True)


# Replacement


def reason(error):
    return str(error) if isinstance(error, DevError) else type(error).__name__


def replace(site, services, override, *, was_ready=True, fresh=True):
    """Start the wanted containers and wait until they are healthy."""
    site.compose(
        *("up", "-d", "--no-deps", "--no-build", "--pull", "never"),
        *("--wait", "--wait-timeout", "180", *services),
        override=override,
        limit=420,
    )
    time.sleep(2)
    now = site.running()
    for service in services:
        item = now[service]
        if (item["image"], item["config"]) != site.expected(service, override):
            raise DevError(f"{service} does not run the wanted image")
        if item["health"] not in ("healthy", "running") or (fresh and item["restarts"]):
            raise DevError(f"{service} is {item['health']}")
    if was_ready:
        for _ in range(30):
            if site.ready():
                return
            time.sleep(1)
        raise DevError("The gateway does not report ready")


def failure_log(site, services):
    """Startup messages of the services that failed. Addresses are masked."""
    for service in services:
        try:
            item = site.container(service)
            state = item["State"]
            if state.get("Health", {}).get("Status", state["Status"]) in (
                "healthy",
                "running",
            ):
                continue
            done = subprocess.run(
                ["docker", "logs", "--tail", "8", item["Id"]],
                check=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
            )
            for line in (done.stdout + done.stderr).splitlines():
                say(f"  {service}: {mask(line)[:300]}")
        except DevError:
            continue


def apply_migrations(site, root, tag):
    keys = site.services["gateway"]["environment"]
    before = site.tables()
    user = docker(
        *("exec", site.container("postgres")["Id"], "sh", "-c", 'echo "$POSTGRES_USER"')
    )
    names = ("JOB_SECRET_KEYS", "JOB_SECRET_ACTIVE_VERSION")
    # The image trusts connections inside its own network namespace.
    output = run(
        [
            *("docker", "run", "--rm", "--pull", "never", "--read-only"),
            *("--cap-drop", "ALL", "--security-opt", "no-new-privileges"),
            *("--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp"),
            *("--network", "container:" + site.container("postgres")["Id"]),
            *("--mount", f"type=bind,source={root},target=/checkout,readonly"),
            *("--workdir", "/checkout", "-e", "PYTHONPATH=/checkout"),
            *("-e", "DATABASE_URL", *(w for n in names for w in ("-e", n))),
            *(tag, "--apply"),
        ],
        "Migration",
        limit=1800,
        env={
            **os.environ,
            **{n: keys[n] for n in names if keys.get(n)},
            "DATABASE_URL": f"postgresql://{user}@127.0.0.1:5432/{site.database}",
        },
    )
    say(" ", output)
    added = sorted(site.tables() - before)
    if added and site.role != user:
        if not all(re.fullmatch("[a-z][a-z0-9_]*", n) for n in (*added, site.role)):
            raise DevError("Unsupported table or role name")
        names_list = ", ".join(f'"{n}"' for n in added)
        site.sql(
            f'GRANT SELECT, INSERT, UPDATE, DELETE ON {names_list} TO "{site.role}";'
            f' GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO "{site.role}";',
            change=True,
        )
        say(f"  {site.role} may read and write the new tables: {', '.join(added)}")


def report(site):
    say(f"Site {site.project}, installed release {site.commit[:12]}")
    for service, item in site.running().items():
        if item["development"]:
            kind = "DEVELOPMENT " + (item["source"] or "")
        elif item["config"] and item["config"] != site.released(service)[1]:
            kind = "release image, DEVELOPMENT config"
        else:
            kind = "release"
        say(f"  {service:<18} {item['health']:<10} {kind}")
    say("Gateway ready:", "yes" if site.ready() else "NO")
    copy = site.state.get("database")
    if copy:
        say(
            f"Database: migrated by a development build. Copy from before: {copy['copy']}"
        )


def up(site, request):
    root = site.folder / "src" / request["run"]
    if not re.fullmatch(r"20[0-9]{6}T[0-9]{6}", request["run"]) or not root.is_dir():
        raise DevError("The source did not arrive")
    source = request["source"]
    changes = request["changes"]
    host = {"aarch64": "linux/arm64", "x86_64": "linux/amd64"}[platform.machine()]
    if site.plan.profile.platform != host:
        raise DevError("Refusing an emulated build")
    now = site.running()
    site.verify(now)
    pending = pending_migrations(site, root)
    if pending and not request["migrate"]:
        raise DevError(needs_migrations(pending))

    # What each service should run
    listed = runpy.run_path(str(root / "tools/ci/python_images.py"))["matrices"]
    builds = {b["name"]: b for b in listed(root / "workers")[1]}
    paths = [c["path"] for c in changes]
    folder, edits = config_folder(site, root, changes)
    services, tags = {}, {}
    for role, service in site.plan.profile.roles.items():
        entry = {}
        if role not in STORES:
            matches = image_input(role, builds[role], root)
            if any(matches(path) for path in paths):
                inputs = fingerprint(root, matches)
                item = now[service]
                kept = item["image"] if item["development"] else ""
                if not kept.endswith("-" + inputs[:12]) or not image_exists(kept):
                    kept = f"babilus-dev/{site.project}-{role}:{request['tag']}-{inputs[:12]}"
                    tags[role] = (kept, inputs)
                entry["image"] = kept
        if folder and site.released(service)[1]:
            mount = {"type": "bind", "source": folder, "target": CONFIG}
            mount["read_only"] = service != "gateway"
            entry["volumes"] = [mount]
        if entry:
            services[service] = entry
    override = {"services": services}
    changed = [
        s
        for s in site.plan.profile.roles.values()
        if s not in STORES
        and (now[s]["image"], now[s]["config"]) != site.expected(s, override)
    ]
    for path in [p for p in paths if p.startswith(RELEASE_ONLY)][:10]:
        say("  Not applied, needs a release:", path)
    if edits:
        say("  Configuration from this source:", ", ".join(edits))
    if not changed and not pending:
        site.state["source"] = source
        site.save()
        say("No service differs from what already runs. Nothing replaced.")
        return

    started = time.monotonic()
    spec = bake(root, builds, tags, source, site.project, host)
    tool = f"babilus-dev/{site.project}-migrations:{request['tag']}"
    if pending:
        spec["target"]["migrations"] = migration_target(root, tool, site.project, host)
        spec["group"]["default"]["targets"].append("migrations")
    if spec["group"]["default"]["targets"]:
        say("Building:", ", ".join(spec["group"]["default"]["targets"]))
        build(site, spec)
    say(f"Build took {time.monotonic() - started:.0f} s")

    started = time.monotonic()
    before = site.state.get("override", {"services": {}})
    # An interrupted run can leave a state that differs from the containers.
    before = {
        "services": {
            s: e
            for s, e in before["services"].items()
            if (now[s]["image"], now[s]["config"]) == site.expected(s, before)
        }
    }
    was_ready = site.ready()
    if not was_ready:
        say("The gateway was not ready before. Only container health is checked.")
    if pending:
        migrate_and_replace(
            site, root, tool, pending, changed, override, before, was_ready
        )
    else:
        for service in [s for s in WRITERS if s in changed]:
            site.compose(
                *("run", "--rm", "--no-deps", "--pull", "never", service, "--check"),
                override=override,
            )
        say("Replacing:", ", ".join(changed))
        try:
            replace(site, changed, override, was_ready=was_ready)
        except Exception as error:  # noqa: BLE001
            say("FAILED:", reason(error))
            failure_log(site, changed)
            replace(site, changed, before, was_ready=was_ready, fresh=False)
            raise DevError("The previous images are running again") from None
    site.state |= {"stage": site.stage, "source": source, "override": override}
    site.save()
    say(f"Replacement took {time.monotonic() - started:.0f} s")
    prune(site, override)


def needs_migrations(pending):
    return (
        "The database lacks these migrations of the source: "
        + ", ".join(pending)
        + "\nNothing changed. Add --migrate to copy the database and apply them"
    )


def migrate_and_replace(
    site, root, tool, pending, changed, override, before, was_ready
):
    size = int(site.sql(f"SELECT pg_database_size('{site.database}')"))
    volume = docker(
        "exec",
        site.container("postgres")["Id"],
        "df",
        "-Pk",
        "/var/lib/postgresql/data",
    )
    if int(volume.splitlines()[-1].split()[3]) * 1024 < 3 * size:
        raise DevError("Not enough disk space for a database copy. Nothing changed")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    copy = f"{site.database}_before_dev_{stamp}"
    aside = f"{site.database}_dev_{stamp}"
    say(
        f"Stopping the gateway and consumer, then copying the database ({size >> 20} MB)"
    )
    copied = migrated = False
    try:
        site.stop_writers()
        started = time.monotonic()
        site.copy_database(copy)
        copied = True
        say(f"  Copy {copy} complete, {time.monotonic() - started:.0f} s")
        # Keep the first copy. It belongs to the release.
        first = site.state.get("database")
        if not first or site.state.get("stage") != site.stage:
            site.state["database"] = {"copy": copy, "migrations": pending}
        site.state["stage"] = site.stage
        site.save()
        migrated = True
        apply_migrations(site, root, tool)
        for service in WRITERS:
            site.compose(
                *("run", "--rm", "--no-deps", "--pull", "never", service, "--check"),
                override=override,
            )
        say("Replacing:", ", ".join(changed))
        replace(site, changed, override, was_ready=was_ready)
    except Exception as error:  # noqa: BLE001
        say("FAILED:", reason(error))
        failure_log(site, changed)
        if migrated:
            site.stop_writers()
            site.swap_database(copy, aside)
            if site.state["database"]["copy"] == copy:
                del site.state["database"]
            site.save()
            say(
                f"The database from before is back. The migrated one is kept as {aside}"
            )
        elif copied:
            say(f"The unused copy {copy} is kept")
        back = sorted({*changed, *WRITERS})
        replace(site, back, before, was_ready=was_ready, fresh=False)
        raise DevError("The previous images are running again") from None
    say("Way back: the release command with --return-database.")
    say(
        f"  It puts {site.state['database']['copy']} in place and keeps this database too."
    )


def release(site, request):
    now = site.running()
    site.verify(now)
    empty = {"services": {}}
    changed = [
        s
        for s in site.plan.profile.roles.values()
        if s not in STORES and (now[s]["image"], now[s]["config"]) != site.released(s)
    ]
    files = sorted((site.source / "database/migrations").glob("*.sql"))
    newer = len(site.ledger()) > len(files)
    copy = site.state.get("database", {}).get("copy")
    if newer and not copy:
        raise DevError(
            "The database is newer than the release, and no copy is recorded"
        )
    if newer and not request["return_database"]:
        raise DevError(
            "A development build migrated the database, and the release refuses it. "
            "Nothing changed\nAdd --return-database to use the copy from before the "
            f"migration ({copy}). Data written since then stays in the migrated "
            "database, which is kept under another name"
        )
    if copy and not newer:
        site.state.pop("database")
        say(f"The release has the same migrations. The database copy {copy} is kept.")
    if not changed and not newer:
        say("The site already runs the published release.")
    if newer:
        aside = f"{site.database}_dev_{time.strftime('%Y%m%d_%H%M%S')}"
        site.stop_writers()
        site.swap_database(copy, aside)
        site.state.pop("database")
        site.save()
        say(
            f"The database from before the migration is back. The migrated one is kept as {aside}"
        )
        changed = sorted({*changed, *WRITERS})
    if changed:
        say("Returning to the release:", ", ".join(changed))
        replace(site, changed, empty)
    folders = {
        i["config"] for s, i in now.items() if i["config"] != site.released(s)[1]
    }
    for folder in sorted(folders):
        if edits := edited_config(folder):
            say(
                f"Settings saved during development remain in {folder}: {', '.join(edits)}"
            )
    if check := site.operator.get("ready"):
        try:
            check()
        except Exception as error:  # noqa: BLE001
            raise DevError(
                f"The release runs, but its own check failed ({type(error).__name__})"
            ) from None
    site.state = {k: v for k, v in site.state.items() if k == "database"}
    site.save()
    prune(site, empty)


def main(request):
    os.umask(0o077)
    try:
        site = Site(request)
        lock = os.open(site.folder / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DevError("Another run is in progress on this site") from None
        if request["mode"] == "prepare":
            site.verify(site.running())
            folder = site.folder / "src" / request["run"]
            folder.mkdir(mode=0o700, parents=True)
            say(json.dumps({"commit": site.commit, "folder": str(folder)}))
            return 0
        if request["mode"] == "up":
            up(site, request)
        elif request["mode"] == "release":
            release(site, request)
        report(site)
        return 0
    except DevError as error:
        say("ERROR:", error)
    except subprocess.TimeoutExpired as error:
        say("ERROR: a command took longer than", error.timeout, "seconds")
    except Exception as error:  # noqa: BLE001
        # The message could hold private values. The place is enough to find the cause.
        lines = [f.lineno for f in traceback.extract_tb(error.__traceback__)]
        say(f"ERROR: unexpected {type(error).__name__} in dgx_remote.py, lines {lines}")
    return 1
