"""The daily question for a newer release, and its installation from a repository made up here."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from test_tap2term import ME, ORIGIN, Server, t

CODE = Path(t.__file__).read_text(encoding="utf-8")


class GitHub(BaseHTTPRequestHandler):
    answer, asked = (200, {"tag_name": "v9.1"}), 0

    def log_message(self, *a):
        pass

    def do_GET(self):
        type(self).asked += 1
        self.send_response(self.answer[0])
        self.end_headers()
        self.wfile.write(json.dumps(self.answer[1]).encode())


class Repo(unittest.TestCase):
    """A repository with the releases 9.0 and 9.1, a clone that stands at 9.0, and a GitHub that knows 9.1."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"} | {
            f"GIT_{who}_{what}": "t@example.com" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")})
        env.start()
        self.addCleanup(env.stop)
        for key in ("right", "wrong"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.tmp / key)], check=True)
        GitHub.answer, GitHub.asked = (200, {"tag_name": "v9.1"}), 0
        web = ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        self.repo, self.here = self.tmp / "repo", self.tmp / "clone"
        self.known = {"VERSION": "9.0", "RELEASES": f"http://127.0.0.1:{web.server_port}/", "SOURCE": str(self.repo),
                      "RELEASE_KEY": " ".join((self.tmp / "right.pub").read_text().split()[:2])}
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.release("9.0")
        subprocess.run(["git", "clone", "-q", str(self.repo), str(self.here)], check=True)
        self.release("9.1")
        for k, v in (self.known | {"HERE": self.here}).items():
            p = mock.patch.object(t, k, v)
            p.start()
            self.addCleanup(p.stop)
        config = self.tmp / "config.json"
        config.write_text(json.dumps({"allowed_users": [ME], "origins": [ORIGIN], "terminal": "tmux-session", "port": self.free_port()}))
        self.config = config
        p = mock.patch.dict(os.environ, {"TAP2TERM_CONFIG": str(config), "HOME": str(self.tmp)})
        p.start()
        self.addCleanup(p.stop)
        self.updates = t.Updates(True, self.tmp / "memory.json")

    @staticmethod
    def free_port():
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def git(self, *args, at=None):
        return subprocess.run(["git", "-C", str(at or self.repo), *args], check=True, capture_output=True, text=True).stdout.strip()

    def release(self, version, code=CODE, key="right", tag=True):
        for k, v in (self.known | {"VERSION": version}).items():
            code = re.sub(rf"^{k} = .*$", lambda _: f"{k} = {v!r}", code, count=1, flags=re.M)
        (self.repo / "tap2term.py").write_text(code, encoding="utf-8")
        for name in ("page.html", "icon-192.png"):
            shutil.copy(Path(t.__file__).parent / name, self.repo)
        self.git("add", ".")
        self.git("commit", "-q", "-m", version)
        if tag:
            self.sign(version, key)

    def sign(self, version, key="right"):
        self.git("-c", "gpg.format=ssh", "-c", f"user.signingkey={self.tmp / key}", "tag", "-f", "-s", f"v{version}", "-m", f"Tap2Term {version}")

    def ready(self):
        self.updates.look()
        self.assertEqual(self.updates.available(), "9.1")

    def refused(self, why, version="9.1"):
        before = self.git("rev-parse", "HEAD", at=self.here)
        with self.assertRaisesRegex(t.Problem, why):
            self.updates.install(version)
        self.assertEqual(self.git("rev-parse", "HEAD", at=self.here), before)

    def test_asks_once_a_day_and_remembers(self):
        self.assertIsNone(self.updates.available())         # it does not wait for the answer
        for _ in range(100):
            if self.updates.available():
                break
            time.sleep(0.05)
        self.assertEqual(self.updates.available(), "9.1")
        for _ in range(100):
            if self.updates.memory.exists() and self.updates.memory.read_text():
                break
            time.sleep(0.05)
        self.assertEqual(t.Updates(True, self.updates.memory).available(), "9.1")
        self.assertEqual(GitHub.asked, 1)
        self.updates.next = 0
        self.updates.on = False
        self.assertIsNone(self.updates.available())
        self.assertEqual(GitHub.asked, 1)

    def test_only_a_newer_release_counts(self):
        for tag, want in (("v9.0", None), ("v8.9", None), ("v9.0.1", "9.0.1"), ("v10.0", "10.0"), ("9.5", None), ("v9.5-beta", None), (7, None), ("v9.5\n", None)):
            GitHub.answer = 200, {"tag_name": tag}
            self.updates.look()
            self.assertEqual(self.updates.available(), want, tag)
            self.assertEqual(self.updates.latest(), tag in ("v9.0", "v8.9"), tag)     # not when the answer makes no sense
        GitHub.answer = 404, {}
        self.updates.look()
        self.assertIsNone(self.updates.available())

    def test_offline_asks_again_sooner(self):
        with mock.patch.object(t, "RELEASES", f"http://127.0.0.1:{self.free_port()}/"):
            self.updates.look()
        self.assertLess(self.updates.next, time.time() + 3700)

    def test_installs(self):
        self.ready()
        self.updates.install("9.1")
        self.assertEqual(self.git("rev-parse", "HEAD", at=self.here), self.git("rev-parse", "HEAD"))
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", at=self.here), "main")
        self.updates.install("9.1")                         # only the restart was missing

    def test_only_the_version_that_is_out(self):
        self.ready()
        for version in ("9.0", "9.2", None, "--upload-pack=x", 9):
            self.refused("no such update", version)

    def test_needs_the_right_signature(self):
        self.ready()
        self.sign("9.1", "wrong")
        self.refused("not signed")
        self.git("tag", "-f", "-a", "v9.1", "-m", "no signature")
        self.refused("not signed")
        self.git("tag", "-f", "v9.1")
        self.refused("not signed")

    def test_an_old_release_under_a_new_name(self):
        self.ready()
        self.git("update-ref", "refs/tags/v9.1", self.git("rev-parse", "v9.0"))
        self.refused("not signed")

    def test_a_signature_for_something_else(self):
        self.ready()
        tag = self.git("cat-file", "tag", "v9.1").replace(self.git("rev-parse", "HEAD"), self.git("rev-parse", "HEAD~1")) + "\n"
        made = subprocess.run(["git", "-C", str(self.repo), "hash-object", "-t", "tag", "-w", "--stdin"], input=tag, capture_output=True, text=True, check=True)
        self.git("update-ref", "refs/tags/v9.1", made.stdout.strip())
        self.refused("not signed")

    def test_leaves_own_work_alone(self):
        self.ready()
        page = self.here / "page.html"
        page.write_text("mine")
        self.refused("changed t2t's own files")
        self.git("commit", "-qam", "mine", at=self.here)
        self.refused("commits or files of its own")
        self.git("switch", "-qc", "mine", at=self.here)
        self.refused("branch of its own")
        self.assertEqual(page.read_text(), "mine")
        shutil.rmtree(self.here / ".git")
        with self.assertRaisesRegex(t.Problem, "git clone"):
            self.updates.install("9.1")

    def test_a_broken_version_is_taken_back(self):
        self.release("9.1", "import nothing_like_this\n")
        self.ready()
        self.refused("the old one is back")
        self.assertEqual(self.git("status", "--porcelain", at=self.here), "")

    def test_the_running_page_updates_itself(self):
        port = json.loads(self.config.read_text())["port"]
        with open(self.tmp / "log", "w") as log:
            p = subprocess.Popen([sys.executable, "-I", str(self.here / "tap2term.py"), "serve"], stdout=log, stderr=log)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)

        def call(path, body=None):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body and json.dumps(body).encode(),
                                         headers={"Tailscale-User-Login": ME, "Origin": ORIGIN, "X-Tap2Term": "1"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())

        def until(right):
            for _ in range(150):
                try:
                    if right(call("/status")):
                        return
                except (OSError, ValueError):
                    pass
                time.sleep(0.1)
            self.fail((self.tmp / "log").read_text())
        until(lambda s: s["version"] == "9.0" and s["update"] == "9.1")
        self.assertEqual(call("/update", {"version": "9.1"}), {"ok": True})
        until(lambda s: s["version"] == "9.1" and s["update"] is None)
        self.assertIsNone(p.poll())                         # still the same process


class Switched(Server):
    def test_off(self):
        self.assertIsNone(self.call("/status")[1]["update"])
        self.assertFalse(self.call("/status")[1]["latest"])
        code, body = self.call("/update", {"version": "9.9"})
        self.assertEqual((code, body["error"]), (500, "there is no such update"))
        self.assertIn('updates must be true or false', t.config_problems({"allowed_users": [ME], "origins": [ORIGIN], "updates": "no"}))
        self.assertEqual(self.call("/update", {"version": "9.9"}, Origin="https://evil.example")[0], 403)


if __name__ == "__main__":
    unittest.main()
