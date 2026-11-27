.pragma library

// Pure helpers for the YouTube Music panel: parsing and bounding backend
// output, and small formatting/navigation functions. No QML types in here so
// the harness can load it directly.

var MAX_STRING = 200
var MAX_RESULTS = 8
var THUMB_HOSTS = [".googleusercontent.com", ".ytimg.com", ".ggpht.com"]

function str(value) {
  if (value === undefined || value === null) return ""
  return String(value).slice(0, MAX_STRING)
}

function num(value) {
  var n = Number(value)
  return isFinite(n) && n >= 0 ? n : 0
}

function parseJson(raw) {
  if (typeof raw !== "string") return null
  var text = raw.trim()
  if (text === "" || text.charAt(0) !== "{") return null
  try {
    var parsed = JSON.parse(text)
    return parsed && typeof parsed === "object" ? parsed : null
  } catch (e) {
    return null
  }
}

// One `status` / `watch` line -> a bounded status object, or null.
function parseStatus(raw) {
  var p = parseJson(raw)
  if (!p || p.ok === false || p.state === undefined) return null
  var state = str(p.state)
  if (["playing", "paused", "idle", "loading", "error"].indexOf(state) < 0) state = "idle"
  return {
    running: p.running === true,
    state: state,
    videoId: str(p.videoId),
    title: str(p.title),
    artist: str(p.artist),
    album: str(p.album),
    position: num(p.position),
    duration: num(p.duration),
    art: str(p.art),
    queue: Math.floor(num(p.queue)),
    queueIndex: p.queueIndex === undefined || p.queueIndex === null ? -1 : Math.floor(num(p.queueIndex)),
    error: str(p.error),
    volume: p.volume === undefined || p.volume === null ? -1 : clampVolume(p.volume),
    muted: p.muted === true
  }
}

// Thumbnails come from the network; only fixed Google/YouTube image hosts over https.
function safeThumb(url) {
  var s = str(url)
  var m = /^https:\/\/([A-Za-z0-9.-]+)(?::\d+)?\//.exec(s)
  if (!m) return ""
  var host = m[1].toLowerCase()
  for (var i = 0; i < THUMB_HOSTS.length; i++) {
    var suffix = THUMB_HOSTS[i]
    if (host.length > suffix.length && host.slice(-suffix.length) === suffix) return s
  }
  return ""
}

var TYPES = ["songs", "albums", "playlists"]
var ID_RE = /^[A-Za-z0-9_-]{4,64}$/

// A `search` reply -> { ok, error, results }. Rows are normalised to
// { kind: song|album|playlist, id, title, artist, album, year, count, duration, thumb }.
function parseSearch(raw) {
  var p = parseJson(raw)
  if (!p) return { ok: false, error: "No answer from the music backend", results: [] }
  if (p.ok === false) return { ok: false, error: str(p.error) || "Search failed", results: [] }
  var list = Array.isArray(p.results) ? p.results : []
  var out = []
  for (var i = 0; i < list.length && out.length < MAX_RESULTS; i++) {
    var r = list[i]
    if (!r || typeof r !== "object") continue
    var kind = str(r.kind) || "song"
    var id
    if (kind === "song") id = str(r.videoId)
    else if (kind === "album") id = str(r.browseId)
    else if (kind === "playlist") id = str(r.playlistId)
    else continue
    if (!(kind === "song" ? /^[A-Za-z0-9_-]{1,32}$/ : ID_RE).test(id)) continue
    out.push({
      kind: kind,
      id: id,
      videoId: kind === "song" ? id : "",
      title: str(r.title),
      artist: str(kind === "playlist" ? (r.author || r.artist) : r.artist),
      album: str(r.album),
      year: str(r.year),
      count: Math.floor(num(r.count)),
      duration: num(r.duration),
      thumb: safeThumb(r.thumb)
    })
  }
  return { ok: true, error: "", results: out }
}

