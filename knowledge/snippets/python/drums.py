"""Python engine drum kit, pure numpy synthesis: kick (sine sweep + click), 808, clap, snare, closed/open hat,
shaker, rim, conga, laid on a 16-step grid with velocity and swing. Run: song.py --out raw.wav --soundfont SF2 --seed N
"""
import argparse

import numpy as np
import soundfile as sf

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True); ap.add_argument("--soundfont"); ap.add_argument("--seed", type=int, default=1)
a = ap.parse_args()
rng = np.random.default_rng(a.seed)
SR, BPM, SWING = 44100, 120, 0.12          # SWING: fraction of a 16th that odd steps are delayed
STEP = 60 / BPM / 4


def t(n):
    return np.arange(int(n * SR)) / SR


def kick(f0=150, f1=48, dur=0.45, click=0.3):
    x = t(dur)
    f = f1 + (f0 - f1) * np.exp(-x / 0.035)                 # fast exponential pitch drop
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-x / 0.16)
    clk = rng.standard_normal(len(x)) * np.exp(-x / 0.003) * click
    return np.tanh(1.5 * (body + clk))


def k808(freq=55, dur=1.4):
    x = t(dur)
    f = freq * (1 + 0.6 * np.exp(-x / 0.02))
    return np.tanh(2.0 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-x / 0.5)) * 0.8   # saturation = audible on phones


def bp_noise(dur, lo, hi):
    n = rng.standard_normal(int(dur * SR))
    spec = np.fft.rfft(n); fr = np.fft.rfftfreq(len(n), 1 / SR)
    spec[(fr < lo) | (fr > hi)] = 0
    return np.fft.irfft(spec, len(n))


def clap(dur=0.25):
    x = t(dur); n = bp_noise(dur, 900, 2500)
    env = sum(np.where(x >= d, np.exp(-(x - d) / 0.008), 0) for d in (0, 0.011, 0.022))     # 3 quick bursts
    env += np.where(x >= 0.03, np.exp(-(x - 0.03) / 0.07), 0)                               # then the tail
    return n * env / 3


def snare(dur=0.25):
    x = t(dur)
    tone = np.sin(2 * np.pi * np.cumsum(180 + 80 * np.exp(-x / 0.02)) / SR) * np.exp(-x / 0.05)
    return 0.5 * tone + 0.6 * bp_noise(dur, 1800, 9000) * np.exp(-x / 0.06)


def hat(open_=False):
    dur = 0.35 if open_ else 0.05; x = t(dur)
    return bp_noise(dur, 7000, 16000) * np.exp(-x / (0.12 if open_ else 0.012)) * 2


def shaker():
    x = t(0.08); return bp_noise(0.08, 4000, 9000) * np.sin(np.pi * x / 0.08) ** 2


def rim():
    x = t(0.04); return (np.sin(2 * np.pi * 1700 * x) + 0.5 * np.sin(2 * np.pi * 820 * x)) * np.exp(-x / 0.006)


def conga(freq=220):
    x = t(0.3); f = freq * (1 + 0.15 * np.exp(-x / 0.01))
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-x / 0.09)


def place(buf, sound, bar, step, vel=1.0, pan=0.0):
    i = max(0, int(((bar * 16 + step) * STEP + (SWING * STEP if step % 2 else 0) + rng.uniform(-0.002, 0.002)) * SR))
    s = sound[: max(0, len(buf) - i)] * vel
    buf[i:i + len(s), 0] += s * (1 - max(pan, 0)); buf[i:i + len(s), 1] += s * (1 + min(pan, 0))


GRID = {   # one bar, 16 steps: X accent, x normal, g ghost, . rest
    "kick":  "X...X...X...X...", "clap": "....X.......X...", "chat": "x.x.x.x.x.x.x.x.",
    "ohat":  "..o...o...o...o.", "shak": "gxgxgxgxgxgxgxgx", "rim": "...x..x......x..", "conga": "..x...xg..x.x...",
}
VEL = {"X": 1.0, "x": 0.7, "g": 0.3, "o": 0.6}
SOUND = {"kick": kick, "clap": clap, "chat": hat, "ohat": lambda: hat(True), "shak": shaker, "rim": rim, "conga": conga}
PAN = {"chat": 0.3, "ohat": -0.3, "shak": 0.5, "rim": -0.5, "conga": -0.4}
GAIN = {"kick": 0.9, "clap": 0.5, "chat": 0.2, "ohat": 0.15, "shak": 0.12, "rim": 0.2, "conga": 0.35}
BARS = 4
out = np.zeros((int((BARS * 16 * STEP + 1.5) * SR), 2))
for bar in range(BARS):
    for name, row in GRID.items():
        if bar == 0 and name not in ("kick", "chat"):
            continue                                         # bar 1: kick and hats only, then the full kit
        for step, c in enumerate(row):
            if c != ".":
                place(out, SOUND[name](), bar, step, VEL[c] * GAIN[name], PAN.get(name, 0))
    if bar == 2:
        for step in (0, 7, 10):
            place(out, k808(55 if step else 49), bar, step, 0.6)   # 808 phrase in bar 3
        place(out, snare(), bar, 12, 0.6)
out /= max(1e-9, np.max(np.abs(out))) / 0.8
sf.write(a.out, out, SR, subtype="FLOAT")
