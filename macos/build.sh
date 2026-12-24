#!/bin/zsh
# Builds "Local Chat.app" into build/, with everything it needs inside. With --install,
# also copies it to /Applications. With --zip, also makes the file people download.
set -euo pipefail
cd "${0:A:h}/.."

app="build/Local Chat.app"
rm -rf "$app" build/AppIcon.iconset
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"

swiftc -O -target arm64-apple-macos13.0 macos/main.swift macos/dictation.swift -o build/apple & main=$!
# Apple's tools no longer have the Intel copies of these libraries, and it needs none.
swiftc -O -target x86_64-apple-macos10.15 -runtime-compatibility-version none \
  macos/intel.swift -o build/intel & intel=$!
{ swiftc -O macos/icon.swift -o build/icon && build/icon build/AppIcon.iconset } & icon=$!
macos/helpers.sh "$app/Contents/Resources/runtime" & helpers=$!
wait $main; wait $intel; wait $icon; wait $helpers
lipo -create build/apple build/intel -output "$app/Contents/MacOS/Local Chat"
iconutil --convert icns build/AppIcon.iconset -o "$app/Contents/Resources/AppIcon.icns"

cp macos/Info.plist "$app/Contents/"
rsync -a --exclude __pycache__ localchat macos/local-chat-{mcp,model} "$app/Contents/Resources/"
licences="$app/Contents/Resources/Licences"
mkdir "$licences"
cp LICENSE "$licences/Local Chat.txt"
cp docs/licenses/*.txt "$licences/"
cp "$app/Contents/Resources/runtime/llama/LICENSE" "$licences/llama.cpp.txt"
cp "$app/Contents/Resources/runtime/python/lib/python3.12/LICENSE.txt" "$licences/Python.txt"
for name in highlight markdown-it; do
  cp localchat/web/vendor/$name.LICENSE "$licences/$name.txt"
done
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
  echo "Installed in Applications."
fi

if [[ "${1:-}" == --zip ]]; then
  ditto -c -k --keepParent "$app" "build/Local-Chat.zip"
  (cd build && shasum -a 256 Local-Chat.zip | tee Local-Chat.zip.sha256)
fi
