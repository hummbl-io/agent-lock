"""Exercise CLI inputs, diagnostics and output using only temporary fixtures."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agent_lock import UrlRegistry, config_sha256, produce, verify
from agent_lock.cli import main


class TestCli(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "config.json"
        self.output = self.root / "lock.json"
        self.registry = self.root / "registry.json"
        self.doc = {
            "policy": {"network": False},
            "tools": [{"name": "demo", "schema": {"type": "object"}}],
        }
        self.config.write_text(json.dumps(self.doc), encoding="utf-8")
        baseline = produce(self.doc, generated_by="test")
        self.output.write_text(json.dumps(baseline), encoding="utf-8")

    def invoke(self, status, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main([str(arg) for arg in args])
        self.assertEqual(code, status)
        self.assertEqual(bool(stderr.getvalue()), status == 2)
        self.assertNotIn("PRIVATE", stdout.getvalue() + stderr.getvalue())
        return stdout.getvalue()

    def test_round_trip(self):
        self.assertEqual(
            self.invoke(0, "hash", self.config).strip(), config_sha256(self.doc)
        )
        self.assertTrue(verify(json.loads(self.invoke(0, "produce", self.config))))
        self.invoke(0, "produce", self.config, "-o", self.output)
        if os.name == "posix":
            self.assertEqual(self.output.stat().st_mode & 0o077, 0)
        self.invoke(0, "verify", self.output)
        self.assertIn("NO DRIFT", self.invoke(0, "drift", self.output, self.config))

    def test_invalid_json_cannot_replace_lockfile(self):
        before = self.output.read_bytes()
        for raw in (
            b"[]",
            b"{",
            b"\xff",
            b'{"a":0,"a":1}',
            b'{"policy":{"PRIVATE":false,"PRIVATE":true}}',
            b'{"x":NaN}',
            b'{"x":Infinity}',
            b'{"x":-Infinity}',
            b'{"x":1e999}',
        ):
            with self.subTest(raw=raw):
                self.config.write_bytes(raw)
                self.invoke(2, "produce", self.config, "-o", self.output)
                self.assertEqual(self.output.read_bytes(), before)
        self.config.unlink()
        self.invoke(2, "hash", self.config)

    def test_failed_replace_preserves_previous_file_and_cleans_up(self):
        before = self.output.read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("PRIVATE")):
            self.invoke(2, "produce", self.config, "-o", self.output)
        self.assertEqual(self.output.read_bytes(), before)
        self.assertEqual(list(self.root.glob(".agent-lock-*")), [])

    def test_refuses_directory_or_symlink_output(self):
        self.invoke(2, "produce", self.config, "-o", self.root)
        link = self.root / "link"
        try:
            link.symlink_to(self.output)
        except OSError:
            self.skipTest("symlinks unavailable")
        before = self.output.read_bytes()
        self.invoke(2, "produce", self.config, "-o", link)
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.output.read_bytes(), before)

    def test_inconsistent_lockfile_skips_remote_registry(self):
        self.output.write_text('{"provenance": []}', encoding="utf-8")
        self.invoke(1, "verify", self.output)
        with patch("urllib.request.urlopen") as fetch:
            out = self.invoke(
                1,
                "drift",
                self.output,
                self.config,
                "--registry",
                "https://registry.invalid/PRIVATE",
            )
            self.assertIn("digest", out)
            fetch.assert_not_called()

    def test_drift_omits_values(self):
        self.config.write_text(
            '{"policy":"PRIVATE","tools":[{"name":"PRIVATE"}]}', encoding="utf-8"
        )
        out = self.invoke(1, "drift", self.output, self.config)
        self.assertIn("policy changed", out)
        self.assertIn("absent", out)

    def test_registry_resolves_absent_but_not_invalid_schema(self):
        self.registry.write_text(
            '{"tools":{"demo":{"schema":{"type":"object"}}}}', encoding="utf-8"
        )
        self.config.write_text(
            '{"policy":{"network":false},"tools":[{"name":"demo"}]}', encoding="utf-8"
        )
        args = ("drift", self.output, self.config)
        self.invoke(1, *args)
        for location in (self.registry, self.registry.as_uri()):
            self.invoke(0, *args, "--registry", location)
        self.doc["tools"][0]["schema"] = None
        self.config.write_text(json.dumps(self.doc), encoding="utf-8")
        self.invoke(1, *args, "--registry", self.registry)

    def test_invalid_registry(self):
        for raw in (
            '{"tools":[]}',
            '{"models":null}',
            '{"tools":{"PRIVATE":1,"PRIVATE":2}}',
        ):
            self.registry.write_text(raw, encoding="utf-8")
            self.invoke(
                2, "drift", self.output, self.config, "--registry", self.registry
            )

    def test_url_registry_uses_timeout_and_checks_response(self):
        url = "https://registry.invalid/PRIVATE"
        with patch(
            "urllib.request.urlopen", return_value=io.BytesIO(b'{"a":1,"a":2}')
        ) as fetch:
            self.invoke(2, "drift", self.output, self.config, "--registry", url)
            fetch.assert_called_once_with(url, timeout=10.0)
        with patch("urllib.request.urlopen", side_effect=TimeoutError("PRIVATE")):
            self.invoke(2, "drift", self.output, self.config, "--registry", url)

    def test_unsupported_registry_scheme(self):
        with patch("urllib.request.urlopen") as fetch:
            with self.assertRaises(ValueError):
                UrlRegistry.load("other://registry.invalid")
            fetch.assert_not_called()
