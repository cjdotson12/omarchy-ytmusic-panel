#!/bin/sh
# Creates the plugin-local Python venv with ytmusicapi.
# Omarchy rejects symlinks inside plugin folders, so the venv is built with
# --copies and its lib64 convenience symlink is removed.
set -eu
cd "$(dirname "$0")/.."
for t in python3 mpv yt-dlp; do
  command -v "$t" >/dev/null || { echo "missing: $t (sudo pacman -S mpv yt-dlp python)" >&2; exit 1; }
done
rm -rf .venv
python3 -m venv --copies .venv
rm -f .venv/lib64
.venv/bin/pip install --quiet --disable-pip-version-check ytmusicapi
find .venv -type l -delete
echo "ytmusicapi installed in $(pwd)/.venv"
