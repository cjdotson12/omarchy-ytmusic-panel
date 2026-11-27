#!/usr/bin/env python3
"""Offline fake of backend/ytm.py (same subcommands / JSON shapes, canned data, no network).
State lives in $XDG_RUNTIME_DIR/ytmusic-panel/fake-state.json so separate invocations share a clock."""
import json, os, re, sys, time, zlib, struct

RT = os.environ.get("YTM_RUNTIME_DIR") or os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "ytmusic-panel")
ART = os.path.join(RT, "art")
STATE = os.path.join(RT, "fake-state.json")

CATALOG = [
    ("fake0000001", "Midnight Drive", "Neon Harbor", "City Lights", 212),
    ("fake0000002", "Paper Planes", "The Quiet Hours", "Small Hours", 187),
    ("fake0000003", "Slow Orbit", "Kora Vale", "Gravity Wells", 245),
    ("fake0000004", "Static Bloom", "Neon Harbor", "City Lights", 198),
    ("fake0000005", "Low Tide", "Marlow & Finch", "Salt", 230),
    ("fake0000006", "Glass Garden", "Kora Vale", "Gravity Wells", 176),
    ("fake0000007", "Afterglow", "The Quiet Hours", "Small Hours", 264),
    ("fake0000008", "Telegraph Hill", "Marlow & Finch", "Salt", 201),
    ("fake0000009", "Ember Season", "Neon Harbor", "Night Shift", 223),
]
BY_ID = {c[0]: c for c in CATALOG}
ALBUMS = [("MPREb_fakeAlbum001", "City Lights", "Neon Harbor", "2021"), ("MPREb_fakeAlbum002", "Small Hours", "The Quiet Hours", "2019"),
          ("MPREb_fakeAlbum003", "Gravity Wells", "Kora Vale", "2023"), ("MPREb_fakeAlbum004", "Salt", "Marlow & Finch", "2018")]
PLAYLISTS = [("PLfakePlaylist001", "Late Night Drive", "Fake Curator", "42"), ("PLfakePlaylist002", "Focus Flow", "Fake Curator", "120"),
             ("PLfakePlaylist003", "Sunday Slow", "Somebody Else", "30")]


def out(o):
    sys.stdout.write(json.dumps(o) + "\n"); sys.stdout.flush()


def load():
    try:
        with open(STATE) as f: return json.load(f)
    except Exception:
        return {"videoId": "", "meta": {}, "paused": True, "base": 0.0, "t": time.time(), "queue": [], "idx": -1,
                "volume": int(os.environ.get("YTM_VOLUME", "70")) if os.environ.get("YTM_VOLUME", "70").isdigit() else 70, "muted": False}


def save(s):
    os.makedirs(RT, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f: json.dump(s, f)
    os.replace(tmp, STATE)


def pos(s):
    if not s["videoId"]: return 0.0
    p = s["base"] + (0 if s["paused"] else time.time() - s["t"])
    d = dur(s)
    return max(0.0, min(p, d))


def dur(s):
    return float(s["meta"].get("duration", 0))


def roll(s):
    """Advance the clock; auto-next when a track ends."""
    if s["videoId"] and not s["paused"] and pos(s) >= dur(s) > 0:
        if s["idx"] + 1 < len(s["queue"]): start(s, s["queue"][s["idx"] + 1], s["idx"] + 1)
        else: s.update(videoId="", meta={}, paused=True, base=0.0, queue=[], idx=-1)
    return s


def png_jpg(path, vid):
    """Write a 256x256 placeholder JPEG with a colour keyed by the id (magick, ffmpeg or PIL)."""
    import subprocess
    h = zlib.crc32(vid.encode())
    col = "#%06x" % (h & 0xFFFFFF)
    tmp = path + ".tmp.jpg"
    cmds = [["magick", "-size", "256x256", "xc:" + col, tmp],
            ["ffmpeg", "-loglevel", "quiet", "-y", "-f", "lavfi", "-i", "color=c=0x%06x:s=256x256" % (h & 0xFFFFFF),
             "-frames:v", "1", tmp]]
    for c in cmds:
        try:
            if subprocess.run(c, timeout=10).returncode == 0 and os.path.exists(tmp):
                os.replace(tmp, path); return
        except Exception:
            pass
    try:
        from PIL import Image
        Image.new("RGB", (256, 256), ((h >> 16) & 255, (h >> 8) & 255, h & 255)).save(path, "JPEG"); return
    except Exception:
        pass
    open(path, "wb").close()  # last resort: empty file so status.art still points somewhere


def art_path(vid):
    p = os.path.join(ART, vid + ".jpg")
    if not os.path.exists(p):
        os.makedirs(ART, exist_ok=True)
        png_jpg(p, vid)
    return p


def start(s, vid, idx=None):
    c = BY_ID.get(vid)
    m = s.get("metas", {}).get(vid)
    meta = m if m else {"title": c[1], "artist": c[2], "album": c[3], "duration": c[4]} if c else {"title": vid[:200], "artist": "", "album": "", "duration": 200}
    s.update(videoId=vid, meta=meta, paused=False, base=0.0, t=time.time())
    if idx is not None: s["idx"] = idx
    art_path(vid)


def status(s):
    s = roll(s)
    if not s["videoId"]:
        return {"ok": True, "running": False, "state": "idle", "videoId": "", "title": "", "artist": "", "album": "",
                "position": 0.0, "duration": 0.0, "art": "", "queue": 0, "queueIndex": 0,
                "volume": s.get("volume", 70), "muted": bool(s.get("muted", False))}
    m = s["meta"]
    return {"ok": True, "running": True, "state": "paused" if s["paused"] else "playing", "videoId": s["videoId"],
            "title": m.get("title", ""), "artist": m.get("artist", ""), "album": m.get("album", ""),
            "position": round(pos(s), 2), "duration": dur(s), "art": art_path(s["videoId"]), "queue": len(s["queue"]),
            "queueIndex": max(0, s["idx"]),
            "volume": s.get("volume", 70), "muted": bool(s.get("muted", False))}


def arg(argv, name, default=None):
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv): return argv[i + 1]
    return default


