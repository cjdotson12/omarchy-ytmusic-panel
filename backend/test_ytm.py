#!/usr/bin/env python3
"""Integration test for ytm.py. Uses a private XDG_RUNTIME_DIR and mpv --ao=null. Needs network.
Run: python3 test_ytm.py"""
import json, os, shutil, subprocess, sys, tempfile, time, unittest

PY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".venv", "bin", "python")
HERE = os.path.dirname(os.path.abspath(__file__))
YTM = os.path.join(HERE, "ytm.py")
TRACKS = [
    {"videoId": "jNQXAC9IVRw", "title": "Me at the zoo", "artist": "jawed", "album": "", "duration": 19,
     "thumb": "https://i.ytimg.com/vi/jNQXAC9IVRw/hqdefault.jpg"},
    {"videoId": "dQw4w9WgXcQ", "title": "Never Gonna Give You Up", "artist": "Rick Astley", "album": "",
     "duration": 213, "thumb": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"},
    {"videoId": "9bZkp7q19f0", "title": "Gangnam Style", "artist": "PSY", "album": "", "duration": 252,
     "thumb": "https://i.ytimg.com/vi/9bZkp7q19f0/hqdefault.jpg"},
]


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = tempfile.mkdtemp(prefix="ytmtest")
        cls.env = dict(os.environ, XDG_RUNTIME_DIR=cls.rt, YTM_AO="null")
        d = os.path.join(cls.rt, "ytmusic-panel")
        os.makedirs(d)
        json.dump(TRACKS, open(os.path.join(d, "last_search.json"), "w"))

    @classmethod
    def tearDownClass(cls):
        cls.run_ytm("stop")
        shutil.rmtree(cls.rt, ignore_errors=True)

    @classmethod
    def run_ytm(cls, *a):
        p = subprocess.run([PY, YTM, *a], env=cls.env, capture_output=True, text=True, timeout=60)
        return json.loads(p.stdout.strip().splitlines()[-1])

    def wait(self, pred, t=40):
        end = time.time() + t
        while time.time() < end:
            s = self.run_ytm("status")
            if pred(s):
                return s
            time.sleep(0.5)
        self.fail("timeout, last status %s" % s)

    def test_01_idle(self):
        s = self.run_ytm("status")
        self.assertTrue(s["ok"]); self.assertFalse(s["running"]); self.assertEqual(s["state"], "idle")

    def test_02_bad_input(self):
        self.assertFalse(self.run_ytm("play", "bad;id")["ok"])
        self.assertFalse(self.run_ytm("bogus")["ok"])
        self.assertFalse(self.run_ytm("toggle")["ok"])

    def test_03_search(self):
        try:
            import ytmusicapi  # noqa
        except ImportError:
            r = self.run_ytm("search", "daft punk")
            self.assertFalse(r["ok"]); self.skipTest("ytmusicapi missing")
        r = self.run_ytm("search", "daft punk", "--limit", "3")
        self.assertTrue(r["ok"]); self.assertTrue(0 < len(r["results"]) <= 3)
        for k in ("videoId", "title", "artist", "album", "duration", "thumb"):
            self.assertIn(k, r["results"][0])

    def test_04_playback(self):
        # restore seeded search (test_03 may have replaced it)
        json.dump(TRACKS, open(os.path.join(self.rt, "ytmusic-panel", "last_search.json"), "w"))
        self.assertTrue(self.run_ytm("play", TRACKS[0]["videoId"])["ok"])
        s = self.wait(lambda s: s["state"] == "playing")
        self.assertEqual(s["videoId"], TRACKS[0]["videoId"]); self.assertEqual(s["queue"], 3)
        self.assertEqual(s["title"], "Me at the zoo")
        s = self.wait(lambda s: s["art"])
        self.assertTrue(os.path.getsize(s["art"]) > 0)
        self.assertTrue(self.run_ytm("toggle")["ok"])
        self.wait(lambda s: s["state"] == "paused")
        self.run_ytm("toggle")
        self.wait(lambda s: s["state"] == "playing")
        self.assertTrue(self.run_ytm("seek", "+5")["ok"])
        self.run_ytm("next")
        s = self.wait(lambda s: s["videoId"] == TRACKS[1]["videoId"] and s["state"] == "playing")
        self.run_ytm("prev")  # position <3s -> previous track
        self.wait(lambda s: s["videoId"] == TRACKS[0]["videoId"])

    def test_05_watch(self):
        self.run_ytm("play", TRACKS[0]["videoId"])
        self.wait(lambda s: s["state"] == "playing")
        p = subprocess.Popen([PY, YTM, "watch"], env=self.env, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        lines = [json.loads(p.stdout.readline()) for _ in range(3)]
        p.stdin.close()
        self.assertEqual(p.wait(timeout=5), 0)
        self.assertTrue(all(l["ok"] for l in lines))

    def test_055_types_and_collections(self):
        r = self.run_ytm("search", "daft punk", "--type", "albums", "--limit", "3")
        self.assertTrue(r["ok"]); self.assertTrue(r["results"])
        al = r["results"][0]
        self.assertEqual(al["kind"], "album")
        for k in ("browseId", "title", "artist", "year", "thumb"):
            self.assertIn(k, al)
        r = self.run_ytm("search", "daft punk", "--type", "playlists", "--limit", "3")
        self.assertTrue(r["ok"]); self.assertEqual(r["results"][0]["kind"], "playlist")
        self.assertIn("playlistId", r["results"][0])
        r = self.run_ytm("search", "daft punk", "--limit", "2")
        self.assertEqual(r["results"][0]["kind"], "song")
        self.assertFalse(self.run_ytm("search", "x", "--type", "bogus")["ok"])
        # play an album, walk the queue
        r = self.run_ytm("search", "daft punk discovery", "--type", "albums", "--limit", "1")
        c = self.run_ytm("play-collection", r["results"][0]["browseId"], "--kind", "album")
        self.assertTrue(c["ok"]); self.assertGreater(c["count"], 3)
        s = self.wait(lambda s: s["state"] == "playing")
        self.assertEqual((s["queue"], s["queueIndex"]), (c["count"], 0))
        first = s["videoId"]
        self.run_ytm("next")
        s = self.wait(lambda s: s["state"] == "playing" and s["queueIndex"] == 1)
        self.assertNotEqual(s["videoId"], first)
        self.run_ytm("prev")
        s = self.wait(lambda s: s["state"] == "playing" and s["queueIndex"] == 0)
        self.assertEqual(s["videoId"], first)
        # playlist
        r = self.run_ytm("search", "daft punk", "--type", "playlists", "--limit", "1")
        c = self.run_ytm("play-collection", r["results"][0]["playlistId"], "--kind", "playlist")
        self.assertTrue(c["ok"]); self.assertGreater(c["count"], 0)
        # rejected input
        for args in (("bad;id", "--kind", "album"), ("ab", "--kind", "album"), ("MPREb_x1234", "--kind", "song"),
                     ("../../x", "--kind", "playlist")):
            self.assertFalse(self.run_ytm("play-collection", *args)["ok"], args)

    def test_056_volume(self):
        self.run_ytm("stop")
        v = self.run_ytm("volume")
        self.assertEqual((v["ok"], v["volume"], v["muted"]), (True, 70, False))  # default, nothing running
        self.assertEqual(self.run_ytm("volume", "40")["volume"], 40)
        self.assertEqual(self.run_ytm("volume", "+5")["volume"], 45)
        self.assertEqual(self.run_ytm("volume", "-100")["volume"], 0)
        self.assertEqual(self.run_ytm("volume", "999")["volume"], 100)
        for bad in ("abc", "1.5", "--5", "5;x", ""):
            self.assertFalse(self.run_ytm("volume", bad)["ok"], bad)
        self.run_ytm("volume", "30")
        self.assertTrue(self.run_ytm("mute")["muted"])
        st = self.run_ytm("status")
        self.assertEqual((st["volume"], st["muted"]), (30, True))
        # applied at spawn, then live
        self.run_ytm("play", TRACKS[0]["videoId"])
        s = self.wait(lambda s: s["state"] == "playing")
        self.assertEqual((s["volume"], s["muted"]), (30, True))
        self.assertEqual(self.run_ytm("volume", "+10")["volume"], 40)
        self.assertFalse(self.run_ytm("mute")["muted"])
        s = self.run_ytm("status")
        self.assertEqual((s["volume"], s["muted"]), (40, False))
        self.run_ytm("stop")
        self.assertEqual(self.run_ytm("volume")["volume"], 40)  # remembered

    def test_06_stop(self):
        self.assertTrue(self.run_ytm("stop")["ok"])
        s = self.run_ytm("status")
        self.assertFalse(s["running"])
        time.sleep(0.5)
        self.assertEqual(subprocess.run(["pgrep", "-f", self.rt], capture_output=True).returncode, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
