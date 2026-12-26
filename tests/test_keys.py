"""Keys from the phone into a .env file."""
import json
import subprocess
import unittest

from test_tap2term import ME, Server, t

SECRET = "sk_test_" + "a1B2" * 6 + "SfnG"


class Keys(Server):
    def setUp(self):
        super().setUp()
        self.dir = self.root / "code/app"
        self.env = self.dir / ".env"

    def save(self, value=SECRET, name="STRIPE_SECRET_KEY", yes=(), file=".env", path="code/app", **headers):
        return self.call("/key", {"path": path, "file": file, "name": name, "value": value, "yes": list(yes)}, **headers)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.dir), "-c", "user.name=a", "-c", "user.email=a@example.com", *args], check=True, capture_output=True)

    def test_a_new_file_is_private(self):
        code, d = self.save()
        self.assertEqual((code, d["ends"], d["notes"]), (200, "SfnG", []))
        self.assertEqual(self.env.read_text(), f"STRIPE_SECRET_KEY={SECRET}\n")
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
        self.assertEqual([p.name for p in self.dir.iterdir()], [".env"])

    def test_says_what_it_took_off(self):
        for raw, note in ((SECRET + "\r\n", "Removed a line break at the end"), (" " + SECRET, "Removed a space at the start"),
                          (SECRET + " \n", "Removed a line break and a space at the end"), ("\u200b" + SECRET, "Removed invisible characters"),
                          (f'export STRIPE_SECRET_KEY="{SECRET}"', "Removed STRIPE_SECRET_KEY= in front")):
            code, d = self.save(raw, yes=["replace"])
            self.assertEqual((code, d["notes"]), (200, [note]))
            self.assertEqual(self.env.read_text(), f"STRIPE_SECRET_KEY={SECRET}\n")

    def test_the_rest_of_the_file_stays(self):
        self.env.write_bytes(b'# mine\r\nexport A = "1" # why\r\nB=2\r\nPEM="x\r\nA=no\r\n"\r\nEMPTY=\r\nC=3')
        self.env.chmod(0o640)
        self.assertEqual(self.save("new", "A")[1]["ask"], ["replace"])
        self.assertEqual(self.save("new", "A", ["replace"])[0], 200)
        self.assertEqual(self.save("e", "EMPTY")[0], 200)
        self.assertEqual(self.save("d", "D")[0], 200)
        self.assertEqual(self.env.read_bytes(), b'# mine\r\nexport A = new # why\r\nB=2\r\nPEM="x\r\nA=no\r\n"\r\nEMPTY=e\r\nC=3\r\nD=d\r\n')
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.save("x", "PEM")[0], 400)

    def test_quotes_only_where_needed(self):
        for value, line in (("a/b+c==", "a/b+c=="), ("pa ss#$1", "'pa ss#$1'"), ("it's ok", '"it\'s ok"')):
            self.save(value, "V", ["replace"])
            self.assertEqual(self.env.read_text(), f"V={line}\n")
            self.assertTrue(t.env_entries(self.env.read_text())["V"][1])
        self.assertEqual(self.save("it's $5", "V", ["replace"])[0], 500)

    def test_an_empty_value_is_not_a_value(self):
        for line in ("K=", "K= # comment", "K=''", 'K = ""'):
            self.assertFalse(t.env_entries(line)["K"][2], line)
        self.assertTrue(t.env_entries('K= "a"')["K"][2])

    def test_asks_when_it_looks_wrong(self):
        for name, value in (("STRIPE_SECRET_KEY", "pk_test_" + "a" * 20), ("STRIPE_SECRET_KEY", "sk_test_...SfnG"), ("PUBLIC_STRIPE_KEY", SECRET)):
            code, d = self.save(value, name)
            self.assertEqual((code, d["ask"]), (409, ["doubt"]))
            self.assertFalse(self.env.exists())
            self.assertEqual(self.save(value, name, ["doubt"])[0], 200)
            self.env.unlink()
        self.assertEqual(self.save("pk_test_" + "a" * 20, "PUBLIC_STRIPE_KEY")[0], 200)

    def test_refuses(self):
        for name in ("", "1A", "A B", "A=B", "A\nB", "NODE_OPTIONS", "LD_PRELOAD", "PATH", "PYTHONPATH", None):
            self.assertEqual(self.save("x", name)[0], 400, name)
        for value in ("", " \n", "a\nb", "a\0b", "a" * 5000, None, 5):
            self.assertEqual(self.save(value)[0], 400, value)
        for file in ("../.env", ".env/../x", ".bashrc", ".env.example", ".gitignore", "env", None):
            self.assertEqual(self.save(file=file)[0], 404, file)
        for path in ("..", ".ssh", "out", None):
            self.assertEqual(self.save(path=path)[0], 404, path)
        self.assertFalse(self.env.exists())

    def test_only_the_page_and_its_user(self):
        self.assertEqual(self.save(Tailscale_User_Login="other@example.com")[0], 403)
        self.assertEqual(self.save(Origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("/keys?path=code/app", Tailscale_User_Login="")[0], 403)
        self.assertFalse(self.env.exists())

    def test_links(self):
        (self.root / "code/other").mkdir()
        real = self.root / "code/other/.env"
        real.write_text("A=1\n")
        self.env.symlink_to(real)
        self.assertEqual(self.save("2", "B")[0], 200)
        self.assertEqual(real.read_text(), "A=1\nB=2\n")
        self.assertTrue(self.env.is_symlink())
        for bad in (self.root / ".ssh/.env", self.root.parent / ".env", self.root / "code/notes.txt"):
            self.env.unlink()
            self.env.symlink_to(bad)
            self.assertEqual(self.save("2", "B")[0], 500)
            self.assertFalse(bad.exists())

    def test_git(self):
        self.git("init", "-q")
        code, d = self.save()
        self.assertEqual((code, d["ask"]), (409, ["ignore"]))
        self.assertEqual(self.save(yes=["ignore"])[1]["notes"], ["Added .env to .gitignore"])
        self.assertEqual((self.dir / ".gitignore").read_text(), "/.env\n")
        self.assertEqual(self.save(name="OTHER", value="1")[0], 200)
        self.git("add", "-f", ".env")
        self.git("commit", "-qm", "oops")
        self.assertIn("history", self.save(name="THIRD", value="1")[1]["error"])

    def test_shows_names_and_never_values(self):
        self.env.write_text(f"STRIPE_SECRET_KEY={SECRET}\nEMPTY=\n")
        (self.dir / ".env.example").write_text("# X=1\nSTRIPE_SECRET_KEY=\nSTRIPE_WEBHOOK_SECRET=hidden-example\n")
        (self.dir / "site").mkdir()
        (self.dir / "site/.env.example").write_text("SITE_URL=\n")
        code, d = self.call("/keys?path=code/app")
        self.assertEqual([(f["path"], f["label"], f["new"]) for f in d["files"]], [("code/app", ".env", False), ("code/app/site", "site/.env", True)])
        self.assertEqual(d["files"][0]["names"], [{"name": "STRIPE_SECRET_KEY", "set": True}, {"name": "STRIPE_WEBHOOK_SECRET", "set": False},
                                                  {"name": "EMPTY", "set": False}])
        self.assertNotIn(SECRET, json.dumps(d))
        self.assertNotIn("hidden-example", json.dumps(d))

    def test_the_log_never_has_the_value(self):
        for p in (self.dir,):
            for value, yes in ((SECRET, []), (SECRET, []), ("pk_" + SECRET, ["replace"]), (SECRET + "\nx", []), ("'\"" + SECRET, ["replace", "doubt"])):
                code, d = self.save(value, yes=yes)
                self.assertNotIn(SECRET, json.dumps(d))
        self.assertEqual(self.logged_secrets(), [])

    def logged_secrets(self):
        import builtins
        return [c for c in builtins.print.call_args_list if SECRET in str(c)]


if __name__ == "__main__":
    unittest.main()
