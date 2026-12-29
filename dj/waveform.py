"""Min/max peak buckets of a cached render for the song editor's waveform (card 4455bf3b, slice S1).

Computed on the fly from the WAV and never written anywhere: a read-only view, so watching a waveform creates no file, row or event."""
from __future__ import annotations

from pathlib import Path

BUCKETS = 1000


def peaks(wav: Path, buckets: int = BUCKETS) -> dict:
    """{buckets, duration_s, sample_rate, min, max}: per bucket the lowest and highest sample over all channels (-1..1, 3 decimals)."""
    import numpy as np
    import soundfile as sf

    x, sr = sf.read(str(wav), dtype="float32", always_2d=True)
    n = int(x.shape[0])
    if n == 0:
        return {"buckets": 0, "duration_s": 0.0, "sample_rate": int(sr), "min": [], "max": []}
    b = max(1, min(int(buckets), n))
    edges = np.linspace(0, n, b + 1).astype(np.int64)[:-1]
    lo = np.minimum.reduceat(x.min(axis=1), edges)
    hi = np.maximum.reduceat(x.max(axis=1), edges)
    return {"buckets": int(b), "duration_s": round(n / float(sr), 3), "sample_rate": int(sr),
            "min": [round(float(v), 3) for v in np.clip(lo, -1.0, 1.0)], "max": [round(float(v), 3) for v in np.clip(hi, -1.0, 1.0)]}
