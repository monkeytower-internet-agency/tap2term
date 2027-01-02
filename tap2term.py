#!/usr/bin/env python3
"""Tap2Term: start a Claude Code session in your terminal from your phone.

A small web page for your own tailnet. One tap opens a normal, interactive Claude Code session in
herdr or tmux on this computer, with Remote Control on: carry on in the Claude app, and pick up the
same session in the terminal when you are back at your desk. Python standard library only.

  tap2term.py setup       ask a few questions, write the config, install the service
  tap2term.py serve       run the web server (what the service does)
  tap2term.py start DIR   start a session from the command line, prints JSON
  tap2term.py detect      list the development servers that run here and how to restart them
  tap2term.py check       show config problems
  tap2term.py uninstall   remove the service (the config stays)
"""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import mimetypes
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "1.4"        # .github/release.sh makes the release
SITE = "https://t2t.olaf-klein.de"
RELEASES = "https://api.github.com/repos/monkeytower-internet-agency/tap2term/releases/latest"
SOURCE = "https://github.com/monkeytower-internet-agency/tap2term.git"
# Only releases signed with this key are installed, so a stolen GitHub account is not enough to reach anybody's computer.
RELEASE_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOfVslpKB2GCIY89ymWM8NyYPohMrzvKLQzshPxbO5Md"
HERE = Path(__file__).resolve().parent
CONFIG = Path(os.environ.get("TAP2TERM_CONFIG", "~/.config/tap2term/config.json")).expanduser()
TERMINALS = {
    "herdr-space": "herdr: a space of its own in the left-hand list",
    "herdr-tab": "herdr: a tab in the folder's space",
    "tmux-session": "tmux: a session of its own",
    "tmux-window": "tmux: a window in the folder's session",
}
PERMISSIONS = {
    "settings": "as your Claude Code settings say",
    "manual": "always ask before edits and commands",
    "auto": "auto mode",
    "bypassPermissions": "never ask (only on a computer you can afford to lose)",
}
# "Oh" is Opus with high effort, "O" is Opus with the effort from the settings.
MODELS = {"F": "fable", "O": "opus", "S": "sonnet", "H": "haiku"}
EFFORTS = {"l": "low", "m": "medium", "h": "high", "x": "xhigh", "u": "max"}
MODEL = re.compile(r"[FOSH][lmhxu]?")
COLORS = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink")       # what /color knows
DEFAULTS = {
    "terminal": "herdr-space", "permissions": "settings", "claude": "claude", "claude_args": [], "trust_folders": False,
    "root": "~", "start_dir": "~", "favorites": [], "colors": {}, "buttons": [],
    "allowed_users": [], "origins": [], "auth": "serve", "trusted_proxies": [],
    "bind": "127.0.0.1", "port": 5722, "updates": True,
}
TRUST = re.compile(r"trust (?:this|the files in this) folder\?", re.I)
LINK = re.compile(r"https://claude\.ai/code/session_[A-Za-z0-9]+")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,63}$")
BUTTON_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
STATIC = {
    "/": ("page.html", "text/html; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}
ACCOUNT, NAME_LIKE = re.compile(r"[^\s@-][^\s@]*@[^\s@]+"), re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@+-]{0,63}")
GOOGLE = {"site": "Google", "link": re.compile(r"(https://accounts\.google\.com/\S+)\s"),
          "code": re.compile(r"[A-Za-z0-9/._~%-]{10,1024}")}
# Button setting: what to run, with the setting's value for {}. `code` is what the web page gives the user to paste here.
# `device` is the other way round: the command shows a code for the web page and ends by itself. With `callback` the page
# sends the browser to localhost, which fails on a phone: the user pastes that address. `proof`: {} must be logged in then.
# `accounts` lists who is logged in from what the first `check` command prints. `switch` and `logout` get an account's id
# for {}; a logout without `one` covers all of them. `other` and `manage` are further logins, offered while logged in.
# `tries`: the command wants a terminal, and asks that often for the code before it gives up.
def one_account(name: str | None) -> list[dict]:
    return [{"id": name, "name": name, "active": True}] if name else []


def stripe_accounts(shown: str) -> list[dict]:
    d = json.loads(shown)
    return [{"id": a["id"] + (":live" if m == "live" else ""), "name": a["name"] + ("" if m == "live" else f" ({m})"),
             "active": (a["id"], m) == (d.get("account_id"), d.get("mode"))}
            for a in d.get("authorized_accounts") or [] for m in a.get("modes") or ["test"]] or one_account(d.get("display_name"))


LOGINS = {
    "claude_login": {
        "site": "Claude", "label": "Claude", "name": "{}", "proof": True,
        "value": ACCOUNT, "hint": 'the Claude account, e.g. "you@example.com"',
        "login": ["claude", "auth", "login", "--email", "{}"],
        "other": ["claude", "auth", "login"],
        "check": [["claude", "auth", "status"]], "logout": ["claude", "auth", "logout"],
        "accounts": lambda shown: one_account(json.loads(shown).get("email")),
        "link": re.compile(r"(https://claude\.(?:ai|com)/\S+)\s"),
        "code": re.compile(r"[A-Za-z0-9_#./~=%-]{10,2048}"),
    },
    "github_login": {
        "site": "GitHub", "label": "GitHub", "name": "{}", "proof": True,
        "value": NAME_LIKE, "hint": 'the GitHub user name, e.g. "octocat"',
        "login": ["gh", "auth", "login", "--hostname", "github.com", "--web", "--skip-ssh-key"],
        "other": ["gh", "auth", "login", "--hostname", "github.com", "--web", "--skip-ssh-key"],
        "check": [["gh", "auth", "status", "--hostname", "github.com", "--json", "hosts"],
                  ["gh", "auth", "status", "--active", "--hostname", "github.com"]],
        "accounts": lambda shown: [{"id": a["login"], "name": a["login"], "active": a["active"]}
                                   for a in json.loads(shown)["hosts"].get("github.com", [])],
        "switch": ["gh", "auth", "switch", "--hostname", "github.com", "--user", "{}"],
        "logout": ["gh", "auth", "logout", "--hostname", "github.com", "--user", "{}"], "one": True,
        "link": re.compile(r"(https://github\.com/login/device)\s"),
        "device": re.compile(r"one-time code: (\S+)"),
    },
    "gcloud_login": GOOGLE | {
        "label": "gcloud", "name": "{}",
        "value": ACCOUNT, "hint": 'the Google account, e.g. "you@example.com"',
        "login": ["gcloud", "auth", "login", "{}", "--no-launch-browser", "--force", "--brief"],
        "other": ["gcloud", "auth", "login", "--no-launch-browser", "--force", "--brief"],
        "check": [["gcloud", "auth", "list", "--format=json"], ["gcloud", "auth", "print-access-token"]],
        "accounts": lambda shown: [{"id": a["account"], "name": a["account"], "active": a["status"] == "ACTIVE"}
                                   for a in json.loads(shown)],
        "switch": ["gcloud", "config", "set", "account", "{}"],
        "logout": ["gcloud", "auth", "revoke", "{}"], "one": True,
    },
    "gcloud_app_login": GOOGLE | {
        "label": "gcloud for apps", "name": "application default credentials",
        "value": ACCOUNT, "hint": 'the Google account for your own programs, e.g. "you@example.com"',
        "login": ["gcloud", "auth", "application-default", "login", "--no-launch-browser"],
        "check": [["gcloud", "auth", "application-default", "print-access-token"]],
        "logout": ["gcloud", "auth", "application-default", "revoke", "--quiet"],
    },
    "aws_login": {
        "site": "AWS", "label": "AWS", "name": "AWS profile {}",
        "value": NAME_LIKE, "hint": 'the AWS profile, e.g. "default"',
        "login": ["aws", "login", "--remote", "--profile", "{}"],
        "check": [["aws", "sts", "get-caller-identity", "--output", "json", "--profile", "{}"]],
        "accounts": lambda shown: one_account("{0[5]} {0[4]}".format(json.loads(shown)["Arn"].split(":", 5))),
        "logout": ["aws", "logout", "--profile", "{who}"],
        "link": re.compile(r"(https://(?:[a-z0-9-]+\.)*signin\.[a-z0-9.-]+/\S+)\s"),
        "code": re.compile(r"[A-Za-z0-9+/=_-]{10,8192}"),
    },
    "expo_login": {
        "site": "Expo", "label": "Expo", "name": "{}", "proof": True,
        "value": NAME_LIKE, "hint": 'the Expo user name, e.g. "you"',
        "login": ["eas", "login", "--browser"],
        "check": [["eas", "whoami"]], "logout": ["eas", "logout"], "again": False,
        "accounts": lambda shown: one_account(shown.strip().split("\n")[0].strip()),
        "link": re.compile(r"(https://expo\.dev/login\?\S+)\s"),
        "code": re.compile(r"http://localhost:\d+/auth/callback\?[A-Za-z0-9&=_.~%+-]{10,2048}"), "callback": True,
    },
    "stripe_login": {
        "site": "Stripe", "label": "Stripe", "name": "Stripe project {}",
        "value": NAME_LIKE, "hint": 'the project name in the Stripe CLI, normally "default"',
        "login": ["sh", "-c", 'stripe login --non-interactive -p "$0" && exec stripe login --complete-device -p "$0"', "{}"],
        "other": ["sh", "-c", 'stripe login --non-interactive --new-session -p "$0" && exec stripe login --complete-device -p "$0"', "{}"],
        "manage": ["stripe", "reauth", "-p", "{}"],
        "check": [["stripe", "whoami", "--format", "json", "-p", "{}"]], "tool": "stripe", "accounts": stripe_accounts,
        "switch": ["stripe", "switch", "context", "{}", "-p", "{who}"], "logout": ["stripe", "logout", "-p", "{who}"], "again": False,
        "link": re.compile(r"(https://access\.stripe\.com/[^\"\s]+)[\"\s]"),
        "device": re.compile(r'"verification_code": "([^"]+)"'),
    },
    "supabase_login": {
        "site": "Supabase", "label": "Supabase", "name": "Supabase profile {}",
        "value": NAME_LIKE, "hint": 'the profile in the Supabase CLI, normally "supabase"',
        "login": ["supabase", "login", "--no-browser", "--profile", "{}"], "tries": 3,
        "check": [["supabase", "orgs", "list", "--output", "json", "--profile", "{}"]],
        "accounts": lambda shown: one_account(", ".join(o["name"] for o in json.loads(shown)) or "no organization yet"),
        "logout": ["supabase", "logout", "--yes", "--profile", "{who}"],
        "link": re.compile(r"(https://supabase\.com/dashboard/cli/login\?\S+)\s"),
        "code": re.compile(r"[A-Za-z0-9]{8}"),
    },
}
LOGIN_LINK_S, LOGIN_CHECK_S, LOGIN_OPEN_S = 30, 60, 15 * 60
LOGIN_FRESH_S, PAGE_AWAY_S = 5 * 60, 15      # the open page asks for the status every 5 s
LINK_WAIT_S, START_COOLDOWN_S, BUTTON_COOLDOWN_S, MAX_BODY = 40, 5, 20, 10240
MAX_PROMPT = 30000        # letters; Linux takes 128 KB in one word of a command


class Problem(Exception):
    """Something to tell the user, in words. It is logged too: never put a key's value in one."""


class Untrusted(Problem):
    """Claude asks whether to trust the folder, and nobody has said yes."""


# --- config ---------------------------------------------------------------------------------

def load_config(path: Path = CONFIG) -> dict:
    try:
        given = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Problem(f"no config at {path}: run `tap2term.py setup` first") from None
    except ValueError as e:
        raise Problem(f"{path} is not valid JSON: {e}") from None
    problems = config_problems(given)
    if problems:
        raise Problem("; ".join(problems))
    return DEFAULTS | given


def config_problems(given: object) -> list[str]:
    if not isinstance(given, dict):
        return ["the config must be a JSON object"]
    cfg, out = DEFAULTS | given, []
    out += [f"unknown setting: {k}" for k in given if k not in DEFAULTS and k != "models"]      # models: only in 1.1
    for key, choices in (("terminal", TERMINALS), ("permissions", PERMISSIONS), ("auth", ("serve", "proxy"))):
        if cfg[key] not in tuple(choices):
            out.append(f"{key} must be one of: {', '.join(choices)}")
    out += [f"{key} must be true or false" for key in ("trust_folders", "updates") if not isinstance(cfg[key], bool)]
    if not isinstance(cfg["colors"], dict) or not all(c in COLORS for c in cfg["colors"].values()):
        out.append(f"colors must give folders one of these: {', '.join(COLORS)}, e.g. {{\"~/Projects/shop\": \"red\"}}")
    if not cfg["allowed_users"]:
        out.append("allowed_users is empty: nobody could use the page")
    if not cfg["origins"]:
        out.append("origins is empty: the page's own address must be listed")
    if cfg["auth"] == "serve" and cfg["bind"] not in ("127.0.0.1", "::1"):
        out.append('with auth "serve", bind must be 127.0.0.1: anyone who reaches the port directly can fake the user')
    if cfg["auth"] == "proxy" and not cfg["trusted_proxies"]:
        out.append('auth "proxy" needs trusted_proxies')
    seen = set()
    for b in cfg["buttons"]:
        if not isinstance(b, dict) or not BUTTON_ID.match(str(b.get("id", ""))) or b["id"] in seen:
            out.append("each button needs its own id (a-z, 0-9, dashes)")
            continue
        seen.add(b["id"])
        server = b.get("server")
        logins = [k for k in LOGINS if k in b]
        if ("command" in b) + (server is not None) + len(logins) != 1:
            out.append(f"button {b['id']}: give it one of command, server, {' or '.join(LOGINS)}")
            continue
        if logins:
            kind = LOGINS[logins[0]]
            if not isinstance(b[logins[0]], str) or not kind["value"].fullmatch(b[logins[0]]):
                out.append(f"button {b['id']}: {logins[0]} must be {kind['hint']}")
            if "scopes" in b and not (logins[0] == "github_login" and re.fullmatch(r"[a-z_:]+(,[a-z_:]+)*", str(b["scopes"]))):
                out.append(f"button {b['id']}: scopes is for github_login, e.g. \"project,workflow\"")
            continue
        if server is not None and not (isinstance(server, dict) and isinstance(server.get("dir"), str)
                                       and isinstance(server.get("port"), int)):
            out.append(f"button {b['id']}: server needs dir, command and port")
            continue
        cmd = b.get("command") or (server or {}).get("command")
        if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) for x in cmd):
            out.append(f"button {b['id']}: command must be a list of words, e.g. [\"systemctl\", \"--user\", \"restart\", \"api\"]")
    return out


