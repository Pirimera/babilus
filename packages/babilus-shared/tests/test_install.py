"""Verify the actual wheel in each consumer environment using Python -I."""

import sys
import unittest
from importlib.metadata import distribution
from pathlib import Path

import babilus_shared

SOURCE = Path(__file__).resolve().parents[1] / "src" / "babilus_shared"


class SharedPackageTests(unittest.TestCase):
    def test_import_uses_the_installed_package(self) -> None:
        location = distribution("babilus-shared").locate_file("babilus_shared")
        installed = Path(str(location)).resolve()
        self.assertTrue(installed.is_relative_to(Path(sys.prefix).resolve()))
        self.assertEqual(
            Path(babilus_shared.__file__).resolve(), installed / "__init__.py"
        )

    def test_wheel_matches_current_sources(self) -> None:
        installed = Path(babilus_shared.__file__).parent
        files = {p.relative_to(SOURCE) for p in SOURCE.rglob("*.py")}
        self.assertEqual(
            files, {p.relative_to(installed) for p in installed.rglob("*.py")}
        )
        for name in files | {Path("py.typed")}:
            with self.subTest(name=name):
                self.assertEqual(
                    (installed / name).read_bytes(), (SOURCE / name).read_bytes()
                )


if __name__ == "__main__":
    unittest.main()
