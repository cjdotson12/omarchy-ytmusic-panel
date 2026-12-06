#!/bin/sh
# Records docs/demo.gif for the README.
# 1. Open the panel and play something recognizable, with the visualizer running.
# 2. Run this script, drag a box around the bar icon and the open panel, then use the panel
#    (search, pick a result, skip a track) until the recording stops.
# Needs slurp, gpu-screen-recorder and ffmpeg (all ship with Omarchy).
set -eu
cd "$(dirname "$0")/.."
secs="${1:-12}"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

geom=$(slurp -f '%wx%h+%x+%y')
echo "Recording ${secs}s of $geom ..."
gpu-screen-recorder -w region -region "$geom" -f 30 -cursor yes -o "$tmp/demo.mp4" >/dev/null 2>&1 &
rec=$!
sleep "$secs"
kill -INT "$rec"
wait "$rec" || true

# Two-pass palette keeps theme colors and album art clean; 15 fps and 720px wide keep it small.
filters="fps=15,scale='min(720,iw)':-1:flags=lanczos"
ffmpeg -loglevel error -y -i "$tmp/demo.mp4" -vf "$filters,palettegen=stats_mode=diff" "$tmp/palette.png"
ffmpeg -loglevel error -y -i "$tmp/demo.mp4" -i "$tmp/palette.png" \
  -lavfi "$filters [x]; [x][1:v] paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" docs/demo.gif
echo "Wrote docs/demo.gif ($(du -h docs/demo.gif | cut -f1))"
