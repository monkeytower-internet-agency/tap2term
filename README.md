# Tap2Term

**Claude lets you take a session from your desk to your phone. Tap2Term makes it work the other way round too.**

Free and open source, under the [MIT licence](LICENSE). Website: [t2t.olaf-klein.de](https://t2t.olaf-klein.de)

![Five phone screens: start a session in a project folder, choose the model and the first prompt, restart servers and renew logins, put a key into a .env, move files both ways](.github/images/screens.png)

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

And there is more on the same page: start in your favourite folders with one tap, [find any other folder](#find-a-folder) by its name, [choose the model and give Claude a first prompt with screenshots](#model-and-first-prompt), [start from a link](#start-from-a-link), [restart your dev servers](#restart-buttons),
[renew logins](#login-buttons) (Claude, GitHub, gcloud, AWS, Expo, Stripe, Supabase), [put a key into a `.env`](#keys)
and [move files](#files) between the phone and a project, all from the phone.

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
for each. It also asks which [logins](#login-buttons) you want on the phone. Nothing is added unless you say yes. Then it prints the one command that publishes the page inside your tailnet. Open the page on your phone and
choose "Add to home screen": the icon is called **t2t**.

## Settings

`~/.config/tap2term/config.json`. See [config.example.json](config.example.json). Restart the service after a change.

| Setting | Meaning |
| :-- | :-- |
| `terminal` | `herdr-space`, `herdr-tab`, `tmux-session`, `tmux-window` |
| `permissions` | `settings`, `manual`, `auto`, `bypassPermissions` |
| `favorites` | folders with a button of their own |
| `colors` | the session color of a folder until you pick another one on the phone, e.g. `{"~/Projects/shop": "red"}` |
| `start_dir`, `root` | where the folder list opens, and the folder it can never leave (default: your home folder) |
| `buttons` | restart buttons and your own, see below |
| `trust_folders` | `true`: always trust a new folder instead of asking on the phone (default: `false`) |
| `claude_args` | extra words for the `claude` command, for example `["--model", "opus"]` |
| `allowed_users` | Tailscale logins that may use the page |
| `origins` | the page's address |
| `updates` | `false`: never ask GitHub for a new version, and no update button (default: `true`) |

`python3 tap2term.py check` tells you what is wrong with a config.

## Model and first prompt

A tap on **Start in …** starts at once. The arrow next to it, or a long press on the button, opens the choice:

- **First prompt:** type or paste it, for example the one another session wrote for the next ticket, and Claude begins with it. Slash commands
  work too. It is used once; a plain tap on the button never sends it. 30,000 letters at most.
- **Screenshots and files:** **Paste** also takes a picture from the clipboard, and **+ Photo** opens the photo library and **+ File** takes any file from
  the phone, ten at most and 50 MB each. Claude gets them with the prompt. They do not go into the project: they stay in `~/.local/state/tap2term/attached` on the computer, and t2t deletes
  them after 30 days, the next time you attach something. To put a file into the project, use [Files](#files).
- **Model:** Fable, Opus, Sonnet or Haiku, always the newest version. **Default** uses your Claude Code settings.
- **Effort:** low, medium, high, xhigh or max. t2t remembers the last effort of each model, like Claude Code does.
- **Color:** the session starts with this color, as if you had typed `/color red`. Red, orange, yellow, green, cyan, blue, purple, pink or none.

The phone remembers the model and the color for each folder, and the button shows them, for example a red dot and **Opus · high**. The choice holds for the session you
start and changes no settings on the computer; you can still switch the model in the session.

## Start from a link

A link can open this choice with everything filled in. Put one next to each task in a ticket or in your notes, or let Claude end a session
with a list of the next tasks and a link for each:

```text
https://<your t2t address>/#start=Projects/shop&model=opus&effort=high&color=red&prompt=Fix%20the%20checkout
```

| Part | Meaning |
| :-- | :-- |
| `start` | the folder, seen from `root` (your home folder, unless you changed it). Only this one is needed |
| `prompt` | the first prompt, URL-encoded, 30,000 letters at most; the rest is cut off |
| `model` | `fable`, `opus`, `sonnet` or `haiku` |
| `effort` | `low`, `medium`, `high`, `xhigh` or `max`; counts only together with `model` |
| `color` | `red`, `orange`, `yellow`, `green`, `cyan`, `blue`, `purple` or `pink` |

- **Nothing starts before you tap Start.** You can change the text, the model, the effort and the color first. Read the prompt if the link comes from somebody else.
- What you leave out, or a value t2t does not know, stays as you last chose it on this phone. A prompt you had already typed stays too, and the one from the link goes below it.
- The phone does not remember the choice from a link. Only if you then change a model, an effort or a color, it keeps what the link had set as well.
- The part after `#` stays in the browser, so the prompt is in no server log. It goes to your computer when you tap **Start**.
- The link works wherever your t2t page works: on your devices in your tailnet, for the logins in `allowed_users`.

## Find a folder

Type a part of the name into **Find a folder** above the list. The list gets shorter while you type. From two letters on, t2t also looks up to six levels
further down and shows those folders with their path. Hidden folders and the likes of `node_modules` are left out. Enter opens the first one.

## Restart buttons

When the dev server hangs, or needs a restart to pick up new code, press **Restart** on the phone. The button also works
while the server is running fine.
`python3 tap2term.py detect` lists the development servers that run right now and how it would restart them:

- **Run by a service manager** (systemd, launchd, pm2, Docker, Podman): it uses that manager.
- **Started by hand in a terminal**, such as `npm run dev`: it stops the server and runs the same command in the same folder
  again. After that it runs in the background instead of your terminal window, with its output in
  `~/.local/state/tap2term/<button>.log`. Variables you had set only in that terminal are gone, so keep them in a `.env`.
  If another program has taken the port, nothing is touched.

These get a button by themselves:

| | |
| :-- | :-- |
| JavaScript | Vite, Next.js, Nuxt, Astro, React, Angular, Remix, Gatsby, Storybook, webpack, Expo, Wrangler, nodemon |
| Python | FastAPI, Django, Flask, Streamlit, Uvicorn, Gunicorn, Hypercorn |
| Ruby, PHP, Elixir, Go | Rails, Puma, Laravel, Phoenix, air |
| Static sites | Hugo, Jekyll |
| Containers | everything that runs in Docker or Podman with an open port |
| Other apps | everything that runs under pm2 |

Databases never get a button.
Add what it suggests with `setup --button <id>`, or write your own:

```json
{"id": "deploy-preview", "label": "Build preview", "command": ["make", "-C", "/home/me/app", "preview"], "check": "http://localhost:4000/"}
```

`command` is a list of words and runs without a shell. `check` is optional: it shows a green or red dot.

## Login buttons

Logins on the command line expire, and renewing them wants a terminal. These buttons do it from the phone:

| Button setting | Runs | Value |
|---|---|---|
| `claude_login` | `claude auth login` | your Claude account, `"you@example.com"` |
| `github_login` | `gh auth login` | your GitHub user name |
| `gcloud_login` | `gcloud auth login` | the Google account |
| `gcloud_app_login` | `gcloud auth application-default login` | the Google account; this login is for your own programs |
| `aws_login` | `aws login` (AWS CLI 2.32 or newer) | the AWS profile, often `"default"` |
| `expo_login` | `eas login` | your Expo user name |
| `stripe_login` | `stripe login` (Stripe CLI 1.50 or newer) | the CLI's project name, normally `"default"` |
| `supabase_login` | `supabase login` | the CLI's profile, normally `"supabase"` |

```json
{"id": "gcloud", "label": "gcloud", "gcloud_login": "you@example.com"},
{"id": "aws", "label": "AWS", "aws_login": "default"}
```

Tap the bar at the bottom of the page: the buttons slide up. The bar names what needs a login. Tap a service, sign in on its
page, copy the code it shows, go back to t2t and press **Paste and log in**. In Chrome, once you have allowed pasting, t2t pastes the
code by itself when you come back; Safari does not let a page do that. GitHub and Stripe work the other way round: t2t
shows a code for their page. Expo ends on a page that does not load; copy that page's address and paste it.

- The dot is green while you are logged in. gcloud keeps an access token for up to an hour, so it can turn red that much late.
- The button shows which account is in use. Tap it while logged in to renew the login, use another account or log out.
  GitHub and gcloud keep several accounts and log out one at a time. The Stripe CLI logs out of all its accounts at once;
  **Add or remove accounts** opens Stripe's page where you choose which ones it may use.
- **Log in** expects the account you set and reports another one. For `gcloud_app_login`, `stripe_login` and `supabase_login` t2t cannot tell.
- The login on the computer waits 15 minutes.
- **AWS:** the login ends after 12 hours at most. The profile needs a region (`aws configure set region eu-central-1 --profile default`)
  and must not hold access keys. The first login decides which AWS user the profile accepts.
- **GitHub:** a new login has gh's standard rights. If yours has more, name them: `"scopes": "project,workflow"`.
- **Expo:** `eas` starts no new login while you are logged in; log out first to change the account.
- **GitHub** needs gh 2.81 or newer.
- **Supabase:** the button shows your organizations. The CLI waits only 10 minutes for the code. Each login makes an access token
  for your whole Supabase account; logging out forgets it on the computer, and you delete it under Account > Access Tokens.

## Keys

Claude needs a Stripe key and you are not at the computer? Don't paste it into the chat. Go to the project's folder in t2t and press
**+ Key**. The value goes straight into the project's `.env`.

- **File:** the `.env` files of the folder and of the folders directly below it. A new one is readable by you only.
- **Name:** typed in capitals, with `_` for a space. t2t offers the names from the project's `.env.example` and those of common
  services (Stripe, PayPal, Supabase, AWS, GitHub, Anthropic, OpenAI and more), and recognises many keys by how they start.
- **Value:** hidden while you enter it. Spaces, line breaks and invisible characters at the ends are taken off, and t2t says so.
- **It asks first** before it replaces a value, when the key does not fit the name, when it is the shortened form a dashboard shows,
  and when a secret would get a name that ends up in the web page (`PUBLIC_…`, `VITE_…`).
- **Git:** if git does not ignore the file, t2t offers to add it to `.gitignore`. It writes no key into a file that git already has.
- **No way back:** the page shows which names have a value, never the value. Neither does the log.

Programs read the file when they start, so press **Restart** afterwards. Claude can read a `.env` like any other file in the
project, unless your Claude Code settings forbid it. Vite and Next.js treat a `$` in a value as a variable. Keys with several lines have to be entered at the computer.

## Files

You need a picture from the project on the phone, or a photo from the phone in the project? Go to the folder in t2t and press **Files**.

- **To the computer:** choose **Photos** or **Files**, paste a picture from the clipboard, or give a link and the computer gets the file. You can
  change the name before you save. Nothing is replaced without asking.
- **To the phone:** the files of the folder, newest first, with small previews of pictures. Tap one to save or share it.
- **50 MB** per file at most.
- **Stay on the computer:** hidden files, `.env` files, and files that look like keys or credentials by their name (`*.pem`, `*.key`, `credentials.json`,
  `*.tfvars` and the like) or start with a private key. A password in a file with a harmless name is not recognised.
- **Links** work only for addresses on the internet, not for your own network or tailnet, and for files that need no login.

## Updates

The bottom of the page shows the version you have, with a green dot while it is the latest one. **Help and what's new** opens the [website](https://t2t.olaf-klein.de/#new). When a newer version is out, a button
appears next to it, for example **Update to 1.1**. It gets the release from GitHub, tries it, and restarts t2t. Your sessions carry on.

- **Signed:** a release is only installed when it carries the signature of the maker's key, which your copy already knows. A stolen GitHub
  account is not enough. It needs `git` and `ssh-keygen` on the computer.
- **Your own changes are safe:** if you changed t2t's files or installed it without `git clone`, nothing is touched, and t2t tells you to update at
  the computer: `git pull`, then `python3 tap2term.py check`, then restart the service. If a new version does not run, the old one comes back.
- **What GitHub learns:** while you use the page, your computer asks GitHub once a day for the newest release. GitHub sees its internet
  address, as with any visit; nothing about you or your version is sent. `"updates": false` in the config switches it off.
- Versions from before 1.0 have no button: update them once at the computer.

## Security

This page starts an agent that can run commands on your computer. Treat it like SSH access.

- It listens on `127.0.0.1` only. `tailscale serve` puts it on your tailnet, never on the internet.
  Do not use `tailscale funnel`; requests from there are refused, because they carry no user.
- Tailscale says who is asking. Only the logins in `allowed_users` get in; tagged devices do not.
- **Other accounts on the same computer can reach the local port and pretend to be you.** Do not use Tap2Term on
  a computer you share with people you do not trust.
- The phone can choose a folder and a model, give Claude its first prompt with pictures and files, press a button and send the code of a login, switch or log out an account, write a value into a `.env` file, read and save files in your project folders, and install a signed [update](#updates) of t2t, nothing else.
  A prompt can make Claude do whatever your `permissions` setting allows, as in the Claude app.
  But a file you save can be a script or a project's settings, so whoever may use the page can change what your projects do.
  The commands behind the buttons come only from your config file. Names that make programs run other code, such as `NODE_OPTIONS` or `PATH`, are refused.
- Hidden folders and everything outside `root` are out of reach, also through symlinks.
- Claude is started by its full path, so a shell alias that skips permission checks does not apply.

### Without `tailscale serve`

With Headscale, or your own reverse proxy with TLS, set `"auth": "proxy"`, `"bind"` to the computer's tailnet
address and `"trusted_proxies"` to the proxy's address. The proxy must overwrite `X-Real-IP` with the caller's
tailnet address; Tap2Term then asks `tailscale whois` who that is.

## Good to know

- **Day or night:** the button at the top right of the page switches the display between System (follows the phone), Day and Night.
- **Mac:** a tmux server that was started over SSH cannot read the keychain, so Claude looks logged out in it.
  Start tmux from a normal terminal window, or let Tap2Term start it.
- **New folders:** Claude asks once per folder whether you trust it, because files in it can run code. t2t shows the question on the
  phone: **Trust it and start**. With `"trust_folders": true` in the config it always says yes; only do that if everything
  below `root` is yours.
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
