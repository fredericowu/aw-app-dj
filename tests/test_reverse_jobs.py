"""Audio -> draft song (card 4415bf3b, slice 1 PR 3): jobs, inbox, codegen, MCP tools, and the gate end to end."""
import ast
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from dj import autoclear, djtools, httpapi, library, rendercache, reverse_api, stationdb, station
from dj.djtools import Caller, DjTools
from dj.reverse import codegen, jobs as jobsmod
from tests.conftest import IMAGE_ID, WavRender
from tests.test_autoclear import Render, cache
from tests.test_library_api import call, who
from tests.test_station import Sink

CALLER = Caller("dj", "run-5")


def canned(**kw):
    a = {"version": 1, "bpm": 120.0, "key": "D major", "n_bars": 32, "duration_s": 64.0, "downbeat_s": 0.0,
         "chords": ["D", "A", "Bm", "G"] * 8, "chord_roots": [2, 9, 11, 7] * 8, "bass_roots": [r for r in [2, 9, 11, 7] * 8 for _ in range(4)],
         "section_starts": [0, 4, 12], "drums": {"kick": [i % 8 == 0 for i in range(16)], "snare": [i % 8 == 4 for i in range(16)],
                                                 "hat": [i % 2 == 0 for i in range(16)], "bars_on": [True] * 32},
         "melody": [{"t": 8.0, "d": 0.5, "p": 74}, {"t": 8.5, "d": 0.5, "p": 73}, {"t": 9.0, "d": 0.5, "p": 60}],
         "melody_confidence": "low", "notes": "x"}
    a.update(kw)
    return a


class FakeRenderJobs:
    def __init__(self):
        self.calls = []

    def auto_submit(self, sid, rev):
        self.calls.append((sid, rev))
        return {"submitted": True}


@pytest.fixture
def rj(lib):
    fake = FakeRenderJobs()
    state = {"analysis": canned(), "calls": 0}

    def child(inp, work):
        state["calls"] += 1
        if isinstance(state["analysis"], Exception):
            raise state["analysis"]
        return state["analysis"]
    r = jobsmod.ReverseJobs(lib, lib.data / "station.db", lib.data, render_jobs=fake, child=child, log=lambda *_: None)
    r.fake, r.state = fake, state
    return r


def put(lib, name, data=b"RIFFxxxx"):
    (jobsmod.inbox_dir(lib.data)).mkdir(parents=True, exist_ok=True)
    (jobsmod.inbox_dir(lib.data) / name).write_bytes(data)


def test_submit_runs_and_creates_a_private_marked_draft(lib, rj):
    put(lib, "track.wav")
    j = rj.submit("track.wav", "My Sketch", None, None, "dj:run-5")
    assert j["state"] == "queued" and not (jobsmod.inbox_dir(lib.data) / "track.wav").exists()      # taken out of the inbox
    done = rj.run_one()
    assert done["state"] == "done" and done["song_id"] == "my-sketch" and done["revision"] == 1
    meta = lib.meta("my-sketch")
    assert meta["engine"] == "python" and meta["reverse"]["licence"] is None and meta["reverse"]["source_file"] == "track.wav"
    info = lib.revision_info("my-sketch", 1)
    assert info["provenance"]["kind"] == "adapted" and info["author"]["run_id"] == "run-5"
    names = {p.name for p in lib.revision_dir("my-sketch", 1).iterdir()}
    assert {"song.py", "analysis.json", "song.json"} <= names
    an = json.loads((lib.revision_dir("my-sketch", 1) / "analysis.json").read_text())
    assert an["source"]["sha256"] == j["sha256"] and an["melody_confidence"] == "low" and "melody" not in an
    assert rj.fake.calls == [("my-sketch", 1)]
    assert jobsmod.TRIPWIRE in (lib.revision_dir("my-sketch", 1) / "song.py").read_text()


