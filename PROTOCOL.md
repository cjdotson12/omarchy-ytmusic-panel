# ytmusic-panel contract (owned by the lead; ask before changing)

Plugin id `io.github.cjdotson12.ytmusic-panel`, folder `~/.config/omarchy/plugins/io.github.cjdotson12.ytmusic-panel/`. Everything lives here. No files outside it
except runtime state in `$XDG_RUNTIME_DIR/ytmusic-panel/` (socket, pid, art cache; wiped on logout).

## Backend: `backend/ytm.py` (Python 3, stdlib + `ytmusicapi` (system copy if installed, else bundled in `backend/vendor/`), shells out to `mpv` and `yt-dlp`)
Every subcommand prints ONE line of JSON on stdout and exits (except `watch`). Errors: `{"ok":false,"error":"msg"}`.
- `ytm.py search <query> [--limit 8]` -> `{"ok":true,"results":[{"videoId","title","artist","album","duration":secs,"thumb":"<https url>"}]}`
- `ytm.py play <videoId> [--title T --artist A --thumb URL]` -> starts mpv (audio only, `--no-video`, IPC socket) playing it; replaces current track.
- `ytm.py toggle | pause | resume | next | prev | seek <+/-secs> | stop`
- `ytm.py status` -> `{"ok":true,"running":bool,"state":"playing|paused|idle|loading|error","videoId","title","artist","album","position":secs,"duration":secs,"art":"/abs/path/to/cached.jpg"|"","queue":n}`
  - Note: `state:"error"` (plus `"error":"msg"`, and the failed `videoId`/title/artist) appears when mpv/yt-dlp failed to play a track and nothing else is playing; it clears on the next `play`/successful load.
- `ytm.py watch` -> long-running; prints one status JSON line (same shape as `status`) on every change and at least every 1s while playing (position). Exits when stdin closes.
- `ytm.py viz` -> long-running; prints `{"bars":[12 floats 0..1]}` at most ~15x/sec while audio plays (frames where no bar moved by >=0.02 are dropped, with a keepalive frame at least every 0.5s), `{"bars":[0,...]}` ~2x/sec while idle/paused. Exits when stdin closes. Low-latency FFT-free band levels (60 Hz-4.5 kHz, log-spaced) computed in-process from raw PCM of a capture child: `pw-record --target <our mpv stream>` (mpv is started with `--audio-client-name=ytmusic-panel`), falling back to `parec` on the default sink monitor. Only levels leave the process; nothing is recorded or written to disk; the capture child exists only while viz runs and audio plays.
- Env overrides (tests): `YTM_AO` (mpv audio output), `YTM_VOLUME` (0-100 mpv start volume), `YTM_RUNTIME_DIR` (replaces `$XDG_RUNTIME_DIR/ytmusic-panel`).
- `next`/`prev` operate on a queue: `play` of a search result queues the remaining results of the last search after it (autoplay-ish); `prev` restarts the track if position > 3s else goes back.
- Album art: downloaded once per videoId to `$XDG_RUNTIME_DIR/ytmusic-panel/art/<videoId>.jpg`, `status.art` is that path ("" until ready). Max 2 MB, https only, fixed hosts (`*.googleusercontent.com`, `*.ytimg.com`, `*.ggpht.com`).
- No account needed. Optional login is out of scope for v1.
- Never interpolate untrusted strings into shell commands (use argv lists). Cap string lengths (200).
- Single mpv instance, controlled via `--input-ipc-server=$XDG_RUNTIME_DIR/ytmusic-panel/mpv.sock`.

## QML (entry `Panel.qml`, bar widget, default section `right`)
Follows the `omarchy.*` kit (`qs.Commons`, `qs.Ui`, `KeyboardPanel`/Panel pattern as in `~/.config/omarchy/plugins/superwhisper-panel/Panel.qml`).
- `Service.qml`: owns the `ytm.py watch` Process (SplitParser) + helper `run(args)` for one-shot commands; exposes properties state/title/artist/album/position/duration/art/videoId and functions toggle/next/prev/seek/search(query)/play(item). Results of search exposed as `results` (array).
- Colors/fonts ONLY from Omarchy tokens (`Commons.Color.*`, `bar.foreground`, `Style.*`) so they follow theme changes live. No hard-coded colors.
- Bar item: music note glyph (+ short "artist - title" marquee/ellipsis when playing, setting `showTitle`). Click opens panel.
- Panel: album art (square, rounded), title/artist, progress bar, prev/play-pause/next buttons, search field + <=8 result rows (thumb, title, artist), Enter plays, Esc closes. Keyboard-first, simple. Text must use `textFormat: Text.PlainText`.
- Motion rules per the omarchy plugins.md (Style.duration, <300ms).

## Addendum: search types + collections (lead)
- `ytm.py search <query> [--type songs|albums|playlists] [--limit 8]` (default songs; same output shape as before for songs).
  - albums: `{"kind":"album","browseId","title","artist","year","thumb"}`; playlists: `{"kind":"playlist","playlistId","title","author","count","thumb"}`. Songs rows get `"kind":"song"`.
- `ytm.py play-collection <id> --kind album|playlist` -> loads tracks (album via get_album using browseId MPRE..., playlist via get_playlist using playlistId; cap 100 tracks, skip unplayable), replaces queue, starts track 1. Returns `{"ok":true,"count":N,"title":"..."}`. ids validated by strict regex ([A-Za-z0-9_-]{4,64}).
- status gains `"queueIndex":i` (0-based) next to `queue`. next/prev walk the collection queue; when the queue ends, state goes idle.
- UI: panel gets three tabs Songs | Albums | Playlists (Tab / Shift+Tab cycles; mouse clickable). Same single search field; switching tab re-runs the query. Enter on a song plays it (queues the other results as before); Enter on an album/playlist plays the whole thing. Panel now-playing area shows "3 / 12" when a collection is queued.
- Bar icon: visualizer ONLY while state=="playing". Paused/idle/loading: music-note glyph, dimmed when paused.

## Addendum 2: volume (lead)
- Volume is mpv's own software volume (0-100), independent of system volume. Default 70.
- `ytm.py volume` -> `{"ok":true,"volume":N,"muted":bool}`; `ytm.py volume <0-100>` sets absolute; `volume +5` / `volume -5` relative (clamped 0..100); `ytm.py mute` toggles mute (`{"ok":true,"volume":N,"muted":bool}`).
- Works with nothing playing: value is remembered in `$RT/volume.json` (runtime dir only, no files elsewhere) and applied at the next mpv spawn (`--volume=N`, `--mute=yes|no`).
- status and watch lines gain `"volume":N,"muted":bool`.
- UI: horizontal slider with a speaker glyph in the panel (glyph click = mute, glyph changes with level/muted), mouse wheel over the slider and over the BAR icon changes volume by 5, `+`/`-` keys in the panel too. Optimistic UI while dragging, throttle backend calls (~10/s), do not fight incoming status while dragging.
