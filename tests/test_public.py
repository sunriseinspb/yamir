"""Offline tests using synthetic archives and disposable profiles only."""
import http.client
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-BS", "-m", "yamir"]


class PublicCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir-public-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.env = dict(HOME=str(self.home), PATH=os.defpath, TZ="UTC")
        self.db = self.home / ".yamir/hub/yamir.db"

    def cli(self, *args, data="", code=0):
        result = subprocess.run([*CLI, *args], cwd=ROOT, env=self.env, input=data, capture_output=True,
                                text=True, timeout=15)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout

    def test_import_apple_and_wearable_then_mcp(self):
        downloads = self.home / "Downloads"
        downloads.mkdir()
        with zipfile.ZipFile(downloads / "export.zip", "w") as archive:
            archive.writestr("apple_health_export/export.xml", '<HealthData><Record type="HKQuantityTypeIdentifierStepCount" '
                             'sourceName="iPhone" unit="count" value="180" startDate="2026-01-05 10:00:00 +0000" '
                             'endDate="2026-01-05 10:04:00 +0000"/></HealthData>')
        stats = json.loads(self.cli("import-apple-health", downloads / "export.zip"))
        self.assertGreater(stats["records_accepted"], 0)
        sample = downloads / "daily.csv"
        sample.write_text("date,sleep_minutes,hrv_ms,resting_hr_bpm,steps\n2026-01-05,448,52,56,8312\n2026-01-06,406,,59,7543\n")
        for _ in range(2):
            stats = json.loads(self.cli("import-wearable", sample, "--provider", "generic_csv"))
            self.assertEqual(stats["imported_metrics"], 7)
        with sqlite3.connect(self.db) as db:
            rows = db.execute("SELECT value FROM health_daily_metrics WHERE metric_name='steps' ORDER BY value").fetchall()
            self.assertEqual(rows, [(180,), (7543,), (8312,)])
        db.close()
        self.assertEqual(self.db.stat().st_mode & 0o077, 0)
        before = self.db.read_bytes()
        messages = [{"id": 1, "method": "initialize"}, {"method": "notifications/initialized"},
                    {"id": 2, "method": "tools/list"}, {"id": 3, "method": "tools/call",
                     "params": {"name": "yamir_get_today_status", "arguments": {"date": "2026-01-05"}}}]
        data = "".join(json.dumps(dict(jsonrpc="2.0", **msg)) + "\n" for msg in messages)
        responses = [json.loads(line)["result"] for line in self.cli("mcp", data=data).splitlines()]
        self.assertEqual(len(responses[1]["tools"]), 3)
        self.assertIn("8312", str(responses[2]["structuredContent"]))
        self.assertEqual(before, self.db.read_bytes())

    def test_profile_isolation(self):
        self.cli("serve", "--demo", "--data-dir", self.home, code=2)
        self.cli("serve", "--demo", "--neurolab", code=2)
        self.cli("serve", "--demo", "--port", "18793", code=2)
        self.cli("serve", "--port", "18792", code=2)
        self.cli("serve", "--host", "0.0.0.0", code=2)
        self.cli("mcp", code=2)
        self.assertFalse(self.db.exists())
        self.db.parent.mkdir(mode=0o700, parents=True)
        other = self.home / "unrelated"
        other.write_bytes(b"untouched")
        self.db.symlink_to(other)
        self.cli("serve", code=2)
        self.assertEqual(other.read_bytes(), b"untouched")

    def test_isolated_bridge_and_browser(self):
        js = (ROOT / "web/yamir_hub/app.js").read_text()
        self.assertNotIn("yamir_web_outbox", js)
        self.assertIn('mode: "local_sim"', js)
        self.assertIn("devSel.value = slState.mode;", js)
        for script in ("run_neurolab.sh", "neurolab/server.py"):
            self.assertNotIn("--allow-cgnat", (ROOT / "extras/neurolab" / script).read_text())
        code = """
from pathlib import Path
from unittest.mock import patch
from neurolab.hub_bridge import get_bridge_status
with patch.object(Path, 'read_text', side_effect=AssertionError):
    status = get_bridge_status(Path.home())
    assert status['state'] == 'disabled' and not status['token_configured']
"""
        subprocess.run([sys.executable, "-BS", "-c", code], cwd=ROOT / "extras/neurolab",
                       env=self.env, check=True, timeout=5)

    def test_container_entry_point(self):
        # Exercise the entry point with only the files named by the Dockerfile.
        app_dir = self.home / "app"
        for line in (ROOT / "Dockerfile").read_text().splitlines():
            if not line.startswith("COPY "):
                continue
            _, *patterns, dest = line.split()
            self.assertTrue(dest.startswith("./") and ".." not in Path(dest).parts)
            target = app_dir / dest
            target.mkdir(parents=True, exist_ok=True)
            for pattern in patterns:
                files = list(ROOT.glob(pattern))
                self.assertTrue(files, pattern)
                for src in files:
                    self.assertTrue(src.is_file() and not src.is_symlink())
                    shutil.copyfile(src, target / src.name)
        code = """
from unittest.mock import patch
import os, sys
from yamir.__main__ import main
os.environ.update(YAMIR_CONTAINER_DEMO="1", HOME="/tmp")
sys.argv = ["yamir", "serve", "--demo", "--lang", "en"]
def fake_bind(server):
    server.server_port = server.server_address[1]
with patch("http.server.ThreadingHTTPServer.server_bind", new=fake_bind), \\
     patch("http.server.ThreadingHTTPServer.server_activate"), \\
     patch("http.server.ThreadingHTTPServer.serve_forever", autospec=True) as serve:
    assert main() == 0
    server = serve.call_args.args[0]
    assert server.server_address == ("0.0.0.0", 18792)
    app = server.app
    headers = {"Host": "127.0.0.1:18792", "Origin": "http://127.0.0.1:18792"}
    for method in ("GET", "POST"):
        response = app.handle_request(method, "/api/v1/sensorlab/mac/state", headers, b"")
        assert response[0] == 403 and b"neurolab_disabled" in response[2]
    assert app.handle_request("GET", "/api/v1/health", {"Host":"127.0.0.1:18792"}, b"")[0] == 200
"""
        subprocess.run([sys.executable, "-BS", "-c", code], cwd=app_dir, env=self.env, check=True, timeout=12)

    def test_local_hub(self):
        for args in (["--demo", "--lang", "en"], ["--demo", "--lang", "ru"], ["--lang", "ru"]):
            with subprocess.Popen([*CLI, "serve", "--port", "0", *args], cwd=ROOT, env=self.env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) as server:
                try:
                    self.assertTrue(select.select([server.stderr], [], [], 15)[0])
                    first = server.stderr.readline()
                    match = re.search(r"http://127\.0\.0\.1:(\d+)/", first)
                    if not match:
                        self.fail(first + (server.stderr.read() if server.poll() is not None else ""))
                    port = int(match[1])
                    def get(path, host=None):
                        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        try:
                            conn.request("GET", path, headers={"Host": host} if host else {})
                            res = conn.getresponse()
                            return res.status, res.read()
                        finally:
                            conn.close()
                    self.assertEqual(get("/", "untrusted.invalid")[0], 403)
                    for route in ("/", "/static/app.js", "/static/atlas-component.css", "/static/atlas-body.png",
                                  "/static/atlas-body-female.png", "/static/atlas-brain.png",
                                  "/api/v1/health", "/api/v1/lab", "/api/v1/me"):
                        self.assertEqual(get(route)[0], 200, route)
                    today = json.loads(get("/api/v1/today")[1])
                    self.assertFalse(today["neurolab_enabled"])
                    self.assertIsInstance(today.get("biophysics"), dict)
                    self.assertEqual(get("/api/v1/compute/jobs/stats")[0], 401)
                    self.assertEqual(get("/api/v1/sensorlab/mac/state")[0], 403)
                    self.assertEqual(today["locale"], args[-1])
                    if "--demo" in args:
                        self.assertEqual(today["environment"]["co2_summary"]["max_ppm"], 1380)
                        self.assertFalse(self.db.exists())
                    else:
                        self.assertTrue(self.db.is_file())
                        self.assertFalse(any(c["value"] is not None for c in today["metrics_cards"]))
                finally:
                    if server.poll() is None:
                        server.send_signal(signal.SIGINT)
                    server.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
