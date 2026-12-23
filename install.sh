#!/bin/zsh
# Installs the latest Local Chat in Applications, or updates it, and opens it.
#   curl -fsSL https://raw.githubusercontent.com/chrisrusselljr/local-chat/main/install.sh | zsh
set -euo pipefail

from="${LOCAL_CHAT_RELEASE:-https://github.com/chrisrusselljr/local-chat/releases/latest/download}"
folder="${LOCAL_CHAT_FOLDER:-/Applications}"
app="$folder/Local Chat.app"

stop() { echo "$1" >&2; exit 1 }

[[ $(uname -s) == Darwin && $(sysctl -n hw.optional.arm64 2>/dev/null) == 1 ]] ||
  stop "Local Chat needs a Mac with an Apple chip (M1 or newer)."
[[ $(sw_vers -productVersion) != 1[0-2].* ]] || stop "Local Chat needs macOS 13 or newer."
if pgrep -f "$app/Contents/MacOS/" > /dev/null; then
  stop "Local Chat is open. Quit it, then run this again."
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
echo "Downloading Local Chat (about 30 MB)…"
curl -fsSL --retry 3 -o "$work/Local-Chat.zip" "$from/Local-Chat.zip"
curl -fsSL --retry 3 -o "$work/Local-Chat.zip.sha256" "$from/Local-Chat.zip.sha256"
(cd "$work" && shasum -a 256 -c --status Local-Chat.zip.sha256) ||
  stop "The download is damaged. Run this again."

ditto -x -k "$work/Local-Chat.zip" "$work/new"
codesign --verify --deep --strict "$work/new/Local Chat.app"
[[ -d "$app" ]] && had=yes || had=
rm -rf "$app"
ditto "$work/new/Local Chat.app" "$app"
if [[ -n "$had" ]]; then
  echo "Updated to $(defaults read "$app/Contents/Info" CFBundleShortVersionString). Your chats and models are still there."
else
  echo "Installed in $folder. Choose Download in the window that opens, and start chatting."
fi
[[ -n "${LOCAL_CHAT_FOLDER:-}" ]] || open "$app"
