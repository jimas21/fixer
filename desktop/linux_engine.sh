#!/bin/bash
# Puts the Linux build of Fixer's chat engine inside Ubuntu (WSL2), in /opt/fixer, for a chat model that runs "from
# memory". Run once from the repo, and again for a new engine version:
#
#   wsl.exe -d Ubuntu -u root --exec bash /mnt/c/Users/<you>/fixer/desktop/linux_engine.sh [folder with earlier downloads]
#
# Everything it writes is under /opt/fixer. Each step is skipped when done. A download is checked against its SHA-256
# before it is used; the engine is renamed into place last, so a half set-up is never picked.
set -euo pipefail

NAME=basalt-v0.11.0-linux-x64
ENGINE_URL="https://github.com/jesdga95/basalt/releases/download/v0.11.0/$NAME.tar.gz"
ENGINE_SHA=393250d0c20e77e64867fb1edc11b9703d5d31d4ea129343b500070515854fdc
UV_TAR=uv-x86_64-unknown-linux-gnu.tar.gz
UV_URL="https://github.com/astral-sh/uv/releases/download/0.13.5/$UV_TAR"
UV_SHA=f68d291c75783122dad58ab77def0e13f3233f358731db5d6d7e8715603b928f
CUBLAS=13.1.0.3

top=/opt/fixer
seed=${1:-}                       # files already downloaded are copied from here when their SHA-256 is right
[ "$(id -u)" = 0 ] || { echo "Run it as root: wsl.exe -d Ubuntu -u root ..."; exit 1; }

sha_is() { [ -f "$1" ] && [ "$(sha256sum "$1" | cut -d' ' -f1)" = "$2" ]; }

fetch() {                         # url, file, sha256
  sha_is "$2" "$3" && return 0
  if [ -n "$seed" ] && sha_is "$seed/$(basename "$2")" "$3"; then cp "$seed/$(basename "$2")" "$2"; return 0; fi
  curl -sS --fail -L -A curl --retry 5 -o "$2" "$1"
  sha_is "$2" "$3" || { echo "The download of $(basename "$2") does not match its SHA-256."; rm -f "$2"; exit 1; }
}

mkdir -p "$top/download" "$top/engine" "$top/new"

if [ ! -x "$top/uv/uv" ]; then
  fetch "$UV_URL" "$top/download/$UV_TAR" "$UV_SHA"
  mkdir -p "$top/uv"
  tar --no-same-owner -xzf "$top/download/$UV_TAR" -C "$top/uv" --strip-components=1
fi

doctor() {                        # in the engine's folder
  local cublas
  cublas=$(find .venv -name 'libcublas.so.13*' | head -1)
  [ -n "$cublas" ] || { echo "cuBLAS is missing."; return 1; }
  LD_LIBRARY_PATH="$(dirname "$cublas"):/usr/lib/wsl/lib" bin/basalt doctor --port 0
}

if [ -x "$top/engine/$NAME/bin/basalt" ]; then
  cd "$top/engine/$NAME"
  doctor
  echo "Already set up: $top/engine/$NAME"
  exit 0
fi

fetch "$ENGINE_URL" "$top/download/$NAME.tar.gz" "$ENGINE_SHA"
rm -rf "$top/new/$NAME"
tar --no-same-owner -xzf "$top/download/$NAME.tar.gz" -C "$top/new"
[ -x "$top/new/$NAME/bin/basalt" ] || { echo "The engine's archive is not laid out as expected."; exit 1; }

export UV_CACHE_DIR="$top/uv-cache" UV_PYTHON_INSTALL_DIR="$top/uv-python"
if [ -n "$seed" ] && [ -d "$seed/uv-cache" ] && [ ! -e "$UV_CACHE_DIR" ]; then cp -a "$seed/uv-cache" "$UV_CACHE_DIR"; fi
cd "$top/new/$NAME"
"$top/uv/uv" sync --frozen
"$top/uv/uv" pip install --python .venv/bin/python "nvidia-cublas==$CUBLAS"
doctor
cd "$top"
mv "$top/new/$NAME" "$top/engine/$NAME"
rm -rf "$top/download" "$top/new"
echo "Set up: $top/engine/$NAME"
