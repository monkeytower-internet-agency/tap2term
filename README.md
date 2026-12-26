# Tap2Term

**Claude lets you take a session from your desk to your phone. Tap2Term makes it work the other way round too.**

Tap once on your phone. A normal, interactive Claude Code session opens in herdr or tmux on your
computer, and the Claude app opens the same session on your phone. Work on it while you are out, then
sit down at your desk and carry on in the terminal.

## Can't the Claude app do this already?

Only half of it. On the train you start a session in the Claude app. At home you sit down to carry on, and
there is no window with it. The session ran on your computer all along, but without a terminal.

| You start it | On the phone | Back at your desk |
| :-- | :-- | :-- |
| in the terminal | works when `/rc` (Remote Control) is on | works, but you had to be there to start it |
| in the Claude app | works | no window, and not in `/resume` |
| **with Tap2Term** | **works** | **already open in your terminal** |

And there is more on the same page: start in your favourite folders with one tap, [restart your dev servers](#restart-buttons)
and log in to [gcloud](#gcloud-login) or [AWS](#aws-login), all from the phone.

**You don't need it** if you never go back to the terminal and have no use for the buttons. Then the Claude app is enough.

The missing half is reported to Anthropic
([anthropics/claude-code#94369](https://github.com/anthropics/claude-code/issues/94369)). If Claude Code learns to do
this itself, t2t is still worth having for its extra features.

## What you need

- A Mac or Linux computer that stays on, with [Claude Code](https://code.claude.com) 2.1 or newer, logged in,
  on a plan with Remote Control
- [herdr](https://github.com/herdrdev/herdr) or [tmux](https://github.com/tmux/tmux)
- [Tailscale](https://tailscale.com) on the computer and the phone, with
  [HTTPS certificates](https://tailscale.com/kb/1153/enabling-https) switched on. Chrome on Android refuses a plain `http://` address.
- Python 3.9 or newer. There is nothing else to install.

## Install

Let Claude do it. Clone the repository, start `claude` in it and say:

> Set up Tap2Term for me, following INSTALL.md

It asks what you prefer, looks at which services you run, and suggests buttons for them.

Or do it yourself:

```sh
python3 tap2term.py setup
```

It asks two questions, then shows the development servers it found:

1. **Where should a session open?** herdr space, herdr tab, tmux session or tmux window.
2. **When may Claude act without asking?** As your Claude Code settings say, always ask, auto mode, or never ask.

It finds Vite, Next.js, FastAPI, Django, Rails and [others](#restart-buttons) that are running, and offers a restart button
for each. Nothing is added unless you say yes. Then it prints the one command that publishes the page inside your tailnet. Open the page on your phone and
choose "Add to home screen": the icon is called **t2t**.

## Settings

`~/.config/tap2term/config.json`. See [config.example.json](config.example.json). Restart the service after a change.

| Setting | Meaning |
| :-- | :-- |
| `terminal` | `herdr-space`, `herdr-tab`, `tmux-session`, `tmux-window` |
| `permissions` | `settings`, `manual`, `auto`, `bypassPermissions` |
| `favorites` | folders with a button of their own |
| `start_dir`, `root` | where the folder list opens, and the folder it can never leave (default: your home folder) |
| `buttons` | restart buttons and your own, see below |
| `claude_args` | extra words for the `claude` command, for example `["--model", "opus"]` |
| `allowed_users` | Tailscale logins that may use the page |
| `origins` | the page's address |

`python3 tap2term.py check` tells you what is wrong with a config.

## Restart buttons

When the dev server hangs, or needs a restart to pick up new code, press **Restart** on the phone. The button also works
while the server is running fine.
`python3 tap2term.py detect` lists the development servers that run right now and how it would restart them:

- **Run by a service manager** (systemd, launchd, pm2, Docker, Podman): it uses that manager.
- **Started by hand in a terminal**, such as `npm run dev`: it stops the server and runs the same command in the same folder
  again. After that it runs in the background instead of your terminal window, with its output in
  `~/.local/state/tap2term/<button>.log`. Variables you had set only in that terminal are gone, so keep them in a `.env`.
  If another program has taken the port, nothing is touched.

It knows Vite, Next.js, Nuxt, Astro, Storybook, webpack, React, Angular, Expo, Gatsby, Remix, Wrangler, nodemon, FastAPI,
Uvicorn, Hypercorn, Gunicorn, Django, Flask, Streamlit, Rails, Puma, Laravel, Hugo, Jekyll, air and Phoenix. Databases never get a button.
Add what it suggests with `setup --button <id>`, or write your own:

```json
{"id": "deploy-preview", "label": "Build preview", "command": ["make", "-C", "/home/me/app", "preview"], "check": "http://localhost:4000/"}
```

`command` is a list of words and runs without a shell. `check` is optional: it shows a green or red dot.

## gcloud login

Google Cloud logins expire, and `gcloud auth login` wants a terminal. This button does it from the phone:

```json
{"id": "gcloud", "label": "gcloud auth login", "gcloud_login": "you@example.com"}
```

**Log in** opens Google's page for that account. Copy the code it shows, go back to t2t and press **Paste**. The page says it
worked for two seconds, then closes. The dot is green while that account is logged in, red when it is not;
gcloud keeps an access token for up to an hour, so it can turn red that much late. Only that account is accepted, and it becomes gcloud's active account. The
login on the computer waits 15 minutes for the code.

## AWS login

The same for `aws login` (AWS CLI 2.32 or newer), which ends after 12 hours at most:

```json
{"id": "aws", "label": "Amazon SES", "aws_login": "default"}
```

`aws_login` is the AWS profile. It needs a region (`aws configure set region eu-central-1 --profile default`) and must not hold
access keys. If the profile already belongs to an AWS login, no other one is accepted; the first login decides.

## Security

This page starts an agent that can run commands on your computer. Treat it like SSH access.

- It listens on `127.0.0.1` only. `tailscale serve` puts it on your tailnet, never on the internet.
  Do not use `tailscale funnel`; requests from there are refused, because they carry no user.
- Tailscale says who is asking. Only the logins in `allowed_users` get in; tagged devices do not.
- **Other accounts on the same computer can reach the local port and pretend to be you.** Do not use Tap2Term on
  a computer you share with people you do not trust.
- The phone can choose a folder, press a button and send the code of a gcloud or AWS login, nothing else. It cannot send a command or a prompt.
  Commands come only from your config file.
- Hidden folders and everything outside `root` are out of reach, also through symlinks.
- Claude is started by its full path, so a shell alias that skips permission checks does not apply.

### Without `tailscale serve`

With Headscale, or your own reverse proxy with TLS, set `"auth": "proxy"`, `"bind"` to the computer's tailnet
address and `"trusted_proxies"` to the proxy's address. The proxy must overwrite `X-Real-IP` with the caller's
tailnet address; Tap2Term then asks `tailscale whois` who that is.

## Good to know

- **Mac:** a tmux server that was started over SSH cannot read the keychain, so Claude looks logged out in it.
  Start tmux from a normal terminal window, or let Tap2Term start it.
- **New folders:** Claude asks once per folder whether you trust it. Do that once at the computer.
- **First start:** Claude sometimes asks a one-time question, for example about its Chrome extension. The page tells you
  which one; answer it once at the computer.
- Titles: the herdr tab or tmux window takes the title Claude gives the session.
- Remove it with `python3 tap2term.py uninstall`.

## Safety terms

You run Tap2Term at your own risk. It is free software without any warranty (see [LICENSE](LICENSE)). You decide who may use your
page, what Claude may do without asking, and what your buttons run, and you are responsible for what happens on your computer.
Do not use it for computers that are not yours, or where a mistake could hurt somebody.

## Support

A small tool, made for its author’s own use. Bug reports and pull requests are welcome, answers may take
a while. Not affiliated with or endorsed by Anthropic. Claude is a trademark of Anthropic.

MIT licence.
