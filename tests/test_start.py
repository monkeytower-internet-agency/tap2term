"""Starting with a chosen model and a first prompt."""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

from test_tap2term import LINK, ME, ORIGIN, FakeTerminal, Server, t


class Reading(FakeTerminal):
    """Does what the shell would do, with a Claude that writes down its words."""

    def open(self, folder, name, command):
        super().open(folder, name, command)
        self.words = json.loads(subprocess.run(command, shell=True, capture_output=True, text=True, check=True).stdout)
        return "p1"


class Start(Server):
    def setUp(self):
        super().setUp()
        self.notes = self.root / "tmp"
        self.notes.mkdir()
        own = mock.patch.object(tempfile, "tempdir", str(self.notes))
        own.start()
        self.addCleanup(own.stop)
        claude = self.root / "claude"
        claude.write_text(f"#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n")
        claude.chmod(0o755)
        self.app.cfg["claude"] = str(claude)
        self.app.terminal = self.term = Reading()

    def start(self, **more):
        self.app.last.clear()
        return self.call("/session", {"path": "code/app"} | more)

    def test_model_and_effort(self):
        self.app.cfg["claude_args"] = ["--model", "sonnet"]
        for model, want in (("Oh", ["--model", "opus", "--effort", "high"]), ("Sx", ["--model", "sonnet", "--effort", "xhigh"]),
                            ("Fu", ["--model", "fable", "--effort", "max"]), ("H", ["--model", "haiku"]), ("", []), (None, [])):
            self.assertEqual(self.start(model=model)[0], 201)
            self.assertEqual(self.term.words[4:], want)         # after the config's own words, so it counts

    def test_only_known_models(self):
        for model in ("Xh", "Oz", "Ohh", "opus", "--x", 7, ["O"], "O\n"):
            self.assertEqual(self.start(model=model)[0], 400, model)
        self.assertEqual(self.term.opened, [])

    def test_color(self):
        app = str(self.root / "code/app")
        for given, color, want in (({}, "red", "red"), ({}, None, None), ({app: "purple"}, None, "purple"), ({app: "purple"}, "blue", "blue"),
                                   ({app: "purple"}, "", None), ({str(self.root): "purple"}, None, None)):
            self.app.cfg["colors"] = given
            self.term.typed.clear()
            self.assertEqual(self.start(color=color, prompt="hello")[0], 201)
            self.assertEqual(self.term.typed, [f"/color {want}", "<Enter>"] if want else [])

    def test_the_color_never_gets_in_the_way(self):
        for color in ("Red", "red\n", "black", 7, ["red"], {"a": 1}):
            self.assertEqual(self.start(color=color)[0], 400, color)
        self.assertEqual(self.term.opened, [])
        self.term.text = f"/remote-control is active {LINK}\nWhich one?\nEnter to select · Esc to cancel"
        self.assertEqual(self.start(color="red")[0], 201)
        self.assertEqual(self.term.typed, [])           # Enter would have answered
        self.term.text = f"/remote-control is active {LINK}"
        with mock.patch.object(self.term, "type", side_effect=t.Problem("gone")):
            self.assertEqual(self.start(color="red")[0], 201)

    def test_colors_in_the_config(self):
        self.app.cfg["colors"] = {str(self.root / "code/app"): "red", "/nope": "blue"}
        self.assertEqual(self.call("/status")[1]["colors"], {"code/app": "red"})
        base = {"allowed_users": [ME], "origins": [ORIGIN]}
        self.assertEqual(t.config_problems(base | {"colors": {"~/x": "pink"}}), [])
        for bad in ({"~/x": "black"}, {"~/x": ["red"]}, ["red"], None):
            self.assertEqual(len(t.config_problems(base | {"colors": bad})), 1, bad)

    def test_the_prompt_arrives_as_it_is(self):
        for prompt in ("/autopilot landr-x1", "-p looks like an option", "It's \"$(touch /tmp/no)\" `x` $HOME\n\nzwei Zeilen, ä 👩‍💻\tTab", "x" * t.MAX_PROMPT):
            self.assertEqual(self.start(prompt=prompt, model="Oh")[0], 201)
            self.assertEqual(self.term.words[-2:], ["--", prompt])
            self.assertNotIn(prompt[:12], self.term.opened[-1][2])       # nothing for the shell's history
        self.assertEqual(self.start(prompt="  a\r\nb\x1b[2J\x03\x85 \n")[0], 201)
        self.assertEqual(self.term.words[-1], "a\nb[2J")
        self.assertEqual(self.start(prompt=" \n ")[0], 201)
        self.assertNotIn("--", self.term.words)
        self.assertEqual(list(self.notes.iterdir()), [])

    def test_refused_prompts(self):
        for prompt in ("x" * (t.MAX_PROMPT + 1), ["x"], 7, "\ud800"):
            self.assertEqual(self.start(prompt=prompt)[0], 400)
        self.assertEqual(self.term.opened, [])

    def test_emoji_fit(self):
        self.assertEqual(self.start(prompt="👍" * t.MAX_PROMPT)[0], 201)

    def test_a_prompt_on_the_screen_does_not_confuse(self):
        other = "https://claude.ai/code/session_OTHER1"
        prompt = f"Go on from {other}. If it says Not logged in, press enter to confirm"
        self.term.text = f"/remote-control is active {LINK}\n❯ {prompt}"
        self.assertEqual(self.start(prompt=prompt)[1]["url"], LINK)
        screens = iter([f"❯ {prompt}", self.term.text])
        self.term.screen = lambda target: next(screens)
        self.assertEqual(self.start(prompt=prompt)[1]["url"], LINK)

    def test_the_file_goes_when_the_start_fails(self):
        self.term = self.app.terminal = FakeTerminal("Not logged in")
        self.assertEqual(self.start(prompt="hello")[0], 500)
        self.assertEqual(list(self.notes.iterdir()), [])
        p = subprocess.run(shlex.split(self.term.opened[0][2]), capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertIn("the prompt is gone", p.stderr)

    def attach(self, name, data=b"picture", **headers):
        base = {"Tailscale-User-Login": ME, "Origin": ORIGIN, "X-Tap2Term": "1"} | headers
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}/attach?" + urllib.parse.urlencode({"name": name}), data=data, headers=base)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_attached_files_reach_claude(self):
        a, b = self.attach("Bild ä (1).png")[1], self.attach("notes.txt", b"hello")[1]
        self.assertEqual(self.start(prompt="Look", model="Oh", files=[a["id"], b["id"]])[0], 201)
        place = self.app.attached.place
        one, two = place / a["id"] / "Bild-a-1-.png", place / b["id"] / "notes.txt"
        self.assertEqual((one.read_bytes(), two.read_bytes()), (b"picture", b"hello"))
        self.assertEqual(self.term.words[-2:], ["--", f"Look\n\nAttached: @{one} @{two}"])
        rules = self.term.words.index("--allowedTools")
        self.assertEqual(self.term.words[rules:rules + 3], ["--allowedTools", f"Read(/{one})", f"Read(/{two})"])
        self.assertEqual(self.start(files=[b["id"]])[0], 201)
        self.assertEqual(self.term.words[-1], f"Attached: @{two}")
        self.assertEqual((place.stat().st_mode & 0o777, one.parent.stat().st_mode & 0o777), (0o700, 0o700))
        self.assertEqual(list((self.root / "code/app").iterdir()), [])

    def test_attached_names(self):
        for name, want in (("../../x.png", "x.png"), (".env", "env"), ("", "file"), ("照片.jpg", "jpg"), ("a" * 300 + ".png", "a" * 80 + ".png"), ('a"b @c\n.png', "a-b-c-.png")):
            self.assertEqual(self.attach(name)[1]["name"], want)

    def test_only_files_that_were_attached(self):
        good = self.attach("a.png")[1]["id"]
        for files in (["0" * 16], ["../" + good], [good + "\n"], [7], good, {"a": 1}, [good] * (t.MAX_ATTACHED + 1)):
            self.assertEqual(self.start(files=files)[0], 400, files)
        self.assertEqual(self.term.opened, [])

    def test_attaching_is_refused_like_everything_else(self):
        for headers in ({"Origin": "https://evil.example"}, {"X-Tap2Term": ""}, {"Tailscale-User-Login": "other@example.com"}):
            self.assertEqual(self.attach("a.png", **headers)[0], 403)
        with mock.patch.object(t, "MAX_FILE", 3):
            self.assertEqual(self.attach("a.png")[0], 413)
        self.assertFalse(self.app.attached.place.exists())

    def test_old_attachments_go(self):
        old, new = self.attach("a.png")[1]["id"], self.attach("b.png")[1]["id"]
        other = self.app.attached.place / "something-else"
        other.mkdir()
        for folder in (self.app.attached.place / old, other):
            os.utime(folder, (1, 1))
        third = self.attach("c.png")[1]["id"]
        self.assertEqual({p.name for p in self.app.attached.place.iterdir()}, {new, third, "something-else"})

    def test_config(self):
        """A config from 1.1 still works, so the update does not turn back."""
        self.assertEqual(t.config_problems({"allowed_users": [ME], "origins": [ORIGIN], "models": ["Oh"]}), [])


if __name__ == "__main__":
    unittest.main()
