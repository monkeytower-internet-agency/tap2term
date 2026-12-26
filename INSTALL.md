# Setting up Tap2Term: instructions for Claude

You are setting up Tap2Term on the user's own computer. Read README.md first, above all "Security".
Change nothing outside the steps below, and never use `tailscale funnel`.

1. **Check** that `claude`, `tailscale`, Python 3.9+ and at least one of `herdr` or `tmux` are there. If
   something is missing, say what and stop.
2. **Ask** the user, in one go:
   - Where should a session open? herdr space (recommended with herdr), herdr tab, tmux session (recommended with
     tmux), tmux window. Offer only what is installed.
   - When may Claude act without asking? `settings` (recommended), `manual`, `auto`, `bypassPermissions`. Say plainly
     that the last one lets a session started from a phone do anything without a question.
   - Which models do they use most, with which effort? Up to four become favourites (`models` in the config, README.md, "Model and first prompt").
   - Which project folders should get a button of their own? Suggest the ones with recent commits.
   - Which services do they want to log in to from the phone? Offer those from README.md, "Login buttons", whose
     command is installed, and ask for the value each needs. Ask too which other command-line logins expire on them; there is no button for those yet, so
     say so and point to the issues page of this repository.
3. **Run** `python3 tap2term.py setup --yes --terminal <choice> --permissions <choice>`. If it cannot tell the user's
   Tailscale login or address, ask for them and add `--user` and `--origin`.
4. **Suggest buttons.** Run `python3 tap2term.py detect --json`. It lists the development servers that run now and changes nothing.
   Ask whether something they use is not running at the moment; look, read-only, in `systemctl --user list-units --type=service`
   (Linux), `launchctl list` (Mac), `docker ps`, `pm2 list` and the start scripts of their projects.
   Suggest at most five, each with its label and its exact command. Prefer a service manager's command over a server started by
   hand. If a start command contains a password or token, do not suggest it; say why. Leave out system services, databases, and
   anything that deletes, deploys or costs money. **Add only the buttons the user approves.** Commands run without `sudo`.
5. **Write** the approved favorites, models, buttons and login buttons (README.md, "Login buttons") into the config file setup printed (normally `~/.config/tap2term/config.json`).
   A favorite is `{"label": "My app", "path": "~/Projects/my-app"}`; for a detected button copy its `button` object. Then run
   `python3 tap2term.py check`, then run setup again with the same options to restart the service.
6. **Publish** in the tailnet: show the `tailscale serve` command that setup printed and run it once the user agrees.
   Check `tailscale serve status` first: do not replace something that already uses that port; run setup again
   with `--https-port <another>` instead. On Linux the command needs `sudo`; if you cannot use it, ask the user to run it.
7. **Test** with `python3 tap2term.py start <a folder>`: it must print a claude.ai link. Tell the user
   which session you opened, and close it if they do not want it.
8. **Finish** by giving the user the page's address on a line of its own, and tell them to open it on the phone
   and choose "Add to home screen". Mention that t2t asks GitHub once a day for a new version, that nothing is installed
   without a tap, and that `"updates": false` in the config switches it off.
