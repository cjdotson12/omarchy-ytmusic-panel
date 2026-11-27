#!/usr/bin/env python3
"""Contract test: python3 tests/contract_test.py <path-to-ytm-binary> [--network]
Checks every command's JSON shape per PROTOCOL.md. Works against tools/fake-ytm.py or backend/ytm.py.
Real-backend runs should use: YTM_AO=null YTM_VOLUME=5 YTM_RUNTIME_DIR=$(mktemp -d) so the live runtime dir is untouched.
Without --network, search/play against the real backend are skipped (the fake always runs them)."""
import json, os, subprocess, sys, time

if len(sys.argv) < 2:
    sys.exit(__doc__)
BIN = sys.argv[1]
NET = "--network" in sys.argv or "fake" in os.path.basename(BIN)
fails = 0


def run(*a, timeout=60):
    cmd = [BIN, *a] if os.access(BIN, os.X_OK) else [sys.executable, BIN, *a]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    assert len(lines) == 1, "expected exactly 1 stdout line, got %d: %r" % (len(lines), p.stdout[:200])
    return json.loads(lines[0])


def check(name, cond, extra=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(extra)))
    fails += 0 if cond else 1


def num(v): return isinstance(v, (int, float)) and not isinstance(v, bool)


def status_ok(s):
    keys = {"ok": bool, "running": bool, "state": str, "videoId": str, "title": str, "artist": str, "album": str,
            "art": str}
    for k, t in keys.items():
        if not isinstance(s.get(k), t): return "bad/missing %s" % k
    for k in ("position", "duration", "queue"):
        if not num(s.get(k)): return "bad/missing %s" % k
    if s["state"] not in ("playing", "paused", "idle", "loading"): return "bad state %r" % s["state"]
    if s["art"] and not (os.path.isabs(s["art"]) and s["art"].endswith(".jpg")): return "art not abs .jpg path"
    if s["art"] and os.path.exists(s["art"]) and os.path.getsize(s["art"]) > 2 * 1024 * 1024: return "art > 2MB"
    for k in ("title", "artist", "album", "videoId"):
        if len(s[k]) > 200: return k + " > 200 chars"
    return None


def t(name, fn):
    try:
        r = fn()
        check(name, r is None, r)
    except Exception as e:
        check(name, False, repr(e))


def ok_cmd(*a):
    def f():
        r = run(*a)
        return None if r.get("ok") is True else r
    return f


def error_shape():
    r = run("definitely-not-a-command")
    return None if r.get("ok") is False and isinstance(r.get("error"), str) and r["error"] else r


def search_shape():
    r = run("search", "night", "--limit", "5")
    if r.get("ok") is not True or not isinstance(r.get("results"), list): return r
    if not 0 < len(r["results"]) <= 5: return "limit not honoured: %d" % len(r["results"])
    for x in r["results"]:
        for k in ("videoId", "title", "artist", "album"):
            if not isinstance(x.get(k), str): return "result missing str %s" % k
        if not num(x.get("duration")): return "result duration"
        th = x.get("thumb")
        if not isinstance(th, str) or (th and not th.startswith("https://")): return "thumb not https"
    return None


def status_idle():
    run("stop")
    s = run("status")
    return status_ok(s) or (None if s["state"] == "idle" and s["running"] is False else "expected idle after stop: %r" % s)


def lifecycle():
    res = run("search", "night", "--limit", "4")["results"]
    vid = res[0]["videoId"]
    r = run("play", vid, "--title", "T", "--artist", "A")
    if r.get("ok") is not True: return r
    deadline, s = time.time() + 30, None
    while time.time() < deadline:
        s = run("status")
        if s["state"] in ("playing", "paused"): break
        time.sleep(0.5)
    e = status_ok(s)
    if e: return e
    if s["state"] != "playing" or s["videoId"] != vid or not s["running"]: return "not playing: %r" % s
    run("pause"); s = run("status")
    if s["state"] != "paused": return "pause failed: %r" % s
    p0 = s["position"]; time.sleep(1.2)
    if abs(run("status")["position"] - p0) > 0.5: return "position moved while paused"
    run("resume"); time.sleep(1.2)
    s = run("status")
    if s["state"] != "playing" or s["position"] <= p0: return "resume/clock failed: %r" % s
    run("toggle")
    if run("status")["state"] != "paused": return "toggle failed"
    run("toggle")
    run("seek", "+5")
    if run("status")["position"] < p0 + 4: return "seek +5 failed"
    for c in ("next", "prev"):
        if run(c).get("ok") is not True: return c + " not ok"
    e = status_ok(run("status"))
    if e: return e
    run("stop")
    return None


