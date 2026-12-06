#!/usr/bin/env python3
"""ytmusic-panel backend. See ../PROTOCOL.md. Stdlib + lazy ytmusicapi, mpv, yt-dlp."""
import fcntl, json, math, os, re, select, socket, subprocess, sys, tempfile, threading, time
import urllib.request
from urllib.parse import urlparse

MAXS = 200
RT = os.environ.get("YTM_RUNTIME_DIR") or os.path.join(
    os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(), "ytmusic-panel")
SOCK = os.path.join(RT, "mpv.sock")
PIDF = os.path.join(RT, "mpv.pid")
QUEUE = os.path.join(RT, "queue.json")
ERRF = os.path.join(RT, "error.json")
VOLF = os.path.join(RT, "volume.json")
LOCK = os.path.join(RT, "lock")
LAST = os.path.join(RT, "last_search.json")
ART = os.path.join(RT, "art")
VID_RE = re.compile(r"^[A-Za-z0-9_-]{6,20}$")
ART_HOSTS = (".googleusercontent.com", ".ytimg.com", ".ggpht.com")
ART_MAX = 2 * 1024 * 1024


def out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def fail(msg):
    out({"ok": False, "error": str(msg)[:MAXS]})
    sys.exit(1)


def cap(s):
    return str(s or "")[:MAXS]


def ensure_dirs():
    os.makedirs(ART, mode=0o700, exist_ok=True)
    try:
        os.chmod(RT, 0o700)
    except OSError:
        pass


