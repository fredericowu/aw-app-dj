"""Python engine basses: sub sine, rolling saw bass with a filter envelope (Pedalboard LadderFilter), and an 808 with
a pitch slide between notes. Run: song.py --out raw.wav --soundfont SF2 --seed N
"""
import argparse

import numpy as np
import soundfile as sf
from pedalboard import Distortion, LadderFilter, Pedalboard

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True); ap.add_argument("--soundfont"); ap.add_argument("--seed", type=int, default=1)
a = ap.parse_args()
SR, BPM = 44100, 120
STEP = 60 / BPM / 4


def mtof(m):
    return 440 * 2 ** ((m - 69) / 12)


def osc(freqs, kind):
    ph = 2 * np.pi * np.cumsum(freqs) / SR
    if kind == "sine":
        return np.sin(ph)
    return 2 * ((ph / (2 * np.pi)) % 1.0) - 1                 # naive saw: fine below ~200 Hz once low-passed


def notes_to_freq(seq, glide=0.0):
    """seq: list of (start_step, length_steps, midi). Returns per-sample frequency and an amp envelope (0 between notes).
    glide > 0 slides pitch from the previous note over `glide` seconds (portamento)."""
    n = int((max(s + l for s, l, _ in seq) * STEP + 0.5) * SR)
    f, env, prev = np.zeros(n), np.zeros(n), None
    for s, l, m in seq:
        i0, i1 = int(s * STEP * SR), int((s + l) * STEP * SR)
        target = mtof(m); x = np.arange(i1 - i0) / SR
        start = mtof(prev) if (prev is not None and glide) else target
        f[i0:i1] = target + (start - target) * np.exp(-x / max(glide, 1e-4))
        env[i0:i1] = np.minimum(1, x / 0.004) * np.minimum(1, (i1 - i0 - np.arange(i1 - i0)) / (0.01 * SR))
        prev = m
    f[f == 0] = 1.0
    return f, env


# Sub: one held root per bar (A1 F1 C2 G1).
sub_f, sub_e = notes_to_freq([(b * 16, 16, m) for b, m in enumerate([33, 29, 36, 31])])
sub = osc(sub_f, "sine") * sub_e * 0.7
# Rolling bass: off-beat 16ths, octave jump on step 4, a ladder filter per note via a fast envelope trick.
roll_seq = [(b * 16 + s, 1, m + (12 if s % 8 == 3 else 0)) for b, m in enumerate([33, 33, 29, 29])
            for s in range(16) if s % 4 != 0]
rf, re = notes_to_freq(roll_seq)
roll = Pedalboard([LadderFilter(mode=LadderFilter.Mode.LPF24, cutoff_hz=420, resonance=0.45, drive=1.5)])(
    (osc(rf, "saw") * re * 0.5).astype(np.float32), SR)
# 808 with slides: long notes, glide 60 ms, saturation.
b8f, b8e = notes_to_freq([(0, 6, 33), (6, 4, 36), (10, 6, 28), (16, 6, 33), (22, 4, 40), (26, 6, 31)], glide=0.06)
b808 = Pedalboard([Distortion(drive_db=10)])((osc(b8f, "sine") * b8e * 0.5).astype(np.float32), SR)

n = max(len(sub) // 2 + len(roll), len(sub) + len(b808))
mix = np.zeros(n)
mix[:len(sub)] += sub                     # bars 1-4 sub
mix[len(sub) // 2:len(sub) // 2 + len(roll)] += roll * 0.8      # rolling bass enters halfway
mix[len(sub):len(sub) + len(b808)] += b808 * 0.6                 # then the 808 phrase
mix /= np.max(np.abs(mix)) / 0.8
sf.write(a.out, np.stack([mix, mix], 1), SR, subtype="FLOAT")
