"""The editor's "Try it" (card 4455bf3b): a throwaway draft render. A stand-in engine stands for the music engines (the unit job
has none): it reads the staged entry file and writes a tone at the frequency written in it."""
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest
import soundfile as sf

from dj import drafts, drafts_api, engines, httpapi, library_api, renderjobs, rendercache, stationdb
from tests.conftest import AUTHOR, IMAGE_ID, PROV, FakeRender, song_json
from tests.test_checks import SR, music
from tests.test_library_api import FAKE_FFMPEG, call, who

SAVE = {"song.py": "440"}


class Standin:
    """Engine stand-in: tone at the frequency in the entry file. 'quiet'/'short' in the text change the audio, 'boom' raises."""
    def __init__(self):
        self.calls, self.hold, self.started = 0, None, threading.Event()

    def __call__(self, song, staged, work, assets):
        self.calls += 1
        self.started.set()
        if self.hold is not None:
            assert self.hold.wait(20)
        text = (staged / song["entry"]).read_text().strip()
        if text == "boom":
            raise engines.EngineError("the engine said boom")
        secs = 30.0 if text == "short" else 61.0
        f = float(text) if text.replace(".", "").isdigit() else 440.0
        t = np.arange(int(secs * SR)) / SR
        x = 0.3 * np.sin(2 * np.pi * f * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.5 * t))
        p = work / "raw.wav"
        sf.write(p, np.stack([x, x], axis=1), SR, subtype="FLOAT")
        return p


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        self.t += 1.0
        return self.t


@pytest.fixture
def env(tmp_path, monkeypatch):
    ff = tmp_path / "ffmpeg"
    ff.write_text(FAKE_FFMPEG)
    ff.chmod(0o755)
    monkeypatch.setenv("DJ_FFMPEG", str(ff))
    eng = Standin()
    monkeypatch.setitem(engines.ENGINES, "python", eng)
    lib = __import__("dj.library", fromlist=["Library"]).Library(tmp_path / "data")
    lib.init()
    lib.create_song(song_json("s1"), {"song.py": b"440", "blob.bin": b"\x00\xff" * 50}, AUTHOR, PROV)
    jobs = renderjobs.RenderJobs(lib, lib.data / "station.db", image_id=IMAGE_ID, render_fn=FakeRender())
    clock = Clock()
    dr = drafts.Drafts(lib, lib.data, jobs, IMAGE_ID, assets=None, idle_s=0.02, clock=clock)
    yield lib, jobs, dr, eng, clock
    dr.stop()


def wait_state(dr, did, states=("ready", "failed"), timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        g = dr.get(did)
        if g is None or g["state"] in states:
            return g
        time.sleep(0.02)
    raise AssertionError(f"draft {did} stuck in {dr.get(did)}")


def submit(dr, text="440", **kw):
    return dr.submit("s1", 1, {"song.py": text}, kw.get("remove"), kw.get("params"), kw.get("seed"))


def pitch(wav):
    x, sr = sf.read(wav, dtype="float64", always_2d=True)
    spec = np.abs(np.fft.rfft(x[: sr * 10, 0]))
    return np.argmax(spec) * sr / (sr * 10)


def snapshot(lib):
    """The library, renders and every table of station.db, minus <data>/drafts (the only thing a Try may change) and the lock files."""
    tree = {p.relative_to(lib.data).as_posix(): (p.read_bytes() if p.suffix != ".db" else b"")
            for p in sorted(lib.data.rglob("*")) if p.is_file() and not p.relative_to(lib.data).parts[0] in ("drafts", "locks")
            and not p.name.startswith("station.db")}
    conn = stationdb.open_db(lib.data / "station.db")
    tables = {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t}")] for (t,) in
              conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()}
    return tree, tables


def test_a_draft_plays_the_edited_text_not_the_saved_revision(env):
    lib, jobs, dr, eng, _ = env
    out = submit(dr, "880")
    g = wait_state(dr, out["draft_id"])
    assert g["state"] == "ready" and g["would_fail"] == [] and g["duration_s"] > 60
    wav = dr.root / out["draft_id"] / "draft.wav"
    assert abs(pitch(wav) - 880) < 5                      # the text, not the saved 440
    assert dr.audio_path(out["draft_id"]).name == "draft.preview.m4a" and dr.audio_path(out["draft_id"]).is_file()
    assert (dr.root / out["draft_id"] / "src" / "song.json").is_file() and (dr.root / out["draft_id"] / "src" / "blob.bin").is_file()