# --- terminals ------------------------------------------------------------------------------

def run(argv: list[str], timeout: float = 20) -> str:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise Problem(f"{argv[0]} is not installed, or not on the service's PATH") from None
    except subprocess.TimeoutExpired:
        raise Problem(f"{argv[0]} did not answer") from None
    if p.returncode:
        raise Problem(f"{argv[0]} {argv[1] if len(argv) > 1 else ''}: {(p.stderr or p.stdout).strip()[-300:] or 'failed'}")
    return p.stdout


class Herdr:
    """`target` is a pane id."""

    def __init__(self, own_space: bool):
        self.own_space = own_space

    def _q(self, *args: str) -> dict:
        return json.loads(run(["herdr", "--session", "default", *args]) or "{}").get("result", {})

    def open(self, folder: Path, name: str, command: str) -> str:
        space = None
        if not self.own_space:
            spaces = self._q("workspace", "list")["workspaces"]
            space = next((w["workspace_id"] for w in spaces if w["label"] == folder.name), None)
        if space:
            made = self._q("tab", "create", "--workspace", space, "--cwd", str(folder), "--label", name, "--no-focus")
        else:
            label = name if self.own_space else folder.name
            made = self._q("workspace", "create", "--cwd", str(folder), "--label", label, "--no-focus")
            self._q("tab", "rename", made["root_pane"]["tab_id"], name)
        pane = made["root_pane"]["pane_id"]
        time.sleep(1)                       # the shell must be up before it is typed into
        run(["herdr", "--session", "default", "pane", "run", pane, command])
        return pane

    def screen(self, target: str) -> str:
        return run(["herdr", "--session", "default", "pane", "read", target, "--source", "recent-unwrapped", "--lines", "400"])

    def key(self, target: str, name: str) -> None:
        run(["herdr", "--session", "default", "pane", "send-keys", target, name.lower()])

    def type(self, target: str, text: str) -> None:
        run(["herdr", "--session", "default", "pane", "send-text", target, text])

    def close(self, target: str) -> None:
        run(["herdr", "--session", "default", "pane", "close", target])

    def sync_title(self, target: str, last: str) -> str | None:
        """Name the tab after what Claude is doing, unless somebody renamed it by hand."""
        pane = self._q("pane", "get", target)["pane"]
        tab = self._q("tab", "get", pane["tab_id"])["tab"]
        if tab["label"] != last:
            return None
        title = clean_title(pane.get("terminal_title_stripped") or pane.get("terminal_title") or "")
        if title and title != last:
            self._q("tab", "rename", pane["tab_id"], title)
            return title
        return last


class Tmux:
    """`target` is a pane id (%7). tmux names the window after Claude's title by itself."""

    def __init__(self, own_session: bool):
        self.own_session = own_session

    def open(self, folder: Path, name: str, command: str) -> str:
        safe = lambda s: re.sub(r"[^\w-]+", "-", s).strip("-") or "claude"
        # An interactive login shell has the user's PATH; tmux closes the window when Claude ends.
        argv = [os.environ.get("SHELL") or "/bin/sh", "-lic", command]
        fmt = ["-P", "-F", "#{pane_id}", "-c", str(folder)]
        group = safe(folder.name)
        if not self.own_session and self._has(group):
            pane = run(["tmux", "new-window", "-d", "-t", f"={group}:", *fmt, *argv]).strip()
        else:
            want = base = safe(name) if self.own_session else group
            n = 2
            while self._has(want):
                want, n = f"{base}-{n}", n + 1
            pane = run(["tmux", "new-session", "-d", "-s", want, "-x", "200", "-y", "50", *fmt, *argv]).strip()
        run(["tmux", "set-option", "-w", "-t", pane, "automatic-rename-format", "#{s/^[^A-Za-z0-9]+ //:pane_title}"])
        run(["tmux", "set-option", "-w", "-t", pane, "automatic-rename", "on"])
        return pane

    @staticmethod
    def _has(session: str) -> bool:
        return subprocess.run(["tmux", "has-session", "-t", f"={session}"], capture_output=True).returncode == 0

    def screen(self, target: str) -> str:
        return run(["tmux", "capture-pane", "-p", "-J", "-t", target, "-S", "-400"])

    def key(self, target: str, name: str) -> None:
        run(["tmux", "send-keys", "-t", target, name])

    def type(self, target: str, text: str) -> None:
        run(["tmux", "send-keys", "-t", target, "-l", text])

    def close(self, target: str) -> None:
        run(["tmux", "kill-pane", "-t", target])

    def sync_title(self, target: str, last: str) -> str | None:
        return None


def clean_title(raw: str) -> str:
    title = re.sub(r"^[^\w(\[/#]+", "", raw).strip()
    return "" if title.lower() in ("", "claude", "claude code") else title[:100]


def terminal_for(cfg: dict):
    app, kind = cfg["terminal"].split("-")
    return Herdr(kind == "space") if app == "herdr" else Tmux(kind == "session")


# --- sessions -------------------------------------------------------------------------------

def claude_command(cfg: dict, name: str, model: str = "", prompt: Path | None = None, files: list[Path] = ()) -> str:
    binary = shutil.which(os.path.expanduser(cfg["claude"]))
    if not binary:
        raise Problem("claude is not on the service's PATH: set \"claude\" in the config to its full path")
    # The full path, so that a shell alias (often --dangerously-skip-permissions) does not apply.
    argv = [binary, *cfg["claude_args"], "--remote-control", name]
    if cfg["permissions"] != "settings":
        argv += ["--permission-mode", cfg["permissions"]]
    if model:                               # after claude_args: the last one counts
        argv += ["--model", MODELS[model[0]]] + (["--effort", EFFORTS[model[1]]] if model[1:] else [])
    if files:                               # they are outside the project, where Claude would ask before it reads them again
        argv += ["--allowedTools", *(f"Read(/{f})" for f in files)]
    if prompt:                              # not on the command line: it may have many lines, and shells keep a history
        argv = [sys.executable, "-I", str(HERE / "tap2term.py"), "with-prompt", str(prompt), *argv]
    return shlex.join(argv)


def with_prompt(file: Path, argv: list[str]) -> None:
    """Become Claude, with the prompt from the file. The file is gone before Claude starts."""
    try:
        text = file.read_text(encoding="utf-8")
        file.unlink()
    except OSError:
        raise Problem("the prompt is gone, start the session again") from None
    os.execv(argv[0], [*argv, "--", text])


def trust_question(screen: str) -> tuple[str | None, str]:
    """Claude's question whether to trust the folder: the answer that is selected (None: no question), and the screen after it."""
    asked = [m.end() for m in TRUST.finditer(screen)]
    if not asked:
        return None, screen
    question, end, after = screen[asked[0]:].rpartition("esc to cancel")
    chosen = re.findall(r"❯ *(?:\d\. *)?(\w+)", question)
    return (chosen[-1] if end and chosen else ""), after


def color_of(cfg: dict, folder: Path) -> str:
    """The color the config gives this folder."""
    return next((c for f, c in cfg["colors"].items() if Path(f).expanduser().resolve() == folder), "")


def set_color(terminal, target: str, color: str, screen: str) -> None:
    """Claude has no option for the color, so type /color. It works at once, also while Claude is busy with the first prompt."""
    if re.search(r"enter to (?:confirm|select)|esc to cancel", trust_question(screen)[1], re.I):
        return                              # Enter would answer a question
    try:
        terminal.type(target, f"/color {color}")
        time.sleep(0.3)                     # Enter at once would count as part of a paste
        terminal.key(target, "Enter")
    except Problem as e:                    # the session is fine without it
        print(f"no color: {e}", file=sys.stderr, flush=True)


def start_session(cfg: dict, folder: Path, terminal=None, trust: bool = False, model: str = "", prompt: str = "",
                  files: list[Path] = (), color: str | None = None) -> dict:
    """Start Claude in `folder`. `trust` answers yes when Claude asks whether to trust it. The prompt names the `files`.
    Without a `color` the config decides, "" is none."""
    terminal = terminal or terminal_for(cfg)
    name = f"{folder.name or 'home'} {time.strftime('%H:%M')}"
    note, target = None, None
    screen, deadline, answered = "", time.monotonic() + LINK_WAIT_S, False
    try:
        if prompt:
            fd, path = tempfile.mkstemp(prefix="tap2term-", suffix=".txt")      # readable by this user only
            note = Path(path)
            with open(fd, "w", encoding="utf-8") as f:
                f.write(prompt)
        target = terminal.open(folder, name, claude_command(cfg, name, model, note, files))
        while time.monotonic() < deadline:
            time.sleep(0.5)
            screen = terminal.screen(target)
            links = [x for x in LINK.findall(screen) if x not in prompt]        # Claude shows the prompt too
            if links:
                color = color_of(cfg, folder) if color is None else color
                if color:
                    set_color(terminal, target, color, screen)
                return {"url": links[-1], "name": name, "target": target, "folder": str(folder)}
            chosen, after = trust_question(screen)
            if chosen is not None and not answered:
                if not (trust or cfg["trust_folders"]):
                    raise Untrusted("Claude has not worked in this folder yet. Files in it can run code without asking.")
                if chosen:                  # "No, exit" is selected first: only press Enter on a yes that is seen
                    answered = chosen == "Yes"
                    terminal.key(target, "Enter" if answered else "Down")
                continue
            stuck = why_stuck(after)
            if stuck and not why_stuck(prompt):
                raise Problem(stuck)
        print("no link; the screen said:\n" + "\n".join(x for x in screen.splitlines() if x.strip())[-1500:], file=sys.stderr, flush=True)
        raise Problem("Claude started but showed no Remote Control link. Is Remote Control available on your plan? The log has its screen.")
    except Problem:
        try:
            if target:
                terminal.close(target)      # never leave a session nobody knows about
        except Problem:
            pass
        raise
    finally:
        if note:
            note.unlink(missing_ok=True)


def why_stuck(screen: str) -> str | None:
    if re.search(r"Login expired|Not logged in|Select login method", screen):
        hint = " If it is logged in there, tmux was started over SSH and cannot read the keychain: restart tmux from a normal terminal window." \
            if platform.system() == "Darwin" else ""
        return "Claude is not logged in on this computer: run /login there." + hint
    if re.search(r"enter to confirm", screen, re.I):
        lines = [x.strip() for x in re.split(r"[\u2500-\u257f]{8,}", screen)[-1].splitlines() if x.strip()]
        return f"Claude asks something before it starts: \"{lines[0][:120] if lines else '?'}\". Open Claude once at the computer and answer it."
    return None


class Titles(threading.Thread):
    """Keeps herdr tab names in step with Claude's own title for sessions started here."""

    def __init__(self, terminal):
        super().__init__(daemon=True)
        self.terminal, self.names, self.lock = terminal, {}, threading.Lock()

    def watch(self, target: str, name: str) -> None:
        with self.lock:
            self.names[target] = name

    def tick(self) -> None:
        for target, last in list(self.names.items()):
            try:
                now = self.terminal.sync_title(target, last)
            except (Problem, KeyError, ValueError):
                now = None                  # closed, or renamed by hand: leave it alone
            with self.lock:
                if now is None:
                    self.names.pop(target, None)
                else:
                    self.names[target] = now

    def run(self) -> None:
        while True:
            time.sleep(10)
            self.tick()