def main(argv):
    if not argv: return out({"ok": False, "error": "no command"})
    cmd, rest = argv[0], argv[1:]
    s = roll(load())
    if cmd == "search":
        pos_args, skip = [], False
        for i, x in enumerate(rest):
            if skip: skip = False; continue
            if x in ("--limit", "--type"): skip = True; continue
            pos_args.append(x)
        if not pos_args or not pos_args[0].strip(): return out({"ok": False, "error": "missing query"})
        q = " ".join(pos_args).lower()[:200]
        try: limit = int(arg(rest, "--limit", 8))
        except ValueError: return out({"ok": False, "error": "bad --limit"})
        typ = arg(rest, "--type", "songs")
        if typ not in ("songs", "albums", "playlists"): return out({"ok": False, "error": "bad --type"})
        limit = max(1, min(limit, 25))
        words = q.split()
        if typ == "songs":
            hits = [c for c in CATALOG if any(w in (c[1] + " " + c[2] + " " + c[3]).lower() for w in words)] or CATALOG
            res = [{"kind": "song", "videoId": c[0], "title": c[1], "artist": c[2], "album": c[3], "duration": c[4],
                    "thumb": "https://i.ytimg.com/vi/%s/hqdefault.jpg" % c[0]} for c in hits[:limit]]
            s["last_search"] = [r["videoId"] for r in res]; save(s)
        elif typ == "albums":
            hits = [a for a in ALBUMS if any(w in (a[1] + " " + a[2]).lower() for w in words)] or ALBUMS
            res = [{"kind": "album", "browseId": a[0], "title": a[1], "artist": a[2], "year": a[3],
                    "thumb": "https://lh3.googleusercontent.com/fake/%s=w544-h544" % a[0]} for a in hits[:limit]]
        else:
            hits = [a for a in PLAYLISTS if any(w in (a[1] + " " + a[2]).lower() for w in words)] or PLAYLISTS
            res = [{"kind": "playlist", "playlistId": a[0], "title": a[1], "author": a[2], "count": int(a[3]),
                    "thumb": "https://i.ytimg.com/vi/%s/hqdefault.jpg" % a[0]} for a in hits[:limit]]
        return out({"ok": True, "results": res})
    if cmd in ("volume", "mute"):
        v = s.get("volume", 70)
        if cmd == "mute": s["muted"] = not s.get("muted", False)
        elif rest:
            a = rest[0]
            try:
                if not re.fullmatch(r"[+-]?[0-9]{1,3}", a): raise ValueError
                v = v + int(a) if a[0] in "+-" else int(a)
            except ValueError: return out({"ok": False, "error": "bad volume"})
            if a[0] not in "+-" and not 0 <= int(a) <= 100: return out({"ok": False, "error": "bad volume"})
            s["volume"] = max(0, min(100, v))
        save(s); return out({"ok": True, "volume": s.get("volume", 70), "muted": bool(s.get("muted", False))})
    if cmd == "play-collection":
        kind = arg(rest, "--kind", "")
        cid = rest[0] if rest and not rest[0].startswith("--") else ""
        if kind not in ("album", "playlist"): return out({"ok": False, "error": "bad --kind"})
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", cid): return out({"ok": False, "error": "invalid id"})
        src = ALBUMS if kind == "album" else PLAYLISTS
        title = next((x[1] for x in src if x[0] == cid), "Fake " + kind)
        artist = next((x[2] for x in src if x[0] == cid), "Fake Artist")
        metas = s.setdefault("metas", {})
        ids = []
        for n in range(1, 6):
            v = "fc%s_%d" % (cid[-8:], n)
            metas[v] = {"title": "%s - Track %d" % (title, n), "artist": artist, "album": title, "duration": 60 + 20 * n}
            ids.append(v)
        s["queue"] = ids
        start(s, ids[0], 0)
        save(s); return out({"ok": True, "count": len(ids), "title": title})
    if cmd == "play":
        if not rest: return out({"ok": False, "error": "missing videoId"})
        vid = rest[0][:200]
        ls = s.get("last_search", [])
        q = ls[ls.index(vid):] if vid in ls else [vid]
        s["queue"] = q
        start(s, vid, 0)
        if vid not in BY_ID:
            s["meta"].update(title=(arg(rest, "--title", vid) or vid)[:200], artist=(arg(rest, "--artist", "") or "")[:200])
        save(s); return out({"ok": True})
    if cmd in ("toggle", "pause", "resume"):
        if s["videoId"]:
            p = pos(s)
            want = (not s["paused"]) if cmd == "toggle" else (cmd == "pause")
            s.update(base=p, t=time.time(), paused=want)
        save(s); return out({"ok": True})
    if cmd in ("next", "prev"):
        if cmd == "next" and s["idx"] + 1 < len(s["queue"]): start(s, s["queue"][s["idx"] + 1], s["idx"] + 1)
        elif cmd == "next" and s["videoId"]: s.update(videoId="", meta={}, paused=True, base=0.0, queue=[], idx=-1)
        elif cmd == "prev":
            if pos(s) > 3 or s["idx"] <= 0: s.update(base=0.0, t=time.time())
            else: start(s, s["queue"][s["idx"] - 1], s["idx"] - 1)
        save(s); return out({"ok": True})
    if cmd == "seek":
        try: d = float(rest[0])
        except (IndexError, ValueError): return out({"ok": False, "error": "bad seek"})
        if s["videoId"]:
            s.update(base=max(0.0, min(pos(s) + d, dur(s))), t=time.time())
        save(s); return out({"ok": True})
    if cmd == "stop":
        s.update(videoId="", meta={}, paused=True, base=0.0, queue=[], idx=-1); save(s); return out({"ok": True})
    if cmd == "status":
        save(s); return out(status(s))
    if cmd == "watch":
        last = None
        try:
            import select
            while True:
                st = status(roll(load()))
                if st != last or st["state"] == "playing":
                    out(st); last = st
                r, _, _ = select.select([sys.stdin], [], [], 1.0)
                if r and not sys.stdin.readline(): break
        except (KeyboardInterrupt, BrokenPipeError): pass
        return
    if cmd == "viz":
        import math, select
        NB = 12
        t0 = time.time()
        try:
            while True:
                st = roll(load())
                playing = bool(st["videoId"]) and not st["paused"]
                if playing:
                    t = time.time() - t0
                    bars = [round(max(0.0, min(1.0, 0.5 + 0.28 * math.sin(t * (2.0 + 0.45 * i) + i * 0.7)
                                                 + 0.17 * math.sin(t * 5.3 + i * 1.9))), 3) for i in range(NB)]
                    delay = 1.0 / 12  # under the contract's 15 frames/s cap
                else:
                    bars, delay = [0.0] * NB, 0.5
                out({"bars": bars})
                r, _, _ = select.select([sys.stdin], [], [], delay)
                if r and not sys.stdin.readline(): break
        except (KeyboardInterrupt, BrokenPipeError): pass
        return
    out({"ok": False, "error": "unknown command: " + cmd[:50]})


if __name__ == "__main__":
    main(sys.argv[1:])