// Second line of a result row.
function metaLine(item) {
  if (!item) return ""
  var parts = []
  if (item.artist) parts.push(item.artist)
  if (item.kind === "album" && item.year) parts.push(item.year)
  if (item.kind === "playlist" && item.count > 0) parts.push(item.count + (item.count === 1 ? " track" : " tracks"))
  return parts.join(" \u00b7 ")
}

// "3 / 12" while a queue is playing, else "".
function queuePosition(index, total) {
  return index >= 0 && total > 0 && index < total ? (index + 1) + " / " + total : ""
}

function cycleTab(current, direction) {
  var n = TYPES.length
  return ((current + direction) % n + n) % n
}

// One `viz` line -> up to `max` floats clamped to 0..1, or null.
function parseBars(raw, max) {
  var p = parseJson(raw)
  if (!p || !Array.isArray(p.bars)) return null
  var out = []
  var limit = Math.max(1, max || 12)
  for (var i = 0; i < p.bars.length && out.length < limit; i++) {
    var v = Number(p.bars[i])
    out.push(isFinite(v) ? Math.max(0, Math.min(1, v)) : 0)
  }
  return out
}

// Squeeze bars down to `count` columns by averaging neighbours.
function resampleBars(bars, count) {
  var n = Math.max(1, Math.floor(count))
  var src = bars || []
  var out = []
  for (var i = 0; i < n; i++) {
    if (src.length === 0) { out.push(0); continue }
    var from = Math.floor(i * src.length / n)
    var to = Math.max(from + 1, Math.floor((i + 1) * src.length / n))
    var sum = 0
    for (var j = from; j < to && j < src.length; j++) sum += src[j]
    out.push(sum / (to - from))
  }
  return out
}

function clampVolume(v) {
  var n = Math.round(Number(v))
  return isFinite(n) ? Math.max(0, Math.min(100, n)) : 0
}

// `volume` / `mute` reply -> { volume, muted } or null.
function parseVolume(raw) {
  var p = parseJson(raw)
  if (!p || p.ok === false || p.volume === undefined) return null
  return { volume: clampVolume(p.volume), muted: p.muted === true }
}

// Speaker glyph codepoint (Nerd Font) for a level.
function volumeGlyphCode(volume, muted) {
  if (muted || volume <= 0) return 0xF0581
  if (volume < 34) return 0xF057F
  if (volume < 67) return 0xF0580
  return 0xF057E
}

function pad2(n) { return n < 10 ? "0" + n : String(n) }

// 75 -> "1:15", 3725 -> "1:02:05"
function formatTime(secs) {
  var s = Math.max(0, Math.floor(num(secs)))
  var h = Math.floor(s / 3600)
  var m = Math.floor((s % 3600) / 60)
  var r = s % 60
  return h > 0 ? h + ":" + pad2(m) + ":" + pad2(r) : m + ":" + pad2(r)
}

function progress(position, duration) {
  var d = num(duration)
  if (d <= 0) return 0
  return Math.max(0, Math.min(1, num(position) / d))
}

function joinArtist(artist, title) {
  var a = str(artist), t = str(title)
  if (a !== "" && t !== "") return a + " - " + t
  return t !== "" ? t : a
}

// Short text for the bar; empty unless something is playing or paused.
function barLabel(state, artist, title, maxChars) {
  if (state !== "playing" && state !== "paused" && state !== "loading") return ""
  var text = joinArtist(artist, title)
  var max = Math.max(4, maxChars || 28)
  if (text.length <= max) return text
  return text.slice(0, max - 1) + "…"
}

function clampIndex(index, count) {
  if (count <= 0) return -1
  return Math.max(0, Math.min(count - 1, index))
}

// Cursor over results: -1 is the search field. Down from the field enters the
// list, Up from the first row returns to the field.
function moveCursor(current, dy, count) {
  if (count <= 0) return -1
  var next = current + dy
  if (next < -1) return -1
  return Math.min(count - 1, next)
}

// Relative seconds to reach a fraction of the track.
function seekDelta(fraction, position, duration) {
  var f = Math.max(0, Math.min(1, Number(fraction) || 0))
  return Math.round(f * num(duration) - num(position))
}
