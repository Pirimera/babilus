"""Exercise the Publikit copy against a disposable source repository."""

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "sync_publikit", ROOT / "tools/dev/sync-publikit.py"
)
assert SPEC and SPEC.loader
sync = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync)


class SyncTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / "source"
        self.target = Path(temp.name) / "target"
        self.source.mkdir()
        self.git("init", "-q")
        self.write("tsconfig.base.json")
        for package in sync.PACKAGES:
            for name in ("package.json", "LICENSE", "README.md", "src/index.ts"):
                self.write(f"{package}/{name}")
        self.write("other/src/index.ts")
        self.commit()

    def git(self, *args: str) -> None:
        identity = ("-c", "user.name=fixture", "-c", "user.email=f@example.invalid")
        subprocess.run(
            ["git", *identity, "-c", "core.autocrlf=false", *args],
            cwd=self.source,
            check=True,
        )

    def write(self, name: str, text: str = "fixture\n") -> None:
        path = self.source / "packages/publikit" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit(self) -> None:
        self.git("add", ".")
        self.git("commit", "-qm", "synthetic")

    def copy(self) -> None:
        commit, files = sync.upstream(self.source, "packages/publikit", "HEAD")
        sync.copy(self.target, commit, files)

    def test_only_committed_package_files_are_copied(self) -> None:
        self.write("ui/src/index.ts", "uncommitted\n")
        self.copy()
        self.assertEqual(sync.check(self.target), [])
        self.assertEqual((self.target / "ui/src/index.ts").read_text(), "fixture\n")
        self.assertFalse((self.target / "ui/README.md").exists())
        self.assertFalse((self.target / "other").exists())

    def test_local_edits_fail_the_check_and_block_the_next_copy(self) -> None:
        self.copy()
        (self.target / "ui/src/index.ts").write_text("edited\n")
        (self.target / "hooks/src/extra.ts").write_text("added\n")
        self.assertEqual(
            sync.check(self.target), ["hooks/src/extra.ts", "ui/src/index.ts"]
        )
        with self.assertRaises(SystemExit):
            self.copy()
        self.assertEqual((self.target / "ui/src/index.ts").read_text(), "edited\n")

    def test_removed_upstream_files_disappear(self) -> None:
        self.write("ui/src/old.ts")
        self.commit()
        self.copy()
        self.git("rm", "-q", "packages/publikit/ui/src/old.ts")
        self.commit()
        self.copy()
        self.assertFalse((self.target / "ui/src/old.ts").exists())
        self.assertEqual(sync.check(self.target), [])


if __name__ == "__main__":
    unittest.main()