# --- development servers --------------------------------------------------------------------

# What a server is called, by a word in its command line. The first match wins.
KINDS = [(re.compile(rf"(?:^|[/\s]){word}(?=$|[\s.:/@])"), label) for word, label in (
    ("vite", "Vite"), ("next(?:-server)?", "Next.js"), ("nuxt", "Nuxt"), ("astro", "Astro"), ("storybook", "Storybook"),
    ("webpack(?:-dev-server)?", "webpack"), ("react-scripts", "React"), ("ng serve", "Angular"), ("expo", "Expo"),
    ("gatsby", "Gatsby"), ("remix", "Remix"), ("wrangler", "Wrangler"), ("nodemon", "Node"), ("fastapi", "FastAPI"),
    ("uvicorn", "Uvicorn"), ("hypercorn", "Hypercorn"), ("gunicorn", "Gunicorn"), ("manage.py runserver", "Django"),
    ("flask", "Flask"), ("streamlit", "Streamlit"), ("rails", "Rails"), ("puma", "Puma"), ("artisan serve", "Laravel"),
    ("hugo", "Hugo"), ("jekyll", "Jekyll"), ("air", "Go (air)"), ("mix phx.server", "Phoenix"))]
SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "nu"}
# Reaching one of these means the server was started by hand in it, not by a service manager.
HOSTS = {"tmux", "tmux: server", "screen", "herdr", "claude", "sshd", "login", "code", "cursor", "ghostty", "iterm2", "terminal"}
DATABASES = re.compile(r"postgres|mysql|maria|mongo|redis|valkey|elastic|opensearch|clickhouse|minio|rabbit|kafka|supabase", re.I)


class Processes:
    """One look at this user's processes."""

    def __init__(self):
        self.parent, self.args = {}, {}
        for line in run(["ps", "-ww", "-U", str(os.getuid()), "-o", "pid=,ppid=,command="]).splitlines():
            pid, ppid, command = (line.split(None, 2) + [""])[:3]
            self.parent[int(pid)], self.args[int(pid)] = int(ppid), command

    def listening(self) -> dict[int, int]:
        """{port: pid} for this user's TCP listeners."""
        out = {}
        if shutil.which("ss"):
            for line in run(["ss", "-ltnpH"]).splitlines():
                port, pids = re.search(r":(\d+)\s", line), re.findall(r"pid=(\d+)", line)
                if port and pids:
                    out.setdefault(int(port.group(1)), min(map(int, pids)))
        else:
            p = subprocess.run(["lsof", "-nP", "-a", "-u", str(os.getuid()), "-iTCP", "-sTCP:LISTEN", "-Fpn"],
                               capture_output=True, text=True, timeout=20)
            pid = 0
            for line in p.stdout.splitlines():
                if line.startswith("p"):
                    pid = int(line[1:])
                elif line.startswith("n") and line.rsplit(":", 1)[-1].isdigit():
                    out.setdefault(int(line.rsplit(":", 1)[-1]), pid)
        return {port: pid for port, pid in out.items() if pid in self.args}

    def name(self, pid: int) -> str:
        args = self.args.get(pid, "")
        return "tmux" if args.startswith("tmux") else os.path.basename(args.split(" ")[0]).lstrip("-").lower()

    def argv(self, pid: int) -> list[str]:
        try:                                # Linux keeps the exact words; npm overwrites them with one string
            words = [w for w in Path(f"/proc/{pid}/cmdline").read_bytes().decode().split("\0") if w]
            if len(words) > 1:
                return words
        except OSError:
            pass
        try:
            words = shlex.split(self.args.get(pid, ""))
        except ValueError:
            words = self.args.get(pid, "").split()
        return mac_python(words, self.folder(pid)) if words and "/Python.app/" in words[0] else words

    @staticmethod
    def folder(pid: int) -> str:
        try:
            return os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            p = subprocess.run(["lsof", "-a", "-d", "cwd", "-p", str(pid), "-Fn"], capture_output=True, text=True)
            return next((x[1:] for x in p.stdout.splitlines() if x.startswith("n")), "")

    def top(self, pid: int) -> tuple[int, bool]:
        """(the process somebody started, e.g. `npm run dev` for vite's node; started by hand?)"""
        top, at = pid, self.parent.get(pid, 0)
        while at > 1 and at in self.args:
            name = self.name(at)
            if at == os.getpid() or "tap2term.py" in self.args[at]:
                return top, True            # restarted by us earlier: still nobody's service
            # A shell with a script or -c is part of the start command, one without is somebody's prompt.
            by_hand = name in HOSTS or (name in SHELLS and re.fullmatch(r"\S+(\s+-(?!\w*c)\S+)*", self.args[at].strip()))
            if by_hand or name == "systemd":
                return top, bool(by_hand)
            if name not in SHELLS:
                top = at
            at = self.parent.get(at, 0)
        return top, False

    def tree(self, pid: int) -> list[int]:
        out = [pid]
        for p in out:
            out += [c for c, parent in self.parent.items() if parent == p and c not in out]
        return out


def mac_python(words: list[str], folder: str) -> list[str]:
    """On a Mac, Python from Homebrew or Xcode replaces itself with Python.app, and the virtual environment is no longer
    in the command. This finds the python that was really started, or the restarted server would miss its packages."""
    m = re.fullmatch(r"(.*/Versions/([\d.]+))/Resources/Python\.app/Contents/MacOS/Python", words[0])
    if not m:
        return words
    script = Path(folder, words[1]) if len(words) > 1 and not words[1].startswith("-") else None
    look = [script.parent] if script else []            # .venv/bin/uvicorn has its python next to it
    look += [d / v / "bin" for d in (Path(folder), *Path(folder).parents) for v in (".venv", "venv")]
    for python in [d / "python" for d in look] + [Path(m[1], "bin", f"python{m[2]}")]:
        if python.exists():
            return [str(python), *words[1:]]
    return words


def port_open(port: int) -> bool:
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            continue
    return False


def restart_server(key: str, server: dict) -> None:
    """Stops the server on its port, if it is the one we know, and starts it again in the background."""
    folder, port, command = Path(server["dir"]).expanduser().resolve(), server["port"], server["command"]
    if not folder.is_dir():
        raise Problem(f"no such folder: {folder}")
    ps = Processes()
    pid = ps.listening().get(port)
    if pid is None and port_open(port):
        raise Problem(f"port {port} belongs to another user, so it was left alone")
    if pid is not None:
        top, _ = ps.top(pid)
        if ps.argv(top) != command or Path(ps.folder(top)).resolve() != folder:
            raise Problem(f"port {port} is used by something else ({ps.args[top][:80]}), so it was left alone")
        stop(ps.tree(top), port)
    log = Path(os.environ.get("XDG_STATE_HOME", "~/.local/state")).expanduser() / "tap2term" / f"{key}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "wb") as out:            # its own session, so that it outlives this service
        child = subprocess.Popen([os.environ.get("SHELL") or "/bin/sh", "-lic", "exec " + shlex.join(command)], cwd=folder,
                                 stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
    threading.Thread(target=child.wait, daemon=True).start()
    for _ in range(60):
        time.sleep(0.5)
        if port_open(port):
            return
        if child.returncode is not None:
            break
    last = [x.strip() for x in log.read_text(errors="replace").splitlines() if x.strip()][-1:]
    raise Problem(f"it did not come up on port {port}: {last[0][:200] if last else 'no output'} (log: {log})")


def stop(pids: list[int], port: int) -> None:
    for sig, tries in ((signal.SIGTERM, 32), (signal.SIGKILL, 12)):
        for pid in pids:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        for _ in range(tries):
            time.sleep(0.25)
            if not port_open(port):
                return
    raise Problem(f"the server on port {port} does not stop")


def detect() -> list[dict]:
    """Buttons for the development servers that run right now. Changes nothing."""
    ps, found = Processes(), {}
    pm2, launchd = pm2_apps(), launchd_jobs()
    for port, pid in sorted(ps.listening().items()):
        top, by_hand = ps.top(pid)
        words = " ".join(dict.fromkeys((ps.args[pid], ps.args[top])))
        label = next((name for rule, name in KINDS if rule.search(words)), None)
        family = {pid, top, ps.parent.get(top)}
        app = next((name for p, name in pm2.items() if p in family), None)
        if not label and not app:
            continue
        folder = ps.folder(top)
        if label == "Uvicorn" and uses_fastapi(folder):
            label = "FastAPI"
        unit = None if by_hand else systemd_unit(ps, pid)
        job = None if by_hand else next((launchd[p] for p in family if p in launchd), None)
        if app:
            how, action = "pm2", {"command": ["pm2", "restart", app]}
        elif unit:
            how, action = "systemd", {"command": ["systemctl", "--user", "restart", unit]}
        elif job:
            how, action = "launchd", {"command": ["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{job}"]}
        else:
            how, action = "started by hand", {"server": {"dir": folder, "command": ps.argv(top), "port": port}}
        name = f"{label or app} · {Path(folder).name or 'home'}"
        # One server can hold several ports (hot reload, inspector): the lowest is the one to know.
        found.setdefault(json.dumps(action if how != "started by hand" else [folder, ps.argv(top)]),
                         {"how": how, "port": port, "button": {"id": slug(name), "label": f"Restart {name}", **action}})
    for name, ports in containers():
        found[name] = {"how": "container", "port": ports, "button": {
            "id": slug(name), "label": f"Restart {name}", "command": [container_cli(), "restart", name]}}
    out, ids = list(found.values()), set()
    for x in out:
        base, n = x["button"]["id"], 2
        while x["button"]["id"] in ids:
            x["button"]["id"], n = f"{base[:29]}-{n}", n + 1
        ids.add(x["button"]["id"])
        if x["how"] in ("systemd", "launchd", "pm2"):
            x["button"]["check"] = f"http://localhost:{x['port']}/"
    return out


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:32].strip("-") or "server"


def uses_fastapi(folder: str) -> bool:
    for name in ("pyproject.toml", "requirements.txt", "Pipfile"):
        try:
            if "fastapi" in (Path(folder) / name).read_text(errors="replace").lower():
                return True
        except OSError:
            pass
    return False


def systemd_unit(ps: Processes, pid: int) -> str | None:
    """The user service that runs this process. A process left behind by a terminal still carries the
    terminal's service (say herdr.service), so the service's main process must be one of its parents."""
    try:
        units = re.findall(r"/user@\d+\.service/(?:[^/\n]+\.slice/)*([^/\n]+\.service)", Path(f"/proc/{pid}/cgroup").read_text())
    except OSError:
        return None
    if not units:
        return None
    try:
        main = int(run(["systemctl", "--user", "show", "-p", "MainPID", "--value", units[-1]]).strip() or 0)
    except (Problem, ValueError):
        return None
    while pid > 1 and pid != main:
        pid = ps.parent.get(pid, 0)
    return units[-1] if main and pid == main else None


def launchd_jobs() -> dict[int, str]:
    if platform.system() != "Darwin":
        return {}
    rows = [line.split("\t") for line in run(["launchctl", "list"]).splitlines()[1:]]
    return {int(r[0]): r[2] for r in rows if len(r) == 3 and r[0].isdigit() and not r[2].startswith(("com.apple.", "application."))}


def pm2_apps() -> dict[int, str]:
    try:
        return {a["pid"]: a["name"] for a in json.loads(run(["pm2", "jlist"], 10)) if a.get("pid")} if shutil.which("pm2") else {}
    except (Problem, ValueError, KeyError, TypeError):
        return {}


def container_cli() -> str:
    return "docker" if shutil.which("docker") else "podman"


def containers() -> list[tuple[str, str]]:
    """(name, ports) of running containers with a published port, databases left out."""
    try:
        rows = [x.split("\t") for x in run([container_cli(), "ps", "--format", "{{.Names}}\t{{.Image}}\t{{.Ports}}"], 10).splitlines()]
    except Problem:
        return []
    return [(r[0], ", ".join(sorted(set(re.findall(r":(\d+)->", r[2]))))) for r in rows
            if len(r) == 3 and "->" in r[2] and not DATABASES.search(r[0] + " " + r[1])]


# --- folders --------------------------------------------------------------------------------

FIND_S, FIND_DEPTH, FIND_MOST = 1.5, 6, 50
NOT_SEARCHED = {"node_modules", "bower_components", "__pycache__", "venv", "site-packages", "vendor", "target", "Pods"}