def jload(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def jsave(path, obj):
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


# ---------------------------------------------------------------- search
ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")


def pick_thumb(thumbs):
    t = (thumbs or [{}])[-1].get("url", "") if thumbs else ""
    t = re.sub(r"=w\d+-h\d+", "=w544-h544", t)
    return t if art_url_ok(t) else ""


def names(lst):
    return cap(", ".join(a.get("name", "") for a in (lst or []) if a.get("name")))


def need_api():
    # A system ytmusicapi (pacman python-ytmusicapi) wins; otherwise use the vendored copy.
    vendor = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor")
    if vendor not in sys.path:
        sys.path.append(vendor)
    try:
        from ytmusicapi import YTMusic
    except ImportError as e:
        fail("ytmusicapi could not load (%s); is python-requests installed?" % cap(str(e)))
    return YTMusic()


def cmd_search(query, limit, kind="songs"):
    yt = need_api()
    query = cap(query).strip()
    if not query:
        fail("empty query")
    if kind not in ("songs", "albums", "playlists"):
        fail("bad type")
    limit = max(1, min(int(limit), 25))
    try:
        raw = yt.search(query, filter=kind, limit=limit)
    except Exception as e:
        fail("search failed: %s" % e)
    res = []
    for r in raw:
        thumb = pick_thumb(r.get("thumbnails"))
        if kind == "songs":
            vid = r.get("videoId")
            if not vid or not VID_RE.match(vid):
                continue
            res.append({
                "kind": "song", "videoId": vid, "title": cap(r.get("title")),
                "artist": names(r.get("artists")), "album": cap((r.get("album") or {}).get("name")),
                "duration": int(r.get("duration_seconds") or 0), "thumb": thumb})
        elif kind == "albums":
            bid = r.get("browseId")
            if not bid or not ID_RE.match(bid):
                continue
            res.append({"kind": "album", "browseId": bid, "title": cap(r.get("title")),
                        "artist": names(r.get("artists")), "year": cap(r.get("year")), "thumb": thumb})
        else:
            pid = re.sub(r"^VL", "", r.get("browseId") or "")
            if not ID_RE.match(pid):
                continue
            cnt = r.get("itemCount") or ""
            res.append({"kind": "playlist", "playlistId": pid, "title": cap(r.get("title")),
                        "author": cap(r.get("author") if isinstance(r.get("author"), str) else names(r.get("author"))),
                        "count": int(cnt) if str(cnt).isdigit() else 0, "thumb": thumb})
        if len(res) >= limit:
            break
    if kind == "songs":
        ensure_dirs()
        jsave(LAST, res)
    out({"ok": True, "results": res})


def cmd_play_collection(cid, kind):
    if kind not in ("album", "playlist"):
        fail("bad kind")
    if not ID_RE.match(cid or ""):
        fail("invalid id")
    yt = need_api()
    try:
        if kind == "album":
            d = yt.get_album(cid)
            tracks, title = d.get("tracks") or [], cap(d.get("title"))
            athumb = pick_thumb(d.get("thumbnails"))
            aname = names(d.get("artists"))
        else:
            d = yt.get_playlist(cid, limit=100)
            tracks, title = d.get("tracks") or [], cap(d.get("title"))
            athumb, aname = "", ""
    except Exception as e:
        fail("load failed: %s" % e)
    queue = []
    for t in tracks:
        vid = t.get("videoId")
        if not vid or not VID_RE.match(vid) or t.get("isAvailable") is False:
            continue
        queue.append({
            "videoId": vid, "title": cap(t.get("title")),
            "artist": names(t.get("artists")) or aname,
            "album": cap((t.get("album") or {}).get("name")) if kind == "playlist" else title,
            "duration": int(t.get("duration_seconds") or 0),
            "thumb": pick_thumb(t.get("thumbnails")) or athumb})
        if len(queue) >= 100:
            break
    if not queue:
        fail("no playable tracks")
    start_queue(queue)
    out({"ok": True, "count": len(queue), "title": title})


# ---------------------------------------------------------------- mpv ipc
class IPC:
    def __init__(self):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.settimeout(2)
        self.s.connect(SOCK)
        self.buf = b""
        self.rid = 0

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass

    def cmd(self, *args):
        self.rid += 1
        rid = self.rid
        self.s.sendall(json.dumps({"command": list(args), "request_id": rid}).encode() + b"\n")
        end = time.time() + 3
        while time.time() < end:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if m.get("request_id") == rid:
                    return m
            chunk = self.s.recv(65536)
            if not chunk:
                raise ConnectionError("mpv closed")
            self.buf += chunk
        raise TimeoutError("mpv timeout")

    def get(self, prop):
        m = self.cmd("get_property", prop)
        return m.get("data") if m.get("error") == "success" else None


def connect():
    """Return IPC or None if mpv isn't running."""
    if not os.path.exists(SOCK):
        return None
    try:
        return IPC()
    except OSError:
        try:
            os.unlink(SOCK)
        except OSError:
            pass
        return None


def spawn_mpv():
    ensure_dirs()
    try:
        os.unlink(SOCK)
    except OSError:
        pass
    args = ["mpv", "--idle=yes", "--force-window=no", "--no-video", "--no-audio-display",
            "--no-terminal", "--no-config", "--ytdl=yes", "--ytdl-format=bestaudio/best",
            "--input-ipc-server=" + SOCK, "--really-quiet"]
    args.append("--audio-client-name=ytmusic-panel")
    v = load_vol()
    args += ["--volume=%d" % v["volume"], "--mute=" + ("yes" if v["muted"] else "no")]
    if os.environ.get("YTM_AO"):
        args.append("--ao=" + os.environ["YTM_AO"])
    p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    with open(PIDF, "w") as f:
        f.write(str(p.pid))
    for _ in range(50):
        if os.path.exists(SOCK):
            try:
                ipc = IPC()
                subprocess.Popen([sys.executable, os.path.abspath(__file__), "_monitor"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                return ipc
            except OSError:
                pass
        time.sleep(0.1)
    fail("mpv did not start")


def load_vol():
    d = jload(VOLF, {})
    try:
        vol = int(d.get("volume"))
    except (TypeError, ValueError):
        env = os.environ.get("YTM_VOLUME", "")
        vol = int(env) if re.fullmatch(r"[0-9]{1,3}", env) else 70
    return {"volume": max(0, min(100, vol)), "muted": bool(d.get("muted", False))}


def save_vol(v):
    ensure_dirs()
    jsave(VOLF, v)


def cmd_volume(arg, toggle_mute=False):
    v = load_vol()
    ipc = connect()
    try:
        if ipc:  # mpv is the source of truth while running
            try:
                cur, mu = ipc.get("volume"), ipc.get("mute")
                if cur is not None:
                    v["volume"] = max(0, min(100, int(round(cur))))
                if mu is not None:
                    v["muted"] = bool(mu)
            except Exception:
                pass
        if toggle_mute:
            v["muted"] = not v["muted"]
        elif arg is not None:
            if re.fullmatch(r"[+-][0-9]{1,3}", arg):
                v["volume"] += int(arg)
            elif re.fullmatch(r"[0-9]{1,3}", arg):
                v["volume"] = int(arg)
            else:
                fail("bad volume value")
            v["volume"] = max(0, min(100, v["volume"]))
        if toggle_mute or arg is not None:
            save_vol(v)
            if ipc:
                try:
                    ipc.cmd("set_property", "volume", v["volume"])
                    ipc.cmd("set_property", "mute", v["muted"])
                except Exception as e:
                    fail("volume failed: %s" % e)
    finally:
        if ipc:
            ipc.close()
    out({"ok": True, **v})


def url_for(vid):
    return "https://music.youtube.com/watch?v=" + vid


# ---------------------------------------------------------------- playback
def start_queue(queue):
    ensure_dirs()
    with open(LOCK, "w") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        ipc = connect() or spawn_mpv()
    try:
        try:
            os.unlink(ERRF)
        except OSError:
            pass
        jsave(QUEUE, queue)
        ipc.cmd("loadfile", url_for(queue[0]["videoId"]), "replace")
        for q in queue[1:]:
            ipc.cmd("loadfile", url_for(q["videoId"]), "append")
        ipc.cmd("set_property", "pause", False)
    except Exception as e:
        fail("play failed: %s" % e)
    finally:
        ipc.close()


def cmd_play(vid, title, artist, thumb):
    if not VID_RE.match(vid or ""):
        fail("invalid videoId")
    ensure_dirs()
    queue = [{"videoId": vid, "title": cap(title), "artist": cap(artist), "album": "",
              "duration": 0, "thumb": thumb if art_url_ok(thumb or "") else ""}]
    last = jload(LAST, [])
    idx = next((i for i, r in enumerate(last) if r.get("videoId") == vid), None)
    if idx is not None:
        known = last[idx]
        queue[0] = {**known, **{k: v for k, v in queue[0].items() if v}}
        queue += last[idx + 1:]
    start_queue(queue)
    out({"ok": True})


def simple(action, arg=None):
    ipc = connect()
    if not ipc:
        if action == "stop":
            return out({"ok": True})
        fail("not running")
    try:
        if action == "toggle":
            ipc.cmd("cycle", "pause")
        elif action == "pause":
            ipc.cmd("set_property", "pause", True)
        elif action == "resume":
            ipc.cmd("set_property", "pause", False)
        elif action == "next":
            m = ipc.cmd("playlist-next", "force")
            if m.get("error") not in ("success",):
                ipc.cmd("stop")
        elif action == "prev":
            pos = ipc.get("time-pos") or 0
            cur = ipc.get("playlist-pos") or 0
            if pos > 3 or cur <= 0:
                ipc.cmd("seek", 0, "absolute")
            else:
                ipc.cmd("playlist-prev", "force")
        elif action == "seek":
            try:
                secs = float(arg)
            except (TypeError, ValueError):
                fail("bad seek value")
            if not math.isfinite(secs):
                fail("bad seek value")
            secs = max(-86400.0, min(86400.0, secs))
            ipc.cmd("seek", secs, "relative")
        elif action == "stop":
            try:
                ipc.cmd("quit")
            except Exception:
                pass
            cleanup_runtime()
    except SystemExit:
        raise
    except Exception as e:
        fail("%s failed: %s" % (action, e))
    finally:
        ipc.close()
    out({"ok": True})


def cleanup_runtime():
    pid = None
    try:
        pid = int(open(PIDF).read().strip())
    except (OSError, ValueError):
        pass
    if pid:
        time.sleep(0.2)
        try:
            with open("/proc/%d/comm" % pid) as f:
                if f.read().strip() == "mpv":
                    os.kill(pid, 15)
        except (OSError, ProcessLookupError):
            pass
    needle = ("--input-ipc-server=" + SOCK).encode()
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) == os.getpid():
            continue
        try:
            with open("/proc/%s/cmdline" % d, "rb") as f:
                parts = f.read().split(b"\0")
            if needle in parts and os.path.basename(parts[0].decode(errors="ignore")) == "mpv":
                os.kill(int(d), 15)
        except (OSError, ValueError):
            pass
    for p in (SOCK, PIDF, QUEUE, ERRF):
        try:
            os.unlink(p)
        except OSError:
            pass


# ---------------------------------------------------------------- art
def art_url_ok(u):
    try:
        p = urlparse(u)
    except ValueError:
        return False
    h = p.hostname or ""
    return p.scheme == "https" and any(h.endswith(s) for s in ART_HOSTS)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not art_url_ok(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_inflight = set()


def fetch_art(vid, url):
    dest = os.path.join(ART, vid + ".jpg")
    if os.path.exists(dest) or vid in _inflight or not art_url_ok(url):
        return
    _inflight.add(vid)
    try:
        ensure_dirs()
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "ytmusic-panel"}), timeout=8) as r:
            data = r.read(ART_MAX + 1)
        if 0 < len(data) <= ART_MAX:
            tmp = "%s.%d.%d.part" % (dest, os.getpid(), threading.get_ident())
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, dest)
    except Exception:
        pass
    finally:
        _inflight.discard(vid)


