import QtQuick
import Quickshell
import Quickshell.Io
import "Model.js" as Model

// Owns the backend: one long-running `ytm.py watch` for live status, plus
// one-shot commands. Everything the UI shows comes from the properties here.
Item {
  id: root

  readonly property string pluginDir: decodeURIComponent(String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "")).replace(/\/$/, "")
  readonly property string backendPath: pluginDir + "/backend/ytm.py"
  // Tests point this at tools/fake-ytm.py.
  property string backendOverride: ""
  readonly property string backend: backendOverride !== "" ? backendOverride : backendPath

  property bool running: false
  property string state: "idle"
  property string videoId: ""
  property string title: ""
  property string artist: ""
  property string album: ""
  property real position: 0
  property real duration: 0
  property string art: ""
  property int queue: 0
  property string statusError: ""
  property int queueIndex: -1
  property int volume: 70
  property bool muted: false
  // True while the user drags the slider; incoming status must not fight it.
  property bool volumeDragging: false
  readonly property bool volumeBusy: volumeDragging || volumeTimer.running
  property int _volumeToSend: -1
  // songs | albums | playlists
  property string searchType: "songs"

  // Live spectrum from `ytm.py viz`, 0..1 per bar; empty unless playing.
  property var bars: []

  property var results: []
  property bool searching: false
  property string lastQuery: ""
  property string error: ""

  readonly property bool active: state === "playing" || state === "paused" || state === "loading"
  readonly property bool playing: state === "playing"

  // Prefers <plugin>/.venv/bin/python, falling back to python3. The paths ride
  // in as positional arguments, so nothing is interpolated into the shell text.
  readonly property string launcher: 'py="$1/.venv/bin/python"; [ -x "$py" ] || py=python3; script="$2"; shift 2; exec "$py" "$script" "$@"'
  function argvFor(args) {
    return ["sh", "-c", launcher, "sh", pluginDir, backend].concat(args.map(function(a) { return String(a) }))
  }

  function applyStatus(raw) {
    var s = Model.parseStatus(raw)
    if (!s) return
    running = s.running
    state = s.state
    videoId = s.videoId
    title = s.title
    artist = s.artist
    album = s.album
    position = s.position
    duration = s.duration
    art = s.art
    queue = s.queue
    queueIndex = s.queueIndex
    if (!volumeBusy && s.volume >= 0) { volume = s.volume; muted = s.muted }
    statusError = s.state === "error" ? (s.error || "Can't play this track") : ""
  }

  // ---- one-shot commands ---------------------------------------------------

  Component {
    id: commandComponent
    Process {
      id: proc
      property bool wantStatus: true
      stdout: StdioCollector {}
      onExited: function(exitCode) {
        if (wantStatus) { root.applyStatus(stdout.text); root.applyVolumeReply(stdout.text) }
        else if (exitCode !== 0) root.error = "Backend command failed"
        proc.destroy()
      }
    }
  }

  function run(args) {
    if (!Array.isArray(args) || args.length === 0) return
    commandComponent.createObject(root, { command: argvFor(args), running: true })
  }

  function applyVolumeReply(raw) {
    var v = Model.parseVolume(raw)
    if (!v || volumeBusy) return
    volume = v.volume
    muted = v.muted
  }

  // Optimistic: the UI moves at once; the backend hears at most ~10 times a
  // second, always ending on the latest value.
  function setVolume(value) {
    volume = Model.clampVolume(value)
    if (muted && volume > 0) muted = false
    _volumeToSend = volume
    if (!volumeTimer.running) { volumeTimer.start(); _sendVolume() }
  }
  function changeVolume(delta) { setVolume(volume + delta) }
  function toggleMute() { muted = !muted; run(["mute"]) }

  function _sendVolume() {
    if (_volumeToSend < 0) return
    var v = _volumeToSend
    _volumeToSend = -1
    run(["volume", String(v)])
  }

  Timer {
    id: volumeTimer
    interval: 100
    repeat: true
    onTriggered: {
      if (root._volumeToSend >= 0) root._sendVolume()
      else stop()
    }
  }

  function toggle() { run(["toggle"]) }
  function next() { run(["next"]) }
  function prev() { run(["prev"]) }
  function stop() { run(["stop"]) }
  function seek(secs) { run(["seek", (secs >= 0 ? "+" : "") + Math.round(secs)]) }
  function refresh() { run(["status"]) }

  function play(item) {
    if (!item) return
    if (item.kind === "album" || item.kind === "playlist") {
      // The reply is a summary, not a status; the watcher shows the change.
      if (item.id) run(["play-collection", item.id, "--kind", item.kind])
      return
    }
    if (!item.videoId) return
    var args = ["play", item.videoId]
    if (item.title) args = args.concat(["--title", item.title])
    if (item.artist) args = args.concat(["--artist", item.artist])
    if (item.thumb) args = args.concat(["--thumb", item.thumb])
    run(args)
  }

  // ---- search --------------------------------------------------------------

  property string _pending: ""
  property int _searchSeq: 0
  property string _runningType: "songs"

  function setType(type) {
    if (Model.TYPES.indexOf(type) < 0 || type === searchType) return
    searchType = type
    results = []
    error = ""
  }

  function search(query) {
    var q = String(query || "").trim().slice(0, Model.MAX_STRING)
    if (q === "") { results = []; error = ""; lastQuery = ""; return }
    lastQuery = q
    error = ""
    // One search at a time; the newest request runs when the current ends.
    if (searchProcess.running) { _pending = q; return }
    _startSearch(q)
  }

  function _startSearch(q) {
    _pending = ""
    _searchSeq++
    searching = true
    _runningType = searchType
    searchProcess.command = argvFor(["search", q, "--type", searchType, "--limit", String(Model.MAX_RESULTS)])
    searchProcess.running = true
  }

  Process {
    id: searchProcess
    stdout: StdioCollector {}
    onExited: function(exitCode) {
      var stale = root._pending !== ""
      if (!stale) {
        // A reply for a tab the user has since left is dropped.
        if (root._runningType === root.searchType) {
          var parsed = Model.parseSearch(stdout.text)
          root.results = parsed.results
          root.error = parsed.ok ? "" : parsed.error
        }
        root.searching = false
      }
      if (stale) root._startSearch(root._pending)
    }
  }

  // ---- visualizer ----------------------------------------------------------
  // Runs only while playing, so a paused or idle player captures nothing.

  Process {
    id: vizProcess
    command: root.argvFor(["viz"])
    running: root.playing
    stdinEnabled: true
    stdout: SplitParser {
      onRead: function(line) {
        var b = Model.parseBars(line, 12)
        if (b) root.bars = b
      }
    }
    onExited: function(exitCode) {
      root.bars = []
      // Died while still playing (viz unavailable, device change): retry slowly.
      if (root.playing) vizRetry.restart()
    }
  }

  Timer {
    id: vizRetry
    interval: 5000
    onTriggered: if (root.playing && !vizProcess.running) vizProcess.running = true
  }

  // ---- live status ---------------------------------------------------------

  Process {
    id: watchProcess
    command: root.argvFor(["watch"])
    running: true
    // The backend exits when stdin closes, so it never outlives the shell.
    stdinEnabled: true
    stdout: SplitParser {
      onRead: function(line) { root.applyStatus(line) }
    }
    onExited: function(exitCode) {
      root.running = false
      root.state = "idle"
      restartTimer.restart()
    }
  }

  // The watcher can die (backend upgraded, python missing); retry slowly.
  Timer {
    id: restartTimer
    interval: 5000
    onTriggered: watchProcess.running = true
  }
}
