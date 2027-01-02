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
if 'list' in sys.argv:
    print('[{{"account": "x@example.com", "status": "ACTIVE"}}]')
    sys.exit()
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
    if not os.path.exists(sys.argv[0] + '.ok'):
        sys.exit("aws: [ERROR]: Your session has expired.")
    sys.exit(print('{{"Arn": "arn:aws:iam::123456789012:user/me"}}'))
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
        self.assertEqual(self.call("/login/aws", {})[1]["link"], "https://eu-central-1.signin.aws.amazon.com/v1/authorize?a=1&b=2")
        code = "c3RhdGU9" + "aB+/" * 1000 + "=="        # base64, and long
        self.assertEqual(self.call("/login/aws/code", {"code": code}), (200, {"account": "AWS profile work"}))
        d = self.checked()
        self.assertTrue(d["up"])
        self.assertEqual([a["name"] for a in d["accounts"]], ["user/me 123456789012"])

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


FAKE_GH = f"""#!{sys.executable}
import json, os, sys, time
ok = sys.argv[0] + '.ok'
names = open(ok).read().split() if os.path.exists(ok) else []       # the first one is active
if 'status' in sys.argv:
    print(json.dumps({{'hosts': {{'github.com': [{{'login': n, 'active': n == names[0]}} for n in names]}}}}))
    sys.exit(0 if names or '--json' in sys.argv else 1)
if 'switch' in sys.argv or 'logout' in sys.argv:
    names.remove(sys.argv[-1])
    open(ok, 'w').write(' '.join([sys.argv[-1]] * ('switch' in sys.argv) + names))
    sys.exit()
open(sys.argv[0] + '.args', 'w').write(' '.join(sys.argv[1:]))
print('! First copy your one-time code: AB12-CD34', flush=True)
print('Open this URL to continue in your web browser: https://github.com/login/device', flush=True)
while not os.path.exists(sys.argv[0] + '.approve'):
    time.sleep(0.05)
os.rename(sys.argv[0] + '.approve', sys.argv[0] + '.ok')
"""
FAKE_SUPABASE = f"""#!{sys.executable}
import os, sys
if 'list' in sys.argv:
    sys.exit(print('[{{"id": "a", "name": "One"}}, {{"id": "b", "name": "Two"}}]') if os.path.exists(sys.argv[0] + '.ok') else 1)
if not sys.stdin.isatty():
    sys.exit('Cannot use automatic login flow inside non-TTY environments.')
print('Here is your login link, open it in the browser https://supabase.com/dashboard/cli/login?session_id=a&public_key=b\\n', flush=True)
for _ in range(3):
    if sys.stdin.readline().strip() == '600dc0de':
        sys.exit(open(sys.argv[0] + '.ok', 'w').close())
    print('Error status 404: ', flush=True)
sys.exit(1)
"""
FAKE_EAS = f"""#!{sys.executable}
import http.server, os, socketserver, sys
if 'whoami' in sys.argv:
    sys.exit(print('octo-expo') if os.path.exists(sys.argv[0] + '.ok') else 1)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/auth/callback?code=good&state=abc':
            open(sys.argv[0] + '.ok', 'w')
        self.send_response(302)
        self.end_headers()
    def log_message(self, *a):
        pass
s = socketserver.TCPServer(('localhost', 0), H)       # HTTPServer looks up the computer's name, slow on a Mac
print(f'visit this link to log in: https://expo.dev/login?client_id=x&redirect_uri=http://localhost:{{s.server_address[1]}}/auth/callback&state=abc', flush=True)
s.handle_request()
sys.exit(0 if os.path.exists(sys.argv[0] + '.ok') else 'Error: State mismatch.')
"""


