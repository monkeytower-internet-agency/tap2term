"""Detection and restart, with real processes."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tap2term as t

SERVER = """import http.server, os, sys
open('starts', 'a').write('x')
http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), http.server.BaseHTTPRequestHandler).serve_forever()
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Servers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve() / "shop"
        self.dir.mkdir()
        (self.dir / "vite").write_text(SERVER)
        self.port = free_port()
        self.command = [os.path.realpath(sys.executable), "vite", str(self.port)]
        env = mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp.name, "SHELL": shutil.which("bash")})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.kill)

    def kill(self):
        ps = t.Processes()
        for pid, args in ps.args.items():
            if args.endswith(f"vite {self.port}"):
                os.kill(pid, 9)
        time.sleep(0.2)

    def run_by_hand(self):
        child = subprocess.Popen(self.command, cwd=self.dir, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (child.kill(), child.wait()))
        for _ in range(100):
            if t.port_open(self.port):
                return child
            time.sleep(0.1)
        self.fail("test server did not start")

    @property
    def server(self):
        return {"dir": str(self.dir), "command": self.command, "port": self.port}

    def test_found_and_restarted(self):
        child = self.run_by_hand()
        with mock.patch.object(t.Processes, "top", lambda self, pid: (pid, True)):   # the test runner is its parent
            found = [x for x in t.detect() if x["port"] == self.port]
            self.assertEqual(found[0]["button"], {"id": "vite-shop", "label": "Restart Vite · shop", "server": self.server})
            t.restart_server("x", self.server)
        self.assertIsNotNone(child.wait(5))
        self.assertTrue(t.port_open(self.port))
        self.assertEqual((self.dir / "starts").read_text(), "xx")

    def test_started_when_it_is_down(self):
        t.restart_server("x", self.server)
        self.assertTrue(t.port_open(self.port))
        t.restart_server("x", self.server)      # and it recognises its own work
        self.assertEqual((self.dir / "starts").read_text(), "xx")

    def test_another_program_on_the_port_is_left_alone(self):
        child = self.run_by_hand()
        with self.assertRaisesRegex(t.Problem, "left alone"):
            t.restart_server("x", self.server | {"command": ["npm", "run", "dev"]})
        self.assertIsNone(child.poll())

    def test_a_failed_start_says_why(self):
        (self.dir / "vite").write_text("raise SystemExit('no such config')")
        with self.assertRaisesRegex(t.Problem, "no such config"):
            t.restart_server("x", self.server)


class Chains(unittest.TestCase):
    def ps(self, *rows):
        p = t.Processes.__new__(t.Processes)
        p.parent, p.args = {r[0]: r[1] for r in rows}, {r[0]: r[2] for r in rows}
        return p

    def test_what_somebody_started(self):
        npm = ((9, 8, "node /app/node_modules/.bin/vite"), (8, 7, "sh -c vite"), (7, 6, "npm run dev"))
        self.assertEqual(self.ps(*npm, (6, 5, "-zsh"), (5, 1, "tmux new")).top(9), (7, True))
        self.assertEqual(self.ps(*npm, (6, 5, "/bin/zsh -c eval 'npm run dev'"), (5, 1, "claude")).top(9), (7, True))
        self.assertEqual(self.ps(*npm, (6, 1, "/usr/lib/systemd/systemd --user")).top(9), (7, False))
        self.assertEqual(self.ps(*npm, (6, 5, "/bin/bash /home/me/run-dev.sh"), (5, 1, "/usr/lib/systemd/systemd --user")).top(9), (7, False))

    def test_a_server_we_restarted_is_nobodys_service(self):
        ours = self.ps((9, 8, "node vite"), (8, 7, "npm run dev"), (7, 1, "python3 -I /x/tap2term.py serve"))
        self.assertEqual(ours.top(9), (8, True))

    def test_the_terminals_own_service_is_never_offered(self):
        ps = self.ps((9, 2, "node vite"), (2, 1, "systemd --user"), (5, 2, "herdr server"))
        with mock.patch.object(t.Path, "read_text", return_value="0::/user.slice/user@1000.service/app.slice/herdr.service\n"):
            with mock.patch.object(t, "run", return_value="5\n"):
                self.assertIsNone(t.systemd_unit(ps, 9))
            with mock.patch.object(t, "run", return_value="9\n"):
                self.assertEqual(t.systemd_unit(ps, 9), "herdr.service")

    def test_names(self):
        kind = lambda s: next((n for rule, n in t.KINDS if rule.search(s)), None)
        for words, want in (("node /a/node_modules/.bin/vite --port 1", "Vite"), ("/v/bin/uvicorn app.main:app", "Uvicorn"),
                            ("python manage.py runserver", "Django"), ("next-server (v15)", "Next.js"),
                            ("node /home/me/invite/server.js", None), ("claude", None)):
            self.assertEqual(kind(words), want, words)

    def test_mac_python_keeps_its_virtual_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            fw, app = Path(tmp, "Python.framework/Versions/3.9"), Path(tmp, "code/api")
            for f in (fw / "bin/python3.9", app / ".venv/bin/python", app / ".venv/bin/uvicorn", Path(tmp, "other/server.py")):
                f.parent.mkdir(parents=True, exist_ok=True)
                f.touch()
            started, venv = f"{fw}/Resources/Python.app/Contents/MacOS/Python", str(app / ".venv/bin/python")
            uvicorn = str(app / ".venv/bin/uvicorn")
            self.assertEqual(t.mac_python([started, uvicorn, "main:app"], "/"), [venv, uvicorn, "main:app"])
            self.assertEqual(t.mac_python([started, "-m", "uvicorn"], str(app)), [venv, "-m", "uvicorn"])
            self.assertEqual(t.mac_python([started, "server.py"], f"{tmp}/other"), [str(fw / "bin/python3.9"), "server.py"])

    def test_databases_get_no_button(self):
        rows = "web\tnginx\t0.0.0.0:80->80/tcp\ndb\tpostgres:16\t0.0.0.0:5432->5432/tcp\njob\tapp\t\n"
        with mock.patch.object(t, "run", return_value=rows):
            self.assertEqual(t.containers(), [("web", "80")])


if __name__ == "__main__":
    unittest.main()
