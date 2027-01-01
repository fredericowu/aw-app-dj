"""Scorecard (dj.scorecard) against synthetic audio: silent, clipped, too quiet, exact loop, normal.
Every fixture is deterministic (seeded), so the same audio must give the same scorecard."""
import functools
import json
import math

import numpy as np
import pytest

from dj import checks, scorecard

SR = 44100
SCALE = [220.0, 246.94, 261.63, 293.66, 329.63, 349.23, 392.0, 440.0, 493.88, 523.25]


def _tone(f, n, amp=1.0, decay=0.0):
    t = np.arange(n) / SR
    return amp * np.sin(2 * math.pi * f * t) * np.exp(-decay * t)


@functools.lru_cache(maxsize=None)
def _normal(seconds, seed):
    x = _build(seconds, seed)
    x.setflags(write=False)
    return x


def normal_track(seconds=150.0, seed=3):
    return _normal(seconds, seed).copy()


def _build(seconds, seed):
    """120 BPM, A minor: kick every beat, offbeat hats (fresh noise each time), an Am chord that enters in the
    build, a bass+lead layer in the drop, and a sparse outro. Sections repeat, the samples do not."""
    rng = np.random.default_rng(seed)
    beat = SR // 2
    bars = int(seconds / 2)
    out = np.zeros(bars * 4 * beat)
    for bar in range(bars):
        frac = bar / bars
        sec = 0 if frac < 0.15 else 1 if frac < 0.35 else 2 if frac < 0.85 else 3
        lvl = [0.25, 0.5, 1.0, 0.3][sec]
        for b in range(4):
            i = (bar * 4 + b) * beat
            out[i:i + beat] += _tone(55, beat, 0.9 * lvl, 6)
            if sec >= 1:
                out[i + beat // 2:i + beat] += rng.standard_normal(beat // 2) * 0.05 * lvl * np.exp(-np.arange(beat // 2) / 2000)
        if sec >= 1:
            i, n = bar * 4 * beat, 4 * beat
            for f in (220.0, 261.63, 329.63):
                out[i:i + n] += _tone(f, n, 0.12 * lvl)
        if sec == 2:
            i, n = bar * 4 * beat, 4 * beat
            out[i:i + n] += _tone(110.0, n, 0.2)
        if sec >= 1:
            i, n = bar * 4 * beat, 4 * beat
            out[i:i + n] += _tone(float(rng.choice(SCALE)), n, 0.1 * lvl, 1.5)     # a different lead note every bar
    out *= np.minimum(1.0, np.minimum(np.arange(len(out)), len(out) - np.arange(len(out))) / (SR * 2.0))
    return np.stack([out, out * 0.97], axis=1)


def pcm_at_target(x, target=checks.TARGET_LUFS):
    g = target - checks.integrated_lufs(x, SR)
    return checks.to_pcm16(x * 10 ** (g / 20))


def card(pcm, **declared):
    return scorecard.analyse(pcm, SR, declared or None)


@functools.lru_cache(maxsize=None)
def normal_card(**declared):
    return card(pcm_at_target(normal_track()), **declared)


def test_normal_track_passes_gates_and_scores_well():
    sc = normal_card(bpm=120, key="A minor")
    assert sc["gates_pass"], sc["gates"]
    assert sc["analyzer_version"] == scorecard.ANALYZER_VERSION
    assert sc["metrics"]["energy_contrast"]["spread_db"] > 3
    assert not sc["metrics"]["exact_loop"]["is_loop"]
    assert sc["style"]["tempo"]["fit"] == 1.0, sc["style"]
    assert sc["style"]["key"]["fit"] in (1.0, 0.5), sc["style"]
    assert sc["score"] >= 60, sc
    assert not [f for f in sc["failing"] if f.startswith("gate:")]


def test_deterministic_same_audio_same_scorecard():
    pcm = pcm_at_target(normal_track())
    a, b = normal_card(bpm=120, key="A minor"), card(pcm.copy(), bpm=120, key="A minor")
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_silent_track_fails_not_silent_and_scores_low():
    pcm = np.zeros((SR * 150, 2), dtype=np.int16)
    sc = scorecard.analyse(pcm, SR, None, stats={"sample_rate": SR, "channels": 2, "duration_s": 150.0, "peak_dbfs": -math.inf,
                                                 "clipped_samples": 0, "loudness_lufs": None, "quiet_windows_s": [0.5]})
    assert not sc["gates_pass"]
    assert "gate:not_silent" in sc["failing"] and "gate:loudness" in sc["failing"]
    assert sc["score"] <= scorecard.SCORE_CAP_ON_GATE_FAIL


def test_clipped_track_fails_peak_gate():
    x = normal_track(130.0)
    pcm = checks.to_pcm16(x / np.abs(x).max() * 3.0)       # driven well past full scale
    sc = card(pcm)
    assert sc["gates"]["peak"]["clipped_samples"] > 0
    assert "gate:peak" in sc["failing"] and not sc["gates_pass"]


def test_too_quiet_track_fails_loudness_gate():
    sc = card(pcm_at_target(normal_track(), target=-30.0))
    assert not sc["gates"]["loudness"]["pass"]
    assert "gate:loudness" in sc["failing"]
    assert sc["gates"]["peak"]["pass"]


def test_exact_loop_is_detected_and_penalised():
    bar = normal_track(4.0)[:SR * 2]
    loop = np.tile(bar, (75, 1))                              # 150 s of the same 2 s bar
    sc = card(pcm_at_target(loop))
    assert sc["metrics"]["exact_loop"]["is_loop"], sc["metrics"]["exact_loop"]
    assert "metric:exact_loop" in sc["failing"]
    good = normal_card()
    assert good["score"] > sc["score"]


def test_dead_air_and_long_tail_gates():
    x = normal_track()
    x[SR * 60:SR * 66] = 0.0                                  # 6 s of nothing mid-song
    x[-SR * 8:] = 0.0                                         # and an 8 s silent tail
    g = card(pcm_at_target(x))["gates"]
    assert not g["no_dead_air"]["pass"] and not g["no_long_tail"]["pass"]


def test_duration_gate_follows_the_render_contract():
    assert normal_card()["gates"]["duration"]["pass"]
    base = {"peak_dbfs": -3.0, "clipped_samples": 0, "loudness_lufs": -16.0}
    for d, ok in ((59.0, False), (60.5, True), (100.0, True), (299.5, True), (301.0, False)):
        g = scorecard._gates({**base, "duration_s": d}, np.full(int(d * 2), -20.0))
        assert g["duration"]["pass"] is ok, d


def test_style_mismatch_is_reported():
    sc = normal_card(bpm=100, key="F# major")    # not 1:1, 2:1, 3:2 or 4:3-related to a 60/120 read of a 120 BPM track
    assert "style:tempo_mismatch" in sc["failing"] and "style:key_mismatch" in sc["failing"]


def test_undeclared_style_is_not_penalised():
    sc = normal_card()
    assert sc["style"]["tempo"]["fit"] is None and sc["style"]["key"]["fit"] is None


@pytest.mark.parametrize("text,want", [("A minor", (9, "minor")), ("F# major", (6, "major")), ("Bb min", (10, "minor")),
                                       ("C", (0, "major")), ("nonsense", None), (None, None)])
def test_parse_key(text, want):
    assert scorecard.parse_key(text) == want


def test_relative_key_is_half_credit_and_wrong_key_none():
    assert scorecard._key_fit("A minor", "C major") == 0.5
    assert scorecard._key_fit("A minor", "A minor") == 1.0
    assert scorecard._key_fit("A minor", "F# major") == 0.0


# -- wiring: the render pipeline computes it, the cache stores it, the render-all backfill recomputes it ------------
def _song_dir(tmp_path, bpm=120, key="A minor"):
    song = tmp_path / "song"
    song.mkdir()
    (song / "song.json").write_text(json.dumps({"id": "t", "title": "T", "engine": "python", "entry": "t.py", "seed": 1,
                                                "bpm": bpm, "key": key}))
    (song / "t.py").write_text("")
    return song


def test_render_stores_the_scorecard_beside_the_audio(tmp_path, monkeypatch):
    import soundfile as sf
    from dj import engines, render
    x = normal_track(130.0)

    def fake(song_, staged, work, assets):
        out = work / "raw.wav"
        sf.write(str(out), x, SR, subtype="FLOAT")
        return out

    monkeypatch.setitem(engines.ENGINES, "python", fake)
    rep = render.render(_song_dir(tmp_path), tmp_path / "out")
    assert rep["pass"], rep["reason"]
    stored = json.loads((tmp_path / "out" / "t.render.json").read_text())["scorecard"]
    assert stored == rep["scorecard"] and stored["analyzer_version"] == scorecard.ANALYZER_VERSION
    pcm, sr = __import__("soundfile").read(str(tmp_path / "out" / "t.wav"), dtype="int16", always_2d=True)
    again = scorecard.analyse(pcm, sr, {"bpm": 120, "key": "A minor"})       # from the published file: identical
    assert json.dumps(again, sort_keys=True) == json.dumps(stored, sort_keys=True)


def test_rescore_backfills_missing_and_older_scorecards(tmp_path):
    import soundfile as sf
    from dj import library, rendercache, stationdb
    from tests.conftest import AUTHOR, IMAGE_ID, PROV, song_json
    lib = library.Library(tmp_path / "d")
    lib.init()
    rc = rendercache.RenderCache(stationdb.open_db(tmp_path / "d" / "station.db"), lib, image_id=IMAGE_ID,
                                 render_fn=lambda song_dir, out, assets=None: _legacy_render(song_dir, out))
    lib.create_song(song_json("a"), {"song.py": b"print('hi')\n"}, AUTHOR, PROV)
    rc.get_or_render("a", 1)                                                  # a render from before the scorecard existed
    assert rc.outdated_scorecards() == [("a", 1)]
    sc = rc.rescore("a", 1)
    assert sc["analyzer_version"] == scorecard.ANALYZER_VERSION and sc["gates_pass"] is False     # 12 s: duration gate
    assert rc.outdated_scorecards() == []
    assert rc.lookup("a", 1)["report"]["scorecard"] == sc and lib.renders("a", 1)[rc.fingerprint]["scorecard"] == sc
    p = rc.renders / rc.peek("a", 1)["path"] / "a.render.json"                # an older analyzer is recomputed too
    rep = json.loads(p.read_text())
    rep["scorecard"]["analyzer_version"] = scorecard.ANALYZER_VERSION - 1
    p.write_text(json.dumps(rep))
    assert rc.outdated_scorecards() == [("a", 1)]


def _legacy_render(song_dir, out):
    import hashlib
    import soundfile as sf
    song = json.loads((song_dir / "song.json").read_text())
    out.mkdir(parents=True, exist_ok=True)
    wav = out / f"{song['id']}.wav"
    t = np.arange(SR * 12) / SR
    sf.write(str(wav), np.stack([0.1 * np.sin(2 * math.pi * 220 * t)] * 2, axis=1), SR, subtype="PCM_16")
    rep = {"song_id": song["id"], "engine": song["engine"], "seed": song["seed"], "pass": True, "reason": "ok", "duration_s": 12.0,
           "loudness_lufs": -16.0, "peak_dbfs": -3.0, "sha256": hashlib.sha256(wav.read_bytes()).hexdigest()}
    (out / f"{song['id']}.render.json").write_text(json.dumps(rep))
    return rep


def test_duration_bonus_peaks_at_three_minutes_and_fades_out():
    assert scorecard.duration_bonus(180.0) == scorecard.DURATION_BONUS_MAX
    assert scorecard.duration_bonus(120.0) == scorecard.duration_bonus(240.0) == scorecard.DURATION_BONUS_MAX / 2
    assert scorecard.duration_bonus(60.0) == scorecard.duration_bonus(300.0) == 0.0
    assert scorecard.duration_bonus(500.0) == 0.0
    assert scorecard.duration_bonus(180.0) > scorecard.duration_bonus(150.0) > scorecard.duration_bonus(90.0)


def test_scorecard_reports_the_bonus_and_never_exceeds_100():
    sc = normal_card()
    assert sc["duration_bonus"] == scorecard.duration_bonus(sc["gates"]["duration"]["value"])
    assert 0 <= sc["score"] <= 100


def _clicks(bpm, seconds=60.0, dotted=False):
    """Click track at `bpm`. `dotted` swaps the strong beat for a bar-long figure of 3/4-beat hits (a strong lag at
    4/3 of the tempo): the single-lag estimator measured 112 for 84 BPM on it."""
    n = int(seconds * SR)
    out = np.zeros(n)
    rng = np.random.default_rng(5)

    def hit(at, amp):
        i = int(at * SR)
        m = min(int(0.05 * SR), n - i)
        if m > 0:
            out[i:i + m] += rng.standard_normal(m) * amp * np.exp(-np.arange(m) / 400)

    beat = 60.0 / bpm
    for k in range(int(seconds / beat)):
        hit(k * beat, 0.2 if dotted else 0.9 if k % 4 == 0 else 0.6)
    if dotted:        # four 3/4-beat hits per 4-beat bar (3-3-3-3 over 4 beats, then rest)
        for bar in range(int(seconds / (4 * beat))):
            for j in range(4):
                hit(bar * 4 * beat + j * 0.75 * beat, 0.9 if j == 0 else 0.72)
    return out


@pytest.mark.parametrize("bpm", [60, 72, 84, 96, 100, 120, 128, 140, 150, 170])
def test_tempo_of_click_tracks(bpm):
    measured = scorecard._tempo(_clicks(bpm), SR)
    assert abs(measured - bpm) <= 0.02 * bpm or abs(measured - bpm / 2) <= 0.02 * bpm    # an octave down is allowed
    assert scorecard._tempo_fit(measured, bpm) == 1.0


@pytest.mark.parametrize("bpm", [84, 96, 120])
def test_tempo_ignores_dotted_subdivision(bpm):
    measured = scorecard._tempo(_clicks(bpm, dotted=True), SR)
    assert abs(measured - bpm) <= 0.02 * bpm or abs(measured - bpm / 2) <= 0.02 * bpm, measured    # never 4/3 of it


@pytest.mark.parametrize("measured,want,fit", [(84.0, 84, 1.0), (168.0, 84, 1.0), (42.0, 84, 1.0), (126.0, 84, 1.0),
                                               (56.0, 84, 1.0), (112.0, 84, 0.0), (100.0, 84, 0.0)])
def test_tempo_fit_accepts_metrical_ratios(measured, want, fit):
    assert scorecard._tempo_fit(measured, want) == fit


def test_analyzer_version_bumped_so_old_scorecards_are_outdated():
    assert scorecard.ANALYZER_VERSION >= 3 and not scorecard.current({"analyzer_version": 2})


# -- reverse draft regression (card 4485bf3b): a 180 BPM F# major draft measured 60 BPM / D minor ------------------
_PCS = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}


