"""The gcloud and AWS login buttons, against stand-ins for gcloud and aws."""
import os
import sys
import tempfile
import unittest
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
        self.app.checks["gc"] = t.LoginCheck("gcloud_login", ME)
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


FAKE_AWS = f"""#!{sys.executable}
import sys
import os
if 'get-caller-identity' in sys.argv:
    sys.exit(0 if os.path.exists(sys.argv[0] + '.ok') else "aws: [ERROR]: Your session has expired.")
assert sys.argv[1:] == ['login', '--remote', '--profile', 'work']
print('Please visit the following URL:\\n\\nhttps://eu-central-1.signin.aws.amazon.com/v1/authorize?a=1&b=2\\n')
code = input('Enter the authorization code displayed in your browser: ')
if code.startswith('other'):
    input('Profile work is already configured to use session a. Do you want to overwrite it to use b instead? (y/n): ')
if not code.startswith('c3RhdGU9'):
    sys.exit('aws: [ERROR]: Failed to decode the verification code.')
open(sys.argv[0] + '.ok', 'w')
"""


class AwsLogin(Server):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        aws = Path(tmp.name) / "aws"
        aws.write_text(FAKE_AWS)
        aws.chmod(0o755)
        path = mock.patch.dict(os.environ, {"PATH": f"{tmp.name}{os.pathsep}{os.environ['PATH']}"})
        path.start()
        self.addCleanup(path.stop)
        button = {"id": "aws", "label": "Amazon SES", "aws_login": "work"}
        self.app.buttons["aws"] = button
        self.app.checks["aws"] = t.LoginCheck("aws_login", "work")
        self.app.cfg["buttons"].append(button)
        self.addCleanup(lambda: [x.cancel() for x in self.app.logins.values()])

    def checked(self):
        self.call("/status")
        self.app.checks["aws"].thread.join(10)
        return self.call("/status")[1]["buttons"][-1]

    def test_login(self):
        d = self.checked()
        self.assertEqual((d["login"], d["site"], d["up"]), ("AWS profile work", "AWS", False))
        self.assertEqual(self.call("/login/aws", {}),
                         (201, {"link": "https://eu-central-1.signin.aws.amazon.com/v1/authorize?a=1&b=2"}))
        code = "c3RhdGU9" + "aB+/" * 1000 + "=="        # base64, and long
        self.assertEqual(self.call("/login/aws/code", {"code": code}), (200, {"account": "AWS profile work"}))
        self.assertTrue(self.checked()["up"])

    def test_refused(self):
        for code, why in (("bad-code-123", "Failed to decode the verification code."),
                          ("other-code-123", "that is another AWS login than this profile uses")):
            self.call("/login/aws", {})
            self.assertEqual(self.call("/login/aws/code", {"code": code}), (500, {"error": why}))
        self.assertEqual(self.call("/button/aws", {})[0], 404)

    def test_config(self):
        good = {"allowed_users": [ME], "origins": ["https://x"]}
        button = {"id": "a", "aws_login": "default"}
        self.assertEqual(t.config_problems(good | {"buttons": [button]}), [])
        for bad in ({"aws_login": "--debug"}, {"aws_login": "a b"}, {"aws_login": None}, {"gcloud_login": ME}):
            self.assertTrue(t.config_problems(good | {"buttons": [button | bad]}), bad)


class Setup(unittest.TestCase):
    def ask(self, *answers, buttons=(), installed=("gcloud", "aws")):
        with mock.patch.object(t.shutil, "which", lambda x: x if x in installed else None), \
                mock.patch("builtins.input", side_effect=answers), mock.patch("builtins.print"):
            return t.ask_logins(list(buttons))

    def test_setup_asks_which_services(self):
        gcloud = {"id": "gcloud", "label": "gcloud", "gcloud_login": ME}
        aws = {"id": "aws", "label": "AWS", "aws_login": "default"}
        self.assertEqual(self.ask("me", ME, "default"), [gcloud, aws])
        self.assertEqual(self.ask("", ""), [])
        self.assertEqual(self.ask("default", buttons=[gcloud]), [aws])
        self.assertEqual(self.ask(installed=()), [])
        self.assertEqual(self.ask(ME, "", buttons=[{"id": "gcloud"}])[0]["id"], "gcloud-login")
