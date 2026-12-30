"""Band mutes against the real engines (card 4455bf3b S3). A fixture song with one tone at the centre of each of the six bands is
rendered by the engine as written and again with bass muted in its source; the engines are the image's own, so each test is skipped
where its engine is not installed (like the other engine tests) and runs in the built image.

The render contract normalises loudness AFTER the engine, so removing a band raises the rest: the levels are compared after the same
gain render.py applies, with the difference between the two gains taken off (the spec's gain_db_applied subtraction)."""
import json
import math
import os
import shutil
import tempfile
from pathlib import Path

import numpy as np
import pytest

from dj import bands, checks, engines, scorecard, visual

sf = pytest.importorskip("soundfile")
pytest.importorskip("scipy")
ASSETS = Path("/opt/dj/assets")
TONES = (30, 122, 354, 1000, 3464, 10000)            # the centres of sub, bass, low-mid, mid, presence, air
SONGS = Path(__file__).resolve().parent.parent / "songs"
NEED_BASS = 18.0                                      # dB the muted band must drop
OTHERS_DB = 2.0                                       # dB the others may move


@pytest.fixture(autouse=True)
def no_sandbox(monkeypatch):
    monkeypatch.setenv("DJ_SANDBOX", "off")           # the image's bubblewrap is its own test; limits (rlimits) still apply


def python_song(seconds, channels=2):
    return f'''import argparse
import numpy as np
import soundfile as sf

ap = argparse.ArgumentParser()
ap.add_argument("--out")
ap.add_argument("--soundfont")
ap.add_argument("--seed")
args = ap.parse_args()
SR, N, TONES = 44100, 44100 * {seconds}, {TONES!r}
mix = np.zeros((N, {channels}), np.float32)
t = np.arange(N, dtype=np.float32) / SR
for f in TONES:
    for c in range({channels}):
        mix[:, c] += (0.05 * np.sin(2 * np.pi * f * t)).astype(np.float32)
sf.write(args.out, mix, SR, subtype="FLOAT")
'''


def csound_song(seconds):
    osc = "\n".join(f"  a{i} oscili 0.05, {f}" for i, f in enumerate(TONES))
    mix = " + ".join(f"a{i}" for i in range(len(TONES)))
    return f'''<CsoundSynthesizer>
<CsOptions>
</CsOptions>
<CsInstruments>
sr = 44100
ksmps = 32
nchnls = 2
0dbfs = 1
instr 1
{osc}
  aL = {mix}
  aR = aL
  outs aL, aR
endin
</CsInstruments>
<CsScore>
i1 0 {seconds}
e
</CsScore>
</CsoundSynthesizer>
'''


def sonicpi_song():
    def note(f):
        return round(69 + 12 * math.log2(f / 440), 3)
    loops = []
    for k, group in enumerate((TONES[:3], TONES[3:])):
        plays = "\n".join(f"  play {note(f)}, attack: 0, sustain: 0.9, release: 0.05, amp: 0.12" for f in group)
        loops.append(f"live_loop :l{k} do\n  use_synth :beep\n{plays}\n  sleep 1\nend\n")
    return "\n".join(loops)


def run(engine, entry, text, seconds=8):
    d = Path(tempfile.mkdtemp(prefix="vis-"))
    try:
        (d / "song").mkdir()
        (d / "song" / entry).write_text(text)
        song = {"id": "t", "engine": engine, "entry": entry, "seed": 1, "params": {"seconds": seconds}}
        work = d / "work"
        work.mkdir()
        raw = engines.ENGINES[engine](song, d / "song", work, ASSETS)
        x, sr = sf.read(raw, dtype="float64", always_2d=True)
        gain = checks.normalise_gain_db(x, sr)
        return x.mean(axis=1) * 10 ** (gain / 20), sr, gain
    finally:
        shutil.rmtree(d, ignore_errors=True)


def band_db(mono, sr):
    p = scorecard._power_frames(mono).sum(axis=0)
    f = np.fft.rfftfreq(scorecard.NFFT, 1 / sr)
    out = {}
    for name, lo, hi in bands.BANDS:
        m = (f >= lo) & (f < (hi if hi else sr)) & (f > 0)
        out[name] = 10 * math.log10(max(p[m].sum(), 1e-30))
    return out