def _key_track(bpm, tonic, mode, seconds=60.0):
    """Bass-heavy i-i-VI-VII (minor) / I-I-V-IV (major) loop: a root bass on every beat, a quiet triad above, a click
    on the beat. The bass sits at 65-125 Hz, where a 4096-point FFT cannot tell the semitones apart."""
    rng = np.random.default_rng(7)
    t0 = _PCS[tonic]
    steps = (0, 0, 8, 10) if mode == "minor" else (0, 0, 7, 5)
    third = 3 if mode == "minor" else 4
    beat = 60.0 / bpm
    n = int(seconds * SR)
    out = np.zeros(n)
    for k in range(int(seconds / beat)):
        i = int(k * beat * SR)
        m = min(int(beat * SR), n - i)
        root = (t0 + steps[(k // 4) % 4]) % 12
        f = 440.0 * 2 ** ((36 + root - 69) / 12)
        out[i:i + m] += _tone(f, m, 0.8, 3)
        for iv in (0, third, 7):
            out[i:i + m] += _tone(440.0 * 2 ** ((60 + (root + iv) % 12 - 69) / 12), m, 0.04, 1)
        c = min(int(0.04 * SR), n - i)
        out[i:i + c] += rng.standard_normal(c) * 0.5 * np.exp(-np.arange(c) / 300)
    return out


# (bpm, tonic, mode): dotted-lanterns, fx-amber-steps, fx-slow-tide, fx-glass-orchard, the fast case and the failing draft
REVERSE_CASES = [(96, "A", "minor"), (120, "D", "major"), (78, "F#", "minor"), (104, "E", "major"), (176, "B", "minor"),
                 (180, "F#", "major")]


@pytest.mark.parametrize("bpm,tonic,mode", REVERSE_CASES)
def test_reverse_fixtures_measure_their_declared_tempo_and_key(bpm, tonic, mode):
    x = _key_track(bpm, tonic, mode)
    assert scorecard._tempo_fit(scorecard._tempo(x, SR), bpm) == 1.0
    assert scorecard._tempo(x, SR) >= 0.98 * bpm, "a steady grid must not collapse onto its 1/3 subharmonic"
    assert scorecard._key(x, SR) == f"{tonic} {mode}"


def test_comb_near_tie_resolves_to_the_higher_multiple(monkeypatch):
    """The comb scores measured on the failing render (60 0.7022, 180 0.6964, 90 0.6813, 120 0.5588)."""
    scores = {60.0: 0.7022, 90.0: 0.6813, 120.0: 0.5588, 180.0: 0.6964}
    assert scorecard._pick_tempo(scores) == 180.0
    monkeypatch.setattr(scorecard, "TEMPO_TIE", 2.0)         # tie-break off: the old strict-'>' behaviour
    assert scorecard._pick_tempo(scores) == 60.0


def test_a_clearly_weaker_multiple_does_not_win():
    assert scorecard._pick_tempo({60.0: 0.70, 120.0: 0.56, 180.0: 0.50}) == 60.0      # half-time feel stays
    assert scorecard._pick_tempo({}) is None


def test_key_needs_the_long_chroma_window(monkeypatch):
    x = _key_track(180, "F#", "major")
    assert scorecard._key(x, SR) == "F# major"
    monkeypatch.setattr(scorecard, "KEY_NFFT", 4096)          # the old resolution
    assert scorecard._key(x, SR) != "F# major"


def test_declared_tempo_read_a_third_off_still_fits():
    assert scorecard._tempo_fit(60.0, 180) == 1.0 and scorecard._tempo_fit(180.0, 60) == 1.0
    assert scorecard._tempo_fit(75.0, 180) == 0.0
