#!/bin/zsh
# Tests, builds and publishes the version in Info.plist, from an up-to-date main.
#   make release NOTES=notes.md
set -euo pipefail
cd "${0:A:h}/.."

stop() { echo "$1" >&2; exit 1 }

notes="${1:-}"
[[ -s "$notes" ]] || stop "Say what is new: make release NOTES=notes.md"
version=$(plutil -extract CFBundleShortVersionString raw macos/Info.plist)
tag="v$version"

git fetch --quiet --tags origin main
[[ -z $(git status --porcelain --untracked-files=no) ]] || stop "Commit your changes first."
commit=$(git rev-parse HEAD)
[[ $commit == $(git rev-parse origin/main) ]] || stop "Switch to main and pull first."
[[ -z $(git tag --list "$tag") ]] || stop "$version is out already. Set the next one in macos/Info.plist."

make test
make package

# A published version is final, so its files go in while it is still a draft.
gh release create "$tag" --draft --target "$commit" --title "Local Chat $version" \
  --notes-file "$notes" build/Local-Chat.zip build/Local-Chat.zip.sha256
gh release edit "$tag" --draft=false --latest
