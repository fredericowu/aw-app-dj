"""The render contract with a stand-in engine: outputs, exit codes, no stale file on failure."""
import json

import numpy as np
import soundfile as sf

from dj import engines, render
from tests.test_checks import SR, music


def make_song(tmp_path, engine="fake", song_id="t1"):
    d = tmp_path / "songs" / song_id
    d.mkdir(parents=True)
    (d / "song.json").write_text(json.dumps({"id": song_id, "title": "T", "engine": engine, "entry": "x", "seed": 1,
                                             "cleared_for_broadcast": False}))
    (d / "x").write_text("")
    return d


def test_pass_writes_wav_and_report(tmp_path, monkeypatch):
    def fake(song, song_dir, work, assets):
        p = work / "raw.wav"
        sf.write(p, music(60.0, -9), SR, subtype="FLOAT")
        return p
    monkeypatch.setitem(engines.ENGINES, "fake", fake)
    d, out = make_song(tmp_path), tmp_path / "out"
    assert render.main([str(d), str(out)]) == 0
    rep = json.loads((out / "t1.render.json").read_text())
    assert rep["pass"] and rep["sample_rate"] == 44100 and rep["channels"] == 2 and len(rep["sha256"]) == 64
    info = sf.info(out / "t1.wav")
    assert (info.samplerate, info.channels, info.subtype) == (44100, 2, "PCM_16")


def test_failed_check_exits_1_and_leaves_no_wav(tmp_path, monkeypatch):
    def fake(song, song_dir, work, assets):
        p = work / "raw.wav"
        sf.write(p, music(30.0, -9), SR, subtype="FLOAT")   # too short
        return p
    monkeypatch.setitem(engines.ENGINES, "fake", fake)
    d, out = make_song(tmp_path), tmp_path / "out"
    out.mkdir()
    (out / "t1.wav").write_bytes(b"stale")
    assert render.main([str(d), str(out)]) == 1
    assert not (out / "t1.wav").exists()
    assert "duration" in json.loads((out / "t1.render.json").read_text())["reason"]


def test_engine_error_exits_1(tmp_path, monkeypatch):
    def boom(song, song_dir, work, assets):
        raise engines.EngineError("engine logged an error")
    monkeypatch.setitem(engines.ENGINES, "fake", boom)
    d, out = make_song(tmp_path), tmp_path / "out"
    assert render.main([str(d), str(out)]) == 1
    assert json.loads((out / "t1.render.json").read_text())["reason"] == "engine logged an error"


def test_malformed_song_exits_2(tmp_path):
    d = tmp_path / "bad"
    d.mkdir()
    (d / "song.json").write_text("{}")
    assert render.main([str(d), str(tmp_path / "o")]) == 2


def test_child_env_has_no_caller_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_TOKEN", "x")
    assert "SECRET_TOKEN" not in engines.child_env(tmp_path)