class Folders:
    """Everything below root, without hidden folders, symlinks resolved before the check."""

    def __init__(self, root: str):
        self.root = Path(root).expanduser().resolve()

    def get(self, rel: object) -> Path | None:
        if not isinstance(rel, str) or len(rel) > 1024 or "\0" in rel:
            return None
        try:
            p = (self.root / rel.lstrip("/")).resolve()
            parts = p.relative_to(self.root).parts
        except (ValueError, OSError, RuntimeError):
            return None
        return p if p.is_dir() and not any(x.startswith(".") for x in parts) else None

    def rel(self, p: Path) -> str:
        s = p.relative_to(self.root).as_posix()
        return "" if s == "." else s

    def listing(self, p: Path) -> dict:
        try:
            names = sorted((d.name for d in p.iterdir() if not d.name.startswith(".") and d.is_dir()), key=str.lower)
        except OSError as e:
            raise Problem(f"cannot list this folder: {e.strerror}") from None
        names = [n for n in names if self.get(self.rel(p / n)) is not None] if len(names) < 500 else names
        return {"path": self.rel(p), "parent": None if p == self.root else self.rel(p.parent), "dirs": names}

    def find(self, p: Path, text: str) -> dict:
        """Folders further down with `text` in their name, the nearest first. Leaves out the ones directly in `p`: the page has those."""
        text, found, level, end = text.strip().lower(), [], [p], time.monotonic() + FIND_S
        for depth in range(FIND_DEPTH if text else 0):
            below = []
            for folder in level:
                if time.monotonic() > end:
                    return {"dirs": found, "more": True}
                try:
                    with os.scandir(folder) as entries:
                        names = sorted((e.name for e in entries if e.is_dir(follow_symlinks=False)
                                        and not e.name.startswith(".") and e.name not in NOT_SEARCHED), key=str.lower)
                except OSError:
                    continue
                below += [folder / n for n in names]
                if depth:
                    found += [(folder / n).relative_to(p).as_posix() for n in names if text in n.lower()]
                if len(found) > FIND_MOST:
                    return {"dirs": found[:FIND_MOST], "more": True}
            level = below
        return {"dirs": found, "more": False}


# --- keys -----------------------------------------------------------------------------------
# The phone can add or replace one value in a folder's .env. It never gets a value back, only the names.

ENV_FILE = re.compile(r"\.env(?:\.(?!example|sample|template|dist|bak|old|orig)[A-Za-z0-9_-]+)*|\.dev\.vars")
EXAMPLES = (".env.example", ".env.sample", ".env.template", ".env.dist", "env.example", ".dev.vars.example")
KEY_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
# These make a program run other code, and the page must not be able to send a command.
RUNS_CODE = re.compile(r"PATH|SHELL|IFS|BASH_.*|PROMPT_COMMAND|EDITOR|VISUAL|PAGER|BROWSER|LD_.*|DYLD_.*|NODE_(OPTIONS|PATH)|PYTHON.*|PERL5.*|"
                       r"RUBY(OPT|LIB)|GIT_(?:SSH.*|EXTERNAL_DIFF|ASKPASS|PAGER|EDITOR|CONFIG.*|EXEC_PATH|PROXY_COMMAND)|JAVA_TOOL_OPTIONS|_JAVA_OPTIONS|JDK_JAVA_OPTIONS|PHP_INI_SCAN_DIR|PHPRC|NPM_CONFIG_.*", re.I)
MAX_VALUE, MAX_ENV = 4096, 1 << 20
INVISIBLE = "\u200b\u200c\u200d\u2060\ufeff"
# Common keys: the service, and how its values start where that is certain.
KNOWN = {
    "STRIPE_SECRET_KEY": ("Stripe", "sk_", "rk_"), "STRIPE_PUBLISHABLE_KEY": ("Stripe", "pk_"), "STRIPE_WEBHOOK_SECRET": ("Stripe", "whsec_"),
    "PAYPAL_CLIENT_ID": ("PayPal",), "PAYPAL_CLIENT_SECRET": ("PayPal",),
    "ANTHROPIC_API_KEY": ("Anthropic", "sk-ant-"), "OPENAI_API_KEY": ("OpenAI", "sk-"), "GEMINI_API_KEY": ("Gemini",),
    "SUPABASE_URL": ("Supabase",), "SUPABASE_PUBLISHABLE_KEY": ("Supabase", "sb_publishable_"), "SUPABASE_SECRET_KEY": ("Supabase", "sb_secret_"),
    "SUPABASE_ANON_KEY": ("Supabase",), "SUPABASE_SERVICE_ROLE_KEY": ("Supabase",),
    "AWS_ACCESS_KEY_ID": ("AWS", "AKIA", "ASIA"), "AWS_SECRET_ACCESS_KEY": ("AWS",), "AWS_REGION": ("AWS",),
    "CLOUDFLARE_API_TOKEN": ("Cloudflare",), "CLOUDFLARE_ACCOUNT_ID": ("Cloudflare",),
    "GITHUB_TOKEN": ("GitHub", "ghp_", "github_pat_", "gho_", "ghs_"),
    "RESEND_API_KEY": ("Resend", "re_"), "SENDGRID_API_KEY": ("SendGrid", "SG."), "SLACK_BOT_TOKEN": ("Slack", "xoxb-"),
    "TWILIO_ACCOUNT_SID": ("Twilio", "AC"), "TWILIO_AUTH_TOKEN": ("Twilio",), "TELEGRAM_BOT_TOKEN": ("Telegram",),
    "SENTRY_DSN": ("Sentry", "https://"), "DATABASE_URL": ("Database",),
}
GUESS = {start: name for name, (_, *starts) in KNOWN.items() for start in starts if start not in ("AC", "https://")}
PUBLIC_VALUES = ("pk_", "sb_publishable_", "AKIA", "ASIA")
PUBLIC_NAMES = re.compile(r"(?:NEXT_|NUXT_|EXPO_)?PUBLIC_|VITE_|REACT_APP_|GATSBY_")
ASSIGN = re.compile(r"""([ \t]*(?:export[ \t]+)?)([A-Za-z_][\w.-]*)([ \t]*=[ \t]*?)"""
                    r"""('[^']*'|"(?:\\.|[^"\\])*"|(?![ \t]*['"]).*?)([ \t]+\#.*|[ \t]*)""")
OPENS = re.compile(r"""[ \t]*(?:export[ \t]+)?([A-Za-z_][\w.-]*)[ \t]*=[ \t]*(['"])(.*)""")


def env_entries(text: str) -> dict[str, tuple[int, re.Match | None, bool]]:
    """name: (line number, its parts or None if it is too odd to change, has a value). The last one wins, as in dotenv."""
    out, lines, i = {}, [x.rstrip("\r") for x in text.split("\n")], 0
    while i < len(lines):
        m, opens = ASSIGN.fullmatch(lines[i]), OPENS.fullmatch(lines[i])
        if m:
            out[m[2]] = (i, m, m[4].strip() not in ("", "''", '""'))
        elif opens:
            out[opens[1]] = (i, None, True)
            if opens[2] not in opens[3]:        # a value over several lines: skip to its end
                i = next((n for n in range(i + 1, len(lines)) if opens[2] in lines[n]), i)
        i += 1
    return out


def guess_name(value: str) -> str | None:
    return GUESS.get(max((s for s in GUESS if value.startswith(s)), key=len, default=""))


def clean_value(name: str, raw: str) -> tuple[str, list[str]]:
    """The value without what copying adds, and what was taken off."""
    notes, value = [], raw.translate({ord(c): None for c in INVISIBLE})
    if value != raw:
        notes.append("Removed invisible characters")
    for where, cut in (("start", value[:len(value) - len(value.lstrip())]), ("end", value[len(value.rstrip()):])):
        if cut and value.strip():
            what = ["a line break"] * bool(set(cut) & set("\r\n")) + ["a space"] * bool(set(cut) - set("\r\n"))
            notes.append(f"Removed {' and '.join(what)} at the {where}")
    value = value.strip()
    whole = re.match(rf"(?:export\s+)?{re.escape(name)}\s*=\s*", value)
    if whole:
        value = value[whole.end():]
        if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        notes.append(f"Removed {name}= in front")
    return value, notes


def quoted(value: str) -> str:
    """As it must stand in the file. Bare where possible: `docker --env-file` keeps quotes as part of the value."""
    if re.fullmatch(r"[A-Za-z0-9_./:@%+=,-]+", value):
        return value
    if "'" not in value:
        return f"'{value}'"
    if not re.search(r'["$`\\]', value):
        return f'"{value}"'
    raise Problem("this value mixes quotes and special characters, which programs read differently: enter it at the computer")


def doubts(name: str, value: str) -> str | None:
    """Why this is probably the wrong value for this name."""
    if "..." in value or "\u2026" in value or "\u2022" in value:
        return "This looks shortened, as a dashboard shows it. Use the copy button there to get the whole key."
    guess, (site, *starts) = guess_name(value), KNOWN.get(name, ("",))
    if starts and not value.startswith(tuple(starts)):
        return f"{name} normally starts with {' or '.join(starts)}. " + (f"This looks like {guess}." if guess else "This one does not.")
    if PUBLIC_NAMES.match(name) and guess and not value.startswith(PUBLIC_VALUES):
        return f"This looks like a secret ({guess}), but values named {PUBLIC_NAMES.match(name)[0]}… end up in the web page, where everybody can read them."
    return None


def git_keeps(file: Path) -> str | None:
    """None when the file stays out of git, "tracked" when git has it already, "open" when the next commit could take it."""
    def git(*args):
        try:                                    # no fsmonitor: a repository's settings must not run anything here
            return subprocess.run(["git", "-C", str(file.parent), "-c", "core.fsmonitor=false", *args, "--", file.name],
                                  capture_output=True, text=True, timeout=10, env=os.environ | {"LC_ALL": "C"})
        except FileNotFoundError:
            return None
        except subprocess.TimeoutExpired:
            raise Problem("git did not answer") from None
    p = git("check-ignore", "-q")
    if p is None or p.returncode == 0 or "not a git repository" in p.stderr:
        return None
    if p.returncode != 1:
        raise Problem(f"git cannot tell whether it ignores {file.name}: {p.stderr.strip()[-200:]}")
    return "tracked" if git("ls-files", "--error-unmatch").returncode == 0 else "open"


def read_env(file: Path) -> str:
    try:
        if not file.exists():
            return ""
        if not file.is_file() or file.stat().st_size > MAX_ENV:
            raise Problem(f"{file.name} is not a normal .env file")
        return file.read_bytes().decode("utf-8")
    except OSError as e:
        raise Problem(f"cannot read {file.name}: {e.strerror}") from None
    except UnicodeDecodeError:
        raise Problem(f"{file.name} is not a text file") from None


def write_env(file: Path, text: str) -> None:
    """All or nothing. A new file is for this user only, an old one keeps its rights."""
    tmp = None
    try:
        mode = file.stat().st_mode & 0o777 if file.exists() else 0o600
        fd, tmp = tempfile.mkstemp(prefix=".env.", dir=file.parent)
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, file)
    except OSError as e:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
        raise Problem(f"cannot write {file.name}: {e.strerror}") from None


