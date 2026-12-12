"""Python engine FX: noise riser (rising band-pass + volume), impact (sub drop + noise), sidechain ducking (gain
envelope keyed to the kick grid), room vs plate-ish reverb, tempo-synced ping-pong delay.
Run: song.py --out raw.wav --soundfont SF2 --seed N
"""
import argparse

import numpy as np
import soundfile as sf
from pedalboard import Delay, Limiter, Pedalboard, Reverb
from scipy.signal import butter, sosfilt

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True); ap.add_argument("--soundfont"); ap.add_argument("--seed", type=int, default=1)
a = ap.parse_args()
rng = np.random.default_rng(a.seed)
SR, BPM = 44100, 120
BEAT = 60 / BPM
x = np.arange(int(16 * BEAT * SR)) / SR                 # 4 bars

# A sustained saw chord to process.
pad = sum(2 * ((440 * 2 ** ((m - 69) / 12) * x) % 1) - 1 for m in (45, 52, 57, 60)) * 0.08
kick_t = np.arange(0, 8 * BEAT, BEAT)                    # kicks on every beat of bars 1-2


def sidechain(sig, hits, depth=0.8, attack=0.005, release=0.18):
    """Duck `sig` after every hit time: gain drops by `depth` then recovers exponentially over `release` s."""
    g = np.ones(len(sig))
    for h in hits:
        i = int(h * SR); seg = np.arange(len(sig) - i) / SR
        g[i:] = np.minimum(g[i:], 1 - depth * np.where(seg < attack, seg / attack, np.exp(-(seg - attack) / (release / 4))))
    return sig * g


def kick():
    t = np.arange(int(0.35 * SR)) / SR
    return np.sin(2 * np.pi * np.cumsum(50 + 100 * np.exp(-t / 0.03)) / SR) * np.exp(-t / 0.12)


mix = np.zeros(len(x))
mix += sidechain(pad, kick_t) * (x < 8 * BEAT)                                     # bars 1-2: pumping pad
for h in kick_t:
    i = int(h * SR); k = kick(); mix[i:i + len(k)] += k * 0.8

# Riser over bar 3: white noise through a band-pass whose centre rises 300 Hz -> 8 kHz, squared volume ramp.
r0, r1 = int(8 * BEAT * SR), int(12 * BEAT * SR)
noise = rng.standard_normal(r1 - r0); riser = np.zeros_like(noise); blk = 2048
for j in range(0, len(noise), blk):
    fc = 300 * (8000 / 300) ** (j / len(noise))
    riser[j:j + blk] = sosfilt(butter(2, [fc * 0.7, min(fc * 1.4, 20000)], btype="bandpass", fs=SR, output="sos"), noise[j:j + blk])
mix[r0:r1] += riser * np.linspace(0, 1, len(riser)) ** 2 * 0.6

# Impact at bar 4: a sine dropping 120 -> 35 Hz + a short noise crack, into a big reverb.
t = np.arange(int(2 * SR)) / SR
imp = np.sin(2 * np.pi * np.cumsum(35 + 85 * np.exp(-t / 0.15)) / SR) * np.exp(-t / 0.6)
imp[:2000] += rng.standard_normal(2000) * np.exp(-np.arange(2000) / 300) * 0.6
mix[r1:r1 + len(imp)] += imp[:len(mix) - r1]

# Dotted-8th delay on a stab in bar 4, then room vs plate-ish reverb as two sends.
stab = np.zeros(len(x)); st = r1 + int(BEAT * SR); n = int(0.15 * SR)
stab[st:st + n] = pad[st:st + n] * np.exp(-np.arange(n) / (0.04 * SR)) * 3
delay = Pedalboard([Delay(delay_seconds=0.75 * BEAT, feedback=0.4, mix=1.0)])(stab.astype(np.float32), SR)
room = Pedalboard([Reverb(room_size=0.3, damping=0.6, wet_level=1.0, dry_level=0.0)])
plate = Pedalboard([Reverb(room_size=0.9, damping=0.2, wet_level=1.0, dry_level=0.0, width=1.0)])
st2 = np.stack([mix + stab, mix + stab]).astype(np.float32)
imp_track = np.zeros(len(x)); imp_track[r1:] = imp[:len(x) - r1]
plate_send = plate(np.stack([imp_track, imp_track]).astype(np.float32), SR)       # only the impact gets the long plate
out = st2 + 0.4 * np.stack([delay, delay]) + 0.15 * room(st2, SR) + 0.2 * plate_send
out = Pedalboard([Limiter(threshold_db=-3)])(out.astype(np.float32), SR)        # render.py normalises loudness after
sf.write(a.out, out.T, SR, subtype="FLOAT")