def art_path(vid):
    p = os.path.join(ART, vid + ".jpg")
    return p if os.path.exists(p) else ""


# ---------------------------------------------------------------- status
IDLE = {"ok": True, "running": False, "state": "idle", "videoId": "", "title": "", "artist": "",
        "album": "", "position": 0, "duration": 0, "art": "", "queue": 0, "queueIndex": 0, "volume": 70, "muted": False}


def idle_status():
    return dict(IDLE, **load_vol())


def build_status(ipc, bg_art):
    if ipc is None:
        return idle_status()
    try:
        idle = ipc.get("idle-active")
        mv, mm = ipc.get("volume"), ipc.get("mute")
        pos_i = ipc.get("playlist-pos")
        queue = jload(QUEUE, [])
        item = queue[pos_i] if isinstance(pos_i, int) and 0 <= pos_i < len(queue) else {}
        st = dict(IDLE, **load_vol(), running=True, queue=len(queue), queueIndex=pos_i if isinstance(pos_i, int) and pos_i >= 0 else 0)
        if mv is not None:
            st["volume"] = max(0, min(100, int(round(mv))))
        if mm is not None:
            st["muted"] = bool(mm)
        if idle or not item:
            err = jload(ERRF, None)
            if idle and err:
                st.update(state="error", error=cap(err.get("error")), videoId=cap(err.get("videoId")))
                if item or err.get("videoId"):
                    for q in queue:
                        if q.get("videoId") == err.get("videoId"):
                            st.update(title=cap(q.get("title")), artist=cap(q.get("artist")))
            return st
        vid = item.get("videoId", "")
        dur = ipc.get("duration")
        pos = ipc.get("time-pos")
        paused = ipc.get("pause")
        if dur is None or pos is None or ipc.get("paused-for-cache"):
            state = "paused" if paused and pos is not None else "loading"
        else:
            state = "paused" if paused else "playing"
        if not art_path(vid) and item.get("thumb"):
            if bg_art:
                threading.Thread(target=fetch_art, args=(vid, item["thumb"]), daemon=True).start()
            else:
                t = threading.Thread(target=fetch_art, args=(vid, item["thumb"]), daemon=True)
                t.start(); t.join(4)
        title = item.get("title") or ipc.get("media-title") or ""
        st.update(state=state, videoId=vid, title=cap(title), artist=cap(item.get("artist")),
                  album=cap(item.get("album")), position=round(pos or 0, 1),
                  duration=round(dur or item.get("duration") or 0, 1), art=art_path(vid))
        return st
    except (OSError, ConnectionError, TimeoutError):
        return idle_status()


