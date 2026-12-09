#!/usr/bin/env python3
"""Live drill for the station (checks E and F of Agents FM 03): a real server process, a polling HLS
client, a container-style stop/start in the middle and a long run with a rolling queue.

    python3 tools/live_drill.py --work DIR [--minutes 20] [--restart-at 1.0]

Needs ffmpeg on PATH and the unit-test dependencies. Uses synthetic noise renders (no engines needed).
The client does what a player does: reload the playlist, fetch each new segment, remember the highest
media sequence it has seen. Prints a JSON report; exits 0 when there were no stalls and the sequence
never went backwards.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNNER = '''
import sys, threading
sys.path.insert(0, %(root)r)
from pathlib import Path
from http.server import ThreadingHTTPServer
from container import server as s
from dj import hls, station, stationdb, rendercache
data = Path(%(data)r)
s.init_state(data)
st = station.Station(s.STATE["lib"], stationdb.open_db(data / "station.db"), hls.Hls(data / "hls"))
s.STATE["station"] = st
st.start()
ThreadingHTTPServer(("127.0.0.1", %(port)d), s.Handler).serve_forever()
'''


def seed(data: Path) -> None:
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "tests"))
    from dj import firstboot, library
    from tests.test_stationset import noise_render
    firstboot.run(ROOT / "songs", Path("/nonexistent"), data, Path("/x"), render_fn=noise_render,
                  image_id={"git_sha": "t", "toolchain_sha256": "ab" * 32, "fingerprint": "ab" * 8, "image_digest": None})
    lib = library.Library(data)
    for sid in lib.song_ids():
        lib.clear(sid, 1, "live-drill")


def start_server(data: Path, port: int, env) -> subprocess.Popen:
    code = RUNNER % {"root": str(ROOT), "data": str(data), "port": port}
    return subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.DEVNULL, stderr=open(data.parent / "server.log", "ab"))


def get(url: str, timeout=5):
    req = urllib.request.Request(url, headers={"x-aw-identity-sub": "drill"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


class Player:
    """Polls like a player: playlist every second, every new segment fetched in order."""
    def __init__(self, base: str):
        self.base, self.seen, self.max_seq, self.events, self.errors = base, {}, -1, [], []
        self.regress = []
        self.last_new = time.time()
        self.stop = threading.Event()
        self.blob = bytearray()

    def run(self):
        while not self.stop.is_set():
            try:
                _, body = get(self.base + "/live.m3u8")
                seqs = [int(l.split("n=")[1]) for l in body.decode().splitlines() if l.startswith("segment?n=")]
                ms = int([l for l in body.decode().splitlines() if l.startswith("#EXT-X-MEDIA-SEQUENCE:")][0].split(":")[1])
                if seqs and ms < self.max_seq - len(seqs):
                    self.regress.append((time.time(), ms, self.max_seq))
                for n in seqs:
                    if n > self.max_seq:
                        _, seg = get(f"{self.base}/segment?n={n}")
                        self.blob += seg
                        self.max_seq, self.last_new = n, time.time()
                        self.events.append((self.last_new, n))
            except (urllib.error.URLError, OSError, ValueError, IndexError) as e:
                self.errors.append((time.time(), type(e).__name__))
            self.stop.wait(1.0)


def rss_kb(pid: int) -> int:
    try:
        for line in open(f"/proc/{pid}/status"):
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except OSError:
        pass
    return 0


def du(p: Path) -> int:
    return sum(f.stat().st_size for f in p.glob("*") if f.is_file())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--minutes", type=float, default=20)
    ap.add_argument("--restart-at", type=float, default=1.0, help="minutes into the run for the stop/start")
    ap.add_argument("--port", type=int, default=18080)
    a = ap.parse_args()
    data = a.work / "data"
    data.mkdir(parents=True, exist_ok=True)
    seed(data)
    env = dict(os.environ, DJ_TOOLCHAIN_SHA256="ab" * 32)      # the fingerprint the seeded renders were cached under
    base = f"http://127.0.0.1:{a.port}/api/apps/dj"
    srv = start_server(data, a.port, env)
    player = Player(base)
    threading.Thread(target=player.run, daemon=True).start()
    t0, restarted, rep = time.time(), False, {"samples": [], "restart": None}
    next_q = 0.0
    try:
        while time.time() - t0 < a.minutes * 60:
            now = time.time() - t0
            if now >= next_q:
                try:
                    q = json.loads(get(base + "/queue")[1])["queue"]
                    if sum(1 for x in q if x["state"] == "queued") < 2:
                        sid = random.choice(["copper-wire", "dotted-lanterns", "glass-tide", "neon-rain"])
                        req = urllib.request.Request(base + "/queue", data=json.dumps({"song_id": sid, "crossfade_s": 8}).encode(),
                                                     method="POST", headers={"x-aw-identity-sub": "drill"})
                        urllib.request.urlopen(req, timeout=5).read()
                except (urllib.error.URLError, OSError, ValueError):
                    pass
                next_q = now + 20
            if int(now) % 15 == 0 and (not rep["samples"] or now - rep["samples"][-1][0] >= 14):
                rep["samples"].append((round(now), rss_kb(srv.pid), du(data / "hls")))
            if not restarted and now >= a.restart_at * 60:
                restarted = True
                before = json.loads(get(base + "/queue")[1])["queue"]
                seq_before, t_stop = player.max_seq, time.time()
                srv.send_signal(signal.SIGTERM)       # docker stop
                try:
                    srv.wait(10)
                except subprocess.TimeoutExpired:
                    srv.kill()
                subprocess.run(["pkill", "-f", "ffmpeg.*hls_time"], check=False)
                srv = start_server(data, a.port, env)
                while player.max_seq <= seq_before and time.time() - t_stop < 120:
                    time.sleep(0.5)
                after = json.loads(get(base + "/queue")[1])["queue"]
                rep["restart"] = {"recovered_s": round(time.time() - t_stop, 1), "seq_before": seq_before, "seq_after": player.max_seq,
                                  "queue_before": [x["id"] for x in before if x["state"] in ("queued", "locked")],
                                  "queue_after": [x["id"] for x in after if x["state"] in ("queued", "locked")]}
            time.sleep(1)
        ev = json.loads(get(base + "/activity?after=0")[1])["events"]
        rep["committed"] = {src: sum(1 for e in ev if e["kind"] == "committed" and e["detail"].get("source") == src)
                            for src in ("queue", "fallback")}
        rep["state_at_end"] = json.loads(get(base + "/station")[1])["state"]
    finally:
        player.stop.set()
        srv.send_signal(signal.SIGTERM)
        time.sleep(1)
        srv.kill()
        subprocess.run(["pkill", "-f", "ffmpeg.*hls_time"], check=False)
    gaps = [(round(b[0] - a_[0], 1), a_[1]) for a_, b in zip(player.events, player.events[1:]) if b[0] - a_[0] > 8.5]
    rs = [s[1] for s in rep["samples"] if s[1]]
    rep.update(minutes=a.minutes, segments=len(player.events), max_seq=player.max_seq, sequence_regressions=player.regress,
               client_errors=len(player.errors), error_kinds=sorted({e[1] for e in player.errors}),
               gaps_over_8_5s=gaps, rss_kb_first_last_max=[rs[0], rs[-1], max(rs)] if rs else None,
               hls_bytes_max=max([s[2] for s in rep["samples"]] or [0]))
    (a.work / "stream.ts").write_bytes(bytes(player.blob))
    rc = subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-i", str(a.work / "stream.ts"), "-f", "null", "-"],
                        capture_output=True, text=True)
    rep["decode_errors"] = [l for l in rc.stderr.splitlines() if l.strip()][:10]
    r = rep.get("restart") or {}
    stalls = [g for g in gaps if not (r and g[1] <= r.get("seq_before", -1) <= g[1] + 1)]
    rep["stalls_outside_restart"] = stalls
    rep["audible"] = rep.get("state_at_end") == "on_air" and sum(rep.get("committed", {}).values()) > 3
    rep["ok"] = rep["audible"] and not player.regress and not stalls and (not r or (r["recovered_s"] <= 30 and r["queue_before"] == r["queue_after"] or
                                                                  set(r["queue_before"]) >= set(r["queue_after"]) and r["recovered_s"] <= 30))
    (a.work / "live-drill.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
