"""Only synthetic counters and temporary mount directories. No vendor binary required."""

import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

helper = runpy.run_path(str(Path(__file__).resolve().parents[1] / "diagnostics/sample-gpu.py"))
GB10 = b"NVIDIA GB10, [N/A], [N/A], [N/A], 0\n"


class HostGpuSampleTests(unittest.TestCase):
    def test_collects_only_public_columns_and_never_passes_host_secrets(self) -> None:
        with patch("subprocess.run") as run:
            run.return_value.stdout = GB10
            self.assertEqual(helper["collect"](), GB10)
            self.assertEqual(
                run.call_args.args[0],
                [
                    "/usr/bin/nvidia-smi",
                    "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu",
                    "--format=csv,noheader,nounits",
                ],
            )
            self.assertEqual(set(run.call_args.kwargs["env"]), {"PATH", "LC_ALL"})
            self.assertEqual(run.call_args.kwargs["stderr"], subprocess.DEVNULL)
            for data in (
                b"",
                GB10.rstrip(),
                GB10 * 33,
                GB10 + b"secret\n",
                b"NVIDIA A10, 1000, 511, 500, 50\n",
                b"NVIDIA A10, 1000, 500, 500, 110\n",
            ):
                run.return_value.stdout = data
                with self.assertRaises(ValueError):
                    helper["collect"]()

    def test_replaces_sample_without_following_links_or_touching_previous_inode(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            target = directory / "nvidia-gpu.csv"
            old = directory / "unrelated"
            old.write_bytes(b"previous")
            target.symlink_to(old)
            with target.open("rb") as first:
                helper["publish"](directory, GB10)
                self.assertEqual(first.read(), b"previous")
                self.assertEqual(target.read_bytes(), GB10)
                self.assertFalse(target.is_symlink())
            link = directory / "alias"
            link.symlink_to(directory)
            with self.assertRaises(OSError):
                helper["publish"](link, b"unsafe")
            directory.chmod(0o777)
            with self.assertRaises(ValueError):
                helper["publish"](directory, b"unsafe")
            self.assertEqual(target.read_bytes(), GB10)