class Keys:
    def __init__(self, folders: Folders):
        self.folders, self.lock = folders, threading.Lock()

    def target(self, folder: Path, name: str) -> Path:
        """The real file: a .env is often a link to another project's, which must be within reach too."""
        real = (folder / name).resolve()
        if self.folders.get(os.path.relpath(real.parent, self.folders.root)) != real.parent or not ENV_FILE.fullmatch(real.name):
            raise Problem(f"{name} is a link to a place this page cannot reach")
        return real

    def look(self, folder: Path) -> dict:
        """The .env files here and one level down, with the names in them and in their example. No values."""
        files = []
        below = [d for d in (self.folders.get(self.folders.rel(folder / n)) for n in self.folders.listing(folder)["dirs"]) if d]
        for d in [folder] + [x for x in below if x.parent == folder]:
            try:
                there = {x.name for x in d.iterdir() if x.name.startswith((".", "env."))}
            except OSError:
                continue
            wanted = [n for e in EXAMPLES if e in there for n in self.names(d / e)]
            envs = sorted(n for n in there if ENV_FILE.fullmatch(n))
            if ".env" not in envs and (d == folder or (wanted and not envs)):
                envs.insert(0, ".env")
            for name in envs:
                try:
                    has = {k: v[2] for k, v in env_entries(read_env(self.target(d, name))).items() if KEY_NAME.fullmatch(k)}
                except Problem:
                    continue
                files.append({"path": self.folders.rel(d), "file": name, "label": ("" if d == folder else d.name + "/") + name, "new": name not in there,
                              "names": [{"name": n, "set": has.get(n, False)} for n in dict.fromkeys([*wanted, *has])]})
        return {"files": files, "known": [{"name": n, "site": site} for n, (site, *_) in KNOWN.items()], "guess": GUESS}

    def names(self, example: Path) -> list[str]:
        try:
            return [n for n in env_entries(read_env(self.folders.root / example.resolve().relative_to(self.folders.root))) if KEY_NAME.fullmatch(n)]
        except (Problem, ValueError, OSError):
            return []

    def save(self, rel: object, file: object, name: object, raw: object, yes: object) -> tuple[int, dict]:
        folder = self.folders.get(rel)
        if folder is None or not isinstance(file, str) or not ENV_FILE.fullmatch(file):
            return 404, {"error": "no such file"}
        if not isinstance(name, str) or not KEY_NAME.fullmatch(name):
            return 400, {"error": "a name has letters, digits and _ only, and starts with a letter"}
        if RUNS_CODE.fullmatch(name):
            return 400, {"error": f"{name} can make programs run other code: set it at the computer"}
        value, notes = clean_value(name, raw if isinstance(raw, str) else "")
        if not value:
            return 400, {"error": "the value is empty"}
        if "\n" in value or "\r" in value:
            return 400, {"error": "the value has several lines. Copy the key alone; a key that really has several lines must be entered at the computer"}
        if len(value) > MAX_VALUE or not value.isprintable():
            return 400, {"error": "that is not a key: too long, or with control characters"}
        yes, written = yes if isinstance(yes, list) else [], quoted(value)
        with self.lock:
            real = self.target(folder, file)
            text, git = read_env(real), git_keeps(real)
            if git == "tracked":
                return 400, {"error": f"{real.name} is part of the git repository, so the key would end up in its history. Choose another file"}
            at, parts, has = env_entries(text).get(name, (None, None, False))
            if at is not None and parts is None:
                return 400, {"error": f"{name} is written over several lines or in an unusual way: change it at the computer"}
            ask = {"doubt": doubts(name, value), "replace": f"{name} already has a value in {file}. The old one will be gone." if has else None,
                   "ignore": f"Git does not ignore {real.name}, so the key could end up in a commit. t2t will add it to .gitignore." if git else None}
            ask = {k: v for k, v in ask.items() if v and k not in yes}
            if ask:
                return 409, {"error": " ".join(ask.values()), "ask": list(ask)}
            if git:
                self.ignore(real)
                notes.append(f"Added {real.name} to .gitignore")
            end = "\r" if "\r\n" in text else ""
            lines = text.split("\n")
            if parts:
                lines[at] = parts[1] + parts[2] + parts[3] + written + parts[5] + ("\r" if lines[at].endswith("\r") else "")
            else:
                if lines[-1].strip():
                    lines[-1] = lines[-1].rstrip("\r") + end
                else:
                    lines.pop()
                lines += [f"{name}={written}{end}", ""]
            write_env(real, "\n".join(lines))
        if value.startswith(("sk_live_", "rk_live_")):
            notes.append("This is a live key: it moves real money")
        return 200, {"name": name, "file": file, "ends": value[-4:] if len(value) >= 20 else "", "notes": notes}

    @staticmethod
    def ignore(file: Path) -> None:
        rules = file.parent / ".gitignore"
        try:
            if rules.is_symlink():
                raise Problem(".gitignore is a link: add the file to it at the computer")
            old = rules.read_bytes() if rules.exists() else b""
            with open(rules, "ab") as f:
                f.write(b"\n" * bool(old and not old.endswith(b"\n")) + f"/{file.name}\n".encode())
        except OSError as e:
            raise Problem(f"cannot write .gitignore: {e.strerror}") from None
        if git_keeps(file):
            raise Problem(f"git still does not ignore {file.name}: look at .gitignore at the computer")


# --- files ----------------------------------------------------------------------------------
# Files from the phone, the clipboard or a link into a folder, and a folder's files to the phone.

MAX_FILE, SHOWN_FILES, LINK_S = 50 << 20, 200, 120
MAX_ATTACHED, ATTACHED_DAYS, ATTACHED_ID = 10, 30, re.compile(r"[0-9a-f]{16}")
PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
            ".avif": "image/avif", ".svg": "image/svg+xml", ".ico": "image/x-icon"}
# Never listed, never handed out. Hidden files are left out as well, and so is every file with a private key at its start.
SECRET_FILE = re.compile(r".*\.(?:pem|key|p8|p12|pfx|jks|keystore|kdbx|ppk|gpg|age|tfstate|tfvars|env)(?:\..*)?|env\..*|id_(?:rsa|dsa|ecdsa|ed25519).*|"
                         r"(?:.*[-_.])?(?:credentials?|secrets?|service[-_]?account|client_secret)(?:[-_.].*)?\.(?:json|ya?ml|toml|ini|txt|csv)", re.I)


def file_name(name: object) -> str:
    name = name.strip() if isinstance(name, str) else ""
    if not name or name.startswith(".") or "/" in name or "\\" in name or not name.isprintable() or len(name.encode()) > 200:
        raise Problem("that name does not work: no slashes, no dot at the start, not too long")
    return name


def size_text(n: int) -> str:
    return f"{n / (1 << 20):.1f} MB" if n >= 1 << 20 else f"{max(1, n >> 10)} KB"


class Exists(Problem):
    """A file with this name is there, and nobody has said to replace it."""


class Files:
    def __init__(self, folders: Folders):
        self.folders, self.lock = folders, threading.Lock()

    def reach(self, folder: Path, name: str) -> Path | None:
        """The real file, if the phone may have it."""
        if name.startswith(".") or "/" in name or "\0" in name or SECRET_FILE.fullmatch(name):
            return None
        try:
            real = (folder / name).resolve()
            fine = real.is_file() and self.folders.get(os.path.relpath(real.parent, self.folders.root)) == real.parent
        except (OSError, ValueError, RuntimeError):
            return None
        return real if fine and not real.name.startswith(".") and not SECRET_FILE.fullmatch(real.name) else None

    def look(self, folder: Path) -> dict:
        found = []
        try:
            for name in os.listdir(folder):
                real = self.reach(folder, name)
                if real:
                    st = real.stat()
                    found.append({"name": name, "bytes": st.st_size, "size": size_text(st.st_size), "time": int(st.st_mtime),
                                  "picture": real.suffix.lower() in PICTURES, "type": mimetypes.guess_type(name)[0] or "application/octet-stream"})
        except OSError as e:
            raise Problem(f"cannot list this folder: {e.strerror}") from None
        found.sort(key=lambda f: -f["time"])
        return {"files": found[:SHOWN_FILES], "more": max(0, len(found) - SHOWN_FILES), "max": MAX_FILE}

    def open(self, rel: object, name: object):
        """The open file and its type, or None."""
        folder = self.folders.get(rel)
        real = self.reach(folder, name) if folder and isinstance(name, str) else None
        if real is None:
            return None
        try:
            f = open(real, "rb")
        except OSError as e:
            raise Problem(f"cannot read {name}: {e.strerror}") from None
        if b"PRIVATE KEY-----" in f.read(8192):
            f.close()
            raise Problem(f"{name} holds a private key: t2t does not hand it out")
        f.seek(0)
        return f, PICTURES.get(real.suffix.lower(), "application/octet-stream")

    def store(self, folder: Path, name: str, chunks, replace: bool) -> dict:
        """All or nothing: a file that breaks off half-way leaves nothing behind."""
        to = folder / name
        self.free(to, replace)
        tmp, size = folder / f".t2t-{os.urandom(6).hex()}", 0
        try:
            with open(tmp, "xb") as f:
                for chunk in chunks:
                    size += len(chunk)
                    if size > MAX_FILE:
                        raise Problem(f"too big: {MAX_FILE >> 20} MB at most")
                    f.write(chunk)
            with self.lock:
                self.free(to, replace)
                if to.exists():
                    os.chmod(tmp, to.stat().st_mode & 0o777)
                os.replace(tmp, to)
        except OSError as e:
            raise Problem(f"cannot save {name}: {e.strerror or 'the connection broke off'}") from None
        finally:
            if tmp.exists():
                tmp.unlink()
        return {"name": name, "size": size_text(size)}

    @staticmethod
    def free(to: Path, replace: bool) -> None:
        if to.is_symlink() or (to.exists() and not to.is_file()):
            raise Problem(f"{to.name} is a folder or a link here: choose another name")
        if to.exists() and not replace:
            raise Exists(f"{to.name} exists already")

    def upload(self, rel: object, name: object, chunks, replace: bool) -> tuple[int, dict]:
        folder = self.folders.get(rel)
        if folder is None:
            return 404, {"error": "no such folder"}
        try:
            return 201, self.store(folder, file_name(name), chunks, replace)
        except Exists as e:
            return 409, {"error": str(e), "ask": ["replace"]}

    def fetch(self, rel: object, link: object, name: object, replace: bool) -> tuple[int, dict]:
        folder = self.folders.get(rel)
        if folder is None:
            return 404, {"error": "no such folder"}
        conn, r = open_link(link)
        try:
            if r.status != 200:
                raise Problem(f"that website answers {r.status}: the link does not give the file")
            name = file_name(name)
            kind = (r.getheader("Content-Type") or "").split(";")[0].strip().lower()
            if kind == "text/html" and not name.lower().endswith((".html", ".htm")):
                raise Problem("that link opens a web page, not a file. Hold the picture there and copy the link of the picture itself")
            if "." not in name:
                name += {"image/jpeg": ".jpg"}.get(kind) or mimetypes.guess_extension(kind) or ""
            return 201, self.store(folder, name, link_chunks(r), replace)
        except Exists as e:
            return 409, {"error": str(e), "ask": ["replace"]}
        finally:
            conn.close()


class Attached:
    """Pictures and files for a first prompt. They wait outside the project, so that they never end up in git, each in a folder of its own."""

    def __init__(self, files: Files, place: Path | None = None):
        self.files = files
        self.place = place or Path(os.environ.get("XDG_STATE_HOME", "~/.local/state")).expanduser() / "tap2term" / "attached"

    def add(self, name: object, chunks) -> tuple[int, dict]:
        self.tidy()
        key = os.urandom(8).hex()
        folder = self.place / key
        try:
            self.place.mkdir(mode=0o700, parents=True, exist_ok=True)
            folder.mkdir(mode=0o700)
        except OSError as e:
            raise Problem(f"cannot save the file: {e.strerror}") from None
        try:
            made = self.files.store(folder, self.plain(name), chunks, False)
        except Problem:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return 201, {"id": key, **made}

    @staticmethod
    def plain(name: object) -> str:
        """A name that needs no quotes in a prompt."""
        name = unicodedata.normalize("NFKD", name if isinstance(name, str) else "").encode("ascii", "ignore").decode()
        stem, dot, end = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-").rpartition(".")
        return f"{stem[:80]}.{end[:10]}" if dot else end[:80] or "file"

    def paths(self, keys: object) -> list[Path] | None:
        """The files with these ids, or None if one of them is not there."""
        if not isinstance(keys, list) or len(keys) > MAX_ATTACHED:
            return None
        out = []
        for key in keys:
            if not isinstance(key, str) or not ATTACHED_ID.fullmatch(key) or not (self.place / key).is_dir():
                return None
            found = [f for f in (self.place / key).iterdir() if not f.name.startswith(".")]
            if len(found) != 1:
                return None
            out += found
        return out

    def tidy(self) -> None:
        old = time.time() - ATTACHED_DAYS * 86400
        try:
            for folder in self.place.iterdir():
                if ATTACHED_ID.fullmatch(folder.name) and not folder.is_symlink() and folder.stat().st_mtime < old:
                    shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass                                    # nothing there yet


def link_chunks(r):
    end = time.monotonic() + LINK_S
    try:
        while True:
            chunk = r.read1(1 << 16)
            if not chunk:
                break
            if time.monotonic() > end:
                raise Problem("that website is too slow")
            yield chunk
    except (OSError, http.client.HTTPException):
        raise Problem("the connection to that website broke off") from None
    if r.length:
        raise Problem("the connection to that website broke off")


def public_address(host: str, port: int) -> str:
    """The address to connect to. Links must not reach this computer, the home network or the tailnet."""
    try:
        found = [x[4][0] for x in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError):
        raise Problem("no website with that name") from None
    for text in found:
        ip = ipaddress.ip_address(text.partition("%")[0])
        wrapped = ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip in ipaddress.ip_network("64:ff9b::/96"))
        if not ip.is_global or ip.is_multicast or wrapped:
            raise Problem("that link leads into a private network: t2t only gets files from the internet")
    return found[0]


def open_link(link: object):
    """The connection and its answer, after at most five redirects. Every step is checked, and goes to the address that was checked."""
    for _ in range(6):
        try:
            url = urllib.parse.urlsplit(link.strip() if isinstance(link, str) and len(link) < 4096 else "")
            host, port = url.hostname, url.port or (443 if url.scheme == "https" else 80)
        except ValueError:
            host = None
        if not host or url.scheme not in ("http", "https") or url.username is not None:
            raise Problem("that is not a link to a file")
        conn = http.client.HTTPConnection(host, port, timeout=20)
        address = public_address(host, port)
        try:
            conn.sock = socket.create_connection((address, port), timeout=20)
            if url.scheme == "https":
                conn.sock = ssl.create_default_context().wrap_socket(conn.sock, server_hostname=host)
                conn.default_port = 443
            where = urllib.parse.quote(url.path or "/", safe="/%:@!$&'()*+,;=~-._") + ("?" + urllib.parse.quote(url.query, safe="/%:@!$&'()*+,;=~-._?") if url.query else "")
            conn.request("GET", where, headers={"User-Agent": "Mozilla/5.0 (compatible; tap2term)", "Accept": "*/*", "Accept-Encoding": "identity"})
            r = conn.getresponse()
        except (OSError, http.client.HTTPException, ValueError):
            conn.close()
            raise Problem("that website does not answer") from None
        if r.status not in (301, 302, 303, 307, 308) or not r.getheader("Location"):
            return conn, r
        link = urllib.parse.urljoin(link.strip(), r.getheader("Location"))
        conn.close()
    raise Problem("that link goes round in circles")