def test_the_gate_end_to_end_through_the_mcp_tool(lib, rj):
    jobs = type("J", (), {"auto_submit": lambda *a: {}})()
    tools = DjTools(lib, None, jobs, None, rj)
    put(lib, "a.wav")
    out = tools.submit_audio_analysis(CALLER, "a.wav", "Unlicensed One")
    assert out["state"] == "queued" and out["licence_stated"] is False
    rj.run_one()
    got = tools.get_audio_analysis(CALLER, out["analysis_id"], detail=True)
    assert got["state"] == "done" and got["song_id"] == "unlicensed-one" and got["summary"]["bpm"] == 120.0 and got["detail"]["chords"][0] == "D"
    with pytest.raises(library.ReverseNoLicence):
        lib.clear("unlicensed-one", 1, "user:7")
    conn = stationdb.open_db(lib.data / "station.db")
    rc = rendercache.RenderCache(conn, lib, image_id=IMAGE_ID, render_fn=WavRender())
    rc.get_or_render("unlicensed-one", 1)
    assert station.Station(lib, conn, Sink(), rc=rc).enqueue("unlicensed-one", None, "end", None, "dj:x")["error"] == "not_cleared"
    # a later DJ revision declaring original + CC0 changes nothing
    r2 = tools.add_revision(CALLER, "unlicensed-one", {"song.py": "print(1)"}, provenance={"kind": "original", "licence": "CC0-1.0"})
    assert r2["revision"] == 2
    autoclear.set_settings(lib, True, "all", "user:7")
    assert autoclear.evaluate(lib, cache(lib), "unlicensed-one", 2)["eligible"] is False
    # stated licence: a person can clear, auto-clear still never
    put(lib, "b.wav")
    lic = tools.submit_audio_analysis(CALLER, "b.wav", "Licensed One", licence="own work", licence_note="I wrote it")
    assert lic["licence_stated"] is True
    rj.run_one()
    lib.clear("licensed-one", 1, "user:7")
    assert lib.is_cleared("licensed-one", 1)
    assert autoclear.evaluate(lib, cache(lib), "licensed-one", 1)["eligible"] is False


def test_bad_inputs_are_refused_before_anything_is_recorded(lib, rj):
    for bad in ("../x.wav", "a/b.wav", "x.flac", ".hid.wav", "", None, "a" * 130 + ".wav"):
        with pytest.raises(ValueError):
            rj.submit(bad, "t", None, None, "dj:1")
    with pytest.raises(ValueError, match="no file"):
        rj.submit("missing.wav", "t", None, None, "dj:1")
    put(lib, "ok.wav")
    with pytest.raises(ValueError, match="title"):
        rj.submit("ok.wav", " ", None, None, "dj:1")
    (jobsmod.inbox_dir(lib.data) / "link.wav").symlink_to(jobsmod.inbox_dir(lib.data) / "ok.wav")
    with pytest.raises(ValueError, match="no file"):
        rj.submit("link.wav", "t", None, None, "dj:1")
    put(lib, "empty.wav", b"")
    with pytest.raises(ValueError, match="empty"):
        rj.submit("empty.wav", "t", None, None, "dj:1")
    assert rj.list_jobs() == []


def test_a_failing_analysis_fails_the_job_and_creates_no_song(lib, rj):
    rj.state["analysis"] = RuntimeError("sandbox unavailable: render refused")
    put(lib, "a.wav")
    j = rj.submit("a.wav", "Nope", None, None, "dj:1")
    done = rj.run_one()
    assert done["state"] == "failed" and "sandbox unavailable" in done["reason"] and lib.song_ids() == []
    assert rj.run_one() is None


def test_a_job_running_at_restart_is_failed_not_left_running(lib, rj):
    put(lib, "a.wav")
    j = rj.submit("a.wav", "T", None, None, "dj:1")
    rj._conn.execute("UPDATE reverse_jobs SET state='running' WHERE id=?", (j["id"],))
    assert rj.recover() == 1 and rj.get(j["id"])["state"] == "failed"


def test_render_and_analysis_share_one_heavy_lock(lib, rj):
    from dj import heavy, renderjobs
    from tests.conftest import AUTHOR, PROV, song_json
    lib.create_song(song_json("s1"), {"song.py": b"x"}, AUTHOR, PROV)
    jobs = renderjobs.RenderJobs(lib, lib.data / "station.db", image_id=IMAGE_ID, render_fn=WavRender())
    jobs.submit("s1", 1, "t")
    rc = rendercache.RenderCache(stationdb.open_db(lib.data / "station.db"), lib, image_id=IMAGE_ID, render_fn=WavRender())
    put(lib, "a.wav")
    rj.submit("a.wav", "T", None, None, "dj:1")
    heavy.LOCK.acquire()
    try:
        out = []
        ts = [threading.Thread(target=lambda: out.append(("render", jobs.run_one(rc)))),
              threading.Thread(target=lambda: out.append(("analyse", rj.run_one())))]
        for t in ts:
            t.start()
        for t in ts:
            t.join(0.6)
        assert all(t.is_alive() for t in ts) and not out            # both wait while someone else holds the lock
    finally:
        heavy.LOCK.release()
    for t in ts:
        t.join(15)
    assert sorted(k for k, _ in out) == ["analyse", "render"] and all(j["state"] == "done" for _, j in out)


