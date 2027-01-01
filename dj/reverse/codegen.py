"""Analysis -> a Python-engine song (pretty_midi + FluidSynth, like the seed songs). Deterministic: the same analysis gives
the same song.py. No LLM, and none of the input audio: the output is code and tables only."""
from __future__ import annotations

import json

NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAX_SONG_S = 280.0          # checks.MAX_DURATION_S is 300 s: leave room for the tail
LEAD_PROG, PAD_PROG, BASS_PROG = 4, 89, 33
MIN_SPREAD_DB = 1.5         # sections closer than this in level stay at one level


def plan(a: dict) -> dict:
    """The tables the song script embeds, cut to the longest song the render contract accepts."""
    beat = 60.0 / a["bpm"]
    bars = min(a["n_bars"], int(MAX_SONG_S // (4 * beat)))
    scale = _scale(a.get("key"))
    mel = []
    for n in a.get("melody", []):
        step = int(round(n["t"] / (beat / 4)))
        bar = (step - int(round(a["downbeat_s"] / (beat / 4)))) // 16
        if 0 <= bar < bars and n["p"] % 12 in scale and 55 <= n["p"] <= 91:
            s = (step - int(round(a["downbeat_s"] / (beat / 4)))) % 16
            mel.append([bar, s, max(1, min(8, int(round(n["d"] / (beat / 4))))), n["p"]])
    sections = [b for b in a["section_starts"] if b < bars]
    return {"bpm": a["bpm"], "bars": bars, "energy": _energy(a.get("bar_energy_db"), sections, bars), "chords": a["chords"][:bars], "chord_roots": a["chord_roots"][:bars],
            "bass": a["bass_roots"][:bars * 4], "sections": sections,
            "drums": a["drums"], "melody": mel, "truncated": a["n_bars"] > bars}


def _energy(bar_db: list | None, sections: list[int], bars: int) -> list[float]:
    """Per-bar level 0..1 that follows the source's section energy: the mean bar level of each section, scaled so the
    quietest section is 0 and the loudest 1. Empty (the song plays at full level, as before) when the analysis has no
    bar levels or the sections do not differ by at least MIN_SPREAD_DB."""
    if not bar_db or bars <= 0:
        return []
    db = [float(x) for x in bar_db[:bars]]
    db += [db[-1]] * (bars - len(db))
    edges = sorted({0, *[b for b in sections if 0 <= b < bars]}) + [bars]
    means = [sum(db[a:b]) / (b - a) for a, b in zip(edges[:-1], edges[1:])]
    lo, hi = min(means), max(means)
    if hi - lo < MIN_SPREAD_DB:
        return []
    out = [0.0] * bars
    for (a, b), m in zip(zip(edges[:-1], edges[1:]), means):
        out[a:b] = [round((m - lo) / (hi - lo), 2)] * (b - a)
    return out


def _scale(key: str | None) -> set[int]:
    if not key:
        return set(range(12))
    tonic, mode = key.split()
    t = NOTES.index(tonic)
    return {(t + i) % 12 for i in ((0, 2, 4, 5, 7, 9, 11) if mode == "major" else (0, 2, 3, 5, 7, 8, 10))}


def song_doc(a: dict, song_id: str, title: str, seed: int) -> dict:
    p = plan(a)
    return {"id": song_id, "title": title[:120], "engine": "python", "entry": "song.py", "params": {}, "seed": seed,
            "target_duration_s": int(p["bars"] * 4 * 60.0 / a["bpm"]) + 2, "bpm": int(round(a["bpm"])), "key": a.get("key")}


def song_source(a: dict) -> str:
    p = plan(a)
    return _TEMPLATE.replace("__PLAN__", json.dumps(p, separators=(",", ":")))


_TEMPLATE = '''"""A structural sketch rebuilt from an analysis of an operator-supplied recording (tempo, key, sections, chord roots,
bass roots, a 16-step drum pattern and a rough low-confidence melody). Code and tables only; no audio from the source.

    python -I song.py --out raw.wav --soundfont GeneralUser-GS.sf2 --seed N
"""
import argparse
import json

import fluidsynth
import numpy as np
import pretty_midi
import soundfile as sf

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True)
ap.add_argument("--soundfont", required=True)
ap.add_argument("--seed", type=int, default=1)
args = ap.parse_args()

PLAN = json.loads(r"""__PLAN__""")
SR, TAIL = 44100, 1.5
BEAT = 60.0 / PLAN["bpm"]
STEP, BAR = BEAT / 4, 4 * BEAT
MINOR = {"m"}
drums = pretty_midi.Instrument(program=0, is_drum=True)
bass = pretty_midi.Instrument(program=33)
pad = pretty_midi.Instrument(program=89)
lead = pretty_midi.Instrument(program=4)


def add(inst, pitch, t, ln, vel):
    inst.notes.append(pretty_midi.Note(int(vel), int(pitch), t, t + ln))


ENERGY = PLAN.get("energy") or []


def gain(b):
    """Velocity scale of bar b: the quietest section plays at 45 % of full velocity, the loudest at 100 %."""
    return 0.45 + 0.55 * ENERGY[b] if b < len(ENERGY) else 1.0


NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
for b in range(PLAN["bars"]):
    t0 = b * BAR
    root = PLAN["chord_roots"][b]
    minor = PLAN["chords"][b].endswith("m")
    for iv in (0, 3 if minor else 4, 7):
        add(pad, 60 + ((root + iv) % 12), t0, BAR - 0.05, 52 * gain(b))
    for k in range(4):
        r = PLAN["bass"][b * 4 + k]
        r = root if r is None else r
        p = 36 + r % 12
        add(bass, p - 12 if p > 47 else p, t0 + k * BEAT, BEAT * 0.9, 96 * gain(b))
    if PLAN["drums"]["bars_on"][b] if b < len(PLAN["drums"]["bars_on"]) else True:
        for name, note, vel, ln in (("kick", 36, 100, 0.12), ("snare", 38, 100, 0.12), ("hat", 42, 64, 0.05)):
            for s in range(16):
                if PLAN["drums"][name][s]:
                    add(drums, note, t0 + s * STEP, ln, vel * gain(b))
for bar, s, d, p in PLAN["melody"]:
    add(lead, p, bar * BAR + s * STEP, d * STEP * 0.92, 72 * gain(bar))

TOTAL = int((PLAN["bars"] * BAR + TAIL) * SR)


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
for inst, g in ((drums, 2.0), (bass, 3.0), (pad, 2.0), (lead, 2.4)):
    if inst.notes:
        mix += render(inst, g)
peak = float(np.abs(mix).max()) or 1.0
mix = mix / peak * 0.5
fade = int(1.2 * SR)
mix[-fade:] *= np.linspace(1, 0, fade)[:, None]
sf.write(args.out, mix, SR, subtype="FLOAT")
print(f"wrote {args.out}")
'''