def cmd_status():
    ipc = connect()
    try:
        out(build_status(ipc, False))
    finally:
        if ipc:
            ipc.close()


def cmd_watch():
    ipc = None
    last, last_t = None, 0
    try:
        while True:
            if ipc is None:
                ipc = connect()
            st = build_status(ipc, True)
            if ipc is not None and not st["running"]:
                ipc.close(); ipc = None
            now = time.time()
            if last is None or last_key(st) != last_key(last) or (
                    st["state"] == "playing" and now - last_t >= 1):
                try:
                    out(st)
                except BrokenPipeError:
                    break
                last, last_t = st, now
            r, _, _ = select.select([sys.stdin], [], [], 0.4)
            if r and sys.stdin.readline() == "":
                break
    except KeyboardInterrupt:
        pass
    finally:
        if ipc:
            ipc.close()


def last_key(st):
    return {k: v for k, v in st.items() if k != "position"}


# ---------------------------------------------------------------- monitor
WATCHDOG_GRACE = 20  # seconds without a `watch` client before mpv is stopped
_stopping = threading.Event()


def watchers_alive():
    """True if any `ytm.py watch` process (the shell's status reader) is running."""
    me = os.path.basename(os.path.abspath(__file__)).encode()
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open("/proc/%s/cmdline" % d, "rb") as f:
                parts = f.read().split(b"\0")
        except OSError:
            continue
        if b"watch" in parts and any(os.path.basename(p) == me for p in parts):
            return True
    return False


