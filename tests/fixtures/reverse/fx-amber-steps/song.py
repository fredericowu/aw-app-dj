"""Reverse-engineering ground-truth fixture (card 4415bf3b). Original composition written for tests.

Every table below is the truth the analysis is scored against: `--truth FILE` writes it as JSON.
    python -I song.py --out raw.wav --soundfont GeneralUser-GS.sf2 --seed N [--truth truth.json]
"""
import argparse
import json
import random

import fluidsynth
import numpy as np
import pretty_midi
import soundfile as sf
from pedalboard import Pedalboard, Reverb

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True)
ap.add_argument("--soundfont", required=True)
ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--truth")
args = ap.parse_args()
random.seed(args.seed)

SPEC = {'bass_prog': 33,
 'bpm': 120,
 'comp_prog': 48,
 'id': 'fx-amber-steps',
 'key': {'mode': 'major', 'tonic': 'D'},
 'lead_prog': 24,
 'melody': {'chorus': [[(0, 2, 79), (2, 2, 78), (4, 4, 74), (8, 4, 71), (12, 4, 74)],
                       [(0, 8, 78), (8, 4, 76), (12, 4, 74)], [(0, 4, 76), (4, 4, 73), (8, 4, 76), (12, 4, 81)],
                       [(0, 8, 78), (8, 8, 74)]],
            'intro': [],
            'verse': [[(0, 4, 74), (4, 4, 76), (8, 4, 78), (12, 4, 76)], [(0, 4, 76), (4, 4, 73), (8, 8, 69)],
                      [(0, 4, 71), (4, 4, 74), (8, 4, 78), (12, 4, 74)], [(0, 6, 71), (6, 2, 69), (8, 8, 67)]],
            'verse2': [[(0, 4, 78), (4, 4, 76), (8, 4, 74), (12, 4, 76)], [(0, 4, 73), (4, 4, 76), (8, 8, 81)],
                       [(0, 4, 78), (4, 4, 74), (8, 4, 71), (12, 4, 74)], [(0, 8, 67), (8, 8, 69)]]},
 'prog': {'chorus': [(7, 'maj'), (2, 'maj'), (9, 'maj'), (11, 'min')],
          'intro': [(2, 'maj'), (9, 'maj'), (11, 'min'), (7, 'maj')],
          'outro': [(7, 'maj'), (9, 'maj'), (2, 'maj'), (2, 'maj')],
          'verse': [(2, 'maj'), (9, 'maj'), (11, 'min'), (7, 'maj')],
          'verse2': [(2, 'maj'), (9, 'maj'), (11, 'min'), (7, 'maj')]},
 'sections': [('intro', 4), ('verse', 8), ('chorus', 8), ('verse2', 8), ('outro', 4)]}

SR = 44100
BEAT = 60 / SPEC["bpm"]
STEP, BAR = BEAT / 4, 4 * BEAT
TAIL = 1.5
QUAL = {"maj": (0, 4, 7), "min": (0, 3, 7)}

bars = []                                  # one dict per bar: section, chord (root_pc, quality), melody [(step, dur, pitch)]
for name, n in SPEC["sections"]:
    prog, mel = SPEC["prog"][name], SPEC["melody"].get(name)
    for i in range(n):
        bars.append({"section": name, "chord": prog[i % len(prog)], "rel": i,
                     "mel": (mel[i % len(mel)] if mel else [])})
NBARS = len(bars)

drums = pretty_midi.Instrument(program=0, is_drum=True)
bass = pretty_midi.Instrument(program=SPEC["bass_prog"])
comp = pretty_midi.Instrument(program=SPEC["comp_prog"])
lead = pretty_midi.Instrument(program=SPEC["lead_prog"])
truth_notes, bass_roots, chord_roots = [], [], []


def note(inst, p, t, ln, v):
    inst.notes.append(pretty_midi.Note(int(v), int(p), t, t + ln))