# --- updates --------------------------------------------------------------------------------

def version_number(text: object) -> tuple[int, ...] | None:
    return tuple(int(x) for x in text.split(".")) if isinstance(text, str) and re.fullmatch(r"\d{1,4}(\.\d{1,4}){1,2}", text) else None


def git(*args: str, timeout: float = 20) -> str:
    # hooks are switched off: an update runs nothing but git itself
    return run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(HERE), *args], timeout)


class Updates:
    """Asks GitHub once a day, while somebody has the page open, for the newest release; installs it when told to."""

    def __init__(self, on: bool, memory: Path | None = None):
        self.on, self.busy = on, threading.Lock()
        self.memory = memory or Path("~/.local/state/tap2term/update.json").expanduser()
        self.next, self.newest = 0.0, None
        try:
            known = json.loads(self.memory.read_text(encoding="utf-8"))
            self.next, self.newest = min(float(known["next"]), time.time() + 86400), known["newest"]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def available(self) -> str | None:
        """The newer version, if there is one. Never waits for GitHub."""
        if not self.on:
            return None
        if time.time() >= self.next:
            self.next = time.time() + 86400
            threading.Thread(target=self.look, daemon=True).start()
        found = version_number(self.newest)
        return self.newest if found and found > version_number(VERSION) else None

    def latest(self) -> bool:
        """Is this the newest release? No while that is not known, so that the page promises nothing."""
        found = version_number(self.newest) if self.on else None
        return bool(found) and found <= version_number(VERSION)

    def look(self) -> None:
        try:
            ask = urllib.request.Request(RELEASES, headers={"User-Agent": "tap2term", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(ask, timeout=20) as r:
                tag = json.loads(r.read(1 << 20))["tag_name"]
            self.newest = tag[1:] if tag.startswith("v") and version_number(tag[1:]) else None
        except urllib.error.HTTPError:
            pass
        except OSError:
            self.next = time.time() + 3600              # this computer was offline
        except (ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException):
            pass
        try:
            self.memory.parent.mkdir(parents=True, exist_ok=True)
            self.memory.write_text(json.dumps({"next": self.next, "newest": self.newest}), encoding="utf-8")
        except OSError:
            pass

    def install(self, version: object) -> None:
        """Bring this folder to the release, or change nothing. The new version runs after a restart."""
        if not self.on or version != self.available() or version is None:
            raise Problem("there is no such update")
        if not self.busy.acquire(blocking=False):
            raise Problem("the update is already running")
        try:
            by_hand = "Update it at the computer"
            try:
                own = Path(git("rev-parse", "--show-toplevel").strip()).resolve() == HERE
            except Problem:
                own = False
            if not own:
                raise Problem(f"t2t was not installed with git clone. {by_hand}")
            if git("status", "--porcelain", "--untracked-files=no").strip():
                raise Problem(f"somebody changed t2t's own files on this computer. {by_hand}")
            if git("rev-parse", "--abbrev-ref", "HEAD").strip() not in ("main", "HEAD"):
                raise Problem(f"t2t's folder is on a branch of its own. {by_hand}")
            try:
                git("fetch", "--quiet", "--no-tags", SOURCE, f"refs/tags/v{version}", timeout=90)
            except Problem:
                raise Problem("the update cannot be fetched from GitHub right now") from None
            commit, before = signed_commit(git("rev-parse", "FETCH_HEAD").strip(), version), git("rev-parse", "HEAD").strip()
            if git("merge-base", before, commit).strip() == commit:
                return                                  # the files are there already, only the restart was missing
            try:
                git("merge", "--quiet", "--ff-only", commit)
            except Problem:
                raise Problem(f"t2t's folder has commits or files of its own. {by_hand}") from None
            try:
                run([sys.executable, "-I", str(HERE / "tap2term.py"), "check"])
            except Problem as e:
                git("reset", "--quiet", "--keep", before)
                raise Problem(f"the new version does not run here, the old one is back: {e}") from None
        finally:
            self.busy.release()


def signed_commit(tag: str, version: str) -> str:
    """The commit a release's tag points to, once its signature and its own version number are right."""
    try:
        text = git("cat-file", "tag", tag)
    except Problem:
        text = ""
    at = text.find("-----BEGIN SSH SIGNATURE-----")
    head = re.match(r"object ([0-9a-f]{40,64})\ntype commit\ntag v([\d.]+)\n", text)
    good = False
    if at > 0 and head and head[2] == version:          # an old release under a new name does not pass
        with tempfile.TemporaryDirectory() as d:
            signers, signature = Path(d, "signers"), Path(d, "signature")
            signers.write_text(f"tap2term {RELEASE_KEY}\n", encoding="utf-8")
            signature.write_text(text[at:], encoding="utf-8")
            try:
                good = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(signers), "-I", "tap2term", "-n", "git", "-s", str(signature)],
                                      input=text[:at].encode(), capture_output=True, timeout=20).returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                raise Problem("the signature of the update cannot be checked: ssh-keygen is missing") from None
    if not good:
        raise Problem("this update is not signed by the maker of t2t. Nothing was installed")
    return head[1]


def restart_self() -> None:
    """The same process goes on with the new files, so it does not matter who started it."""
    sys.stdout.flush()
    os.execv(sys.executable, [sys.executable, "-I", str(HERE / "tap2term.py"), "serve"])


# --- logins ---------------------------------------------------------------------------------

def login_kind(button: dict) -> str | None:
    return next((k for k in LOGINS if k in button), None)


def login_tool(kind: str) -> str:
    return LOGINS[kind].get("tool") or LOGINS[kind]["login"][0]


def accounts(kind: str, who: str) -> list[dict]:
    """Who is logged in, as {id, name, active}; empty when the tool does not say. Raises a Problem when nobody is."""
    shown = [run([x.format(who) for x in command]) for command in LOGINS[kind]["check"]]
    if "accounts" not in LOGINS[kind]:
        return []
    try:
        found = LOGINS[kind]["accounts"](shown[0])
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        raise Problem(f"{login_tool(kind)} gave an answer t2t does not understand; is it up to date?") from None
    if not found:
        raise Problem("not logged in")
    return found


def active(found: list[dict]) -> str | None:
    return next((a["name"] for a in found if a["active"]), None)


class Login:
    """One login on the command line, open from the link it prints until the account is logged in.

    The code only fits the process that made the link, so the process stays open in between. gcloud itself refuses
    another account, aws asks before it changes a profile and gets no answer, and `proof` covers the others.
    """

    def __init__(self, button: dict, ended=lambda: None, way: str = "login"):
        self.name = login_kind(button)
        self.kind, self.who, self.tool = LOGINS[self.name], button[self.name], login_tool(self.name)
        self.output, self.url, self.device, self.result, self.ended, self.way = "", None, None, None, ended, way
        self.account = self.kind["name"].format(self.who)
        command = [x.format(self.who) for x in self.kind[way]]
        if button.get("scopes"):
            command += ["--scopes", button["scopes"]]
        self.keyboard, stdin = None, subprocess.DEVNULL if "device" in self.kind else subprocess.PIPE
        if "tries" in self.kind:
            self.keyboard, stdin = os.openpty()
        try:
            self.proc = subprocess.Popen(command, stdin=stdin,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         env=os.environ | {"BROWSER": "none", "NO_COLOR": "1"})      # no window on the computer
        except FileNotFoundError:
            self.hang_up()
            raise Problem(f"{self.tool} is not installed, or not on the service's PATH") from None
        finally:
            if self.keyboard is not None:
                os.close(stdin)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.timer = threading.Timer(LOGIN_OPEN_S, self.cancel)
        self.timer.daemon = True
        self.timer.start()

    def _read(self) -> None:
        for chunk in iter(lambda: os.read(self.proc.stdout.fileno(), 4096), b""):
            self.output += chunk.decode(errors="replace")
        if "device" in self.kind:
            self.proc.wait()
            try:
                self.verify()
                self.result = "ok"
            except Problem as e:
                self.result = str(e)
            self.ended()

    def link(self) -> dict:
        deadline = time.monotonic() + LOGIN_LINK_S
        while time.monotonic() < deadline:
            ended = not self.reader.is_alive()
            link = self.kind["link"].search(self.output)
            device = self.kind["device"].search(self.output) if "device" in self.kind else None
            if link and (device or "device" not in self.kind or self.way == "manage"):
                self.device, self.url = device and device[1], link[1]
                if self.device:                             # saves typing it, where the page looks at this
                    self.url += "?user_code=" + urllib.parse.quote(self.device)
                if self.name == "gcloud_app_login":        # it takes no account: preselect it on Google's page
                    self.url += "&login_hint=" + urllib.parse.quote(self.who)
                return self.state()
            if ended or "already logged in" in self.output:       # eas asks whether to go on
                break
            time.sleep(0.1)
        self.cancel()
        raise Problem(self.why(f"{self.tool} showed no login link"))

    def waiting(self) -> bool:
        return self.url is not None and (self.result is None if "device" in self.kind else self.proc.poll() is None)

    def state(self) -> dict:
        """The link and, for a device login, the code to enter there, while it waits; then how a device login ended."""
        waiting = self.waiting()
        return {"link": self.url if waiting else None, "device": self.device if waiting else None, "result": self.result, "account": self.account}

    def finish(self, code: str) -> None:
        try:
            if self.kind.get("callback"):
                self.call_back(code)
            elif self.keyboard is not None:     # the same code for every try, or a wrong one leaves it waiting
                os.write(self.keyboard, (code + "\n").encode() * self.kind["tries"])
            else:
                self.proc.stdin.write(code.encode() + b"\n")
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(LOGIN_CHECK_S)
        except OSError:
            pass                            # it ended by itself; its output says why
        except subprocess.TimeoutExpired:
            self.cancel()
            raise Problem(f"{self.tool} did not answer") from None
        self.cancel()
        self.verify()
        self.ended()

    def call_back(self, address: str) -> None:
        """Open the pasted address here, where the login listens. Its port comes from our own link, not from the page."""
        port = urllib.parse.urlsplit(urllib.parse.parse_qs(urllib.parse.urlsplit(self.url).query)["redirect_uri"][0]).port
        connection = http.client.HTTPConnection("localhost", port, timeout=LOGIN_CHECK_S)
        try:
            connection.request("GET", "/auth/callback?" + urllib.parse.urlsplit(address).query)
            connection.getresponse()
        except http.client.HTTPException:
            pass                            # the process says whether it worked
        finally:
            connection.close()

    def verify(self) -> None:
        if self.proc.returncode < 0:
            raise Problem("this login has ended, start again")
        if self.proc.returncode:
            raise Problem(self.why(f"{self.tool} refused the login"))
        if self.way == "login" and not self.kind.get("proof"):
            return
        now = active(accounts(self.name, self.who))
        if self.way == "login" and (now or "").lower() != self.who.lower():
            raise Problem(f"that is another account than {self.who}")
        self.account = now or self.account

    def why(self, otherwise: str) -> str:
        if threading.current_thread() is not self.reader:
            self.reader.join(2)
        if "Do you want to overwrite" in self.output:
            return "that is another AWS login than this profile uses"
        if "already logged in" in self.output:
            return "already logged in"
        errors = re.findall(r"(?:ERROR\]?|Error|Couldn't log in|failed to authenticate via web browser): (?:\(\S+\) )?(.+)", self.output)
        return errors[-1].strip()[:300] if errors else otherwise

    def cancel(self) -> None:
        self.timer.cancel()
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.hang_up()

    def hang_up(self) -> None:
        if self.keyboard is not None:
            os.close(self.keyboard)
            self.keyboard = None


class LoginCheck:
    """Is `who` logged in? Asked in the background when the page opens, then every few minutes while it is open."""

    def __init__(self, kind: str, who: str):
        self.kind, self.who = kind, who
        self.up, self.thread, self.found, self.running, self.once_more = None, None, [], False, False
        self.lock = threading.Lock()
        self.asked = self.checked = -1e9

    def look(self) -> dict:
        now = time.monotonic()
        if now - self.asked > PAGE_AWAY_S or now - self.checked > LOGIN_FRESH_S:
            self.start()
        self.asked = now
        return {"up": self.up, "accounts": self.found, "checking": self.running}

    def start(self) -> None:
        with self.lock:
            self.checked = time.monotonic()
            self.once_more = True           # what a running check saw may be out of date
            if not self.running:
                self.running = True
                self.thread = threading.Thread(target=self._check, daemon=True)
                self.thread.start()

    def _check(self) -> None:
        while True:
            with self.lock:
                if not self.once_more:
                    self.running = False
                    return
                self.once_more = False
            try:
                self.found = accounts(self.kind, self.who)
                self.up = True
            except Problem:
                self.found, self.up = [], False