def watchdog():
    """Stop mpv once the plugin is gone: every shell watcher exited (plugin
    disabled, removed, or shell quit) and none came back within the grace period.
    Arms only after a watcher has been seen, so plain CLI use is unaffected."""
    seen, gone_since = False, None
    while True:
        time.sleep(5)
        if watchers_alive():
            seen, gone_since = True, None
        elif seen:
            gone_since = gone_since or time.time()
            if time.time() - gone_since >= WATCHDOG_GRACE:
                _stopping.set()  # keeps cmd_monitor alive until cleanup is done
                try:
                    IPC().cmd("quit")
                except Exception:
                    pass
                cleanup_runtime()
                os._exit(0)


def cmd_monitor():
    """Detached helper: listens for mpv end-file errors and records them in error.json,
    and runs the watchdog that stops mpv once the plugin is unloaded."""
    try:
        ev = IPC()
        ev.s.settimeout(None)
        q = IPC()
    except OSError:
        return
    threading.Thread(target=watchdog, daemon=True).start()
    cur = ""
    buf = b""
    try:
        while True:
            chunk = ev.s.recv(65536)
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                e = m.get("event")
                if e == "start-file":
                    pos = q.get("playlist-pos")
                    queue = jload(QUEUE, [])
                    cur = queue[pos].get("videoId", "") if isinstance(pos, int) and 0 <= pos < len(queue) else ""
                elif e == "file-loaded":
                    try:
                        os.unlink(ERRF)
                    except OSError:
                        pass
                elif e == "end-file" and m.get("reason") == "error":
                    jsave(ERRF, {"videoId": cur, "error": "playback failed: %s" % cap(m.get("file_error") or "yt-dlp error")})
    except (OSError, ConnectionError, TimeoutError):
        return
    finally:
        ev.close(); q.close()
        # mpv quitting ends the event loop above; let the watchdog finish its
        # cleanup (it exits the process) instead of dying with this thread.
        while _stopping.is_set():
            time.sleep(1)


# ---------------------------------------------------------------- viz
VIZ_RATE, VIZ_N, VIZ_BANDS = 11025, 512, 12
# Output throttle: every frame emitted makes the bar redraw (and the compositor
# recomposite), so cap the rate, drop frames no bar visibly moved in, and send
# a keepalive frame now and then so the reader always knows we are alive.
VIZ_MAX_FPS, VIZ_MIN_DELTA, VIZ_KEEPALIVE = 15, 0.02, 0.5
_viz_tabs = None


