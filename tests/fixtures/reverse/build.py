"""Writes the three fixture song dirs (song.py = SPEC + _template.py, song.json). Run: python tests/fixtures/reverse/build.py"""
import json
import pathlib
import pprint

HERE = pathlib.Path(__file__).parent
TEMPLATE = (HERE / "_template.py").read_text()
D, A, B, G, E, Fs, Bb, Eb, F, C, Cs = 2, 9, 11, 7, 4, 6, 10, 3, 5, 0, 1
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
    # 104 BPM, E major, 28 bars (65 s). Section changes are plain to hear: the intro and outro have no drums and no lead,
    # the A section adds drums and the lead, the B section moves the lead up an octave over a new chord order.
    "fx-glass-orchard": dict(
        id="fx-glass-orchard", bpm=104, key={"tonic": "E", "mode": "major"}, bass_prog=34, comp_prog=88, lead_prog=11,
        sections=[("intro", 6), ("a", 8), ("b", 8), ("outro", 6)],
        prog={"intro": [(E, M), (B, M), (Cs, m), (A, M)], "a": [(E, M), (B, M), (Cs, m), (A, M)],
              "b": [(A, M), (B, M), (E, M), (E, M)], "outro": [(A, M), (B, M), (E, M), (E, M)]},
        melody={"a": [bar((0, 4, 76), (4, 4, 80), (8, 4, 83), (12, 4, 80)), bar((0, 6, 78), (6, 2, 76), (8, 8, 83)),
                      bar((0, 4, 77), (4, 4, 80), (8, 4, 85), (12, 4, 80)), bar((0, 8, 81), (8, 4, 80), (12, 4, 78))],
                "b": [bar((0, 4, 88), (4, 4, 92), (8, 8, 95)), bar((0, 4, 90), (4, 4, 87), (8, 8, 83)),
                      bar((0, 6, 92), (6, 2, 88), (8, 4, 83), (12, 4, 88)), bar((0, 12, 88), (12, 4, 83))]}),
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
    tgt = {"fx-amber-steps": 64, "fx-slow-tide": 74, "fx-hard-bloom": 69, "fx-glass-orchard": 65}[sid]
    (d / "song.json").write_text(json.dumps({"id": sid, "title": sid, "engine": "python", "entry": "song.py", "params": {},
                                             "seed": 1, "target_duration_s": tgt, "bpm": spec["bpm"],
                                             "key": f'{spec["key"]["tonic"]} {spec["key"]["mode"]}',
                                             "provenance": {"kind": "original"}}, indent=2) + "\n")


def truth_of(spec: dict) -> dict:
    """The truth table song.py writes with --truth, computed from the SPEC alone (no audio), so it can be regenerated without fluidsynth."""
    beat = 60 / spec["bpm"]
    step, bar_s = beat / 4, 4 * beat
    starts, chords, bass, mel, b = [], [], [], [], 0
    for name, n in spec["sections"]:
        starts.append({"name": name, "start_bar": b})
        prog, m_ = spec["prog"][name], spec["melody"].get(name)
        for i in range(n):
            root = prog[i % len(prog)][0]
            chords.append(root)
            bass += [root % 12] * 4
            for s, d, p in (m_[i % len(m_)] if m_ else []):
                mel.append({"onset_s": round((b + i) * bar_s + s * step, 4), "dur_s": round(d * step * 0.92, 4), "pitch": int(p)})
        b += n
    return {"id": spec["id"], "bpm": spec["bpm"], "key": spec["key"], "n_bars": b, "sections": starts,
            "chord_roots": chords, "bass_roots": bass, "melody": mel}


if __name__ == "__main__":
    for sid in ("fx-slow-tide", "fx-amber-steps", "fx-hard-bloom"):       # self-check against the committed tables
        assert truth_of(SPECS[sid]) == json.loads((HERE / f"{sid}.truth.json").read_text()), sid
    (HERE / "fx-glass-orchard.truth.json").write_text(json.dumps(truth_of(SPECS["fx-glass-orchard"])))
