"""Fake-station harness for #onairview screenshots: serves the real page files and a fake /onair/state."""
import json, sys, time, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

UI = Path(sys.argv[1])
LONG = len(sys.argv) > 2 and sys.argv[2] == "long"
T0 = time.time()

def state():
    now = time.time()
    a = "An Extremely Long Song Title That Keeps Going Through The Night Over Neon Rooftops And Rain-Soaked Streets Of The City" if LONG else "Neon Rain"
    tl = [
        {"title": "Copper Wire", "engine": "scsynth", "bpm": 96.0, "key": "A minor", "start": T0 - 200, "end": T0 - 40, "fade_in_s": 8, "fade_out_s": 8, "by": "Rotation"},
        {"title": a, "engine": "csound", "bpm": 96.0, "key": "A minor", "mood": "dreamy", "start": T0 - 48, "end": T0 + 9, "fade_in_s": 8, "fade_out_s": 8, "by": "Request"},
        {"title": ("Glass Tide Of The Very Long Endless Ocean At Dawn With Strings And Too Many Words In It " * 2) if LONG else "Glass Tide", "engine": "strudel", "bpm": 112.0, "key": "E minor", "mood": "bright", "start": T0 + 1, "end": T0 + 172, "fade_in_s": 8, "fade_out_s": 0, "by": "Request"},
    ]
    nxt = [dict(t, eta=t["start"]) for t in tl if t["start"] > now]
    q = [{"title": "Dotted Lanterns", "engine": "python", "bpm": 96.0, "key": "A minor", "by": "Studio"},
         {"title": ("Midnight Mashup: " + "Very Long Name " * 8) if LONG else "Midnight Mashup", "engine": "tool", "by": "DJ"},
         {"title": "Copper Wire (Extended)", "engine": "scsynth", "bpm": 96.0, "by": "Studio"},
         {"title": "Lantern Dub", "engine": "python", "bpm": 90.0, "by": "DJ"},
         {"title": "Tidal Lights", "engine": "strudel", "bpm": 120.0, "key": "C major", "by": "Studio"}]
    rq = [{"text": "mix neon rain and glass tide, this is f****** great [link]", "kind": "mashup", "status": "In the studio", "at": T0 - 30},
          {"text": "Play something chill with lofi drums for the morning", "kind": "song", "status": "Queued", "at": T0 - 100},
          {"text": "A slower take on copper wire for the evening", "kind": "mix", "status": "Done", "at": T0 - 300},
          {"text": "Something with strings and a big drop", "kind": "song", "status": "Done", "at": T0 - 400},
          {"text": "Anything in A minor please", "kind": "other", "status": "Done", "at": T0 - 500}]
    if now > T0 + 4:
        rq = rq[:4]
        rq.insert(0, {"text": "A happy chiptune for the office rooftop party", "kind": "song", "status": "Queued", "at": T0 + 4})
    return {"station": "Radio Agents FM", "server_time": now, "on_air": True, "state": "on_air", "timeline": tl,
            "up_next": (nxt + q)[:5], "history": HIST_LONG if LONG else HIST, "requests": rq}

HIST = [{"title": "Copper Wire", "engine": "scsynth", "ended": T0 - 40}, {"title": "Dotted Lanterns", "engine": "python", "ended": T0 - 200},
        {"title": "Yesterday's Echo", "engine": "strudel", "ended": T0 - 400}]
# five titles at the 120-character clip of dj/onair.py, the worst case the state endpoint allows
HIST_LONG = [{"title": ("Slow Lantern Drift Over The Harbour At Night %d " % i + "with Strings and Rain " * 6)[:120], "engine": "tool",
              "ended": T0 - 40 - 200 * i} for i in range(5)]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/api/apps/dj/onair/state":
            b = json.dumps(state()).encode(); ct = "application/json"
        elif p.startswith("/api/apps/dj/onair/"):
            f = UI / "onair" / (p[len("/api/apps/dj/onair/"):] or "index.html")
            if not f.is_file(): return self.send_error(404)
            b = f.read_bytes(); ct = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}[f.suffix]
        elif p.startswith("/api/apps/dj/panel/vendor/"):
            b = (UI / "vendor" / p.rsplit("/", 1)[1]).read_bytes(); ct = "text/javascript"
        else:
            return self.send_error(404)
        self.send_response(200); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

ThreadingHTTPServer(("127.0.0.1", int(sys.argv[3]) if len(sys.argv) > 3 else 8765), H).serve_forever()
