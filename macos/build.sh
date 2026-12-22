#!/bin/zsh
# Builds "Local Chat.app" into build/. With --install, also copies it to
# /Applications and puts a shortcut on the Desktop.
set -euo pipefail
cd "${0:A:h}/.."

app="build/Local Chat.app"
rm -rf "$app" build/AppIcon.iconset
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"

swiftc -O -target arm64-apple-macos13.0 macos/main.swift macos/dictation.swift -o "$app/Contents/MacOS/Local Chat" & main=$!
{ swiftc -O macos/icon.swift -o build/icon && build/icon build/AppIcon.iconset } & icon=$!
wait $main; wait $icon
iconutil --convert icns build/AppIcon.iconset -o "$app/Contents/Resources/AppIcon.icns"

cp macos/Info.plist "$app/Contents/"
rsync -a --exclude __pycache__ localchat macos/local-chat-mcp "$app/Contents/Resources/"
xattr -cr "$app"  # Finder metadata would break the signature.
codesign --force --sign - "$app"
echo "Built $app"

if [[ "${1:-}" == --install ]]; then
  if pgrep -xq "Local Chat"; then
    echo "Quit Local Chat first, then run this again." >&2
    exit 1
  fi
  rm -rf "/Applications/Local Chat.app"
  ditto "$app" "/Applications/Local Chat.app"
  ln -sfn "/Applications/Local Chat.app" "$HOME/Desktop/Local Chat"
  echo "Installed in Applications, with a shortcut on the Desktop."
fi
