"""Run the built Rust entrypoints with Compose settings and private socket stores."""

import asyncio
import json
import os
import secrets
import shutil
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import asyncpg

from tools.lib.isolated import ROOT, stores
from tools.lib.test_rust_compose import manifest


async def init_schema(root: Path) -> None:
    db = await asyncpg.connect(host=str(root / "db"), user="pilot", database="postgres")
    try:
        await db.execute((ROOT / "database/schema/init.sql").read_text())
    finally:
        await db.close()


def main() -> None:
    with ExitStack() as cleanup:
        root = Path(cleanup.enter_context(TemporaryDirectory()))
        shutil.copytree(ROOT / "deploy/compose", root / "deploy/compose")
        stores(root, "db", cleanup)
        asyncio.run(init_schema(root))
        subprocess.run(
            [sys.executable, ROOT / "deploy/install/init-job-keys.py", root], check=True
        )
        for profile, layers, transport in [
            ("dev-local", ["base"], "worker"),
            ("dev-local", ["base"], "direct"),
            ("dev-local", ["prod", "inference"], "worker"),
            ("dgx-spark-gb10", ["prod", "inference", "gpu"], "worker"),
            ("dgx-spark-gb10", ["prod", "inference", "gpu"], "direct"),
            ("vps-cpu", ["control"], "worker"),
            ("vps-cpu", ["control"], "direct"),
        ]:
            values = {
                "DEVICE_PROFILE": profile,
                "PLATFORM_ADMIN_KEY": secrets.token_hex(24),
                "POSTGRES_PASSWORD": secrets.token_hex(24),
                "LOCAL_TEXT_TRANSPORT": transport,
            }
            example = (ROOT / ".env.example").read_text() if layers == ["base"] else ""
            lines = [
                line
                for line in example.splitlines()
                if line.partition("=")[0] not in values
            ]
            lines.extend(f"{k}={v}" for k, v in values.items())
            (root / ".env").write_text("\n".join(lines) + "\n")
            args = [
                "docker",
                "compose",
                "--env-file",
                ".env",
                "--project-name",
                "fixture",
            ]
            for layer in layers:
                args.extend(["-f", f"deploy/compose/{layer}.yaml"])
            args.extend(
                [
                    "--profile",
                    "core",
                    "--profile",
                    "inference",
                    "config",
                    "--format",
                    "json",
                ]
            )
            env = {
                "PATH": os.environ["PATH"],
                "HOME": str(root),
                "DOCKER_HOST": f"unix://{root}/offline.sock",
            }
            if layers != ["base"]:
                env.update(manifest())
            services = json.loads(subprocess.check_output(args, cwd=root, env=env))[
                "services"
            ]
            for role, binary in [
                ("gateway", "babilus-gateway"),
                ("job-consumer", "babilus-consumer"),
            ]:
                service = services[role]
                if service["entrypoint"] != [f"/usr/local/bin/{binary}"] or service.get(
                    "command"
                ):
                    raise ValueError(f"Unexpected entrypoint for {role}")
                settings = service["environment"]
                if settings["LOCAL_TEXT_TRANSPORT"] != transport:
                    raise ValueError(f"Text transport did not reach {role}")
                settings.update(
                    DATABASE_URL=f"postgresql://pilot@/postgres?host={root}/db",
                    VALKEY_URL=f"unix://{root}/db/redis.sock",
                    BABILUS_CONFIG_DIR=str(ROOT / "config"),
                )
                target = Path(
                    os.environ.get("CARGO_TARGET_DIR", ROOT / "target")
                ).resolve()
                subprocess.run(
                    [target / "release" / binary, "--check"],
                    cwd=root,
                    env=settings,
                    check=True,
                    timeout=30,
                )
            print(
                f"Checked both Rust services on {profile} ({','.join(layers)}, {transport})"
            )


if __name__ == "__main__":
    main()