def test_b_c_a_try_changes_nothing_and_the_next_save_is_unaffected(env):
    lib, jobs, dr, eng, _ = env
    before, revs = snapshot(lib), lib.revisions("s1")
    g = wait_state(dr, submit(dr, "660")["draft_id"])
    assert g["state"] == "ready"
    assert snapshot(lib) == before and lib.revisions("s1") == revs
    assert any((dr.root).iterdir())                       # only <data>/drafts differs
    from dj import edits
    out = edits.save_edit(lib, None, "s1", 1, {"song.py": "660"}, None, None, None, None, "", {"kind": "operator", "id": "user:7"})
    assert out["revision"] == 2                           # the number it would have had without the Try


def test_d_a_failing_gate_still_plays_and_an_engine_error_does_not_kill_the_worker(env):
    lib, jobs, dr, eng, _ = env
    g = wait_state(dr, submit(dr, "short")["draft_id"])
    assert g["state"] == "ready" and any("duration" in w for w in g["would_fail"]) and dr.audio_path(g["draft_id"]).is_file()
    bad = wait_state(dr, submit(dr, "boom")["draft_id"])
    assert bad["state"] == "failed" and bad["reason"] == "the engine said boom" and dr.audio_path(bad["draft_id"]) is None
    assert not (dr.root / bad["draft_id"] / "draft.wav").exists()
    assert wait_state(dr, submit(dr, "500")["draft_id"])["state"] == "ready"      # the worker still serves the next one


def test_d_clipping_output_reports_what_a_saved_render_would_get(env, monkeypatch):
    lib, jobs, dr, eng, _ = env
    from dj import checks
    monkeypatch.setattr(checks, "verdict", lambda stats: ["peak too hot (stand-in)"])
    g = wait_state(dr, submit(dr, "300")["draft_id"])
    assert g["state"] == "ready" and g["would_fail"] == ["peak too hot (stand-in)"] and dr.audio_path(g["draft_id"]).is_file()


def test_e_a_draft_never_overlaps_a_library_render(env):
    lib, jobs, dr, eng, _ = env
    row = jobs.submit("s1", 1, "t")                       # a queued row
    did = submit(dr, "700")["draft_id"]
    time.sleep(0.4)
    g = dr.get(did)
    assert g["state"] == "waiting" and g["reason"] == "waiting for a library render" and eng.calls == 0
    jobs._conn.execute("UPDATE render_jobs SET state='done' WHERE id=?", (row["id"],))
    assert wait_state(dr, did)["state"] == "ready" and eng.calls == 1
    # the other way round: a job submitted while a draft renders does not start until the draft ends
    eng.hold, eng.started = threading.Event(), threading.Event()
    did2 = submit(dr, "710")["draft_id"]
    assert eng.started.wait(10) and dr.get(did2)["state"] == "rendering"
    jobs.submit("s1", 1, "t2")
    cache = rendercache.RenderCache(stationdb.open_db(lib.data / "station.db"), lib, image_id=IMAGE_ID, render_fn=FakeRender())
    done = []
    th = threading.Thread(target=lambda: done.append(jobs.run_one(cache)), daemon=True)
    th.start()
    time.sleep(0.4)
    assert not done and jobs.latest("s1", 1)["state"] == "running"       # marked running, but blocked behind the draft
    eng.hold.set()
    th.join(20)
    assert wait_state(dr, did2)["state"] == "ready" and done and done[0]["state"] == "done"


def test_f_same_text_once_cap_ttl_wipe_and_replacement(env):
    lib, jobs, dr, eng, clock = env
    a = submit(dr, "401")["draft_id"]
    assert wait_state(dr, a)["state"] == "ready"
    assert submit(dr, "401")["draft_id"] == a and eng.calls == 1           # same text: same id, one engine call
    ids = [a] + [wait_state(dr, submit(dr, str(402 + i))["draft_id"])["draft_id"] for i in range(3)]
    assert dr.get(ids[0]) is None and not (dr.root / ids[0]).exists()      # the 4th evicted the oldest
    assert all(dr.get(i)["state"] == "ready" for i in ids[1:]) and len(list(dr.root.iterdir())) == 3
    clock.t += drafts.TTL_S + 10                                           # older than an hour: gone from memory and disk
    assert all(dr.get(i) is None for i in ids[1:]) and list(dr.root.iterdir()) == []
    keep = submit(dr, "403")["draft_id"]
    wait_state(dr, keep)
    dr2 = drafts.Drafts(lib, lib.data, jobs, IMAGE_ID, assets=None, autostart=False)      # a restart starts empty
    assert dr2.get(keep) is None and list(dr2.root.iterdir()) == []
    # a newer submit replaces the waiting one
    eng.hold, eng.started = threading.Event(), threading.Event()
    r = submit(dr, "501")["draft_id"]
    assert eng.started.wait(10)
    w1, w2 = submit(dr, "502")["draft_id"], None
    w2 = submit(dr, "503")["draft_id"]
    assert dr.get(w1) is None and dr.get(w2)["state"] == "waiting" and dr.get(r)["state"] == "rendering"
    eng.hold.set()
    assert wait_state(dr, w2)["state"] == "ready"


