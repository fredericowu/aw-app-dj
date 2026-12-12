"""Python engine leads: formant / talk-box lead (saw through parallel vowel band-passes, vowel morphing per note) and a
portamento sine/square lead (G-funk whistle style) with vibrato. Run: song.py --out raw.wav --soundfont SF2 --seed N
"""
import argparse

import numpy as np
import soundfile as sf
from pedalboard import Chorus, Delay, Pedalboard, Reverb
from scipy.signal import butter, sosfilt

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True); ap.add_argument("--soundfont"); ap.add_argument("--seed", type=int, default=1)
a = ap.parse_args()
SR, BEAT = 44100, 0.5
# Formant centre frequencies (Hz) for F1, F2, F3 of sung vowels (approximate adult male values).
VOWELS = {"a": (730, 1090, 2440), "e": (530, 1840, 2480), "i": (270, 2290, 3010), "o": (570, 840, 2410), "u": (300, 870, 2240)}


def mtof(m):
    return 440 * 2 ** ((m - 69) / 12)


def glide_freq(notes, glide):
    """notes: (start_beat, beats, midi). Per-sample frequency with exponential portamento of `glide` seconds."""
    n = int((max(s + d for s, d, _ in notes) * BEAT + 0.5) * SR)
    f, env, prev = np.full(n, 1.0), np.zeros(n), None
    for s, d, m in notes:
        i0, i1 = int(s * BEAT * SR), int((s + d) * BEAT * SR); x = np.arange(i1 - i0) / SR
        tgt = mtof(m); st = mtof(prev) if prev else tgt
        f[i0:i1] = tgt + (st - tgt) * np.exp(-x / glide)
        env[i0:i1] = np.minimum(1, x / 0.01) * np.minimum(1, (i1 - i0 - np.arange(i1 - i0)) / (0.03 * SR))
        prev = m
    return f, env


# Talk-box: bright saw (rich in harmonics), each note's vowel sets three band-passes; sum, then chorus.
notes = [(0, 1, 57), (1, .5, 60), (1.5, 1.5, 64), (3, 1, 62), (4, 1, 57), (5, 1, 55), (6, 2, 57)]
vowel_of = "aeoiaou"
f, env = glide_freq(notes, 0.03)
saw = 2 * ((np.cumsum(f) / SR) % 1) - 1
talk = np.zeros_like(saw)
for (s, d, _), v in zip(notes, vowel_of):
    i0, i1 = int(s * BEAT * SR), int((s + d) * BEAT * SR)
    for fc, g in zip(VOWELS[v], (1.0, 0.6, 0.3)):
        sos = butter(2, [fc * 0.85, fc * 1.15], btype="bandpass", fs=SR, output="sos")
        talk[i0:i1] += sosfilt(sos, saw[i0:i1]) * g
talk *= env
talk = Pedalboard([Chorus(mix=0.3), Reverb(room_size=0.3, wet_level=0.15)])(np.stack([talk, talk]).astype(np.float32), SR)

# Portamento whistle lead: sine + a touch of square, 120 ms glide, 5.5 Hz vibrato that fades in.
wn = [(0, 1.5, 76), (1.5, .5, 74), (2, 2, 72), (4, 1, 69), (5, 1, 72), (6, 2, 74)]
wf, we = glide_freq(wn, 0.12)
x = np.arange(len(wf)) / SR
wf = wf * 2 ** ((0.25 * np.minimum(1, (x % 1.0) / 0.4) * np.sin(2 * np.pi * 5.5 * x)) / 12)
ph = 2 * np.pi * np.cumsum(wf) / SR
lead = (np.sin(ph) + 0.15 * np.sign(np.sin(ph))) * we * 0.5
lead = Pedalboard([Delay(delay_seconds=0.375, feedback=0.35, mix=0.25), Reverb(room_size=0.5, wet_level=0.25)])(
    np.stack([lead, lead]).astype(np.float32), SR)

n = talk.shape[1] + lead.shape[1]
mix = np.zeros((2, n))
mix[:, :talk.shape[1]] += talk
mix[:, talk.shape[1]:] += lead
mix /= np.max(np.abs(mix)) / 0.8
sf.write(a.out, mix.T, SR, subtype="FLOAT")
