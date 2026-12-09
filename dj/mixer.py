"""Clock-free mixer: append decoded tracks, pull N frames of PCM. It never reads a clock, never
touches the library or SQLite and never renders, so CI can run it faster than real time and the
audio path cannot stall on anything but its own sink.

Tracks are placed on one sample timeline. A track appended with a crossfade X starts X seconds
before the previous one ends (equal-power: sin/cos gains, so uncorrelated material keeps its level).
A peak limiter holds the sum at or under CEILING_DBFS (-1.5, so the decoded stream stays under -1 dBFS).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

import numpy as np

SR = 44100
CHANNELS = 2
# The decoded AAC stream must measure at or under -1 dBFS; the encoder can overshoot its input by a
# fraction of a dB, so the mixer holds -1.5 dBFS.
CEILING_DBFS = -1.5
CEILING = 10 ** (CEILING_DBFS / 20)
MAX_CROSSFADE_S = 15.0
DEFAULT_CROSSFADE_S = 8.0
_CHUNK = 64


@dataclass
class Placed:
    pcm: np.ndarray                   # (frames, 2) float32
    start: int                        # absolute sample where it begins
    fade_in: int = 0                  # samples, ramp up from silence at the start
    fade_out: int = 0                 # samples, ramp down to silence at the end
    meta: dict = field(default_factory=dict)

    @property
    def end(self) -> int:
        return self.start + len(self.pcm)


def clamp_crossfade(seconds) -> float:
    try:
        s = float(seconds)
    except (TypeError, ValueError):
        s = DEFAULT_CROSSFADE_S
    return min(MAX_CROSSFADE_S, max(0.0, s))


def limit(x: np.ndarray, ceiling: float = CEILING) -> np.ndarray:
    """Look-around peak limiter. The gain is the minimum of the per-sample requirement over a chunk and
    its neighbours, interpolated between chunk centres, so it never exceeds what any sample needs.
    A final clip at the ceiling is the guarantee for the rare block edge."""
    if not len(x):
        return x
    peak = np.max(np.abs(x), axis=1)
    if peak.max() <= ceiling:
        return x
    n = len(x)
    pad = (-n) % _CHUNK
    need = np.minimum(1.0, ceiling / np.maximum(np.pad(peak, (0, pad)), 1e-9))
    rc = need.reshape(-1, _CHUNK).min(axis=1)
    rc = np.minimum(rc, np.minimum(np.r_[rc[1:], rc[-1]], np.r_[rc[0], rc[:-1]]))
    centres = np.arange(len(rc)) * _CHUNK + _CHUNK / 2
    g = np.interp(np.arange(n), centres, rc).astype(np.float32)
    return np.clip(x * g[:, None], -ceiling, ceiling)


class Mixer:
    def __init__(self, sr: int = SR):
        self.sr = sr
        self.cursor = 0                # samples pulled so far
        self.tracks: list[Placed] = []
        self.lock = threading.Lock()

    @property
    def planned_end(self) -> int:
        with self.lock:
            return max([self.cursor] + [t.end for t in self.tracks])

    def remaining_s(self) -> float:
        return (self.planned_end - self.cursor) / self.sr

    def append(self, pcm: np.ndarray, crossfade_s: float = DEFAULT_CROSSFADE_S, meta: dict | None = None) -> Placed:
        """Queue a track behind what is planned. Returns the placement (start/fades are final)."""
        pcm = np.asarray(pcm, dtype=np.float32)
        with self.lock:
            prev = self.tracks[-1] if self.tracks else None
            xf = int(clamp_crossfade(crossfade_s) * self.sr)
            if prev is None or prev.end <= self.cursor:
                start, xf = max(self.cursor, prev.end if prev else 0), 0
            else:
                xf = min(xf, prev.end - max(self.cursor, prev.start), len(pcm))
                start = prev.end - xf
                prev.fade_out = xf
            t = Placed(pcm, start, fade_in=xf, meta=dict(meta or {}))
            self.tracks.append(t)
            return t

    def pull(self, n: int) -> np.ndarray:
        """The next n frames, float32 (n, 2) in [-CEILING, CEILING]. Silence when nothing is placed."""
        with self.lock:
            a, b = self.cursor, self.cursor + n
            out = np.zeros((n, CHANNELS), dtype=np.float32)
            for t in self.tracks:
                lo, hi = max(a, t.start), min(b, t.end)
                if lo >= hi:
                    continue
                seg = t.pcm[lo - t.start:hi - t.start].copy()
                pos = np.arange(lo, hi) - t.start
                if t.fade_in:
                    m = pos < t.fade_in
                    seg[m] *= np.sin(0.5 * np.pi * pos[m] / t.fade_in).astype(np.float32)[:, None]
                if t.fade_out:
                    m = pos >= len(t.pcm) - t.fade_out
                    r = (pos[m] - (len(t.pcm) - t.fade_out)) / t.fade_out
                    seg[m] *= np.cos(0.5 * np.pi * r).astype(np.float32)[:, None]
                out[lo - a:hi - a] += seg
            self.cursor = b
            self.tracks = [t for t in self.tracks if t.end > b - self.sr]     # keep one second of history
            return limit(out)


def to_s16le(x: np.ndarray) -> bytes:
    return np.clip(np.round(x * 32768.0), -32768, 32767).astype("<i2").tobytes()
