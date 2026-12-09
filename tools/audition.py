"""Build a local audition mix: tracks joined with equal-power crossfades, each
loudness-matched to the station target first.

    python tools/audition.py <out.wav> <track.wav> [<track.wav> ...] [--fade SECONDS]

The first card's mix joins the four ORIGINAL proof-of-concept tracks. Those use
sources with no cleared licence (TR-808/909 banks pulled from GitHub, an unverified
soundfont), so the result is for the owner's ears only and must never enter this
repository, the image or rotation. This script is the only part that is committed.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dj import checks  # noqa: E402

SR = 44100


def load(path):
    x, sr = sf.read(path, dtype="float64", always_2d=True)
    if sr != SR:
        raise SystemExit(f"{path}: {sr} Hz, expected {SR}")
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    return x * 10 ** (checks.normalise_gain_db(x, SR) / 20)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("tracks", type=Path, nargs="+")
    ap.add_argument("--fade", type=float, default=3.0)
    a = ap.parse_args()
    n = int(a.fade * SR)
    t = np.linspace(0, np.pi / 2, n)[:, None]
    mix = load(a.tracks[0])
    for p in a.tracks[1:]:
        nxt = load(p)
        head = mix[-n:] * np.cos(t) + nxt[:n] * np.sin(t)
        mix = np.concatenate([mix[:-n], head, nxt[n:]])
    peak = np.abs(mix).max()
    if peak > 0.89:                       # crossfade overlap can add up; keep clear of clipping
        mix *= 0.89 / peak
    a.out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(a.out, mix, SR, subtype="PCM_16")
    print(f"{a.out}: {len(mix) / SR:.1f} s from {len(a.tracks)} tracks")


if __name__ == "__main__":
    main()