# --- web ------------------------------------------------------------------------------------

class App:
    def __init__(self, cfg: dict, terminal=None):
        self.cfg, self.terminal = cfg, terminal or terminal_for(cfg)
        self.folders, self.titles = Folders(cfg["root"]), Titles(self.terminal)
        self.keys, self.files = Keys(self.folders), Files(self.folders)
        self.attached = Attached(self.files)
        self.updates = Updates(cfg["updates"])
        self.buttons = {b["id"]: b for b in cfg["buttons"]}
        self.last, self.lock, self.whois_cache = {}, threading.Lock(), {}
        self.logins, self.login_lock = {}, threading.Lock()
        self.checks = {b["id"]: LoginCheck(k, b[k]) for b in cfg["buttons"] for k in LOGINS if k in b}

    def user(self, peer: str, headers) -> str | None:
        """Who is asking, or None. The proof comes from Tailscale, never from the page."""
        if self.cfg["auth"] == "serve":     # `tailscale serve` strips these headers from outside requests
            who = headers.get("Tailscale-User-Login") if peer in ("127.0.0.1", "::1") else None
        else:
            who = self._whois((headers.get("X-Real-IP") or "").strip()) if peer in self.cfg["trusted_proxies"] else None
        return who if who and who in self.cfg["allowed_users"] else None

    def _whois(self, ip: str) -> str | None:
        if not re.fullmatch(r"[0-9a-fA-F.:]{3,45}", ip):
            return None
        at, who = self.whois_cache.get(ip, (-1e9, None))
        if time.monotonic() - at > 60:
            try:
                who = json.loads(run([tailscale_cli(), "whois", "--json", ip], 5))["UserProfile"]["LoginName"]
            except (Problem, ValueError, KeyError, TypeError):
                who = None
            self.whois_cache[ip] = (time.monotonic(), who)
        return who

    def cooldown(self, key: str, seconds: int, take: bool = False) -> int:
        with self.lock:
            left = seconds - (time.monotonic() - self.last.get(key, -1e9))
            if left <= 0 and take:
                self.last[key] = time.monotonic()
            return max(0, int(left) + 1) if left > 0 else 0

    def status(self, user: str) -> dict:
        def rel(path):
            p = self.folders.get(os.path.relpath(Path(path).expanduser().resolve(), self.folders.root))
            return None if p is None else self.folders.rel(p)
        favorites = [{"label": f.get("label") or Path(f["path"]).name, "path": rel(f["path"])} for f in self.cfg["favorites"]]
        return {"user": user, "version": VERSION, "update": self.updates.available(), "latest": self.updates.latest(), "host": platform.node().split(".")[0], "start_dir": rel(self.cfg["start_dir"]) or "",
                "favorites": [f for f in favorites if f["path"] is not None],
                "colors": {p: c for p, c in ((rel(f), c) for f, c in self.cfg["colors"].items()) if p is not None},
                "buttons": [{"id": b["id"], "label": b.get("label") or b["id"], "up": is_up(b),
                             "cooldown": self.cooldown(b["id"], BUTTON_COOLDOWN_S),
                             **self.login_state(b)} for b in self.cfg["buttons"]]}

    def start(self, rel: object, trust: bool = False, model: object = None, prompt: object = None,
              attached: object = None, color: object = None) -> tuple[int, dict]:
        folder, model, prompt = self.folders.get(rel), model or "", prompt or ""
        if folder is None:
            return 404, {"error": "no such folder"}
        if not isinstance(model, str) or model and not MODEL.fullmatch(model):
            return 400, {"error": "no such model"}
        if color not in (None, "", *COLORS):
            return 400, {"error": "no such color"}
        if not isinstance(prompt, str) or len(prompt) > MAX_PROMPT:
            return 400, {"error": f"the prompt is too long: {MAX_PROMPT} letters at most"}
        # no control characters: a terminal could take them for keys
        prompt = "".join(c for c in prompt.replace("\r\n", "\n").replace("\r", "\n") if c in "\n\t" or c.isprintable() or ord(c) > 159).strip()
        try:
            prompt.encode()
        except UnicodeEncodeError:
            return 400, {"error": "the prompt has broken letters in it"}
        files = self.attached.paths(attached or [])
        if files is None:
            return 400, {"error": "an attached file is not there any more: add it again"}
        if files:                               # Claude reads what stands behind an @ before it answers
            prompt = f"{prompt}\n\nAttached: ".lstrip() + " ".join(f'@"{f}"' if " " in str(f) else f"@{f}" for f in files)
        wait = self.cooldown(":start", START_COOLDOWN_S, take=True)
        if wait:
            return 429, {"error": f"just started one, try again in {wait} s"}
        try:
            made = start_session(self.cfg, folder, self.terminal, trust, model, prompt, files, color)
        except Untrusted as e:
            with self.lock:
                self.last.pop(":start", None)       # the answer may come at once
            return 409, {"error": str(e), "untrusted": True}
        self.titles.watch(made["target"], made["name"])
        return 201, {"url": made["url"], "name": made["name"]}

    def mkdir(self, rel: object, name: object) -> tuple[int, dict]:
        parent = self.folders.get(rel)
        if parent is None:
            return 404, {"error": "no such folder"}
        if not isinstance(name, str) or not NAME.match(name):
            return 400, {"error": "letters, digits, spaces, dots, dashes only"}
        try:
            (parent / name).mkdir()
        except FileExistsError:
            return 409, {"error": "exists already"}
        except OSError as e:
            return 500, {"error": e.strerror or "failed"}
        return 201, {"path": self.folders.rel(parent / name)}

    def login_state(self, button: dict) -> dict:
        """For a login button: its account, whether it is logged in, and the link while a login waits for its code."""
        kind = login_kind(button)
        if kind is None:
            return {}
        login = self.logins.get(button["id"])
        can = [x for x in ("other", "manage", "switch", "logout", "one") if x in LOGINS[kind]]
        return {"login": LOGINS[kind]["name"].format(button[kind]), "can": can + ["again"] * LOGINS[kind].get("again", True), "site": LOGINS[kind]["site"],
                "callback": "callback" in LOGINS[kind], "waits": "device" in LOGINS[kind],
                **(login.state() if login else {"link": None}),
                **self.checks[button["id"]].look()}

    def account(self, key: str, step: str, which: object) -> tuple[int, dict]:
        """Switch to an account that is logged in, or log one out."""
        kind = login_kind(self.buttons[key])
        does, who = LOGINS[kind], self.buttons[key][kind]
        if step not in does:
            return 404, {"error": "no such button"}
        if "{}" in does[step] and which not in [a["id"] for a in self.checks[key].found]:
            return 409, {"error": "that account is not logged in"}
        which, _, live = str(which).partition(":")
        try:
            run([x.format(which, who=who) for x in does[step]] + ["--live"] * bool(live and step == "switch"), timeout=LOGIN_CHECK_S)
        finally:
            self.checks[key].start()
        return 200, {"ok": True}

    def login(self, key: str, step: str, code: object, way: object = None) -> tuple[int, dict]:
        button = self.buttons.get(key)
        kind = login_kind(button or {})
        if kind is None or step not in ("", "code", "cancel", "switch", "logout"):
            return 404, {"error": "no such button"}
        with self.login_lock:
            login = self.logins.get(key)
            if step in ("switch", "logout"):
                return self.account(key, step, code)
            if step == "code":
                if login is None or not login.waiting():
                    return 409, {"error": "this login has ended, start again"}
                code = code.strip() if isinstance(code, str) else ""
                if "code" not in LOGINS[kind] or not LOGINS[kind]["code"].fullmatch(code):
                    what = "address that starts with http://localhost" if "callback" in LOGINS[kind] else f"code from the {LOGINS[kind]['site']} page"
                    return 400, {"error": f"that is not the {what}"}
                login.finish(code)
                return 200, {"account": login.account}
            if login:
                login.cancel()
                del self.logins[key]
            if step == "cancel":
                return 200, {"ok": True}
            way = way if way in ("other", "manage") and way in LOGINS[kind] else "login"
            login = self.logins[key] = Login(button, self.checks[key].start, way)
            return 201, login.link()

    def update(self, version: object) -> tuple[int, dict]:
        with self.login_lock:
            if any(x.waiting() for x in self.logins.values()):
                return 409, {"error": "a login is still open. Finish or cancel it first"}
        self.updates.install(version)
        return 200, {"ok": True}

    def press(self, key: str) -> tuple[int, dict]:
        button = self.buttons.get(key)
        if button is None or login_kind(button):
            return 404, {"error": "no such button"}
        wait = self.cooldown(key, BUTTON_COOLDOWN_S, take=True)
        if wait:
            return 429, {"error": f"just pressed, try again in {wait} s"}
        if "server" in button:
            restart_server(button["id"], button["server"])
        else:
            run([os.path.expanduser(x) for x in button["command"]], timeout=60)
        return 200, {"ok": True}


def probe(url: str | None) -> bool | None:
    if not url:
        return None
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except (OSError, ValueError):
        return False


def is_up(button: dict) -> bool | None:
    if button.get("check") or "server" not in button:
        return probe(button.get("check"))
    return port_open(button["server"]["port"])


def handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "tap2term", ""

        def log_message(self, fmt, *args):
            print(fmt % args, flush=True)

        def reply(self, code: int, body: bytes | dict, ctype: str = "application/json") -> None:
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            for k, v in {"Content-Type": ctype, "Content-Length": str(len(body)), "Cache-Control": "no-store",
                         "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                         "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "connect-src 'self'; manifest-src 'self'; img-src 'self' blob:; form-action 'none'; base-uri 'none'"}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            user = app.user(self.client_address[0], self.headers)
            if not user:
                return self.reply(403, {"error": "not allowed"})
            url = urllib.parse.urlsplit(self.path)
            try:
                if url.path in STATIC:
                    name, ctype = STATIC[url.path]
                    return self.reply(200, (HERE / name).read_bytes(), ctype)
                if url.path == "/status":
                    return self.reply(200, app.status(user))
                query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                if url.path == "/file":
                    return self.hand_out(query.get("path", ""), query.get("name"))
                if url.path == "/find":
                    p = app.folders.get(query.get("path", ""))
                    return self.reply(404, {"error": "no such folder"}) if p is None else self.reply(200, app.folders.find(p, query.get("text", "")))
                if url.path in ("/dirs", "/keys", "/files"):
                    p, show = app.folders.get(query.get("path", "")), {"/dirs": app.folders.listing, "/keys": app.keys.look, "/files": app.files.look}[url.path]
                    return self.reply(404, {"error": "no such folder"}) if p is None else self.reply(200, show(p))
            except Problem as e:
                return self.reply(500, {"error": str(e)})
            return self.reply(404, {"error": "not found"})

        def hand_out(self, rel: str, name: str | None) -> None:
            """Always as a download: a page or a picture from a project must never run as part of this page."""
            if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
                return self.reply(403, {"error": "not allowed"})
            got = app.files.open(rel, name)
            if got is None:
                return self.reply(404, {"error": "no such file"})
            with got[0] as f:
                left = os.fstat(f.fileno()).st_size
                self.send_response(200)
                for k, v in {"Content-Type": got[1], "Content-Length": str(left), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                             "Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name, safe=""), "Referrer-Policy": "no-referrer",
                             "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'", "Cross-Origin-Resource-Policy": "same-origin"}.items():
                    self.send_header(k, v)
                self.end_headers()
                try:
                    while left > 0:
                        chunk = f.read(min(left, 1 << 16))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
                except OSError:
                    pass                            # the phone went away
                self.close_connection = True

        def upload(self, user: str, path: str, query: str) -> None:
            q = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
            size = self.headers.get("Content-Length") or ""
            if not size.isdigit() or int(size) > MAX_FILE:
                self.close_connection = True
                return self.reply(413, {"error": f"too big: {MAX_FILE >> 20} MB at most"})
            left = int(size)
            self.connection.settimeout(60)

            def chunks():
                nonlocal left
                while left:
                    chunk = self.rfile.read(min(left, 1 << 16))
                    if not chunk:
                        raise ConnectionError("the connection broke off")
                    left -= len(chunk)
                    yield chunk
            try:
                code, body = app.attached.add(q.get("name"), chunks()) if path == "/attach" else \
                    app.files.upload(q.get("path", ""), q.get("name"), chunks(), q.get("replace") == "1")
            except Problem as e:
                code, body = 500, {"error": str(e)}
            try:
                for _ in chunks():                  # a proxy reports an error of its own if the rest is not read
                    pass
            except OSError:
                self.close_connection = True
            print(f"{user} {path} {q.get('path', '')!r}: {code} {body.get('error', '')}", flush=True)
            return self.reply(code, body)

        def do_POST(self):
            user = app.user(self.client_address[0], self.headers)
            if not user:
                return self.reply(403, {"error": "not allowed"})
            # No other website can send this header without a CORS permission we never give.
            if self.headers.get("Origin") not in app.cfg["origins"] or self.headers.get("X-Tap2Term") != "1":
                return self.reply(403, {"error": f"open the page at {app.cfg['origins'][0]}"})
            url = urllib.parse.urlsplit(self.path)
            if url.path in ("/upload", "/attach"):
                return self.upload(user, url.path, url.query)
            try:
                size = int(self.headers.get("Content-Length") or 0)
                most = MAX_PROMPT * 12 + 1000 if self.path == "/session" else MAX_BODY       # JSON writes one emoji as 12 letters
                data = json.loads(self.rfile.read(size)) if 0 < size <= most else {}
                if not isinstance(data, dict):
                    raise ValueError
            except ValueError:
                return self.reply(400, {"error": "bad request"})
            try:
                if self.path == "/session":
                    code, body = app.start(data.get("path"), data.get("trust") is True, data.get("model"), data.get("prompt"), data.get("files"),
                                           data.get("color"))
                elif self.path == "/mkdir":
                    code, body = app.mkdir(data.get("path"), data.get("name"))
                elif self.path == "/key":
                    code, body = app.keys.save(data.get("path"), data.get("file"), data.get("name"), data.get("value"), data.get("yes"))
                elif self.path == "/fetch":
                    code, body = app.files.fetch(data.get("path"), data.get("link"), data.get("name"), data.get("replace") is True)
                elif self.path == "/update":
                    code, body = app.update(data.get("version"))
                elif self.path.startswith("/button/"):
                    code, body = app.press(self.path.removeprefix("/button/"))
                elif self.path.startswith("/login/"):
                    key, _, step = self.path.removeprefix("/login/").partition("/")
                    code, body = app.login(key, step, data.get("code"), data.get("way"))
                else:
                    code, body = 404, {"error": "not found"}
            except Problem as e:
                code, body = 500, {"error": str(e)}
            print(f"{user} {self.path} {data.get('path', '')!r}: {code} {body.get('error', '')}", flush=True)
            self.reply(code, body)
            if self.path == "/update" and code == 200:
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)
                time.sleep(0.5)                         # the answer has to reach the phone first
                restart_self()
    return Handler


