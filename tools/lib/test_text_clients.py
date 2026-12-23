"""Exercise editor requests without loading credentials or contacting services."""

from __future__ import annotations

import io
import json
import runpy
import shlex
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]


class TextClientTests(unittest.TestCase):
    def test_editor_smoke(self) -> None:
        main = runpy.run_path(str(SCRIPTS / "diagnostics/smoke-editor-babilus.py"))["main"]
        for playground in (True, False):
            prefix = "https://test.invalid/v1" + ("/admin/playground" if playground else "")
            key = "admin" if playground else "tenant"
            args = [
                "smoke-editor-babilus.py",
                "--gateway-url",
                "https://test.invalid",
                "--admin-key",
                "admin",
                "--api-key",
                "tenant",
                "--tenant-id",
                "demo",
            ]
            if playground:
                args.append("--admin-playground")
            actions = []
            tones = []

            def request(method, url, *, body=None, headers=None, **kwargs):
                if method == "GET":
                    return 200, {"status": "ok"}
                self.assertEqual(headers, {"Authorization": f"Bearer {key}"})
                self.assertTrue(url.startswith(prefix + "/"))
                if playground:
                    self.assertNotIn("tenant_id", body)
                else:
                    self.assertEqual(body["tenant_id"], "demo")
                if url.endswith("/vision/analyze"):
                    return 200, {
                        "status": "completed",
                        "errors": {},
                        "labels": [],
                        "text": [],
                        "moderation": {"safe": True, "categories": {}},
                    }
                action = url.removeprefix(prefix + "/text/")
                actions.append(action)
                self.assertLessEqual(set(body), {"input", "locale", "tenant_id", "options"})
                self.assertTrue(body["input"].strip())
                self.assertEqual(body["locale"], "en" if action == "translate" else "tr")
                if "tone" in body.get("options", {}):
                    tones.append(body["options"]["tone"])
                return 200, {"output": '{"metaTitle":"Title","keywords":"news"}'}

            with (
                self.subTest(playground=playground),
                patch.dict(main.__globals__, request_json=request, load_repo_env=lambda **kwargs: None),
                patch("sys.argv", args),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(main(), 0)
                self.assertEqual(actions, ["rewrite"] * 4 + ["translate", "summarize", "generate"])
                self.assertEqual(tones, ["clear", "plain"])

    def test_seed_example(self) -> None:
        main = runpy.run_path(str(SCRIPTS / "dev/seed-dev-tenant.py"))["main"]
        args = ["seed-dev-tenant.py", "--tenant-id", "demo", "--api-key", "test", "--admin-key", "admin"]
        with (
            patch("sys.argv", args),
            patch("urllib.request.urlopen") as fetch,
            redirect_stdout(io.StringIO()) as output,
        ):
            fetch.return_value.__enter__.return_value.read.return_value = b"{}"
            self.assertEqual(main(), 0)
        command = shlex.split(output.getvalue().splitlines()[-1])
        self.assertEqual(
            json.loads(command[command.index("-d") + 1]),
            {
                "tenant_id": "demo",
                "input": "merhaba dunya",
                "options": {"tone": "formal"},
            },
        )