def test_a_tool_song_and_a_missing_entry_are_refused(env):
    lib, jobs, dr, eng, _ = env
    lib.create_tool("t1", "T", b"def make(ctx):\n    pass\n", AUTHOR)
    lib.create_tool_song({"id": "ts", "title": "TS", "seed": 3}, {"id": "t1", "revision": 1}, [], {"k": 1}, AUTHOR, PROV)
    with pytest.raises(ValueError, match="Try is not available for tool songs yet: Save and Render"):
        dr.submit("ts", 1, {}, None, None, None)
    with pytest.raises(ValueError, match="entry file"):
        dr.submit("s1", 1, {}, ["song.py"], None, None)


@pytest.fixture
def server(env):
    lib, jobs, dr, eng, _ = env
    router = httpapi.Router()
    drafts_api.register(router, lambda: dr)

    class H(BaseHTTPRequestHandler):
        def do_GET(s): router.dispatch(s, "GET")
        def do_POST(s): router.dispatch(s, "POST")
        def log_message(s, *a): pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
    httpd.shutdown()


def test_routes(server, env):
    base = server
    body = {"song_id": "s1", "parent": 1, "files": {"song.py": "440"}}
    assert call(base + "/drafts", "POST", body)[0] == 403
    assert call(base + "/drafts", "POST", body, who("workspace-api-key"))[0] == 403
    assert call(base + "/drafts/x", headers=who("workspace-api-key"))[0] == 403
    code, raw, _ = call(base + "/drafts", "POST", body, who())
    assert code == 202
    did = json.loads(raw)["draft_id"]
    assert call(base + "/drafts", "POST", {**body, "song_id": "nope"}, who())[0] == 404
    assert call(base + "/drafts", "POST", {**body, "parent": 9}, who())[0] == 404
    assert call(base + "/drafts", "POST", {**body, "parent": "1"}, who())[0] == 400
    wait_state(env[2], did)
    code, raw, h = call(base + f"/drafts/{did}", headers=who())
    assert code == 200 and json.loads(raw)["state"] == "ready" and h["Cache-Control"] == "no-cache"
    assert call(base + "/drafts/0000000000000000", headers=who())[0] == 404
    code, data, h = call(base + f"/drafts/{did}/audio", headers=who())
    assert code == 200 and len(data) == 4000 and h["Content-Type"] == "audio/mp4" and h["Accept-Ranges"] == "bytes"
    code, data, h = call(base + f"/drafts/{did}/audio", headers={**who(), "Range": "bytes=10-19"})
    assert code == 206 and len(data) == 10 and h["Content-Range"] == "bytes 10-19/4000"
    assert call(base + f"/drafts/{did}/audio", headers={**who(), "Range": "bytes=9000-"})[0] == 416
    assert call(base + f"/drafts/{did}/audio", headers={**who(), "If-None-Match": h["ETag"]})[0] == 304
    lib = env[0]
    lib.create_tool("t1", "T", b"def make(ctx):\n    pass\n", AUTHOR)
    lib.create_tool_song({"id": "ts", "title": "TS", "seed": 3}, {"id": "t1", "revision": 1}, [], {"k": 1}, AUTHOR, PROV)
    code, raw, _ = call(base + "/drafts", "POST", {"song_id": "ts", "parent": 1}, who())
    assert code == 400 and json.loads(raw)["error"] == "Try is not available for tool songs yet: Save and Render"


def test_draft_waveform_route(server, env):
    """GET /drafts/<id>/waveform: the library's ~1000-bucket min/max format, its own ETag, 404 when unknown/expired/unfinished, read-only."""
    base, (lib, jobs, dr, eng, clock) = server, env
    assert call(base + "/drafts/x/waveform", headers=who("workspace-api-key"))[0] == 403
    assert call(base + "/drafts/0000000000000000/waveform", headers=who())[0] == 404
    did = submit(dr, "440")["draft_id"]
    wait_state(dr, did)
    before = snapshot(lib)
    code, raw, h = call(base + f"/drafts/{did}/waveform", headers=who())
    w = json.loads(raw)
    assert code == 200 and w["buckets"] == 1000 and len(w["min"]) == len(w["max"]) == 1000 and w["duration_s"] > 60 and w["sample_rate"] == SR
    assert max(w["max"]) > 0.1 and min(w["min"]) < -0.1 and h["Cache-Control"] == "private, no-cache"
    assert call(base + f"/drafts/{did}/waveform", headers={**who(), "If-None-Match": h["ETag"]})[0] == 304
    assert call(base + f"/drafts/{did}/waveform/x", headers=who())[0] == 404
    assert snapshot(lib) == before                                    # nothing written, the library untouched
    clock.t += 10_000                                                 # expired: swept
    assert call(base + f"/drafts/{did}/waveform", headers=who())[0] == 404
