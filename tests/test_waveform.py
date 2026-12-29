"""Waveform route of the song editor's visualizer (card 4455bf3b, slice S1): a read-only view of the cached render."""
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from dj import bands, httpapi, library, library_api, renderjobs, rendercache, stationdb, ui, waveform
from tests.conftest import AUTHOR, IMAGE_ID, PROV, FakeRender, song_json
from tests.test_library_api import Stub, call

sf = pytest.importorskip("soundfile")
SR = 8000


class WavRender(FakeRender):
    """A real WAV: 2 s, first second a 0.5 amplitude sine, second second silence (so the min/max are known)."""
    def __call__(self, song_dir, out_dir, assets=None, **kw):
        rep = super().__call__(song_dir, out_dir, assets=assets, **kw)
        t = np.arange(2 * SR) / SR
        x = np.where(t < 1, 0.5 * np.sin(2 * np.pi * (440 + self.calls) * t), 0.0).astype("float32")
        wav = out_dir / f"{rep['song_id']}.wav"
        sf.write(str(wav), np.stack([x, x], axis=1), SR, subtype="FLOAT")
        rep["sha256"] = hashlib.sha256(wav.read_bytes()).hexdigest()
        (out_dir / f"{rep['song_id']}.render.json").write_text(json.dumps(rep))
        return rep


@pytest.fixture
def env(tmp_path):
    lib = library.Library(tmp_path / "d")
    lib.init()
    conn = stationdb.open_db(tmp_path / "d" / "station.db")
    rc = rendercache.RenderCache(conn, lib, image_id=IMAGE_ID, render_fn=WavRender())
    lib.create_song(song_json("a"), {"song.py": b"print('hi')\n"}, AUTHOR, PROV, note="n1")
    jobs = renderjobs.RenderJobs(lib, tmp_path / "d" / "station.db", image_id=IMAGE_ID, render_fn=WavRender())
    rc.jobs = jobs
    router = httpapi.Router()
    library_api.register(router, lambda: lib, lambda: Stub(rc), lambda: jobs)
    ui.register(router)

    class H:
        def do_GET(s): router.dispatch(s, "GET")
        do_HEAD = lambda s: router.dispatch(s, "HEAD")
        def do_POST(s): router.dispatch(s, "POST")
        def log_message(s, *a): pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), type("Handler", (H, BaseHTTPRequestHandler), {}))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield lib, rc, f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
    httpd.shutdown()


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()
            and not p.name.endswith((".db", ".db-wal", ".db-shm"))}


def tables(conn):
    names = ("render_jobs", "activity", "queue", "timeline", "revisions", "clearance")
    return {n: conn.execute(f"SELECT * FROM {n}").fetchall() for n in names}


def test_waveform_buckets_follow_the_render(env):
    lib, rc, base = env
    url = base + "/library/songs/a/revisions/1/waveform"
    assert call(url)[0] == 404                                                    # no render: a clean 404, the UI shows its hint
    rc.get_or_render("a", 1)
    code, body, h = call(url)
    d = json.loads(body)
    assert code == 200 and h["ETag"].endswith('-w"') and h["Cache-Control"] == "private, no-cache"
    assert d["buckets"] == 1000 and len(d["min"]) == len(d["max"]) == 1000 and d["duration_s"] == 2.0 and d["older_toolchain"] is False
    assert max(d["max"][:450]) == pytest.approx(0.5, abs=0.01) and min(d["min"][:450]) == pytest.approx(-0.5, abs=0.01)
    assert set(d["min"][520:]) == {0.0} and set(d["max"][520:]) == {0.0}          # the silent second
    assert call(base + "/library/songs/a/revisions/9/waveform")[0] == 404 and call(base + "/library/songs/A_/revisions/1/waveform")[0] == 400


def test_waveform_revalidates_on_its_own_etag(env):
    lib, rc, base = env
    url = base + "/library/songs/a/revisions/1/waveform"
    rc.get_or_render("a", 1)
    etag = call(url)[2]["ETag"]
    assert call(url, headers={"If-None-Match": etag})[0] == 304
    rc.fingerprint = "e" * 16                                                     # a re-render under a new toolchain: new audio, new validator
    rc.get_or_render("a", 1)
    code, _, h = call(url, headers={"If-None-Match": etag})
    assert code == 200 and h["ETag"] != etag


def test_waveform_falls_back_to_an_older_toolchain_render(env):
    lib, rc, base = env
    url = base + "/library/songs/a/revisions/1/waveform"
    rc.get_or_render("a", 1)
    rc.fingerprint = "f" * 16
    code, body, h = call(url)
    assert code == 200 and json.loads(body)["older_toolchain"] is True and h["ETag"].endswith('-old-w"')


def test_watching_a_waveform_writes_nothing(env):
    lib, rc, base = env
    rc.get_or_render("a", 1)
    root = lib.data
    files, rows = tree(root), tables(rc.conn)
    for _ in range(3):
        assert call(base + "/library/songs/a/revisions/1/waveform")[0] == 200
        assert call(base + "/library/songs/a/revisions/7/waveform")[0] == 404
    assert tree(root) == files                                                    # library tree and render cache files: no new file
    assert tables(rc.conn) == rows                                                # no job, activity, queue, revision or clearance row
    # render_cache.last_used_at is deliberately not compared: the preview lookup already touches it


def test_peaks_small_and_empty_files(tmp_path):
    p = tmp_path / "s.wav"
    sf.write(str(p), np.array([[0.0], [1.0], [-1.0]], dtype="float32"), SR, subtype="FLOAT")
    d = waveform.peaks(p, 1000)
    assert d["buckets"] == 3 and d["max"] == [0.0, 1.0, -1.0] and d["min"] == [0.0, 1.0, -1.0]
    sf.write(str(p), np.zeros((0, 1), dtype="float32"), SR)
    assert waveform.peaks(p)["buckets"] == 0


def test_bands_are_six_contiguous_named_ranges():
    assert bands.BAND_NAMES == ("sub", "bass", "low-mid", "mid", "presence", "air")
    assert bands.BANDS[0][1] == 0 and bands.BANDS[-1][2] is None
    for a, b in zip(bands.BANDS, bands.BANDS[1:]):
        assert a[2] == b[1]


def test_peaks_do_not_depend_on_the_block_size(tmp_path, monkeypatch):
    # the file is read a block at a time: buckets that straddle a block edge must still get the right min/max
    rng = np.random.default_rng(3)
    x = (rng.random((5000, 2)).astype("float32") - 0.5)
    p = tmp_path / "r.wav"
    sf.write(str(p), x, SR, subtype="FLOAT")
    whole = waveform.peaks(p, 37)
    monkeypatch.setattr(waveform, "BLOCK", 101)
    assert waveform.peaks(p, 37) == whole
    edges = np.linspace(0, 5000, 38).astype(int)
    ids = (np.arange(5000) * 37) // 5000
    want = [round(float(x[ids == i].max()), 3) for i in range(37)]
    assert whole["max"] == want