def test_copying_a_recreation_into_an_original_song_is_refused(lib, rj):
    tools = DjTools(lib, None, FakeRenderJobs(), None, rj)
    put(lib, "a.wav")
    rj.submit("a.wav", "Sketch", None, None, "dj:1")
    rj.run_one()
    src = lib.revision_dir("sketch", 1) / "song.py"
    with pytest.raises(ValueError, match="private by rule"):
        tools.create_song(CALLER, engine="python", title="Mine", files={"song.py": src.read_text()})
    assert tools.add_revision(CALLER, "sketch", {"song.py": src.read_text() + "\n# edit"})["revision"] == 2     # the re-creation itself may be revised
    tools.create_song(CALLER, engine="python", title="Honest", files={"song.py": "print(1)"})
    with pytest.raises(ValueError, match="private by rule"):
        tools.add_revision(CALLER, "honest", {"song.py": src.read_text()})


def test_codegen_is_deterministic_valid_python_and_cut_to_the_contract():
    a = canned()
    s1, s2 = codegen.song_source(a), codegen.song_source(a)
    assert s1 == s2
    ast.parse(s1)
    long = canned(n_bars=400, chords=["D"] * 400, chord_roots=[2] * 400, bass_roots=[2] * 1600, section_starts=[0, 399], drums={**a["drums"], "bars_on": [True] * 400})
    p = codegen.plan(long)
    assert p["truncated"] and p["bars"] * 4 * 0.5 <= codegen.MAX_SONG_S and p["sections"] == [0]
    doc = codegen.song_doc(a, "x", "X", 1)
    assert doc["engine"] == "python" and doc["entry"] == "song.py" and 60 <= doc["target_duration_s"] <= 300
    # a melody note outside the key or the register is dropped, one inside is kept (bar, step, length, pitch)
    assert codegen.plan(a)["melody"] == [[4, 0, 4, 74], [4, 4, 4, 73]]          # the C natural is not in D major


def test_migration_6_creates_reverse_jobs_and_reindex_keeps_it(lib, tmp_path):
    c = stationdb.open_db(tmp_path / "s.db")
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(stationdb.MIGRATIONS) >= 6
    c.execute("INSERT INTO reverse_jobs(state,file,sha256,title,created_at) VALUES ('queued','a.wav','x','t',1)")
    stationdb.reindex(c, lib)
    assert c.execute("SELECT COUNT(*) FROM reverse_jobs").fetchone()[0] == 1


# -- the inbox route ------------------------------------------------------------------------------
@pytest.fixture
def web(tmp_path):
    router = httpapi.Router()
    reverse_api.register(router, lambda: tmp_path)

    class H(BaseHTTPRequestHandler):
        def do_PUT(s): router.dispatch(s, "PUT")
        def log_message(s, *a): pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield tmp_path, f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
    httpd.shutdown()


def raw_put(url, data: bytes, length=None):
    import http.client
    from urllib.parse import urlsplit
    u = urlsplit(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    c.putrequest("PUT", u.path)
    c.putheader("Content-Length", str(len(data) if length is None else length))
    c.endheaders()
    c.send(data)
    if length is not None and length > len(data):
        import socket
        c.sock.shutdown(socket.SHUT_WR)         # hang up early
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


def test_put_writes_the_inbox_in_chunks_and_never_leaves_a_partial_file(web):
    root, base = web
    code, body = raw_put(base + "/reverse/inbox/song.wav", b"x" * (3 * (1 << 20) + 5))
    assert code == 200 and body["bytes"] == 3 * (1 << 20) + 5
    assert (root / "reverse" / "inbox" / "song.wav").stat().st_size == body["bytes"]
    code, _ = raw_put(base + "/reverse/inbox/short.wav", b"abc", length=10)       # the client hangs up early
    assert code == 400 and not (root / "reverse" / "inbox" / "short.wav").exists()
    assert not list((root / "reverse" / "inbox").glob(".*.part"))


def test_concurrent_puts_of_one_name_never_interleave(web):
    root, base = web
    size = 2 * (1 << 20) + 7
    res = []
    def go(ch):
        res.append(raw_put(base + "/reverse/inbox/same.wav", bytes([ch]) * size)[0])
    ts = [threading.Thread(target=go, args=(65 + i,)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert res == [200] * 6, res
    data = (root / "reverse" / "inbox" / "same.wav").read_bytes()
    assert len(data) == size and len(set(data)) == 1, "the file is a mix of two uploads"
    assert not list((root / "reverse" / "inbox").glob(".*.part"))


def test_put_over_64_mb_is_413_before_reading_the_body(web):
    root, base = web
    code, body = raw_put(base + "/reverse/inbox/big.wav", b"", length=jobsmod.MAX_BYTES + 1)
    assert code == 413 and body["error"] == "file_too_large" and not (root / "reverse" / "inbox" / "big.wav").exists()


@pytest.mark.parametrize("name", ["x.flac", "..%2Fx.wav", ".hid.wav", "a%20b.wav"])
def test_put_rejects_bad_names(web, name):
    _, base = web
    assert raw_put(base + f"/reverse/inbox/{name}", b"x")[0] == 400
