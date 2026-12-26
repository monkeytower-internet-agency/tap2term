#!/bin/sh
# Makes the release named in tap2term.py: a signed tag, and the GitHub release that running copies look for.
# First raise VERSION, add the version to "What's new" in site/index.html, and merge. Then, on a clean main:
#   .github/release.sh "What is new, in one or two sentences"
# The signature needs the release key. Its public half is RELEASE_KEY in tap2term.py.
set -eu
cd "$(dirname "$0")/.."
key=${TAP2TERM_RELEASE_KEY:-$HOME/.ssh/tap2term_release}
notes=${1:?say what is new}
version=$(sed -n 's/^VERSION = "\([0-9.]*\)".*/\1/p' tap2term.py)
stop() { echo "$1" >&2; exit 1; }
git fetch -q origin main
[ -z "$(git status --porcelain)" ] && [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || stop "not a clean main that is on GitHub"
grep -qF "$(cut -d' ' -f1,2 "$key.pub")" tap2term.py || stop "$key is not the key in tap2term.py"
grep -q "<h3>Version $version<" site/index.html || stop "site/index.html says nothing about version $version"
git -c gpg.format=ssh -c user.signingkey="$key" tag -s "v$version" -m "Tap2Term $version" -m "$notes"
git push -q origin "refs/tags/v$version"
gh release create "v$version" --verify-tag --title "Tap2Term $version" --notes "$notes

[Everything that is new](https://t2t.olaf-klein.de/#new)"