class OtherLogins(Server):
    def add(self, tool, fake, button):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / tool
        path.write_text(fake)
        path.chmod(0o755)
        env = mock.patch.dict(os.environ, {"PATH": f"{tmp.name}{os.pathsep}{os.environ['PATH']}"})
        env.start()
        self.addCleanup(env.stop)
        kind = t.login_kind(button)
        self.app.buttons["x"] = button = {"id": "x"} | button
        self.app.checks["x"] = t.LoginCheck(kind, button[kind])
        self.app.cfg["buttons"].append(button)
        self.addCleanup(lambda: [x.cancel() for x in self.app.logins.values()])
        return path

    def state(self):
        return self.call("/status")[1]["buttons"][-1]

    def approve(self, gh, who):
        Path(f"{gh}.new").write_text(who)
        os.rename(f"{gh}.new", f"{gh}.approve")
        self.app.logins["x"].reader.join(10)
        return self.state()

    def test_github_shows_a_code_and_ends_by_itself(self):
        gh = self.add("gh", FAKE_GH, {"github_login": "octocat", "scopes": "project,workflow"})
        d = self.call("/login/x", {})[1]
        self.assertEqual((d["link"], d["device"]), ("https://github.com/login/device?user_code=AB12-CD34", "AB12-CD34"))
        self.assertTrue(Path(f"{gh}.args").read_text().endswith("--scopes project,workflow"))
        self.assertEqual((self.state()["device"], self.state()["waits"]), ("AB12-CD34", True))
        self.assertEqual(self.call("/login/x/code", {"code": "4/good-code_123"})[0], 400)
        d = self.approve(gh, "octocat")
        self.assertEqual((d["link"], d["result"]), (None, "ok"))
        self.app.checks["x"].thread.join(10)
        self.assertTrue(self.state()["up"])

    def test_another_account_is_reported(self):
        gh = self.add("gh", FAKE_GH, {"github_login": "octocat"})
        self.call("/login/x", {})
        self.assertEqual(self.approve(gh, "octocat-2")["result"], "that is another account than octocat")
        self.assertEqual(self.names(), [("octocat-2", True)])       # the button shows who is in use

    def names(self):
        self.app.checks["x"].thread.join(10)
        return [(a["name"], a["active"]) for a in self.state()["accounts"]]

    def test_switch_and_log_out_one_account(self):
        gh = self.add("gh", FAKE_GH, {"github_login": "octocat"})
        Path(f"{gh}.ok").write_text("octocat work")
        self.state()
        self.assertEqual(self.names(), [("octocat", True), ("work", False)])
        self.assertEqual(self.call("/login/x/switch", {"code": "work"})[0], 200)
        self.assertEqual(self.names(), [("work", True), ("octocat", False)])
        for bad in ("other", "--help", None):
            self.assertEqual(self.call("/login/x/logout", {"code": bad})[0], 409)
        self.assertEqual(self.call("/login/x/logout", {"code": "work"})[0], 200)
        self.assertEqual(self.names(), [("octocat", True)])
        self.assertEqual(self.call("/login/x/manage", {})[0], 404)
        self.assertEqual(self.call("/login/api/logout", {})[0], 404)

    def test_log_in_with_another_account(self):
        gh = self.add("gh", FAKE_GH, {"github_login": "octocat"})
        self.call("/login/x", {"way": "other"})
        d = self.approve(gh, "octocat-2")
        self.assertEqual((d["result"], d["account"]), ("ok", "octocat-2"))

    def test_stripe_accounts(self):
        shown = '{"account_id": "acct_1", "mode": "live", "authorized_accounts": [' \
                '{"id": "acct_1", "name": "One", "modes": ["live", "test"]}, {"id": "acct_2", "name": "Two", "modes": ["live"]}]}'
        self.assertEqual([(a["id"], a["name"], a["active"]) for a in t.stripe_accounts(shown)],
                         [("acct_1:live", "One", True), ("acct_1", "One (test)", False), ("acct_2:live", "Two", False)])

    def test_stripe_switches_with_live(self):
        self.add("stripe", "", {"stripe_login": "default"})
        self.app.checks["x"].found = [{"id": "acct_2:live", "name": "Two", "active": False}]
        with mock.patch.object(t, "run") as run:
            self.call("/login/x/switch", {"code": "acct_2:live"})
        self.assertIn(["stripe", "switch", "context", "acct_2", "-p", "default", "--live"], [c.args[0] for c in run.call_args_list])

    def test_expo_takes_the_address_of_the_page_that_did_not_load(self):
        self.add("eas", FAKE_EAS, {"expo_login": "octo-expo"})
        self.call("/login/x", {})
        for bad in ("https://evil.example/auth/callback?code=good", "http://localhost:22/other?code=good12345"):
            self.assertEqual(self.call("/login/x/code", {"code": bad})[0], 400)
        # the port in the pasted address does not count
        self.assertEqual(self.call("/login/x/code", {"code": "http://localhost:1/auth/callback?code=good&state=abc"}),
                         (200, {"account": "octo-expo"}))

    def test_supabase_gets_a_terminal(self):
        self.add("supabase", FAKE_SUPABASE, {"supabase_login": "supabase"})
        code, body = self.call("/login/x", {})
        self.assertEqual((code, body["link"]), (201, "https://supabase.com/dashboard/cli/login?session_id=a&public_key=b"))
        self.assertEqual(self.call("/login/x/code", {"code": "not a code"})[0], 400)
        self.assertEqual(self.call("/login/x/code", {"code": "600dc0de"}), (200, {"account": "Supabase profile supabase"}))
        self.assertIsNone(self.app.logins["x"].keyboard)
        self.assertEqual([a["name"] for a in t.accounts("supabase_login", "supabase")], ["One, Two"])

    def test_supabase_with_a_wrong_code(self):
        self.add("supabase", FAKE_SUPABASE, {"supabase_login": "supabase"})
        self.call("/login/x", {})
        self.assertEqual(self.call("/login/x/code", {"code": "bad0c0de"}), (500, {"error": "supabase refused the login"}))
        self.assertRaises(t.Problem, t.accounts, "supabase_login", "supabase")

    def test_expo_with_a_wrong_address(self):
        self.add("eas", FAKE_EAS, {"expo_login": "octo-expo"})
        self.call("/login/x", {})
        self.assertEqual(self.call("/login/x/code", {"code": "http://localhost:1/auth/callback?code=bad&state=abc"}),
                         (500, {"error": "State mismatch."}))

    def test_config(self):
        good = {"allowed_users": [ME], "origins": ["https://x"]}
        for kind in t.LOGINS:
            button = {"id": "x", kind: ME}
            self.assertEqual(t.config_problems(good | {"buttons": [button]}), [], kind)
            self.assertTrue(t.config_problems(good | {"buttons": [button | {"scopes": "--x"}]}), kind)
            self.assertTrue(t.config_problems(good | {"buttons": [{"id": "x", kind: "-x"}]}), kind)


class Setup(unittest.TestCase):
    def ask(self, *answers, buttons=(), installed=("gcloud", "aws")):
        with mock.patch.object(t.shutil, "which", lambda x: x if x in installed else None), \
                mock.patch("builtins.input", side_effect=answers), mock.patch("builtins.print"):
            return t.ask_logins(list(buttons))

    def test_setup_asks_which_services(self):
        gcloud = {"id": "gcloud", "label": "gcloud", "gcloud_login": ME}
        aws = {"id": "aws", "label": "AWS", "aws_login": "default"}
        self.assertEqual(self.ask("me", ME, "", "default"), [gcloud, aws])
        self.assertEqual(self.ask("", "", ""), [])
        self.assertEqual(self.ask("", "default", buttons=[gcloud]), [aws])
        self.assertEqual(self.ask(installed=()), [])
        self.assertEqual(self.ask(ME, "", "", buttons=[{"id": "gcloud"}])[0]["id"], "gcloud-login")