def viz_tables():
    """Hann window + per-band cos/sin tables (centre freqs log-spaced 60..4500 Hz)."""
    global _viz_tabs
    if _viz_tabs is None:
        win = [0.5 - 0.5 * math.cos(2 * math.pi * i / (VIZ_N - 1)) for i in range(VIZ_N)]
        bands = []
        for b in range(VIZ_BANDS):
            f = 60.0 * (4500.0 / 60.0) ** (b / (VIZ_BANDS - 1))
            w = 2 * math.pi * f / VIZ_RATE
            tilt = min(4.0, max(0.7, (f / 250.0) ** 0.5))  # music falls off with freq
            bands.append(([win[i] * math.cos(w * i) for i in range(VIZ_N)],
                          [win[i] * math.sin(w * i) for i in range(VIZ_N)], tilt))
        _viz_tabs = (win, bands)
    return _viz_tabs


def viz_node_serial():
    """object.serial of our mpv's PipeWire stream (audio client name ytmusic-panel)."""
    try:
        r = subprocess.run(["pw-dump"], capture_output=True, timeout=3)
        for o in json.loads(r.stdout or b"[]"):
            pr = (o.get("info") or {}).get("props") or {}
            if o.get("type") == "PipeWire:Interface:Node" and pr.get("application.name") == "ytmusic-panel" \
                    and "Stream/Output" in pr.get("media.class", ""):
                return str(pr.get("object.serial") or o.get("id"))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def _die_with_parent():
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").prctl(1, 15)  # PR_SET_PDEATHSIG, SIGTERM
    except Exception:
        pass


def viz_spawn(node_only):
    """Start a PCM capture child (s16le mono 22050). Returns (Popen, kind) or (None, '')."""
    cands = []
    serial = viz_node_serial()
    if serial:
        cands.append((["pw-record", "--target", serial, "--rate", str(VIZ_RATE), "--channels", "1",
                       "--format", "s16", "-"], "node"))
    cands.append((["parec", "-d", "@DEFAULT_MONITOR@", "--rate=%d" % VIZ_RATE, "--channels=1",
                   "--format=s16le", "--latency-msec=40", "--client-name=ytmusic-panel-viz"], "monitor"))
    if node_only:
        cands = cands[:1]
    for argv, kind in cands:
        try:
            return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, preexec_fn=_die_with_parent), kind
        except OSError:
            continue
    return None, ""


def viz_stop(p):
    if p is None:
        return
    try:
        p.terminate()
        p.wait(timeout=1)
    except Exception:
        try:
            p.kill(); p.wait(timeout=1)
        except Exception:
            pass
    try:
        p.stdout.close()
    except Exception:
        pass


def viz_playing(ipc):
    try:
        return not ipc.get("idle-active") and not ipc.get("pause") and ipc.get("time-pos") is not None
    except Exception:
        return False


