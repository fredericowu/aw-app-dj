"""Min/max peak buckets of a cached render for the song editor's waveform (card 4455bf3b, slice S1).

Computed on the fly from the WAV and never written anywhere: a read-only view, so watching a waveform creates no file, row or event."""
from __future__ import annotations

from pathlib import Path

BUCKETS = 1000
BLOCK = 1 << 16


def peaks(wav: Path, buckets: int = BUCKETS) -> dict:
    """{buckets, duration_s, sample_rate, min, max}: per bucket the lowest and highest sample over all channels (-1..1, 3 decimals)."""
    import numpy as np
    import soundfile as sf

    with sf.SoundFile(str(wav)) as f:
        n, sr = int(f.frames), int(f.samplerate)
        if n == 0:
            return {"buckets": 0, "duration_s": 0.0, "sample_rate": sr, "min": [], "max": []}
        b = max(1, min(int(buckets), n))
        lo_all, hi_all = np.full(b, np.inf, dtype="float32"), np.full(b, -np.inf, dtype="float32")
        pos = 0
        for blk in f.blocks(blocksize=BLOCK, dtype="float32", always_2d=True):      # a block at a time: memory stays flat for any render length
            m = blk.shape[0]
            ids = (np.arange(pos, pos + m, dtype=np.int64) * b) // n                # the bucket of each frame, non-decreasing
            starts = np.concatenate(([0], np.flatnonzero(np.diff(ids)) + 1))
            bi = ids[starts]
            lo_all[bi] = np.minimum(lo_all[bi], np.minimum.reduceat(blk.min(axis=1), starts))
            hi_all[bi] = np.maximum(hi_all[bi], np.maximum.reduceat(blk.max(axis=1), starts))
            pos += m
    lo, hi = np.where(np.isfinite(lo_all), lo_all, 0.0), np.where(np.isfinite(hi_all), hi_all, 0.0)
    return {"buckets": int(b), "duration_s": round(n / float(sr), 3), "sample_rate": sr,
            "min": [round(float(v), 3) for v in np.clip(lo, -1.0, 1.0)], "max": [round(float(v), 3) for v in np.clip(hi, -1.0, 1.0)]}