def check_mute(engine, entry, text, seconds=8, muted="bass"):
    a, sr, ga = run(engine, entry, text, seconds)
    b, _, gb = run(engine, entry, visual.transform(engine, entry, text, [muted]), seconds)
    pa, pb = band_db(a, sr), band_db(b, sr)
    diff = {n: (pb[n] - pa[n]) - (gb - ga) for n in pa}                        # level change with the loudness-normalisation change taken off
    assert diff[muted] <= -NEED_BASS, diff
    assert all(abs(diff[n]) <= OTHERS_DB for n in diff if n != muted), diff
    return diff


@pytest.mark.parametrize("muted", bands.BAND_NAMES)
def test_python_mute_is_18_db_down_and_the_rest_within_2(muted):
    check_mute("python", "song.py", python_song(8), muted=muted)


def test_python_300_s_stereo_stays_inside_the_sandbox_memory_limit(monkeypatch):
    """The sandbox gives a render 1 GiB of address space (sandbox.LIMITS mem_mb); sandbox.run applies it even with DJ_SANDBOX=off."""
    from dj import sandbox
    assert sandbox.LIMITS["mem_mb"] == 1024
    text = visual.transform("python", "song.py", python_song(300), ["bass"])
    d = Path(tempfile.mkdtemp(prefix="vis-"))
    try:
        (d / "song").mkdir()
        (d / "song" / "song.py").write_text(text)
        work = d / "work"
        work.mkdir()
        song = {"id": "t", "engine": "python", "entry": "song.py", "seed": 1}
        raw = engines.ENGINES["python"](song, d / "song", work, ASSETS)
        info = sf.info(str(raw))
        assert info.channels == 2 and info.duration == pytest.approx(300, abs=0.01)
    finally:
        shutil.rmtree(d, ignore_errors=True)


@pytest.mark.skipif(shutil.which("csound") is None, reason="csound is not installed")
@pytest.mark.parametrize("muted", bands.BAND_NAMES)
def test_csound_mute(muted):
    check_mute("csound", "s.csd", csound_song(8), muted=muted)


@pytest.mark.skipif(not (shutil.which("scsynth") and shutil.which("ruby") and (ASSETS / "sonicpi" / "compiled" / "sonic-pi-fx_band_eq.scsyndef").is_file()),
                    reason="the sonicpi engine (scsynth, ruby and Sonic Pi's compiled synth defs) is not installed")
@pytest.mark.parametrize("muted", bands.BAND_NAMES)
def test_sonicpi_mute(muted):
    for fx in ("band_eq", "hpf", "lpf"):                       # the image's compiled synth defs carry the three effects the block uses
        assert (ASSETS / "sonicpi" / "compiled" / f"sonic-pi-fx_{fx}.scsyndef").is_file(), fx
    check_mute("sonicpi", "song.rb", sonicpi_song(), muted=muted)


def test_supported_song_count_per_engine_for_the_fixture_set(capsys):
    """The seed songs plus one fixture of each supported engine: how many take a band mute, per engine."""
    rows = []
    for d in sorted(p for p in SONGS.iterdir() if (p / "song.json").is_file()):
        s = json.loads((d / "song.json").read_text())
        rows.append((s["engine"], visual.inspect(s["engine"], s["entry"], (d / s["entry"]).read_text())["supported"]))
    rows += [("python", visual.inspect("python", "song.py", python_song(8))["supported"]),
             ("csound", visual.inspect("csound", "s.csd", csound_song(8))["supported"]),
             ("sonicpi", visual.inspect("sonicpi", "song.rb", sonicpi_song())["supported"])]
    counts = {}
    for e, ok in rows:
        c = counts.setdefault(e, [0, 0])
        c[0] += ok
        c[1] += 1
    with capsys.disabled():
        print("\nsupported songs per engine (supported/total): " + ", ".join(f"{e} {a}/{b}" for e, (a, b) in sorted(counts.items())))
    assert counts["python"][0] >= 2 and counts["csound"][0] >= 2 and counts["sonicpi"][0] >= 2
    assert counts["scsynth"][0] == counts["strudel"][0] == 0


def test_parent_text_is_never_touched_by_a_transform():
    t = python_song(8)
    visual.transform("python", "song.py", t, ["bass"])
    assert t == python_song(8)