def cmd_viz():
    import array, operator, signal
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(0))
    win, bands = viz_tables()
    mul = operator.mul
    dot = getattr(math, "sumprod", None) or (lambda p, q: sum(map(mul, p, q)))
    zeros = {"bars": [0.0] * VIZ_BANDS}
    bars = [0.0] * VIZ_BANDS
    peak = 1e-3
    ipc, proc, kind = None, None, ""
    buf = b""
    last_check, playing, last_data, started = 0.0, False, 0.0, 0.0
    next_idle = 0.0
    sent, sent_at = None, 0.0
    nbytes = VIZ_N * 2
    tries = 0
    try:
        while True:
            now = time.time()
            if now - last_check >= 0.4:
                last_check = now
                if ipc is None:
                    ipc = connect()
                try:
                    playing = ipc is not None and viz_playing(ipc)
                except Exception:
                    playing = False
                if ipc is not None and not playing and not os.path.exists(SOCK):
                    ipc.close(); ipc = None
            if not playing:
                tries = 0
                if proc:
                    viz_stop(proc); proc = None; buf = b""
                bars = [0.0] * VIZ_BANDS
                if now >= next_idle:
                    next_idle = now + 0.5
                    try:
                        out(zeros)
                    except BrokenPipeError:
                        break
                r, _, _ = select.select([sys.stdin], [], [], 0.25)
                if r and sys.stdin.readline() == "":
                    break
                continue
            # playing: make sure a capture child is alive and delivering
            if proc is not None and (proc.poll() is not None or (now - last_data > 1.5 and now - started > 1.5)):
                viz_stop(proc); proc = None; buf = b""
                time.sleep(0.2)
            if proc is None:
                # node capture first; a grace period lets mpv register its stream
                tries += 1
                proc, kind = viz_spawn(tries <= 4)
                started = last_data = time.time()
                if proc is None:
                    time.sleep(0.5)
                    continue
            r, _, _ = select.select([proc.stdout, sys.stdin], [], [], 0.1)
            if sys.stdin in r and sys.stdin.readline() == "":
                break
            if proc.stdout in r:
                chunk = os.read(proc.stdout.fileno(), 8192)
                if not chunk:
                    continue
                last_data = time.time()
                buf += chunk
                if len(buf) > nbytes * 4:
                    buf = buf[-nbytes * 2:]
                while len(buf) >= nbytes:
                    raw, buf = buf[:nbytes], buf[nbytes:]
                    a = array.array("h"); a.frombytes(raw)
                    a = a.tolist()
                    mags = []
                    for c, sn, tilt in bands:
                        re_, im_ = dot(a, c), dot(a, sn)
                        mags.append(math.sqrt(re_ * re_ + im_ * im_) * tilt)
                    m = max(mags)
                    peak = max(peak * 0.9993, m, 1e-3 * VIZ_N * 32768 / 100)
                    for i, v in enumerate(mags):
                        t = max(0.0, 1.0 + math.log10(max(v, 1e-9) / peak) * (20.0 / 36.0))  # 36 dB range
                        bars[i] = t if t > bars[i] else bars[i] * 0.8 + t * 0.2
                    # Analysis runs on every block (the smoothing depends on it);
                    # only the output is throttled.
                    t_now = time.time()
                    since = t_now - sent_at
                    if since < 1.0 / VIZ_MAX_FPS:
                        continue
                    frame = [round(b, 3) for b in bars]
                    if (sent is not None and since < VIZ_KEEPALIVE
                            and max(abs(x - y) for x, y in zip(frame, sent)) < VIZ_MIN_DELTA):
                        continue
                    # Advance on a fixed grid (not to t_now) so ~46ms blocks average
                    # out to VIZ_MAX_FPS instead of rounding down to every other block.
                    sent, sent_at = frame, max(sent_at + 1.0 / VIZ_MAX_FPS, t_now - 1.0 / VIZ_MAX_FPS)
                    try:
                        out({"bars": frame})
                    except BrokenPipeError:
                        return
    except KeyboardInterrupt:
        pass
    finally:
        viz_stop(proc)
        if ipc:
            ipc.close()


# ---------------------------------------------------------------- main
def opt(args, name, default=""):
    if name in args:
        i = args.index(name)
        if i + 1 < len(args):
            return args[i + 1]
    return default


def main():
    a = sys.argv[1:]
    if not a:
        fail("usage: ytm.py search|play|toggle|pause|resume|next|prev|seek|stop|status|watch")
    c = a[0]
    try:
        if c == "search":
            q = [x for i, x in enumerate(a[1:], 1)
                 if x not in ("--limit", "--type") and a[i - 1] not in ("--limit", "--type")]
            lim = opt(a, "--limit", "8")
            cmd_search(" ".join(q), int(lim) if re.fullmatch(r"[0-9]{1,6}", lim) else 8, opt(a, "--type", "songs"))
        elif c == "play-collection":
            if len(a) < 2:
                fail("play-collection needs id")
            cmd_play_collection(a[1], opt(a, "--kind"))
        elif c == "play":
            if len(a) < 2:
                fail("play needs videoId")
            cmd_play(a[1], opt(a, "--title"), opt(a, "--artist"), opt(a, "--thumb"))
        elif c in ("toggle", "pause", "resume", "next", "prev", "stop"):
            simple(c)
        elif c == "seek":
            simple("seek", a[1] if len(a) > 1 else None)
        elif c == "status":
            cmd_status()
        elif c == "volume":
            cmd_volume(a[1] if len(a) > 1 else None)
        elif c == "mute":
            cmd_volume(None, True)
        elif c == "viz":
            cmd_viz()
        elif c == "_monitor":
            cmd_monitor()
        elif c == "watch":
            cmd_watch()
        else:
            fail("unknown command: " + c[:40])
    except SystemExit:
        raise
    except Exception as e:
        fail(e)


if __name__ == "__main__":
    main()
