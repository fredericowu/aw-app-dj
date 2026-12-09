"""Dotted Lanterns: pretty_midi -> FluidSynth stems -> Pedalboard FX -> raw WAV.

96 BPM, A minor, 24 bars (60 s) plus a short reverb tail. Original composition.
Hook: a dotted 3+3+2 rising chord-tone triplet on vibraphone, restated each bar
on the chord of that bar (Am9 | G6/9 | Fmaj7 | Em7), echoed by a dotted-8th delay.

    python -I song.py --out raw.wav --soundfont GeneralUser-GS.sf2 --seed N
"""
import argparse
import random

import fluidsynth
import numpy as np
import pretty_midi
import soundfile as sf
from pedalboard import (Chorus, Compressor, Delay, Gain, HighpassFilter, Limiter,
                        LowpassFilter, Pedalboard, Reverb)

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True)
ap.add_argument("--soundfont", required=True)
ap.add_argument("--seed", type=int, default=1)
args = ap.parse_args()
random.seed(args.seed)

SR, BPM, SWING = 44100, 96, 0.17
BEAT = 60 / BPM
STEP = BEAT / 4
BAR = 4 * BEAT
TAIL = 1.8

# 24 bars: intro 4 | groove 4 | hook 4 | build 2 | drop 6 | outro 4
SECTIONS = [("intro", 4), ("groove", 4), ("hook", 4), ("build", 2), ("drop", 6), ("outro", 4)]
NBARS = sum(n for _, n in SECTIONS)


def section_of(bar):
    b = 0
    for name, n in SECTIONS:
        if bar < b + n:
            return name, bar - b, n
        b += n


def t_of(bar, step):
    off = SWING * STEP if step % 2 else 0.0
    return bar * BAR + step * STEP + off + random.uniform(-0.003, 0.003)


def vel(base, spread=7):
    return max(1, min(127, int(base + random.randint(-spread, spread))))


# Am9 | G6/9 | Fmaj7 | Em7
CHORDS = [[57, 60, 64, 67, 71], [55, 59, 62, 64, 69], [53, 57, 60, 64, 67], [52, 55, 59, 62, 67]]
ROOTS = [45, 43, 41, 40]
TRIADS = [(69, 72, 76), (67, 71, 74), (65, 69, 72), (64, 67, 71)]   # the hook, one triad per bar

drums = pretty_midi.Instrument(program=0, is_drum=True)
bass = pretty_midi.Instrument(program=33)
keys = pretty_midi.Instrument(program=4)       # electric piano arp
pad = pretty_midi.Instrument(program=89)       # warm pad
vibes = pretty_midi.Instrument(program=11)     # the hook
riser = pretty_midi.Instrument(program=119)    # reverse cymbal


def hit(p, bar, step, v, ln=0.1):
    t = t_of(bar, step)
    drums.notes.append(pretty_midi.Note(vel(v), p, t, t + ln))


