"""Writes the three fixture song dirs (song.py = SPEC + _template.py, song.json). Run: python tests/fixtures/reverse/build.py"""
import json
import pathlib
import pprint

HERE = pathlib.Path(__file__).parent
TEMPLATE = (HERE / "_template.py").read_text()
D, A, B, G, E, Fs, Bb, Eb, F, C = 2, 9, 11, 7, 4, 6, 10, 3, 5, 0
M, m = "maj", "min"


def bar(*n):          # n = (step, dur, pitch) triples
    return list(n)


SPECS = {
    # 120 BPM, D major, 32 bars (64 s). Lead: nylon guitar (24), comp: strings (48), bass: finger bass (33).
    "fx-amber-steps": dict(
        id="fx-amber-steps", bpm=120, key={"tonic": "D", "mode": "major"}, bass_prog=33, comp_prog=48, lead_prog=24,
        sections=[("intro", 4), ("verse", 8), ("chorus", 8), ("verse2", 8), ("outro", 4)],
        prog={"intro": [(D, M), (A, M), (B, m), (G, M)], "verse": [(D, M), (A, M), (B, m), (G, M)],
              "chorus": [(G, M), (D, M), (A, M), (B, m)], "verse2": [(D, M), (A, M), (B, m), (G, M)],
              "outro": [(G, M), (A, M), (D, M), (D, M)]},
        melody={"verse": [bar((0, 4, 74), (4, 4, 76), (8, 4, 78), (12, 4, 76)), bar((0, 4, 76), (4, 4, 73), (8, 8, 69)),
                          bar((0, 4, 71), (4, 4, 74), (8, 4, 78), (12, 4, 74)), bar((0, 6, 71), (6, 2, 69), (8, 8, 67))],
                "chorus": [bar((0, 2, 79), (2, 2, 78), (4, 4, 74), (8, 4, 71), (12, 4, 74)), bar((0, 8, 78), (8, 4, 76), (12, 4, 74)),
                           bar((0, 4, 76), (4, 4, 73), (8, 4, 76), (12, 4, 81)), bar((0, 8, 78), (8, 8, 74))],
                "verse2": [bar((0, 4, 78), (4, 4, 76), (8, 4, 74), (12, 4, 76)), bar((0, 4, 73), (4, 4, 76), (8, 8, 81)),
                           bar((0, 4, 78), (4, 4, 74), (8, 4, 71), (12, 4, 74)), bar((0, 8, 67), (8, 8, 69))]}),
    # 78 BPM, F# minor, 24 bars (74 s). Lead: electric piano (4), comp: warm pad (89), bass: fretless (35).
    "fx-slow-tide": dict(
        id="fx-slow-tide", bpm=78, key={"tonic": "F#", "mode": "minor"}, bass_prog=35, comp_prog=89, lead_prog=4,
        sections=[("intro", 4), ("a", 8), ("b", 8), ("outro", 4)],
        prog={"intro": [(Fs, m), (D, M), (A, M), (E, M)], "a": [(Fs, m), (D, M), (A, M), (E, M)],
              "b": [(D, M), (A, M), (E, M), (Fs, m)], "outro": [(Fs, m), (D, M), (Fs, m), (Fs, m)]},
        melody={"a": [bar((0, 6, 81), (6, 2, 80), (8, 8, 78)), bar((0, 4, 78), (4, 4, 81), (8, 8, 86)),
                      bar((0, 6, 85), (6, 2, 81), (8, 8, 78)), bar((0, 8, 76), (8, 4, 80), (12, 4, 83))],
                "b": [bar((0, 4, 86), (4, 4, 85), (8, 8, 81)), bar((0, 4, 85), (4, 4, 81), (8, 8, 78)),
                      bar((0, 6, 80), (6, 2, 81), (8, 8, 83)), bar((0, 12, 81), (12, 4, 78))]}),
    # HARD variant: 140 BPM, Bb major, 40 bars (69 s). Sixteenth-note lead in the same register as a strummed
    # high comp, a lot of reverb, dense hats.
    "fx-hard-bloom": dict(
        id="fx-hard-bloom", bpm=140, key={"tonic": "A#", "mode": "major"}, bass_prog=33, comp_prog=25, lead_prog=4,
        reverb=0.85, strum=True, comp_high=True, comp_gain=3.4, drums_everywhere=True,
        sections=[("intro", 4), ("a", 8), ("b", 8), ("a2", 8), ("b2", 8), ("outro", 4)],
        prog={"intro": [(Bb, M), (G, m), (Eb, M), (F, M)], "a": [(Bb, M), (G, m), (Eb, M), (F, M)],
              "b": [(Eb, M), (F, M), (G, m), (Bb, M)], "a2": [(Bb, M), (G, m), (Eb, M), (F, M)],
              "b2": [(Eb, M), (F, M), (G, m), (Bb, M)], "outro": [(Eb, M), (F, M), (Bb, M), (Bb, M)]},
        melody={"a": [bar((0, 2, 77), (2, 2, 79), (4, 2, 81), (6, 2, 79), (8, 4, 82), (12, 2, 81), (14, 2, 79)),
                      bar((0, 2, 79), (2, 2, 78), (4, 2, 79), (6, 2, 82), (8, 8, 79)),
                      bar((0, 2, 77), (2, 2, 79), (4, 2, 82), (6, 2, 84), (8, 4, 82), (12, 4, 79)),
                      bar((0, 2, 81), (2, 2, 79), (4, 2, 77), (6, 2, 79), (8, 8, 81))],
                "b": [bar((0, 2, 84), (2, 2, 82), (4, 2, 79), (6, 2, 82), (8, 4, 84), (12, 4, 86)),
                      bar((0, 2, 84), (2, 2, 81), (4, 2, 79), (6, 2, 81), (8, 8, 84)),
                      bar((0, 2, 82), (2, 2, 79), (4, 2, 82), (6, 2, 86), (8, 8, 84)),
                      bar((0, 4, 82), (4, 4, 79), (8, 8, 82))]}),
}
SPECS["fx-hard-bloom"]["melody"]["a2"] = SPECS["fx-hard-bloom"]["melody"]["a"]
SPECS["fx-hard-bloom"]["melody"]["b2"] = SPECS["fx-hard-bloom"]["melody"]["b"]
SPECS["fx-amber-steps"]["melody"]["intro"] = []

for sid, spec in SPECS.items():
    d = HERE / sid
    d.mkdir(exist_ok=True)
    (d / "song.py").write_text(TEMPLATE.replace('import argparse', "import argparse", 1).replace(
        '\nSR = 44100', "\nSPEC = " + pprint.pformat(spec, width=118, compact=True) + "\n\nSR = 44100", 1))
    tgt = {"fx-amber-steps": 64, "fx-slow-tide": 74, "fx-hard-bloom": 69}[sid]
    (d / "song.json").write_text(json.dumps({"id": sid, "title": sid, "engine": "python", "entry": "song.py", "params": {},
                                             "seed": 1, "target_duration_s": tgt, "bpm": spec["bpm"],
                                             "key": f'{spec["key"]["tonic"]} {spec["key"]["mode"]}',
                                             "provenance": {"kind": "original"}}, indent=2) + "\n")
