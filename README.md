# YouTube Music for Omarchy

![YouTube Music panel open in the Omarchy bar, playing Frank Ocean. No account needed.](preview.png)

A YouTube Music player in the [Omarchy](https://github.com/omacom/omarchy) bar. Search songs, albums and playlists,
then play them with a queue, album art, volume and a live visualizer. No account, no login, nothing to configure.

```
omarchy plugin add https://github.com/cjdotson12/omarchy-ytmusic-panel.git --enable
```

If it's useful to you, please [star the repo on GitHub](https://github.com/cjdotson12/omarchy-ytmusic-panel). Stars
are how other Omarchy users find it.

Plugin ID: `io.github.cjdotson12.ytmusic-panel`.

## Requirements
- [Omarchy](https://github.com/omacom/omarchy) with the Quattro shell (plugin support)
- That's it: `mpv`, `yt-dlp`, `python` and `python-requests` already ship with Omarchy, and
  [`ytmusicapi`](https://github.com/sigma67/ytmusicapi) is bundled in `backend/vendor/`. If you've removed any of
  them, reinstall the `mpv`, `yt-dlp` and `python` packages.
- PipeWire `pw-record` or PulseAudio `parec`, for the visualizer only (both come with Omarchy)

If `python-ytmusicapi` is installed system-wide, the plugin uses that copy instead of the bundled one.

## Install
```
omarchy plugin add https://github.com/cjdotson12/omarchy-ytmusic-panel.git --enable
```
The widget goes in the right section of the bar by default. To move it, run
`omarchy bar move io.github.cjdotson12.ytmusic-panel --section center`. The `iconSize` setting controls the icon size.
While a track plays, the bar icon shows the album art. Otherwise it shows a music note. The widget works with the bar
on any edge.

Upgrading from 1.0? The old `.venv` folder is no longer used. You can delete it from the plugin folder.

## Update and remove
```
omarchy plugin update io.github.cjdotson12.ytmusic-panel
omarchy plugin remove io.github.cjdotson12.ytmusic-panel
```
Removing the plugin deletes its folder. If music is playing, the player stops within about 25 seconds
of the plugin being disabled or removed, or of the shell quitting. Runtime state lives in
`$XDG_RUNTIME_DIR/ytmusic-panel/`, which is cleared at logout.

## Usage
![Searching for Frank Ocean and playing a track from the Omarchy bar](docs/demo.gif)

![The panel and its keyboard shortcuts](docs/controls.png)

Click the bar icon, type, and press Enter to search. Pick a result with ↓ and Enter (or click it); the results after
it queue up for next/prev. While the search box has text, use Ctrl with Space and ←/→.

## Visualizer
The bar item shows a small live spectrum (12 bands, `ytm.py viz`). It only reads audio *levels* of the plugin's own
mpv stream through PipeWire (`pw-record --target` the `ytmusic-panel` stream), falling back to the default output
monitor (`parec`) if that fails. Levels are computed in memory and discarded: nothing is recorded or written to disk,
and the capture process runs only while the visualizer is active and audio is playing.

## Layout
![How it works](docs/how-it-works.png)

`Panel.qml`, `Service.qml` (UI) · `backend/ytm.py` (search + mpv control, one JSON line per command, `watch` streams status) ·
`backend/vendor/` (bundled ytmusicapi) · `tools/fake-ytm.py` (offline fake with the same interface) · `tools/record-demo.sh` (README GIF) · `tests/contract_test.py` · `PROTOCOL.md` (contract).

## Testing
```
python3 tests/contract_test.py tools/fake-ytm.py
YTM_AO=null YTM_VOLUME=5 YTM_RUNTIME_DIR=$(mktemp -d) \
  python3 tests/contract_test.py backend/ytm.py --network   # real backend; isolated runtime dir, needs network + mpv
```

## Data and privacy
![Data and privacy](docs/privacy.png)

No account, cookies or personal data are sent. Network access is limited to Google/YouTube hosts: search via
`ytmusicapi` (music.youtube.com), audio resolved by `yt-dlp`, and album art only from `*.googleusercontent.com`,
`*.ytimg.com`, `*.ggpht.com` over https (max 2 MB, cached in `$XDG_RUNTIME_DIR/ytmusic-panel/`, wiped on logout).
The visualizer never stores or transmits audio (see above). Nothing is written outside this folder except that runtime directory.

## Links
- Omarchy: <https://github.com/omacom/omarchy>
- This plugin: <https://github.com/cjdotson12/omarchy-ytmusic-panel>
- ytmusicapi: <https://github.com/sigma67/ytmusicapi>

## Disclaimer
This is an unofficial community plugin. It is not affiliated with or endorsed by Google or YouTube. Use it in line with YouTube's Terms of Service.