def watch_stream():
    hung = [False]
    cmd = [BIN] if os.access(BIN, os.X_OK) else [sys.executable, BIN]
    run("search", "night", "--limit", "2")
    run("play", run("search", "night", "--limit", "2")["results"][0]["videoId"])
    p = subprocess.Popen(cmd + ["watch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        got, t0 = [], time.time()
        while time.time() - t0 < 5 and len(got) < 3:
            line = p.stdout.readline()
            if not line: break
            got.append(json.loads(line))
        if not got: return "no output"
        for g in got:
            e = status_ok(g)
            if e: return e
        if len(got) < 2: return "expected >=2 lines in 5s while playing"
    finally:
        p.stdin.close()
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill(); hung[0] = True
        run("stop")
    return "watch did not exit on stdin close" if hung[0] else None


def viz_lines(seconds, playing_check=False):
    """Run `viz`, collect lines for `seconds`, then close stdin and require a prompt exit."""
    cmd = [BIN] if os.access(BIN, os.X_OK) else [sys.executable, BIN]
    p = subprocess.Popen(cmd + ["viz"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    import threading
    got = []
    th = threading.Thread(target=lambda: [got.append(l) for l in p.stdout], daemon=True)
    th.start()
    time.sleep(seconds)
    p.stdin.close()
    try: p.wait(timeout=5); hung = False
    except subprocess.TimeoutExpired: p.kill(); hung = True
    th.join(2)
    if hung: return None, "viz did not exit on stdin close"
    frames = []
    for l in got:
        try: o = json.loads(l)
        except ValueError: return None, "invalid JSON line: %r" % l[:80]
        b = o.get("bars") if isinstance(o, dict) else None
        if not isinstance(b, list) or len(b) != 12: return None, "bars must be 12 floats: %r" % l[:80]
        if not all(num(x) and 0 <= x <= 1 for x in b): return None, "bar outside [0,1]: %r" % l[:80]
        frames.append(b)
    return frames, None


def viz_idle():
    run("stop")
    f, e = viz_lines(2.5)
    if e: return e
    if not 2 <= len(f) <= 12: return "idle rate ~2/s expected, got %d lines in 2.5s" % len(f)
    if any(any(b) for b in f): return "idle bars should be all zero"
    return None


def viz_playing():
    vid = run("search", "night", "--limit", "2")["results"][0]["videoId"]
    run("play", vid)
    for _ in range(60):
        if run("status")["state"] == "playing": break
        time.sleep(0.5)
    try:
        f, e = viz_lines(2.5)
    finally:
        run("stop")
    if e: return e
    # Throttled: at most ~15/s, at least a keepalive every 0.5s.
    if len(f) < 4: return "playing rate >=2/s expected, got %d lines in 2.5s" % len(f)
    if len(f) > 45: return "playing rate <=15/s expected, got %d lines in 2.5s" % len(f)
    if "fake" in os.path.basename(BIN) and not any(any(b) for b in f): return "fake bars should animate"
    return None


def arg_errors():
    for a in (["seek", "abc"], ["play"], ["search"]):
        r = run(*a)
        if r.get("ok") is not False or not r.get("error"): return "%s should error: %r" % (a, r)
    return None


t("unknown command -> ok:false + error", error_shape)
t("status shape when idle", status_idle)
t("controls ok with nothing playing (toggle/pause/resume/next/prev/stop)",
  lambda: next((x for x in (run(c) for c in ("toggle", "pause", "resume", "next", "prev", "stop")) if not isinstance(x.get("ok"), bool)), None))
t("bad arguments return ok:false", arg_errors)
if NET:
    t("search shape + --limit", search_shape)
    t("play/pause/resume/toggle/seek/next/prev/stop lifecycle", lifecycle)
    t("watch streams status lines and exits on stdin close", watch_stream)
    t("viz idle: zero bars ~2/s, exits on stdin close", viz_idle)
    t("viz playing: 12 floats in [0,1] ~20/s, exits on stdin close", viz_playing)
else:
    print("SKIP network tests (pass --network to run against real backend)")
print("\n%d failure(s)" % fails)
sys.exit(1 if fails else 0)
