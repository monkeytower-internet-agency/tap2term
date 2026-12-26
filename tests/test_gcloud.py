"""The gcloud login button, against a stand-in for gcloud."""
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tap2term import ME, Server, t

FAKE = f"""#!{sys.executable}
import sys
import os
if 'print-access-token' in sys.argv:
    sys.exit(0 if os.path.exists(sys.argv[0] + '.ok') else 'ERROR: Reauthentication failed.')
open(sys.argv[0] + '.args', 'w').write(' '.join(sys.argv[1:]))
print('Go to the following link:\\n\\n    https://accounts.google.com/o/oauth2/auth?a=1&b=2\\n')
print('Once finished, enter the verification code: ', end='', flush=True)
if input() != '4/good-code_123':
    sys.exit('ERROR: (gcloud.auth.login) Bad code.')
open(sys.argv[0] + '.ok', 'w')
"""


class Login(Server):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.gcloud = Path(tmp.name) / "gcloud"
        self.gcloud.write_text(FAKE)
        self.gcloud.chmod(0o755)
        path = mock.patch.dict(os.environ, {"PATH": f"{tmp.name}{os.pathsep}{os.environ['PATH']}"})
        path.start()
        self.addCleanup(path.stop)
        button = {"id": "gc", "label": "gcloud", "gcloud_login": ME}
        self.app.buttons["gc"] = button
        self.app.checks["gc"] = t.LoginCheck(ME)
        self.app.cfg["buttons"].append(button)
        self.addCleanup(lambda: [x.cancel() for x in self.app.logins.values()])

    def state(self):
        return self.call("/status")[1]["buttons"][-1]

    def test_login(self):
        self.assertEqual((self.state()["login"], self.state()["link"]), (ME, None))
        code, body = self.call("/login/gc", {})
        self.assertEqual((code, body["link"]), (201, "https://accounts.google.com/o/oauth2/auth?a=1&b=2"))
        self.assertEqual(self.state()["link"], body["link"])
        self.assertTrue(Path(f"{self.gcloud}.args").read_text().startswith(f"auth login {ME} "))
        self.assertEqual(self.call("/login/gc/code", {"code": " 4/good-code_123\n"}), (200, {"account": ME}))
        self.assertIsNone(self.state()["link"])
        self.assertEqual(self.call("/login/gc/code", {"code": "4/good-code_123"})[0], 409)

    def checked(self):
        self.state()
        self.app.checks["gc"].thread.join(10)
        return self.state()

    def test_the_dot_says_whether_the_account_is_logged_in(self):
        self.assertIsNone(self.app.checks["gc"].up)
        d = self.checked()
        self.assertEqual((d["up"], d["checking"]), (False, False))
        self.call("/login/gc", {})
        self.call("/login/gc/code", {"code": "4/good-code_123"})
        self.assertTrue(self.checked()["up"])

    def test_the_login_is_checked_when_the_page_opens_not_on_every_poll(self):
        self.checked()
        check = self.app.checks["gc"]
        with mock.patch.object(check, "start") as start:
            self.state()
            start.assert_not_called()
            check.asked -= t.PAGE_AWAY_S + 1        # the phone was away
            self.state()
            start.assert_called_once()
            check.checked -= t.LOGIN_FRESH_S + 1    # open for a long time
            self.state()
            self.assertEqual(start.call_count, 2)

    def test_a_wrong_code_says_why_and_ends_the_login(self):
        self.call("/login/gc", {})
        self.assertEqual(self.call("/login/gc/code", {"code": "4/other-code"}), (500, {"error": "Bad code."}))
        self.assertIsNone(self.state()["link"])
        self.assertEqual(self.call("/login/gc", {})[0], 201)

    def test_text_that_is_no_code_keeps_the_login_open(self):
        self.call("/login/gc", {})
        for bad in ("", "short", "4/good\ncode_123", None, 5):
            self.assertEqual(self.call("/login/gc/code", {"code": bad})[0], 400)
        self.assertIsNotNone(self.state()["link"])

    def test_cancel_and_restart_leave_no_process(self):
        self.call("/login/gc", {})
        first = self.app.logins["gc"].proc
        self.call("/login/gc", {})
        self.assertIsNotNone(first.poll())
        second = self.app.logins["gc"].proc
        self.assertEqual(self.call("/login/gc/cancel", {})[0], 200)
        self.assertIsNotNone(second.poll())

    def test_only_login_buttons(self):
        self.assertEqual(self.call("/login/api", {})[0], 404)
        self.assertEqual(self.call("/login/gc/rm", {})[0], 404)
        self.assertEqual(self.call("/button/gc", {})[0], 404)
        self.assertEqual(self.call("/login/gc", {}, Tailscale_User_Login="other@example.com")[0], 403)
        self.assertEqual(self.call("/login/gc", {}, Origin="https://evil.example")[0], 403)

    def test_gcloud_that_shows_no_link(self):
        self.gcloud.write_text(f"#!{sys.executable}\nraise SystemExit('ERROR: (gcloud.auth.login) No network.')\n")
        self.assertEqual(self.call("/login/gc", {}), (500, {"error": "No network."}))

    def test_config(self):
        good = {"allowed_users": [ME], "origins": ["https://x"]}
        button = {"id": "g", "gcloud_login": ME}
        self.assertEqual(t.config_problems(good | {"buttons": [button]}), [])
        for bad in ({"gcloud_login": "--x@y"}, {"gcloud_login": "me"}, {"gcloud_login": None}, {"command": ["a"]}):
            self.assertTrue(t.config_problems(good | {"buttons": [button | bad]}), bad)
