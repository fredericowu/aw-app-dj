"""Metrics of the reverse-engineering analysis (card 4415bf3b): pure functions."""
from dj.reverse import metrics as m

REF = [{"onset_s": 1.0, "pitch": 60}, {"onset_s": 2.0, "pitch": 62}, {"onset_s": 3.0, "pitch": 64}]


def test_note_prf_onset_window_and_exact_pitch():
    est = [{"onset_s": 1.05, "pitch": 60}, {"onset_s": 2.2, "pitch": 62}, {"onset_s": 3.0, "pitch": 76}, {"onset_s": 9.0, "pitch": 1}]
    r = m.note_prf(REF, est, 0.125)
    assert r["matched"] == 1 and r["precision"] == 0.25 and r["recall"] == round(1 / 3, 4)
    assert m.note_prf(REF, est, 0.125, pitch_class=True)["matched"] == 2         # 76 is 64 an octave up


def test_note_prf_is_one_to_one():
    est = [{"onset_s": 1.0, "pitch": 60}, {"onset_s": 1.01, "pitch": 60}]
    assert m.note_prf(REF[:1], est, 0.1)["matched"] == 1 and m.note_prf(REF[:1], est, 0.1)["precision"] == 0.5
    assert m.note_prf([], [], 0.1)["f1"] == 0.0


def test_root_accuracy_skips_unplayed_beats_and_octaves():
    assert m.root_accuracy([9, None, 7, 5], [9, 3, 19, 0]) == round(2 / 3, 4)


def test_tempo_and_key():
    assert m.tempo_ok(120, 121.9) and not m.tempo_ok(120, 122.1) and not m.tempo_ok(140, 70.0) and not m.tempo_ok(120, None)
    assert m.key_ok({"tonic": "F#", "mode": "minor"}, "F# minor") and not m.key_ok({"tonic": "F#", "mode": "minor"}, "A major")
    assert m.key_ok({"tonic": "A#", "mode": "major"}, "A# major") and not m.key_ok({"tonic": "A", "mode": "minor"}, "A major")


def test_sections_within_one_bar():
    r = m.sections_ok([0, 4, 12, 20], [0, 5, 12, 22])
    assert r["recall"] == round(2 / 3, 4) and not r["all_found"] and r["precision"] == round(2 / 3, 4)
    assert m.sections_ok([0, 4], [0, 3])["all_found"]


def test_committed_truth_tables_are_consistent():
    import json
    import pathlib
    d = pathlib.Path(__file__).parent / "fixtures" / "reverse"
    for sid in ("dotted-lanterns", "fx-amber-steps", "fx-slow-tide", "fx-hard-bloom", "fx-glass-orchard"):
        t = json.loads((d / f"{sid}.truth.json").read_text())
        assert len(t["chord_roots"]) == t["n_bars"] and len(t["bass_roots"]) == 4 * t["n_bars"]
        assert t["sections"][0]["start_bar"] == 0 and t["melody"] and t["bpm"] and t["key"]["tonic"]
