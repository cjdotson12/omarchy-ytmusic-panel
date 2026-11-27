# YouTube Music for Omarchy

An Omarchy bar widget for searching and playing YouTube Music from the top bar. You don't need an account or login.
Plugin ID: `io.github.cjdotson12.ytmusic-panel`.

![YouTube Music panel in the Omarchy bar](preview.png)

## Requirements
- Omarchy with the Quattro shell (plugin support)
- `mpv`, `yt-dlp` and `python` (`sudo pacman -S --needed mpv yt-dlp python`)
- PipeWire `pw-record` or PulseAudio `parec`, for the visualizer only (both come with Omarchy)
- [`ytmusicapi`](https://github.com/sigma67/ytmusicapi), which the setup step below installs into a venv inside the
  plugin folder. Nothing is installed system-wide.

## Install
```
omarchy plugin add https://github.com/cjdotson12/omarchy-ytmusic-panel.git
~/.config/omarchy/plugins/io.github.cjdotson12.ytmusic-panel/tools/setup.sh
omarchy plugin enable io.github.cjdotson12.ytmusic-panel
```
The widget goes in the right section of the bar by default. To move it, run
`omarchy bar move io.github.cjdotson12.ytmusic-panel --section center`. The `iconSize` setting controls the icon size.
While a track plays, the bar icon shows the album art. Otherwise it shows a music note. The widget works with the bar
on any edge.

`setup.sh` builds the venv with `--copies` and removes its `lib64` symlink, because Omarchy rejects symlinks inside plugin folders.

## Update and remove
```
omarchy plugin update io.github.cjdotson12.ytmusic-panel
omarchy plugin remove io.github.cjdotson12.ytmusic-panel
```
Removing the plugin deletes its folder, venv included. If music is playing, the player stops within about 25 seconds
of the plugin being disabled or removed, or of the shell quitting. Runtime state lives in
`$XDG_RUNTIME_DIR/ytmusic-panel/`, which is cleared at logout.

## Usage
![Controls and keyboard shortcuts](docs/controls.png)

Click the bar item to open the panel. Type to search, Enter plays, Esc closes. Prev / play-pause / next and a
progress bar sit above the results. Results after the one you play are queued for next/prev.

## Visualizer
The bar item shows a small live spectrum (12 bands, `ytm.py viz`). It only reads audio *levels* of the plugin's own
mpv stream through PipeWire (`pw-record --target` the `ytmusic-panel` stream), falling back to the default output
monitor (`parec`) if that fails. Levels are computed in memory and discarded: nothing is recorded or written to disk,
and the capture process runs only while the visualizer is active and audio is playing.

## Layout
![How it works](docs/how-it-works.png)

`Panel.qml`, `Service.qml` (UI) · `backend/ytm.py` (search + mpv control, one JSON line per command, `watch` streams status) ·
`tools/fake-ytm.py` (offline fake with the same interface) · `tests/contract_test.py` · `PROTOCOL.md` (contract).

## Testing
```
python3 tests/contract_test.py tools/fake-ytm.py
YTM_AO=null YTM_VOLUME=5 YTM_RUNTIME_DIR=$(mktemp -d) \
  .venv/bin/python tests/contract_test.py backend/ytm.py --network   # real backend; isolated runtime dir, needs network + mpv
```

## Data and privacy
![Data and privacy](docs/privacy.png)

No account, cookies or personal data are sent. Network access is limited to Google/YouTube hosts: search via
`ytmusicapi` (music.youtube.com), audio resolved by `yt-dlp`, and album art only from `*.googleusercontent.com`,
`*.ytimg.com`, `*.ggpht.com` over https (max 2 MB, cached in `$XDG_RUNTIME_DIR/ytmusic-panel/`, wiped on logout).
The visualizer never stores or transmits audio (see above). Nothing is written outside this folder except that runtime directory.

## Disclaimer
This is an unofficial community plugin. It is not affiliated with or endorsed by Google or YouTube. Use it in line with YouTube's Terms of Service.