def serve() -> None:
    app = App(load_config())
    app.titles.start()
    server = ThreadingHTTPServer((app.cfg["bind"], app.cfg["port"]), handler(app))
    print(f"tap2term on {app.cfg['bind']}:{app.cfg['port']}, open {app.cfg['origins'][0]}", flush=True)
    server.serve_forever()


# --- setup ----------------------------------------------------------------------------------

def tailscale_cli() -> str:
    return shutil.which("tailscale") or "/Applications/Tailscale.app/Contents/MacOS/Tailscale"


def ask(question: str, options: dict[str, str], default: str) -> str:
    print(f"\n{question}")
    keys = list(options)
    for i, k in enumerate(keys, 1):
        print(f"  {i}. {options[k]}{'  [Enter]' if k == default else ''}")
    while True:
        got = input("> ").strip()
        if not got:
            return default
        if got.isdigit() and 1 <= int(got) <= len(keys):
            return keys[int(got) - 1]


def ask_logins(buttons: list[dict]) -> list[dict]:
    """A login button for each service the user names, of those whose command is installed and that have none yet."""
    new, ids = [], {b["id"] for b in buttons}
    kinds = [k for k in LOGINS if shutil.which(login_tool(k)) and not any(k in b for b in buttons)]
    if kinds:
        print("\nWhich services do you want to log in to from the phone? Leave empty for no button.")
    for kind in kinds:
        key, label = kind.removesuffix("_login").replace("_", "-"), LOGINS[kind]["label"]
        while True:
            who = input(f"  {label}: {LOGINS[kind]['hint']}\n  > ").strip()
            if not who or LOGINS[kind]["value"].fullmatch(who):
                break
        if who:
            new.append({"id": key if key not in ids else f"{key}-login", "label": label, kind: who})
    return new


def me_on_tailscale() -> tuple[str, str]:
    """(login name, this computer's tailnet name); empty strings when unknown."""
    try:
        d = json.loads(run([tailscale_cli(), "status", "--json"]))
        me = d["Self"]
        login = "" if me.get("Tags") else d["User"][str(me["UserID"])]["LoginName"]
        return login, me["DNSName"].rstrip(".")
    except (Problem, ValueError, KeyError, TypeError):
        return "", ""


def setup(a) -> None:
    have = [t for t in TERMINALS if shutil.which(t.split("-")[0])]
    if not have:
        raise Problem("install herdr or tmux first")
    if not shutil.which("claude"):
        raise Problem("install Claude Code first: claude is not on your PATH")
    old = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
    talk = sys.stdin.isatty() and not a.yes
    terminal = a.terminal or old.get("terminal") or have[0]
    permissions = a.permissions or old.get("permissions") or "settings"
    if talk and not a.terminal:
        terminal = ask("Where should a session open?", {t: TERMINALS[t] for t in have}, terminal if terminal in have else have[0])
    if talk and not a.permissions:
        permissions = ask("When may Claude act without asking?", PERMISSIONS, permissions)
    login, host = me_on_tailscale()
    users = a.user or old.get("allowed_users") or ([login] if login else [])
    origin = a.origin or (None if a.https_port else (old.get("origins") or [None])[0]) \
        or (f"https://{host}:{a.https_port or 8443}" if host else None)
    projects = next((p for p in ("~/Projects", "~/projects", "~/code", "~/src", "~/dev") if Path(p).expanduser().is_dir()), "~")
    cfg = old | {"terminal": terminal, "permissions": permissions, "claude": old.get("claude") or shutil.which("claude"),
                 "start_dir": old.get("start_dir") or projects, "allowed_users": users, "origins": [origin] if origin else []}
    buttons, known = list(cfg.get("buttons", [])), {b["id"] for b in cfg.get("buttons", [])}
    if talk or a.button:
        new = [x for x in detect() if x["button"]["id"] not in known]
        missing = set(a.button or []) - {x["button"]["id"] for x in new} - known
        if missing:
            raise Problem(f"not running right now: {', '.join(sorted(missing))}. See `tap2term.py detect`")
        if talk and new:
            print("\nThese development servers run here. A button on your phone can restart them.")
        for x in new:
            if x["button"]["id"] in (a.button or []) or (talk and input(f"  {describe(x)}\n    Add it? [y/N] ").strip().lower() in ("y", "yes")):
                buttons.append(x["button"])
    if talk:
        buttons += ask_logins(buttons)
    cfg["buttons"] = buttons
    problems = config_problems(cfg)
    if problems:
        raise Problem("; ".join(problems) + ". Is Tailscale running? Otherwise pass --user and --origin.")
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    CONFIG.chmod(0o600)
    print(f"\nconfig   {CONFIG}")
    if not a.no_service:
        install_service()
    port = (DEFAULTS | cfg)["port"]
    print(f"page     {origin}  (only for {', '.join(users)})")
    if (DEFAULTS | cfg)["auth"] == "serve":
        at = urllib.parse.urlsplit(origin)
        sudo = "sudo " if platform.system() == "Linux" else ""
        print(f"\nLast step, publish it inside your tailnet:\n"
              f"  {sudo}tailscale serve --bg --{at.scheme}={at.port or (443 if at.scheme == 'https' else 80)} http://127.0.0.1:{port}")
    if urllib.parse.urlsplit(origin).scheme == "http":
        print("note     Chrome on Android refuses http:// addresses. Switch on HTTPS certificates in Tailscale, or see\n"
              "         \"Without tailscale serve\" in README.md")
    print('Then open the page on your phone and choose "Add to home screen".')


def describe(x: dict) -> str:
    b = x["button"]
    return f"{b['label']}  (port {x['port']}, {x['how']}): {shlex.join(b.get('command') or b['server']['command'])[:110]}"


def service_file() -> Path:
    if platform.system() == "Darwin":
        return Path("~/Library/LaunchAgents/dev.tap2term.plist").expanduser()
    return Path("~/.config/systemd/user/tap2term.service").expanduser()


def install_service() -> None:
    f, script, path = service_file(), Path(__file__).resolve(), os.environ.get("PATH", "")
    f.parent.mkdir(parents=True, exist_ok=True)
    if platform.system() == "Darwin":
        import plistlib
        log = str(Path("~/Library/Logs/tap2term.log").expanduser())
        env = {"PATH": path, "SHELL": os.environ.get("SHELL", "/bin/zsh"), "TAP2TERM_CONFIG": str(CONFIG),
               "LANG": os.environ.get("LANG", "en_US.UTF-8")}
        f.write_bytes(plistlib.dumps({
            "Label": "dev.tap2term", "ProgramArguments": [sys.executable, "-I", str(script), "serve"], "RunAtLoad": True,
            "KeepAlive": True, "AbandonProcessGroup": True, "EnvironmentVariables": env, "StandardOutPath": log, "StandardErrorPath": log}))
        gui = f"gui/{os.getuid()}"
        subprocess.run(["launchctl", "bootout", f"{gui}/dev.tap2term"], capture_output=True)
        for attempt in range(5):            # bootout returns before the old one is gone
            try:
                run(["launchctl", "bootstrap", gui, str(f)])
                break
            except Problem:
                if attempt == 4:
                    raise
                time.sleep(1)
    else:
        q = lambda s: '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'
        f.write_text(f"""[Unit]
Description=Tap2Term: start Claude Code sessions from a phone
After=network-online.target

[Service]
Environment={q('PATH=' + path)}
Environment={q('SHELL=' + os.environ.get('SHELL', '/bin/sh'))}
Environment={q('TAP2TERM_CONFIG=' + str(CONFIG))}
Environment={q('LANG=' + os.environ.get('LANG', 'C.UTF-8'))}
ExecStart={q(sys.executable)} -I {q(script)} serve
Restart=always
RestartSec=5
# tmux and servers started by this service must survive its restart
KillMode=process

[Install]
WantedBy=default.target
""", encoding="utf-8")
        run(["systemctl", "--user", "daemon-reload"])
        run(["systemctl", "--user", "enable", "tap2term.service"])
        run(["systemctl", "--user", "restart", "tap2term.service"])
        linger = subprocess.run(["loginctl", "show-user", str(os.getuid()), "-p", "Linger", "--value"], capture_output=True, text=True)
        if linger.stdout.strip() != "yes":
            print("note     it stops when you log out; to keep it running: loginctl enable-linger")
    print(f"service  {f}")


def uninstall() -> None:
    f = service_file()
    if platform.system() == "Darwin":
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/dev.tap2term"], capture_output=True)
    else:
        subprocess.run(["systemctl", "--user", "disable", "--now", "tap2term.service"], capture_output=True)
    f.unlink(missing_ok=True)
    print(f"service removed; the config stays at {CONFIG}\nIf you published it: tailscale serve status, then turn that port off")


def main() -> None:
    if sys.argv[1:2] == ["with-prompt"]:    # typed into the terminal by start_session
        try:
            return with_prompt(Path(sys.argv[2]), sys.argv[3:])
        except Problem as e:
            sys.exit(f"tap2term: {e}")
    p = argparse.ArgumentParser(prog="tap2term", description="Start Claude Code sessions in your terminal from your phone.",
                                epilog=f"Instructions and what is new: {SITE}")
    p.add_argument("--version", action="version", version=f"tap2term {VERSION}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="write the config and install the service")
    s.add_argument("--terminal", choices=TERMINALS)
    s.add_argument("--permissions", choices=PERMISSIONS)
    s.add_argument("--user", action="append", help="Tailscale login that may use the page (repeat for more)")
    s.add_argument("--origin", help="the page's address, e.g. https://mac.tail1234.ts.net:8443")
    s.add_argument("--https-port", type=int, help="the port of the page's address (default 8443)")
    s.add_argument("--button", action="append", metavar="ID", help="add a button that `detect` suggests (repeat for more)")
    s.add_argument("--no-service", action="store_true")
    s.add_argument("--yes", action="store_true", help="ask nothing, take the defaults")
    sub.add_parser("serve", help="run the web server")
    sub.add_parser("start", help="start a session in a folder").add_argument("folder")
    sub.add_parser("detect", help="list the development servers that run here").add_argument("--json", action="store_true")
    sub.add_parser("check", help="check the config")
    sub.add_parser("uninstall", help="remove the service")
    a = p.parse_args()
    try:
        if a.cmd == "setup":
            setup(a)
        elif a.cmd == "serve":
            serve()
        elif a.cmd == "start":
            folder = Path(a.folder).expanduser().resolve()
            if not folder.is_dir():
                raise Problem(f"no such folder: {folder}")
            print(json.dumps(start_session(load_config(), folder)))
        elif a.cmd == "detect":
            found = detect()
            if a.json:
                print(json.dumps(found, indent=2, ensure_ascii=False))
            else:
                print("\n".join(f"{x['button']['id']}\n  {describe(x)}" for x in found) or "no development servers are running right now")
        elif a.cmd == "check":
            load_config()
            print("config ok")
        else:
            uninstall()
    except Problem as e:
        sys.exit(f"tap2term: {e}")
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nstopped")


if __name__ == "__main__":
    main()
