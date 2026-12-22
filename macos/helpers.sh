#!/bin/zsh
# Puts what the app runs on, Python and llama.cpp, in the folder given. Both come from
# their official releases and must match the checksums below. To update one, change its
# address and checksum, then run `make test build` and try a model.
set -euo pipefail
cd "${0:A:h}/.."
target="$1" cache=build/helpers

LLAMA=https://github.com/ggml-org/llama.cpp/releases/download/b13368/llama-b13368-bin-macos-arm64.tar.gz
LLAMA_SHA=615d610946ca893197d29d6fe4fced29db4a65aafc06c6883617902cdf8b066c
PYTHON=https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz
PYTHON_SHA=608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255

fetch() {  # name, address, checksum
  local file="$cache/$1-${3:0:12}.tar.gz"
  mkdir -p "$cache"
  if [[ ! -f "$file" ]]; then
    echo "Downloading $1…"
    curl -fsSL --retry 3 -o "$file.part" "$2"
    mv "$file.part" "$file"
  fi
  if ! echo "$3  $file" | shasum -a 256 -c --status; then
    rm "$file"
    echo "The download of $1 does not match its checksum. Run this again." >&2
    exit 1
  fi
  mkdir -p "$target/$1"
  tar xzf "$file" -C "$target/$1" --strip-components 1
}

rm -rf "$target"
fetch llama "$LLAMA" $LLAMA_SHA
fetch python "$PYTHON" $PYTHON_SHA

# Keep the server and its libraries, and the parts of Python the app uses.
cd "$target"
find llama -type f -name '*llama-*' ! -name llama-server ! -name 'libllama-server*' \
  ! -name 'libllama-common*' -delete
rm -f llama/ggml-* llama/llama
rm -rf python/{include,share} python/lib/{tcl,tk,itcl,thread,libtcl,libtk}*(N) python/lib/pkgconfig
rm -rf python/lib/python3.12/{site-packages,ensurepip,idlelib,lib2to3,pydoc_data,tkinter,turtledemo,test,config-3.12-darwin}
find python/bin -type f ! -name python3.12 -delete
find python/lib -name '_tkinter*' -delete
find . -type l ! -exec test -e {} \; -delete  # Links to what was removed.