for bar in range(NBARS):
    sec, rel, n = section_of(bar)
    chord, root = CHORDS[bar % 4], ROOTS[bar % 4]
    full = sec in ("groove", "hook", "drop")

    # --- drums: garage two-step with swung hats ---
    if full or (sec == "intro" and rel >= 2) or (sec == "build" and rel == 0):
        kicks = [0, 10] + ([6] if rel % 2 else []) + ([14] if sec == "drop" and rel % 2 else [])
        for s in kicks:
            hit(36, bar, s, 108 if s == 0 else 90, 0.15)
        hit(38, bar, 4, 100, 0.2); hit(38, bar, 12, 106, 0.2)
        if random.random() < 0.7:
            hit(38, bar, 15, 34, 0.06)             # ghost snare
        if sec in ("hook", "drop"):
            hit(39, bar, 12, 58, 0.1)              # clap layer
    if sec == "intro":
        for s in range(0, 16, 4):
            hit(37, bar, s, 44 + rel * 4, 0.05)     # rim ticks
    if full or sec in ("intro", "outro"):
        for s in range(16):
            if s % 2 == 0:
                hit(42, bar, s, 78 if s % 4 == 0 else 58, 0.05)
            elif sec in ("hook", "drop") or s in (3, 11):
                if random.random() < 0.7:
                    hit(42, bar, s, 32, 0.04)
        if full and bar % 2 == 1:
            hit(46, bar, 14, 66, 0.2)
    if sec == "build":
        steps = range(0, 16, 2) if rel == 0 else range(0, 16)
        for k, s in enumerate(steps):
            hit(38, bar, s, 50 + int(60 * (k / max(1, len(steps) - 1)) * (0.6 + 0.4 * rel)), 0.06)
        if rel == 1:
            hit(36, bar, 0, 100, 0.15)
    if sec == "drop" and rel == 0:
        hit(49, bar, 0, 100, 1.6)                  # crash on the drop
    if sec == "hook" and rel == 0:
        hit(49, bar, 0, 80, 1.4)
    if sec == "outro" and rel < 2:
        hit(36, bar, 0, 92, 0.15); hit(38, bar, 12, 70, 0.2)

    # --- bass ---
    if full or (sec == "outro" and rel < 2):
        pat = [(0, 3), (3, 3), (7, 2), (10, 4)] if sec != "drop" else [(0, 3), (3, 3), (6, 2), (10, 3), (14, 2)]
        for s, ln in pat:
            p = root + (12 if s in (7, 14) else 0)
            t = t_of(bar, s)
            bass.notes.append(pretty_midi.Note(vel(96), p, t, t + ln * STEP * 0.9))

    # --- pad: whole-bar chords, not in the build's last bar (air before the drop) ---
    if not (sec == "build" and rel == 1):
        for p in chord[1:4]:
            pad.notes.append(pretty_midi.Note(vel(46, 3), p, bar * BAR, (bar + 1) * BAR + 0.12))

    # --- arp: chord tones, eighths in groove, sixteenths in the drop ---
    if sec in ("groove", "hook", "drop", "outro") or (sec == "intro" and rel >= 1):
        stepsize = 1 if sec == "drop" else 2
        seq = [chord[0] + 12, chord[2] + 12, chord[3] + 12, chord[2] + 12]
        for i, s in enumerate(range(0, 16, stepsize)):
            t = t_of(bar, s)
            keys.notes.append(pretty_midi.Note(vel(54 if sec != "drop" else 48, 5), seq[i % 4], t, t + STEP * 1.6))

    # --- hook: dotted 3+3+2 rising triad, then an anticipation of the next chord ---
    if sec in ("hook", "drop") or (sec == "outro" and rel == 0):
        tri = TRIADS[bar % 4]
        lift = 12 if (sec == "drop" and rel >= 3) else 0
        for k, s in enumerate((0, 3, 6)):
            t = t_of(bar, s)
            vibes.notes.append(pretty_midi.Note(vel(92, 5), tri[k] + lift, t, t + STEP * (2.6 if k < 2 else 3.4)))
        nxt = TRIADS[(bar + 1) % 4]
        t = t_of(bar, 14)
        vibes.notes.append(pretty_midi.Note(vel(70, 4), nxt[0] + lift, t, t + STEP * 2))

    # --- riser into the drop ---
    if sec == "build" and rel == 0:
        riser.notes.append(pretty_midi.Note(80, 60, bar * BAR, (bar + 2) * BAR))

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


def fx(pcm, board):
    return board(pcm.T, SR).T


# FluidSynth renders far below full scale by default, so every stem gets a high
# synth gain here and the loudness target is met by the contract's gain stage.
stems = {
    "drums": (drums, 2.2, Pedalboard([HighpassFilter(35), Compressor(-20, 3.5, 8, 90), LowpassFilter(11500),
                                      Reverb(room_size=0.14, wet_level=0.07, dry_level=1)])),
    "bass": (bass, 3.0, Pedalboard([LowpassFilter(650), Compressor(-22, 4, 5, 120)])),
    "keys": (keys, 2.4, Pedalboard([HighpassFilter(200), Chorus(0.35, 4, 8, 0.2, 0.25), LowpassFilter(5200),
                                    Delay(delay_seconds=BEAT * 0.75, feedback=0.3, mix=0.22),
                                    Reverb(room_size=0.5, wet_level=0.22, dry_level=0.8), Gain(-4)])),
    "pad": (pad, 2.4, Pedalboard([HighpassFilter(180), LowpassFilter(3200),
                                  Reverb(room_size=0.85, wet_level=0.38, dry_level=0.6), Gain(-5)])),
    "vibes": (vibes, 2.6, Pedalboard([HighpassFilter(300), Delay(delay_seconds=BEAT * 0.75, feedback=0.42, mix=0.34),
                                      Reverb(room_size=0.6, wet_level=0.28, dry_level=0.75), Gain(-1)])),
    "riser": (riser, 2.0, Pedalboard([HighpassFilter(400), Reverb(room_size=0.7, wet_level=0.3), Gain(-9)])),
}
mix = np.zeros((TOTAL, 2), np.float32)
for name, (inst, g, board) in stems.items():
    if inst.notes:
        mix += fx(render(inst, g), board)

mix = fx(mix, Pedalboard([HighpassFilter(28), LowpassFilter(13500), Compressor(-16, 2.2, 20, 200), Gain(4),
                          Limiter(-1.0, 120)]))
fade = int(1.4 * SR)
mix[-fade:] *= np.linspace(1, 0, fade)[:, None]
sf.write(args.out, mix, SR, subtype="FLOAT")
print(f"wrote {args.out}")