for b, bar in enumerate(bars):
    t0, (root, qual) = b * BAR, bar["chord"]
    chord_roots.append(root)
    full = bar["section"] not in ("intro", "outro") or SPEC.get("drums_everywhere")
    # bass: the chord root on every beat (octave pop on beat 3)
    for beat in range(4):
        p = 36 + (root % 12) + (12 if beat == 2 else 0)
        if p > 47:
            p -= 12
        note(bass, p, t0 + beat * BEAT, BEAT * 0.9, 96)
        bass_roots.append(root % 12)
    # comping: whole-bar triad (or strummed in the hard variant)
    voicing = [60 + ((root + iv - 60) % 12) for iv in QUAL[qual]] if not SPEC.get("comp_high") else \
        [67 + ((root + iv - 67) % 12) for iv in QUAL[qual]]
    for k, p in enumerate(voicing):
        off = k * STEP * 0.5 if SPEC.get("strum") else 0
        note(comp, p, t0 + off, BAR - off - 0.05, 52)
    # drums
    if full:
        for s in (0, 8):
            note(drums, 36, t0 + s * STEP, 0.12, 100)
        for s in (4, 12):
            note(drums, 38, t0 + s * STEP, 0.12, 100)
        for s in range(0, 16, 2):
            note(drums, 42, t0 + s * STEP, 0.05, 70 if s % 4 == 0 else 50)
    # melody
    for s, d, p in bar["mel"]:
        note(lead, p, t0 + s * STEP, d * STEP * 0.92, 100)
        truth_notes.append({"onset_s": round(t0 + s * STEP, 4), "dur_s": round(d * STEP * 0.92, 4), "pitch": int(p)})

TOTAL = int((NBARS * BAR + TAIL) * SR)


def render(inst, gain):
    fs = fluidsynth.Synth(samplerate=float(SR), gain=gain)
    sfid = fs.sfload(args.soundfont)
    if inst.is_drum:
        fs.program_select(9, sfid, 128, 0); ch = 9
    else:
        fs.program_select(0, sfid, 0, inst.program); ch = 0
    ev = []
    for n in inst.notes:
        ev.append((n.start, 1, n.pitch, n.velocity)); ev.append((n.end, 0, n.pitch, 0))
    ev.sort()
    pcm = np.zeros((TOTAL, 2), np.float32); pos = 0
    for t, on, key, v in ev:
        idx = min(int(t * SR), TOTAL)
        if idx > pos:
            pcm[pos:idx] = fs.get_samples(idx - pos).reshape(-1, 2) / 32768.0; pos = idx
        fs.noteon(ch, key, v) if on else fs.noteoff(ch, key)
    if pos < TOTAL:
        pcm[pos:] = fs.get_samples(TOTAL - pos).reshape(-1, 2) / 32768.0
    fs.delete()
    return pcm


mix = np.zeros((TOTAL, 2), np.float32)
for inst, g in ((drums, 2.0), (bass, 3.0), (comp, SPEC.get("comp_gain", 2.0)), (lead, 2.6)):
    if inst.notes:
        mix += render(inst, g)
if SPEC.get("reverb"):
    mix = Pedalboard([Reverb(room_size=SPEC["reverb"], wet_level=0.33, dry_level=0.7)])(mix.T, SR).T
peak = float(np.abs(mix).max()) or 1.0
mix = mix / peak * 0.5
fade = int(1.2 * SR)
mix[-fade:] *= np.linspace(1, 0, fade)[:, None]
sf.write(args.out, mix, SR, subtype="FLOAT")

if args.truth:
    starts, b = [], 0
    for name, n in SPEC["sections"]:
        starts.append({"name": name, "start_bar": b}); b += n
    json.dump({"id": SPEC["id"], "bpm": SPEC["bpm"], "key": SPEC["key"], "n_bars": NBARS, "sections": starts,
               "chord_roots": chord_roots, "bass_roots": bass_roots, "melody": truth_notes}, open(args.truth, "w"))
print(f"wrote {args.out}")
