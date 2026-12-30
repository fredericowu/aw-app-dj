"""A band-mute revision whose normalised peaks land over the ceiling is limited, not cut (card 4455bf3b, QA on v0.48.0): the cut would
leave loudness out of tolerance (-20.7 LUFS on a Sonic Pi song that was all bass). A song without the block keeps the one-shot retry."""
import json

import numpy as np
import pytest
import soundfile as sf

from dj import checks, engines, peaklimit, render
from tests.test_checks import SR

pytest.importorskip("scipy")


def residue(seconds=62.0, click=1.0):
    """What is left of a bass-heavy song once its bass is muted: a quiet bed and sparse sharp clicks (crest about 25 dB)."""
    rng = np.random.default_rng(3)
    n = int(seconds * SR)
    x = 0.02 * rng.standard_normal((n, 2))
    env = np.exp(-np.arange(int(0.004 * SR)) / (0.0006 * SR))
    for at in range(SR, n - len(env), SR // 2):
        x[at:at + len(env)] += click * env[:, None] * rng.choice([-1.0, 1.0])
    return x


def run(tmp_path, monkeypatch, x, text):
    song = tmp_path / "song"
    song.mkdir()
    (song / "song.json").write_text(json.dumps({"id": "t", "title": "T", "engine": "python", "entry": "t.py", "seed": 1}))
    (song / "t.py").write_text(text)

    def fake(song_, staged, work, assets):
        out = work / "raw.wav"
        sf.write(str(out), x, SR, subtype="FLOAT")
        return out

    monkeypatch.setitem(engines.ENGINES, "python", fake)
    return render.render(song, tmp_path / "out"), tmp_path / "out" / "t.wav"


def test_the_fixture_really_does_not_fit_without_limiting():
    x = residue()
    g = checks.normalise_gain_db(x, SR)
    assert checks.to_db(float(np.max(np.abs(x))) * 10 ** (g / 20)) > checks.PEAK_CEILING_DBFS + 6


def test_marked_revision_passes_both_gates(tmp_path, monkeypatch):
    rep, wav = run(tmp_path, monkeypatch, residue(), "# dj-band-mute: bass\n")
    assert rep["pass"] and rep["reason"] == "ok" and wav.is_file()
    assert abs(rep["loudness_lufs"] - checks.TARGET_LUFS) <= checks.LUFS_TOLERANCE
    assert rep["peak_dbfs"] <= checks.PEAK_CEILING_DBFS
    assert "peak_retry" not in rep and rep["peak_limiter"]["first_peak_dbfs"] > checks.PEAK_CEILING_DBFS
    assert rep["gain_db_applied"] > 0                     # the loudness compensation is reported


def test_unmarked_song_keeps_the_retry_and_still_fails(tmp_path, monkeypatch):
    rep, wav = run(tmp_path, monkeypatch, residue(), "print(1)\n")
    assert not rep["pass"] and not wav.exists() and "peak_limiter" not in rep
    assert "auto-retry cut" in rep["reason"]


def test_limit_never_exceeds_the_ceiling_and_leaves_quiet_audio_alone():
    x = residue() * 4
    y = peaklimit.limit(x, -2.0, SR)
    assert np.max(np.abs(y)) <= 10 ** (-2.0 / 20) + 1e-9
    q = 0.01 * np.ones((SR, 2))
    assert peaklimit.limit(q, -2.0, SR) is q
