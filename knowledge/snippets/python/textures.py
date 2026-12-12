"""Python engine textures: vinyl crackle + hiss, tape wow/flutter (modulated delay line), bit-crush (Pedalboard
Bitcrush + sample-rate hold), rain bed. Applied to a soft chord so the effect is audible.
Run: song.py --out raw.wav --soundfont SF2 --seed N
"""
import argparse

import numpy as np
import soundfile as sf
from pedalboard import Bitcrush, HighpassFilter, LowpassFilter, Pedalboard, Reverb

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True); ap.add_argument("--soundfont"); ap.add_argument("--seed", type=int, default=1)
a = ap.parse_args()
rng = np.random.default_rng(a.seed)
SR, DUR = 44100, 12.0
x = np.arange(int(DUR * SR)) / SR

chord = sum(np.sin(2 * np.pi * 440 * 2 ** ((m - 69) / 12) * x) for m in (57, 60, 64, 67)) * 0.12 * np.minimum(1, x / 0.3)


def wow_flutter(sig, wow_hz=0.5, wow_ms=2.5, flutter_hz=7.0, flutter_ms=0.25):
    """Tape wow (slow) + flutter (fast): read the signal through a delay whose length is modulated."""
    d = (5 + wow_ms * np.sin(2 * np.pi * wow_hz * x) + flutter_ms * np.sin(2 * np.pi * flutter_hz * x)) / 1000 * SR
    idx = np.clip(np.arange(len(sig)) - d, 0, len(sig) - 1)
    i0 = idx.astype(int); fr = idx - i0
    return sig[i0] * (1 - fr) + sig[np.minimum(i0 + 1, len(sig) - 1)] * fr


def crackle(density=8.0):
    """Sparse random clicks (density per second), each a tiny decaying burst, plus a low hiss floor."""
    out = rng.standard_normal(len(x)) * 0.004
    for p in rng.integers(0, len(x) - 200, int(density * DUR)):
        out[p:p + 200] += rng.standard_normal(200) * np.exp(-np.arange(200) / 25) * rng.uniform(0.05, 0.3)
    return Pedalboard([HighpassFilter(cutoff_frequency_hz=1000)])(out.astype(np.float32), SR)


def hold(sig, factor=4):
    """Sample-rate reduction: hold every `factor`-th sample (aliasing grit)."""
    return np.repeat(sig[::factor], factor)[:len(sig)]


def rain():
    """Brown-ish low bed (integrated white noise) + random high droplets."""
    bed = np.cumsum(rng.standard_normal(len(x))); bed -= np.convolve(bed, np.ones(2000) / 2000, "same")
    bed = bed / np.max(np.abs(bed)) * 0.25
    drops = np.zeros(len(x))
    for p in rng.integers(0, len(x) - 400, int(40 * DUR)):
        drops[p:p + 400] += rng.standard_normal(400) * np.exp(-np.arange(400) / 60) * rng.uniform(0.02, 0.1)
    drops = Pedalboard([HighpassFilter(cutoff_frequency_hz=2500)])(drops.astype(np.float32), SR)
    return Pedalboard([LowpassFilter(cutoff_frequency_hz=6000), Reverb(room_size=0.6, wet_level=0.3)])((bed + drops).astype(np.float32), SR)


q = len(x) // 4
mix = np.zeros(len(x))
mix[:q] = wow_flutter(chord)[:q] + crackle()[:q]                                       # 0-3 s: wow + crackle
crushed = Pedalboard([Bitcrush(bit_depth=6)])(hold(chord, 4).astype(np.float32), SR)   # 3-6 s: crush + hold
mix[q:2 * q] = crushed[q:2 * q] * 0.6
mix[2 * q:] = rain()[2 * q:] + chord[2 * q:] * 0.4                                    # 6-12 s: rain under chord
mix /= np.max(np.abs(mix)) / 0.8
sf.write(a.out, np.stack([mix, mix], 1), SR, subtype="FLOAT")
