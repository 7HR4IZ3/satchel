"""Run with: python3 -m unittest recorder/test_satchel.py"""
import http.server
import importlib.util
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "satchel.py"


def load(data):
    os.environ["SATCHEL_DATA"] = data
    spec = importlib.util.spec_from_file_location("satchel", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s = load(self.tmp.name)
        self.db = self.s.connect()
        self.addCleanup(self.db.close)

    def lane(self, device, **kw):
        return next(l for l in self.s.snapshot(self.db, **kw)["lanes"] if l["device"] == device)

    def texts(self, device, **kw):
        return [c["preview"] for c in self.lane(device, **kw)["clips"]]


class History(Base):
    def test_devices_stay_separate(self):
        self.s.add(self.db, "iphone", "same words")
        self.s.add(self.db, "mac", "same words")
        self.s.add(self.db, "laptop", "other words")
        self.assertEqual(self.texts("iphone"), ["same words"])
        self.assertEqual(self.texts("mac"), ["same words"])
        self.assertEqual(self.texts("laptop"), ["other words"])

    def test_repeat_moves_to_top_once(self):
        for i, t in enumerate(("a one", "b two", "a one")):
            self.s.add(self.db, "mac", t, now=1000 + i)
        self.assertEqual(self.texts("mac"), ["a one", "b two"])

    def test_files_are_private(self):
        self.s.add(self.db, "mac", "x y")
        self.assertEqual(stat.S_IMODE(os.stat(self.tmp.name).st_mode), 0o700)
        for f in Path(self.tmp.name).iterdir():
            self.assertEqual(stat.S_IMODE(f.stat().st_mode) & 0o077, 0, f.name)

    def test_limit_keeps_pins(self):
        self.s.KEEP = 3
        self.s.add(self.db, "mac", "pinned one", now=1)
        self.db.execute("UPDATE clips SET pinned=1")
        for i in range(6):
            self.s.add(self.db, "mac", f"clip {i}", now=10 + i)
        self.assertEqual(self.texts("mac"), ["pinned one", "clip 5", "clip 4", "clip 3"])

    def test_delete_undo_and_purge(self):
        self.s.add(self.db, "mac", "gone soon")
        self.db.execute("UPDATE clips SET deleted=?", (time.time(),))
        self.assertEqual(self.texts("mac"), [])
        self.assertEqual(self.s.purge(self.db), 0)
        self.assertEqual(self.s.purge(self.db, time.time() + 60), 1)
        raw = b"".join(f.read_bytes() for f in Path(self.tmp.name).iterdir())
        self.assertNotIn(b"gone soon", raw)

    def test_search_skips_secrets_and_escapes(self):
        self.s.add(self.db, "mac", "100% sure")
        self.s.add(self.db, "mac", "100 sure")
        self.s.add(self.db, "mac", "Tr0ub4dor&3x")
        self.assertEqual(self.texts("mac", query="100%"), ["100% sure"])
        self.assertEqual(self.texts("mac", query="ub4dor"), [])


class Guesses(Base):
    def test_kinds(self):
        for text, kind in (("https://example.com/a?b=1", "link"), ("a@b.co", "email"), ("#ff8800", "color"),
                           ("+234 801 234 5678", "number"), ("git push origin main", "code"),
                           ("See you at five", "text")):
            self.assertEqual(self.s.kind_of(text), kind, text)

    def test_secrets(self):
        for t in ("Tr0ub4dor&3x", "493021", "ghp_abcdefABCDEF0123456789", "sk-ant-abc"):
            self.assertTrue(self.s.looks_secret(t), t)
        for t in ("hello there", "https://a.com/Ab1?x=2", "Birthday", "~/Projects/App1/x", "a.B1@mail.com", "#FF8800"):
            self.assertFalse(self.s.looks_secret(t), t)

    def test_devices(self):
        d = self.s.device_of
        mac = [{"host_name": "Air", "os": "darwin"}]
        self.assertEqual(d("iPhone (CoreDevice)", "lap", mac), "iphone")
        self.assertEqual(d("Air (via Apple Universal Clipboard)", "lap", mac), "iphone")
        self.assertEqual(d("lap", "lap", mac), "laptop")
        self.assertEqual(d("Someones-Air.local", "lap", mac), "mac")
        self.assertEqual(d("box", "lap", []), "other")


class FakeUClip(http.server.BaseHTTPRequestHandler):
    queue = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        if self.path == "/v1/status":
            self.wfile.write(json.dumps({"device": "lap", "sync_peers": [{"os": "darwin"}]}).encode())
            return
        self.wfile.write(b": connected\n\n")
        self.wfile.flush()
        while type(self).queue is not None:
            if type(self).queue:
                item = type(self).queue.pop(0)
                if item is None:
                    return  # drop the connection
                self.wfile.write(f"event: clip\ndata: {json.dumps(item)}\n\n".encode())
                self.wfile.flush()
            time.sleep(0.02)


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        FakeUClip.queue = []
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeUClip)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        copied = Path(self.tmp.name) / "copied"
        fake = Path(self.tmp.name) / "fake-copy"
        fake.write_text(f"#!/bin/sh\ncat > '{copied}'\n")
        fake.chmod(0o700)
        self.copied = copied
        self.env = dict(os.environ, SATCHEL_DATA=self.tmp.name + "/data", SATCHEL_COPY=str(fake),
                        SATCHEL_UCLIP=f"http://127.0.0.1:{self.http.server_port}")
        self.rec = subprocess.Popen([sys.executable, "-I", SCRIPT, "record"], env=self.env,
                                    stdout=subprocess.PIPE, text=True)
        self.assertEqual(self.rec.stdout.readline().strip(), "recording")

    def tearDown(self):
        self.rec.terminate()
        self.rec.wait()
        self.rec.stdout.close()
        FakeUClip.queue = None
        self.http.shutdown()
        self.http.server_close()

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-I", SCRIPT, *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout

    def lanes(self):
        return {l["device"]: l["clips"] for l in json.loads(self.run_cli("list"))["lanes"]}

    def until(self, check):
        end = time.time() + 6
        while time.time() < end:
            got = self.lanes()
            if check(got):
                return got
            time.sleep(0.05)
        self.fail("timed out")

    def test_the_whole_path(self):
        q = FakeUClip.queue
        q.append({"text": "from the phone\nüñí ✓", "origin": "iPhone (CoreDevice)"})
        q.append({"text": "from the laptop", "origin": "lap"})
        got = self.until(lambda l: l["iphone"] and l["laptop"])
        self.assertTrue(got["laptop"][0]["current"])
        clip = got["iphone"][0]["id"]
        self.assertEqual(self.run_cli("show", str(clip)), "from the phone\nüñí ✓")

        # Putting the phone's clip back must not file it under the laptop too.
        self.run_cli("copy", str(clip))
        self.assertEqual(self.copied.read_text(), "from the phone\nüñí ✓")
        q.append({"text": "from the phone\nüñí ✓", "origin": "lap"})
        q.append(None)  # and the recorder reconnects after a dropped stream
        time.sleep(1.6)
        q.append({"text": "after reconnect", "origin": "Air.local"})
        got = self.until(lambda l: l["mac"])
        self.assertEqual([c["preview"] for c in got["laptop"]], ["from the laptop"])

        self.run_cli("pause")
        q.append({"text": "not saved", "origin": "lap"})
        time.sleep(0.4)
        self.run_cli("resume")
        self.assertEqual(len(self.lanes()["laptop"]), 1)

        self.run_cli("clear", "laptop")
        self.assertEqual(self.lanes()["laptop"], [])
        self.run_cli("undo")
        self.assertEqual(len(self.lanes()["laptop"]), 1)


class Window(Base):
    def test_toggle_closes_only_the_window_that_is_open(self):
        self.s.WINDOW = Path(self.tmp.name).resolve() / "satchel-window"
        self.assertFalse(self.s.close_window())
        shutil.copy(shutil.which("sleep"), self.s.WINDOW)
        window = subprocess.Popen([self.s.WINDOW, "30"])
        other = subprocess.Popen(["sleep", "30"])
        self.addCleanup(lambda: (other.kill(), other.wait()))
        time.sleep(0.2)
        self.s.WINDOW.unlink()  # as an update does
        self.assertTrue(self.s.close_window())
        self.assertEqual(window.wait(5), -signal.SIGTERM)
        self.assertIsNone(other.poll())


if __name__ == "__main__":
    unittest.main()
