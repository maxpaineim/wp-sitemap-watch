"""Exercise the real CLI against a local WordPress and sitemap fixture."""
import json
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

from examples.demo import fixture, invoke


class CommandLine(unittest.TestCase):
    def setUp(self):
        self.site = fixture()
        self.addCleanup(self.site.server_close)
        self.addCleanup(self.site.shutdown)

    def test_json_cli_and_exit_codes(self):
        result = invoke(self.site, ":memory:", "--json")
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.returncode, 1)
        data = json.loads(result.stdout)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["summary"], {"present": 1, "excluded": 1, "missing": 1})
        self.site.stories.append("feature")
        ok = invoke(self.site, ":memory:")
        self.assertEqual(ok.returncode, 0)
        self.assertIn("present", ok.stdout)

    def test_http_failures_and_redirects_are_incomplete(self):
        for mode, status in (("error", 503), ("redirect", 302)):
            with self.subTest(mode=mode):
                self.site.mode = mode
                error = invoke(self.site, ":memory:", "--json")
                self.assertEqual(error.returncode, 3)
                report = json.loads(error.stdout)
                self.assertEqual(report["errors"][0]["code"], f"http_{status}")
                self.assertEqual(report["summary"]["unknown"], 2)
                self.assertNotIn("/unexpected", self.site.paths)

    def test_demo_runs_separate_processes_on_disk(self):
        import os
        import tempfile
        path = Path(tempfile.mkdtemp()) / "observations.sqlite3"
        demo = subprocess.run([sys.executable, "-B", "-m", "examples.demo", "--db", str(path)],
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(demo.returncode, 0, demo.stderr)
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        reports = [json.loads(row[0]) for row in db.execute("SELECT report FROM runs ORDER BY sequence")]
        self.assertEqual([r["outcome"] for r in reports], ["findings", "ok", "incomplete", "findings"])
        self.assertEqual(reports[-1]["posts"][2]["status"], "disappeared")
        self.assertEqual(reports[1]["posts"][2]["first_seen_at"], reports[-1]["posts"][2]["first_seen_at"])