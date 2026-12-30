"""python3 -m unittest discover tests"""
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tap2term as t

ME, ORIGIN = "me@example.com", "https://box.example.ts.net:8443"
LINK = "https://claude.ai/code/session_ABC123"


class FakeTerminal:
    def __init__(self, screen=f"/remote-control is active {LINK}"):
        self.text, self.opened, self.closed, self.typed = screen, [], [], []

    def open(self, folder, name, command):
        self.opened.append((folder, name, command))
        return "p1"

    def screen(self, target):
        return self.text

    def type(self, target, text):
        self.typed.append(text)

    def key(self, target, name):
        self.typed.append(f"<{name}>")

    def close(self, target):
        self.closed.append(target)

    def sync_title(self, target, last):
        return last


class Server(unittest.TestCase):
    """A running page with one button, and `call` to use it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "home"
        (self.root / "code" / "app").mkdir(parents=True)
        (self.root / ".ssh").mkdir()
        (self.root / "out").symlink_to("/")
        self.ran = self.root / "ran"
        cfg = t.DEFAULTS | {
            "root": str(self.root), "start_dir": str(self.root / "code"), "claude": sys.executable,
            "allowed_users": [ME], "origins": [ORIGIN], "updates": False,
            "favorites": [{"label": "App", "path": str(self.root / "code/app")}, {"label": "Gone", "path": "/nope"}],
            "buttons": [{"id": "api", "label": "Restart API", "command": [sys.executable, "-c", f"open({str(self.ran)!r}, 'w')"]}]}
        self.term = FakeTerminal()
        self.app = t.App(cfg, self.term)
        self.app.attached.place = self.root / ".state/attached"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), t.handler(self.app))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        quiet = mock.patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)

    def call(self, path, body=None, **headers):
        base = {"Tailscale-User-Login": ME}
        if body is not None:
            base |= {"Origin": ORIGIN, "X-Tap2Term": "1"}
        base |= {k.replace("_", "-"): v for k, v in headers.items()}
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}",
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={k: v for k, v in base.items() if v})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                raw, code = r.read(), r.status
        except urllib.error.HTTPError as e:
            raw, code = e.read(), e.code
        return code, json.loads(raw) if raw[:1] == b"{" else raw


class Web(Server):
    def test_only_allowed_users_get_anything(self):
        for who in ("", "other@example.com"):
            for path in ("/", "/status", "/dirs", "/icon-192.png"):
                self.assertEqual(self.call(path, Tailscale_User_Login=who)[0], 403)
            self.assertEqual(self.call("/session", {"path": "code"}, Tailscale_User_Login=who)[0], 403)
        self.assertEqual(self.term.opened, [])

    def test_a_faked_user_from_another_machine_is_refused(self):
        self.assertIsNone(self.app.user("100.64.0.9", {"Tailscale-User-Login": ME}))

    def test_other_websites_cannot_post(self):
        self.assertEqual(self.call("/session", {"path": "code"}, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("/session", {"path": "code"}, Origin="")[0], 403)
        self.assertEqual(self.call("/session", {"path": "code"}, X_Tap2Term="")[0], 403)
        self.assertEqual(self.term.opened, [])

    def test_starts_a_session(self):
        code, body = self.call("/session", {"path": "code/app"})
        self.assertEqual((code, body["url"]), (201, LINK))
        folder, name, command = self.term.opened[0]
        self.assertEqual(folder, self.root / "code/app")
        self.assertRegex(name, r"^app \d\d:\d\d$")
        self.assertIn("--remote-control", command)
        self.assertNotIn("permission", command)
        self.assertEqual(self.call("/session", {"path": "code/app"})[0], 429)

    def test_folders_stay_inside_root(self):
        for bad in ("../..", "/../..", ".ssh", "out", "out/etc", "code/../.ssh", "nope", "a\0b", None, 5):
            self.assertIsNone(self.app.folders.get(bad), bad)
            self.assertEqual(self.call("/session", {"path": bad})[0], 404)
        self.assertEqual(self.call("/dirs?path=")[1]["dirs"], ["code"])
        self.assertEqual(self.term.opened, [])

    def test_find(self):
        for d in ("code/app/web/Dashboard", "code/dash", "code/app/node_modules/dash", "code/app/.git/dash", "code/app/a/b/c/dash-deep"):
            (self.root / d).mkdir(parents=True)
        (self.root / "code/app/dash.txt").write_text("")
        (self.root / "code/app/dash-link").symlink_to("/")
        self.assertEqual(self.call("/find?path=code&text=DASH")[1], {"dirs": ["app/web/Dashboard", "app/a/b/c/dash-deep"], "more": False})
        self.assertEqual(self.call("/find?path=code&text=%20")[1]["dirs"], [])
        for bad in ("..", ".ssh", "out"):
            self.assertEqual(self.call(f"/find?path={bad}&text=a")[0], 404)
        with mock.patch.object(t, "FIND_MOST", 1):
            self.assertEqual(self.call("/find?path=code&text=dash")[1], {"dirs": ["app/web/Dashboard"], "more": True})
        with mock.patch.object(t, "FIND_S", -1):
            self.assertEqual(self.call("/find?path=code&text=dash")[1], {"dirs": [], "more": True})

    def test_mkdir(self):
        self.assertEqual(self.call("/mkdir", {"path": "code", "name": "new one"})[1], {"path": "code/new one"})
        for bad in ("../x", ".hidden", "", "a/b", None):
            self.assertEqual(self.call("/mkdir", {"path": "code", "name": bad})[0], 400)
        self.assertEqual(self.call("/mkdir", {"path": "code", "name": "app"})[0], 409)

    def test_buttons_run_only_what_the_config_says(self):
        self.assertEqual(self.call("/button/rm", {})[0], 404)
        self.assertFalse(self.ran.exists())
        self.assertEqual(self.call("/button/api", {"command": ["false"]})[0], 200)
        self.assertTrue(self.ran.exists())
        self.assertEqual(self.call("/button/api", {})[0], 429)

    def test_status(self):
        d = self.call("/status")[1]
        self.assertEqual(d["favorites"], [{"label": "App", "path": "code/app"}])
        self.assertEqual((d["start_dir"], d["buttons"][0]["up"]), ("code", None))
        self.assertNotIn("command", d["buttons"][0])

    def test_a_session_without_a_link_is_closed_and_explained(self):
        for screen, words in (("Opus · Login expired", "/login"),
                              ("hi\n" + "─" * 20 + "\n\n  Claude in Chrome extension detected\n  ...\n  enter to confirm", "Chrome extension detected")):
            term = FakeTerminal(screen)
            with self.assertRaisesRegex(t.Problem, words):
                t.start_session(self.app.cfg, self.root, term)
            self.assertEqual(term.closed, ["p1"])


class AskingTerminal(FakeTerminal):
    """Claude asks whether to trust the folder; "No, exit" is selected first. The question stays in the scrollback."""

    def __init__(self):
        super().__init__("")
        self.keys = []

    def screen(self, target):
        yes = "Down" in self.keys
        asked = f"~ ❯ claude\n Trust this folder?\n /x\n {' ❯'[not yes]} No, exit\n {' ❯'[yes]} Yes, I trust this folder\n enter to confirm · esc to cancel\n"
        return asked + (f"active {LINK}" if self.keys == ["Down", "Enter"] else "")

    def key(self, target, name):
        self.keys.append(name)


class Trust(Server):
    def setUp(self):
        super().setUp()
        self.app.terminal = self.term = AskingTerminal()

    def test_the_phone_is_asked_first(self):
        code, d = self.call("/session", {"path": "code"})
        self.assertEqual((code, d["untrusted"], self.term.keys, self.term.closed), (409, True, [], ["p1"]))
        self.assertEqual(self.call("/session", {"path": "code", "trust": "yes"})[0], 409)
        code, d = self.call("/session", {"path": "code", "trust": True})
        self.assertEqual((code, d["url"], self.term.keys), (201, LINK, ["Down", "Enter"]))

    def test_the_config_can_always_trust(self):
        self.app.cfg["trust_folders"] = True
        self.assertEqual(self.call("/session", {"path": "code"})[0], 201)


class Config(unittest.TestCase):
    good = {"allowed_users": [ME], "origins": [ORIGIN]}

    def test_example_is_valid(self):
        example = json.loads((Path(t.HERE) / "config.example.json").read_text())
        self.assertEqual(t.config_problems(example), [])

    def test_problems(self):
        self.assertEqual(t.config_problems(self.good), [])
        for bad in ({}, {"allowed_users": []}, {"bind": "0.0.0.0"}, {"auth": "proxy"}, {"terminal": "screen"}, {"typo": 1},
                    {"buttons": [{"id": "x", "command": "rm -rf /"}]}, {"buttons": [{"id": "../x", "command": ["a"]}]}):
            self.assertTrue(t.config_problems(self.good | bad if bad else {}), bad)

    def test_permissions_reach_claude(self):
        cfg = t.DEFAULTS | {"claude": sys.executable, "permissions": "manual"}
        self.assertTrue(t.claude_command(cfg, "a b").endswith("--remote-control 'a b' --permission-mode manual"))

    def test_titles(self):
        for raw, want in (("✳ Fix the login", "Fix the login"), ("✳ Claude Code", ""), ("◐ Oh> Do it", "Oh> Do it")):
            self.assertEqual(t.clean_title(raw), want)


if __name__ == "__main__":
    unittest.main()
