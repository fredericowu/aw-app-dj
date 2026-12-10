"""Peak-ceiling auto-retry in dj.render: one measured retry, the check itself unchanged."""
import json
import numpy as np
import soundfile as sf

from dj import checks, engines, render, renderjobs, stationdb
from tests.test_checks import SR, music


def spiky(spike_db):
    """A 60 s track at about -16 LUFS whose single loudest sample sits at spike_db dBFS."""
    x = music(db=-8)
    x = x * 10 ** (checks.normalise_gain_db(x, SR) / 20)
    x[5000, :] = 10 ** (spike_db / 20)
    return x


def run_render(tmp_path, monkeypatch, x):
    song = tmp_path / "song"
    song.mkdir()
    (song / "song.json").write_text(json.dumps({"id": "t", "title": "T", "engine": "python", "entry": "t.py", "seed": 1}))
    (song / "t.py").write_text("")
    calls = []

    def fake(song_, staged, work, assets):
        calls.append(1)
        out = work / "raw.wav"
        sf.write(str(out), x, SR, subtype="FLOAT")
        return out

    monkeypatch.setitem(engines.ENGINES, "python", fake)
    rep = render.render(song, tmp_path / "out")
    return rep, calls, tmp_path / "out" / "t.wav"


def test_peak_over_ceiling_retries_once_and_passes(tmp_path, monkeypatch):
    rep, calls, wav = run_render(tmp_path, monkeypatch, spiky(-0.45))
    assert len(calls) == 1                          # the engine ran once; the retry is a re-scale, not a re-render
    assert rep["pass"] and rep["reason"] == "ok" and wav.is_file()
    r = rep["peak_retry"]
    assert r["passed"] and r["over_db"] > 0 and r["retry_peak_dbfs"] <= checks.PEAK_CEILING_DBFS
    assert rep["peak_dbfs"] <= checks.PEAK_CEILING_DBFS      # the ceiling was met, not relaxed


def test_second_failure_surfaces_the_error_and_writes_no_wav(tmp_path, monkeypatch):
    # a 0.9 dB overshoot: the cut that fixes the peak pushes loudness out of its 1 LU tolerance, so the retry fails too
    rep, calls, wav = run_render(tmp_path, monkeypatch, spiky(-0.1))
    assert len(calls) == 1 and not rep["pass"] and not wav.exists()
    assert rep["peak_retry"]["passed"] is False
    assert "loudness" in rep["reason"] and "auto-retry cut" in rep["reason"] and "the DJ will revise" in rep["reason"]


def test_ceiling_check_itself_is_unchanged():
    assert checks.PEAK_CEILING_DBFS == -1.0
    why = checks.verdict({**GOOD, "peak_dbfs": -0.448})
    assert any("peak -0.448 dBFS above -1 dBFS ceiling (0.55 dB too loud)" in w for w in why)
    assert checks.verdict({**GOOD, "peak_dbfs": -1.0}) == []


def test_in_range_peak_is_not_retried(tmp_path, monkeypatch):
    rep, _, _ = run_render(tmp_path, monkeypatch, spiky(-3.0))
    assert rep["pass"] and "peak_retry" not in rep


GOOD = {"sample_rate": 44100, "channels": 2, "duration_s": 60.0, "quiet_windows_s": [], "clipped_samples": 0,
        "loudness_lufs": -16.0, "peak_dbfs": -3.0}


def test_job_logs_retry_and_failure_to_the_activity_feed(tmp_path):
    conn = stationdb.open_db(tmp_path / "s.db")
    jobs = renderjobs.RenderJobs(None, tmp_path / "s.db")

    class Cache:
        def __init__(self, got):
            self.got = got

        def get_or_render(self, *a, **k):
            return self.got

    retry = {"first_peak_dbfs": -0.448, "over_db": 0.552, "cut_db": 0.752, "retry_peak_dbfs": -1.2, "passed": True}
    j = jobs.submit("s", 1)
    assert jobs.run_one(Cache({"hit": False, "path": "x", "report": {"pass": True, "peak_retry": retry}}))["state"] == "done"
    jobs.submit("s", 2)
    reason = "peak -0.1 dBFS above -1 dBFS ceiling (0.9 dB too loud); the DJ will revise the mix"
    assert jobs.run_one(Cache({"hit": False, "path": None, "report": {"pass": False, "reason": reason}}))["state"] == "failed"
    jobs.submit("s", 3)
    jobs.run_one(Cache({"hit": True, "path": "x", "report": {"pass": True, "peak_retry": retry}}))   # a cache hit logs nothing
    rows = [dict(r) for r in conn.execute("SELECT kind, revision, detail FROM activity ORDER BY id")]
    assert [(r["kind"], r["revision"]) for r in rows] == [("render_peak_retry", 1), ("render_failed", 2)]
    assert "0.552 dB over" in json.loads(rows[0]["detail"])["text"] and "revise" in json.loads(rows[1]["detail"])["text"]


def test_cut_is_measured_on_the_float_signal_not_the_saturated_pcm(tmp_path, monkeypatch):
    # a +0.5 dBFS float transient saturates in 16-bit; the cut must still reflect the true 1.5 dB overshoot
    rep, _, _ = run_render(tmp_path, monkeypatch, spiky(0.5))
    r = rep["peak_retry"]
    assert abs(r["first_peak_dbfs"] - 0.5) < 0.05 and abs(r["over_db"] - 1.5) < 0.05
    assert r["cut_db"] > 1.5                        # not the ~1.2 dB a saturated measurement would give
    assert r["retry_peak_dbfs"] <= checks.PEAK_CEILING_DBFS


def test_station_render_worker_logs_the_retry(tmp_path):
    from dj import station
    conn = stationdb.open_db(tmp_path / "s.db")
    retry = {"first_peak_dbfs": -0.448, "over_db": 0.552, "cut_db": 0.752, "retry_peak_dbfs": -1.2, "passed": True}

    class Cache:
        def __init__(self, got):
            self.got = got

        def get_or_render(self, *a, **k):
            return self.got

    st = station.Station.__new__(station.Station)
    st._rendering, st._next_refresh = set(), 0.0
    assert st.process_render(conn, Cache({"hit": False, "path": "x", "report": {"pass": True, "peak_retry": retry}}), ("s", 1))
    assert not st.process_render(conn, Cache({"hit": False, "path": None, "report": {
        "pass": False, "peak_retry": {**retry, "passed": False}, "reason": "peak -0.1 dBFS above -1 dBFS ceiling"}}), ("s", 2))
    assert st.process_render(conn, Cache({"hit": True, "path": "x", "report": {"pass": True, "peak_retry": retry}}), ("s", 3))
    rows = [(r["kind"], r["revision"]) for r in conn.execute("SELECT kind, revision FROM activity ORDER BY id")]
    assert rows == [("render_peak_retry", 1), ("render_done", 1), ("render_peak_retry", 2), ("render_failed", 2), ("render_done", 3)]
