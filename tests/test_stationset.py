"""The offline set through real ffmpeg. Skipped where ffmpeg is absent (the unit job); runs in the image job."""
import hashlib
import json
import shutil

import numpy as np
import pytest
import soundfile as sf

from dj import checks, stationset
from tests.conftest import IMAGE_ID

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def noise_render(song_dir, out_dir, assets=None):
    """Band-limited noise, normalised to about -16 LUFS and peak under -1 dBFS, 30 s."""
    song = json.loads((song_dir / "song.json").read_text())
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(sum(song["id"].encode()))
    x = rng.standard_normal((30 * 44100, 2))
    k = np.ones(8) / 8
    x = np.stack([np.convolve(x[:, 0], k, "same"), np.convolve(x[:, 1], k, "same")], axis=1)
    x *= 10 ** ((-16.0 - checks.integrated_lufs(x * 0.1, 44100)) / 20) * 0.1
    wav = out_dir / f"{song['id']}.wav"
    sf.write(str(wav), x, 44100, subtype="PCM_16")
    rep = {"song_id": song["id"], "engine": song["engine"], "engine_version": {}, "seed": song["seed"], "pass": True,
           "reason": "ok", "duration_s": 30.0, "loudness_lufs": -16.0, "peak_dbfs": -1.5,
           "sha256": hashlib.sha256(wav.read_bytes()).hexdigest(), "wall_time_s": 0.1}
    (out_dir / f"{song['id']}.render.json").write_text(json.dumps(rep))
    return rep


def test_four_tracks_three_overlaps_through_real_ffmpeg(tmp_path):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    data, out = tmp_path / "d", tmp_path / "out"
    lib = stationset.prepare(data, root / "songs", Path("/x"), render_fn=noise_render, image_id=IMAGE_ID)
    st, sink = stationset.air(lib, data, out, 4, Path("/x"), render_fn=noise_render, image_id=IMAGE_ID)
    wav = out / "set.wav"
    stationset.decode(out / "hls" / "live.m3u8", wav, sink.ffmpeg)
    rep = stationset.analyse(st, sink, wav)
    assert len(rep["tracks"]) == 4 and len(rep["overlaps"]) == 3
    assert abs(rep["planned_s"] - (4 * 30 - 3 * 8)) < 0.01
    bad = {k: v for k, v in rep.items() if k.endswith("_ok") and not v}
    assert rep["ok"], (bad, {k: rep[k] for k in ("planned_s", "decoded_s", "audio_alignment_s", "pdt_vs_extinf_dev_s")}, rep["stats"])


def test_live_pacer_serves_playlist_segment_and_now_playing(tmp_path):
    import threading
    import time
    import urllib.request
    from http.server import ThreadingHTTPServer
    from pathlib import Path

    from container import server as srv
    from dj import hls, station, stationdb

    root = Path(__file__).resolve().parent.parent
    data = tmp_path / "d"
    srv.init_state(data)
    lib = stationset.prepare(data, root / "songs", Path("/x"), render_fn=noise_render, image_id=IMAGE_ID)
    from dj import rendercache
    conn = stationdb.open_db(data / "station.db")
    rc = rendercache.RenderCache(conn, lib, image_id=IMAGE_ID, render_fn=noise_render)
    st = station.Station(lib, conn, hls.Hls(data / "hls"), rc=rc)
    srv.STATE["station"] = st
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
    st.start()
    try:
        pl = None
        for _ in range(40):
            try:
                pl = urllib.request.urlopen(base + "/live.m3u8")
                break
            except Exception:
                time.sleep(0.5)
        assert pl is not None and pl.headers["Content-Type"] == "application/vnd.apple.mpegurl"
        assert pl.headers["Cache-Control"] == "no-cache"
        text = pl.read().decode()
        assert "#EXT-X-PROGRAM-DATE-TIME" in text and "segment?n=0" in text and ".ts" not in text
        seg = urllib.request.urlopen(base + "/segment?n=0")
        body = seg.read()
        assert seg.headers["Content-Type"] == "video/mp2t" and int(seg.headers["Content-Length"]) == len(body) > 1000
        head = urllib.request.urlopen(urllib.request.Request(base + "/segment?n=0", method="HEAD"))
        assert head.status == 200 and head.read() == b"" and int(head.headers["Content-Length"]) == len(body)
        try:
            urllib.request.urlopen(base + "/segment?n=99999")
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 404
        np_ = json.loads(urllib.request.urlopen(base + "/now-playing").read())
        assert np_["clock"] == "program-date-time" and not np_["standby"] and np_["entries"][0]["start"]
        s = json.loads(urllib.request.urlopen(base + "/station").read())
        assert s["state"] == "on_air" and s["current"]["source"] == "fallback" and s["rotation_size"] == 4
        assert json.loads(urllib.request.urlopen(base + "/station/check").read())["ok"]
    finally:
        st.stop()
        httpd.shutdown()
