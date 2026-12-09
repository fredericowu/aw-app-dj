"""Clock-free mixer: append decoded tracks, pull N frames of PCM. It never reads a clock, never
touches the library or SQLite and never renders, so CI can run it faster than real time and the
audio path cannot stall on anything but its own sink.

Tracks are placed on one sample timeline. A track appended with a crossfade X starts X seconds
before the previous one ends (equal-power: sin/cos gains, so uncorrelated material keeps its level).
A peak limiter holds the sum at or under CEILING_DBFS (-3, so the decoded stream stays under -1 dBFS).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

import numpy as np

SR = 44100
CHANNELS = 2
# The decoded AAC stream must measure at or under -1 dBFS; the encoder can overshoot its input by a
# fraction of a dB to a dB on a hard-limited peak, so the mixer holds -3 dBFS.
CEILING_DBFS = -3.0
CEILING = 10 ** (CEILING_DBFS / 20)
MAX_CROSSFADE_S = 15.0
DEFAULT_CROSSFADE_S = 8.0
_CHUNK = 64
# Overlap leveller: seed songs open and close softly, so two equal-power fades of two quiet passages sum to a dip
# of 6 LU or more. Across each overlap (plus a margin) the mix is lifted toward LEVEL_TARGET_DB, never cut, by
# at most MAX_BOOST_DB, and the lift is faded in and out over TAPER_S so the level never steps.
LEVEL_TARGET_DB = -18.5          # mono mean-square level, dB; measures close to the station's -16 LUFS on the seed songs
MAX_BOOST_DB = 10.0
LEVEL_WINDOW_S = 3.0
ZONE_PAD_S = 3.0
TAPER_S = 1.5


@dataclass
class Placed:
    pcm: np.ndarray | None            # (frames, 2) float32; the station drops it once the track has aired
    start: int                        # absolute sample where it begins
    fade_in: int = 0                  # samples, ramp up from silence at the start
    fade_out: int = 0                 # samples, ramp down to silence at the end
    meta: dict = field(default_factory=dict)
    frames: int = 0

    def __post_init__(self):
        self.frames = len(self.pcm)

    @property
    def end(self) -> int:
        return self.start + self.frames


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
        self.comps: list[tuple[int, np.ndarray]] = []     # (first sample, linear gain) from the overlap leveller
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
            if prev is not None and xf:
                self._level_overlap(prev, t)
            return t

    def pull(self, n: int) -> np.ndarray:
        """The next n frames, float32 (n, 2) in [-CEILING, CEILING]. Silence when nothing is placed."""
        with self.lock:
            a, b = self.cursor, self.cursor + n
            out = np.zeros((n, CHANNELS), dtype=np.float32)
            for t in self.tracks:
                out += self._render(t, a, b)
            for c0, g in self.comps:
                lo, hi = max(a, c0), min(b, c0 + len(g))
                if lo < hi:
                    out[lo - a:hi - a] *= g[lo - c0:hi - c0, None]
            self.cursor = b
            self.tracks = [t for t in self.tracks if t.end > b - self.sr]     # keep one second of history
            self.comps = [(c0, g) for c0, g in self.comps if c0 + len(g) > b]
            return limit(out)

    @staticmethod
    def _render(t: Placed, a: int, b: int) -> np.ndarray:
        """Track t with its fades applied over [a, b); zeros where it is not playing."""
        out = np.zeros((b - a, CHANNELS), dtype=np.float32)
        lo, hi = max(a, t.start), min(b, t.end)
        if lo >= hi:
            return out
        seg = t.pcm[lo - t.start:hi - t.start].copy()
        pos = np.arange(lo, hi) - t.start
        if t.fade_in:
            m = pos < t.fade_in
            seg[m] *= np.sin(0.5 * np.pi * pos[m] / t.fade_in).astype(np.float32)[:, None]
        if t.fade_out:
            m = pos >= t.frames - t.fade_out
            r = (pos[m] - (t.frames - t.fade_out)) / t.fade_out
            seg[m] *= np.cos(0.5 * np.pi * r).astype(np.float32)[:, None]
        out[lo - a:hi - a] = seg
        return out

    def _level_overlap(self, prev: Placed, new: Placed) -> None:
        """Lift the mix across the overlap of prev and new toward LEVEL_TARGET_DB. Caller holds the lock."""
        sr = self.sr
        pad, taper = int(ZONE_PAD_S * sr), int(TAPER_S * sr)
        lo, hi = max(self.cursor, new.start - pad), min(prev.end, new.end) + pad
        if hi - lo < 4 * taper:
            return
        mix = self._render(prev, lo, hi) + self._render(new, lo, hi)
        p = np.mean(mix.astype(np.float64) ** 2, axis=1)
        w = int(LEVEL_WINDOW_S * sr)
        cs = np.cumsum(np.pad(p, (w // 2, w - w // 2), mode="edge"))
        level = 10 * np.log10((cs[w:w + len(p)] - cs[:len(p)]) / w + 1e-12)
        need = np.clip(LEVEL_TARGET_DB - level, 0.0, MAX_BOOST_DB)
        cs = np.cumsum(np.pad(need, (taper // 2 + 1, taper - taper // 2), mode="edge"))
        need = (cs[taper:taper + len(p)] - cs[:len(p)]) / taper
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(taper) / taper)
        env = np.ones(len(p))
        env[:taper], env[-taper:] = ramp, ramp[::-1]
        self.comps.append((lo, (10 ** (need * env / 20)).astype(np.float32)))


def to_s16le(x: np.ndarray) -> bytes:
    return np.clip(np.round(x * 32768.0), -32768, 32767).astype("<i2").tobytes()
