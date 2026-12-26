"""Files between the phone and a folder."""
import json
import socket
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from test_tap2term import ME, ORIGIN, Server, t

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 300


class Site(BaseHTTPRequestHandler):
    """A website with pictures on it."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        code, kind, body, more = {
            "/a.png": (200, "image/png", PNG, {}), "/noext?x=1": (200, "image/jpeg", PNG, {}), "/page": (200, "text/html; charset=utf-8", b"<p>", {}),
            "/moved": (302, "text/plain", b"", {"Location": "/a.png"}), "/inside": (302, "text/plain", b"", {"Location": "http://127.0.0.1:1/x"}),
            "/loop": (302, "text/plain", b"", {"Location": "/loop"}), "/short": (200, "image/png", b"abc", {"Content-Length": "9"}),
        }.get(self.path, (404, "text/plain", b"", {}))
        self.send_response(code)
        for k, v in ({"Content-Type": kind, "Content-Length": str(len(body))} | more).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)


class Files(Server):
    def setUp(self):
        super().setUp()
        self.dir = self.root / "code/app"

    def ask(self, path, data=None, **headers):
        base = {"Tailscale-User-Login": ME} | ({"Origin": ORIGIN, "X-Tap2Term": "1"} if data is not None else {})
        base |= {k.replace("_", "-"): v for k, v in headers.items()}
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}", data=data, headers=base)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read(), e.headers

    def put(self, name, data=PNG, path="code/app", replace="", **headers):
        code, body, _ = self.ask("/upload?" + urllib.parse.urlencode({"path": path, "name": name, "replace": replace}), data, **headers)
        return code, json.loads(body)

    def get(self, name, path="code/app", **headers):
        return self.ask("/file?" + urllib.parse.urlencode({"path": path, "name": name}), **headers)

    def test_there_and_back(self):
        self.assertEqual(self.put("Bild ä 1.png")[0], 201)
        self.assertEqual((self.dir / "Bild ä 1.png").read_bytes(), PNG)
        self.assertFalse((self.dir / "Bild ä 1.png").stat().st_mode & 0o111)
        code, body, headers = self.get("Bild ä 1.png")
        self.assertEqual((code, body, headers["Content-Type"]), (200, PNG, "image/png"))
        self.assertTrue(headers["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(self.put("empty.txt", b"")[0], 201)

    def test_a_page_from_a_project_never_runs_as_this_page(self):
        (self.dir / "x.html").write_text("<script>1</script>")
        _, _, headers = self.get("x.html")
        self.assertEqual(headers["Content-Type"], "application/octet-stream")
        self.assertIn("sandbox", headers["Content-Security-Policy"])
        self.assertIn("attachment", headers["Content-Disposition"])

    def test_replaces_only_when_told(self):
        (self.dir / "a.txt").write_text("old")
        code, d = self.put("a.txt", b"new")
        self.assertEqual((code, d["ask"], (self.dir / "a.txt").read_text()), (409, ["replace"], "old"))
        self.assertEqual(self.put("a.txt", b"new", replace="1")[0], 201)
        self.assertEqual((self.dir / "a.txt").read_text(), "new")
        (self.dir / "sub").mkdir()
        (self.dir / "link").symlink_to(self.dir / "a.txt")
        for name in ("sub", "link"):
            self.assertEqual(self.put(name, b"x", replace="1")[0], 500)
        self.assertEqual((self.dir / "a.txt").read_text(), "new")

    def test_names_and_folders(self):
        for name in ("", ".env", "..", "../x", "a/b", "a\\b", "a\nb", "x" * 300):
            self.assertEqual(self.put(name)[0], 500, name)
        for path in ("..", ".ssh", "out", "nope"):
            self.assertEqual(self.put("a.png", path=path)[0], 404, path)
            self.assertEqual(self.get("a.png", path=path)[0], 404, path)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_too_big_or_broken_off_leaves_nothing(self):
        with mock.patch.object(t, "MAX_FILE", 100):
            self.assertEqual(self.ask("/upload?path=code/app&name=a", b"x" * 101)[0], 413)
        with socket.create_connection(("127.0.0.1", self.server.server_port)) as s:
            s.sendall(f"POST /upload?path=code/app&name=a HTTP/1.1\r\nTailscale-User-Login: {ME}\r\nOrigin: {ORIGIN}\r\nX-Tap2Term: 1\r\n"
                      "Content-Length: 99\r\n\r\nhalf".encode())
            s.shutdown(socket.SHUT_WR)
            while s.recv(4096):
                pass
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_secrets_stay(self):
        hidden = [".env", "prod.env", "env.local", "server.key", "cert.pem", "id_ed25519", "credentials.json", "client_secret_1.json", "my-service-account.json",
                  "secrets.yaml", "terraform.tfstate.backup"]
        for name in hidden:
            (self.dir / name).write_text("x")
        (self.dir / "notes.txt").write_text("a\n-----BEGIN OPENSSH PRIVATE KEY-----\n")
        (self.dir / "harmless.txt").symlink_to(self.dir / ".env")
        (self.dir / "away.txt").symlink_to("/etc/hostname")
        (self.root / ".ssh/config").write_text("x")
        (self.dir / "ssh.txt").symlink_to(self.root / ".ssh/config")
        (self.dir / "secretary.md").write_text("fine")
        self.assertEqual({f["name"] for f in json.loads(self.ask("/files?path=code/app")[1])["files"]}, {"notes.txt", "secretary.md"})
        for name in hidden + ["harmless.txt", "away.txt", "ssh.txt", "../app/secretary.md", ""]:
            self.assertEqual(self.get(name)[0], 404, name)
        self.assertEqual(self.get("notes.txt")[0], 500)
        self.assertEqual(self.get("secretary.md")[0], 200)

    def test_only_the_page_and_its_user(self):
        (self.dir / "a.js").write_text("x")
        self.assertEqual(self.get("a.js", Tailscale_User_Login="other@example.com")[0], 403)
        self.assertEqual(self.get("a.js", Sec_Fetch_Site="cross-site")[0], 403)
        self.assertEqual(self.put("b", Origin="https://evil.example")[0], 403)
        self.assertEqual(self.put("b", X_Tap2Term="")[0], 403)
        self.assertEqual(self.put("b", Tailscale_User_Login="")[0], 403)
        self.assertFalse((self.dir / "b").exists())

    def test_links_never_lead_inside(self):
        for link in ("http://127.0.0.1/a", "http://localhost/a", "http://[::1]/a", "http://10.0.0.1/a", "http://192.168.1.1/a", "http://100.64.0.1/a", "http://169.254.169.254/a",
                     "http://0.0.0.0/a", "http://[::ffff:127.0.0.1]/a", "http://[64:ff9b::7f00:1]/a", "http://2130706433/a", "http://224.0.0.1/a",
                     "file:///etc/passwd", "ftp://example.com/a", "http://me:pw@example.com/a", "http://", "nonsense", "http://a:b/", None, 5):
            with self.assertRaises(t.Problem, msg=link):
                t.open_link(link)

    def test_links(self):
        site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        at, real = f"http://pictures.example:{site.server_port}", t.public_address

        def fetch(path, name):
            return self.call("/fetch", {"path": "code/app", "link": at + path, "name": name})
        with mock.patch.object(t, "public_address", lambda host, port: "127.0.0.1" if host == "pictures.example" else real(host, port)):
            self.assertEqual(fetch("/a.png", "a.png")[0], 201)
            self.assertEqual(fetch("/a.png", "a.png")[1]["ask"], ["replace"])
            self.assertEqual(fetch("/moved", "b.png")[0], 201)
            self.assertEqual(fetch("/noext?x=1", "photo")[1]["name"], "photo.jpg")
            for path, says in (("/page", "web page"), ("/inside", "private network"), ("/loop", "circles"), ("/short", "broke off"), ("/none", "404")):
                code, d = fetch(path, "c.png")
                self.assertEqual(code, 500)
                self.assertIn(says, d["error"])
        self.assertEqual({p.name for p in self.dir.iterdir()}, {"a.png", "b.png", "photo.jpg"})
        self.assertEqual((self.dir / "b.png").read_bytes(), PNG)


if __name__ == "__main__":
    unittest.main()
