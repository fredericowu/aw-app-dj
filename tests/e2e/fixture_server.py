"""Operator panel fixture server for the browser (Playwright) tests: the real panel files and the real Library routes
on a small throwaway library, with a stand-in renderer so no music engine is needed.

    python -m tests.e2e.fixture_server --port 8765 [--data DIR]

Songs: ok-*  render fine; flaky  fails once ("memory limit") then renders; broken  always fails with a TypeError;
missing-*  are not rendered until Render all (autorender is off, as after a fresh library). The page is
http://HOST:PORT/api/apps/dj/panel/#library and every request is a signed-in operator ("e2e").
A fake ffmpeg copies the WAV, so Play sample plays the sine tone the stand-in renderer wrote."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import struct
import sys
import tempfile
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("DJ_AUTORENDER", "false")
os.environ.setdefault("DJ_SANDBOX", "off")

from dj import drafts, drafts_api, editor, editor_api, engines, httpapi, library, library_api, renderjobs, rendercache, stationdb, ui, visual_api   # noqa: E402
from dj.djtools import Caller   # noqa: E402
from dj.editortools import EditorTools   # noqa: E402

IMAGE_ID = {"git_sha": "e2e", "toolchain_sha256": "e2" * 32, "fingerprint": "e2" * 8, "image_digest": None}
AUTHOR = {"kind": "agent", "slug": "dj", "run_id": "e2e"}
PROV = {"kind": "original", "source_url": None, "licence": "CC0-1.0", "notes": ""}
TRIES: dict = {}
TONES_HZ = (30, 122, 354, 1000, 3464, 10000)      # geometric centres of sub, bass, low-mid, mid, presence, air (dj/bands.py)


def song_json(sid, title):
    return {"id": sid, "title": title, "engine": "python", "entry": "song.py", "params": {}, "seed": 1}


def render_fn(song_dir, out_dir, assets=None, **_):
    song = json.loads((song_dir / "song.json").read_text())
    sid = song["id"]
    time.sleep(0.6)                                              # long enough to see "Rendering"
    TRIES[sid] = TRIES.get(sid, 0) + 1
    fail = None
    if sid == "broken":
        fail = "python exited 1: Traceback (most recent call last): |   File \"song.py\", line 149, in <module> | TypeError: cannot unpack non-iterable NoneType object"
    elif sid == "flaky" and TRIES[sid] == 1:
        fail = "python stopped: memory limit 1024 MB"
    out_dir.mkdir(parents=True, exist_ok=True)
    rep = {"song_id": sid, "engine": "python", "pass": fail is None, "reason": fail or "ok", "seed": 1, "engine_version": {"x": "1"},
           "duration_s": 60.0, "loudness_lufs": -16.0, "peak_dbfs": -3.0, "wall_time_s": 0.6, "sandboxed": False}
    if fail:
        return rep
    wav = out_dir / f"{sid}.wav"
    if sid == "ok-tones":                       # card 4455bf3b visual editor: one tone at the centre of each of the six bands, 90 s
        import numpy as np
        t = np.arange(44100 * 90) / 44100
        x = sum(0.12 * np.sin(2 * np.pi * f * t) for f in TONES_HZ)
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(44100)
            w.writeframes((x * 32000).astype("<i2").tobytes())
        rep["duration_s"] = 90.0
    else:
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(22050)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / 22050))) for i in range(22050 * 3)))
    rep["sha256"] = hashlib.sha256(wav.read_bytes()).hexdigest()
    (out_dir / f"{sid}.render.json").write_text(json.dumps(rep))
    return rep


def engine_fn(song, staged, work, assets):
    """Stand-in engine for Try it: a sine at the frequency written in the entry file (440 when it is not a number), 61 s."""
    import numpy as np
    import soundfile as sf
    txt = (staged / song["entry"]).read_text().strip().splitlines()[0:1]
    try:
        f = float(txt[0]) if txt else 440.0
    except ValueError:
        f = 440.0
    time.sleep(0.8)
    t = np.arange(61 * 44100) / 44100
    x = 0.3 * np.sin(2 * np.pi * f * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.5 * t))
    p = work / "raw.wav"
    sf.write(p, np.stack([x, x], axis=1), 44100, subtype="FLOAT")
    return p


class Station:
    def __init__(self, rc):
        self.rc, self._db_path = rc, rc.lib.data / "station.db"


def stand_in_platform(lib, jobs, box):
    """Stands in for Agents Platform: the 'agent' does what the real dj-editor does, through the real editor tools. Say 'slow' in the
    message and it answers before the render ends; the render itself fails on the song 'broken' (see render_fn)."""
    def call(prompt, deadline):
        chat = box[0]
        tools = EditorTools(lib, jobs, chat)
        turn = chat.turn()
        sid, base = turn["song_id"], turn["base_revision"]
        text = prompt.split("The operator says: ", 1)[1].split("\n", 1)[0].lower()
        src = tools.get_song(Caller("dj-editor", "e2e"), sid, base)["files"]["song.py"]
        out = tools.save_revision(Caller("dj-editor", "e2e"), sid, base, "stand-in edit: " + text[:80], {"song.py": src + "# bass down an octave\n"})
        job = tools.render(Caller("dj-editor", "e2e"), sid, out["revision"])
        if "slow" in text:
            return f"Saved r{out['revision']}; it is still rendering."
        done = tools.wait_render(Caller("dj-editor", "e2e"), job["id"], 30)
        return f"Saved r{out['revision']}; the render {done['state']}" + (f": {done.get('reason')}" if done["state"] == "failed" else ".")
    return call


def build(data: Path):
    data.mkdir(parents=True, exist_ok=True)
    ff = data / "fake-ffmpeg"
    ff.write_text('#!/bin/sh\nfor a; do case "$prev" in -i) in="$a";; esac; prev=$a; last=$a; done\ncp -- "$in" "$last"\n')
    ff.chmod(0o755)
    os.environ["DJ_FFMPEG"] = str(ff)
    lib = library.Library(data)
    lib.init()
    names = [("ok-aurora", "Aurora Static"), ("ok-harbour", "Harbour Lights"), ("ok-tide", "Slow Tide"), ("flaky", "Flaky Weather"),
             ("broken", "Broken Horizon"), ("ok-tones", "Six Tones"), ("missing-one", "Missing One"), ("missing-two", "Missing Two"), ("missing-three", "Missing Three")]
    for sid, title in names:
        lib.create_song(song_json(sid, title), {"song.py": f"print({sid!r})\n".encode()}, AUTHOR, PROV)
    conn = stationdb.open_db(data / "station.db")
    rc = rendercache.RenderCache(conn, lib, image_id=IMAGE_ID, render_fn=render_fn)
    jobs = renderjobs.RenderJobs(lib, data / "station.db", image_id=IMAGE_ID, render_fn=render_fn)
    cache = rendercache.RenderCache(stationdb.open_db(data / "station.db"), lib, image_id=IMAGE_ID, render_fn=render_fn)
    for sid in ("ok-aurora", "ok-harbour", "ok-tide", "ok-tones"):          # three songs start rendered, the rest are not
        cache.get_or_render(sid, 1)
    jobs.start()
    router = httpapi.Router()
    station = Station(rc)
    library_api.register(router, lambda: lib, lambda: station, lambda: jobs)
    box = []
    chat = editor.EditorChat(data / "station.db", lib, jobs, library_api.cache_getter(lambda: station), "http://stand-in", "k", "dj-editor",
                             timeout_s=60, call=stand_in_platform(lib, jobs, box))
    box.append(chat)
    chat.start()
    editor_api.register(router, lambda: chat, mcp_probe=lambda: True)
    engines.ENGINES["python"] = engine_fn                      # Try it renders through the engine table, not render_fn
    dr = drafts.Drafts(lib, data, jobs, IMAGE_ID, assets=None)
    drafts_api.register(router, lambda: dr)
    visual_api.register(router)
    ui.register(router)
    return router


def serve(port: int, data: Path, host: str = "0.0.0.0"):
    router = build(data)

    class H(BaseHTTPRequestHandler):
        def parse_request(self):
            ok = super().parse_request()
            if ok and "x-aw-identity-sub" not in self.headers:
                self.headers["x-aw-identity-sub"] = "e2e"
            return ok

        def do_GET(self): router.dispatch(self, "GET")
        do_HEAD = lambda self: router.dispatch(self, "HEAD")
        def do_POST(self): router.dispatch(self, "POST")
        def log_message(self, *a): pass

    httpd = ThreadingHTTPServer((host, port), H)
    print(f"panel: http://{host}:{port}/api/apps/dj/panel/#library", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--data", type=Path, default=None)
    a = ap.parse_args()
    serve(a.port, a.data or Path(tempfile.mkdtemp(prefix="dj-e2e-")))
