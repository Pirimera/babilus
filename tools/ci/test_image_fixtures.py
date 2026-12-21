"""Exercise the native image check's bind mounts without a Docker daemon."""

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class ImageFixtureTests(unittest.TestCase):
    def test_only_public_catalogs_and_schema_are_staged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixtures = Path(tmp) / "fixtures"
            subprocess.run(
                ["bash", ROOT / "tools/ci/stage-image-fixtures.sh", fixtures],
                cwd=tmp,
                check=True,
                umask=0o077,
            )
            catalogs = [
                ROOT / "config/devices/profiles.yaml",
                ROOT / "config/providers/registry.yaml",
                ROOT / "config/prompts/catalog.yaml",
                ROOT / "config/voices/default.yaml",
                *ROOT.glob("config/models/*.yaml"),
                *ROOT.glob("config/schemas/*.json"),
            ]
            expected = {file.relative_to(ROOT): file for file in catalogs}
            expected[Path("init.sql")] = ROOT / "database/schema/init.sql"
            files = {p.relative_to(fixtures) for p in fixtures.rglob("*") if p.is_file()}
            self.assertEqual(files, set(expected))
            for name, source in expected.items():
                with self.subTest(name=name):
                    staged = fixtures / name
                    self.assertEqual(staged.read_bytes(), source.read_bytes())
                    self.assertTrue(staged.stat().st_mode & 0o004)
