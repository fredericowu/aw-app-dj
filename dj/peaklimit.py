"""Peak limiter for revisions that carry a band-mute block (card 4455bf3b, QA finding on v0.48.0).

Muting a band lowers loudness more than it lowers the peaks of what is left (a song whose energy is almost all bass keeps its kick
clicks and little else). The render then normalises to the station's loudness, the clicks land above the -1 dBFS ceiling, and the
one-shot peak retry has to cut so far that loudness falls out of its tolerance: the revision is unplayable. For those revisions the
render limits the peaks instead and normalises again, so loudness and ceiling are both met. The gate itself (checks.py) is unchanged,
and a song with no band-mute block never comes here: its render is exactly what it was."""
from __future__ import annotations

import re

import numpy as np

from dj import checks

MARK = re.compile(r"\bdj-band-mute\b")
LOOKAHEAD_S = 0.005        # the gain starts to fall this long before a peak and recovers this long after it
MARGIN_DB = 0.3            # aim this far under the ceiling so 16-bit rounding and the last loudness nudge cannot land on it
MAX_PASSES = 8
LUFS_SLACK = 0.1           # accept within this of the target (the gate allows 1 LU)


def carries_band_mute(text: str) -> bool:
    return bool(MARK.search(text))


def limit(x: np.ndarray, ceiling_db: float, sr: int) -> np.ndarray:
    """x (frames, channels) float with no sample above ceiling_db: a linked, look-ahead gain (the same on every channel)."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d

    ceil = 10 ** (ceiling_db / 20)
    pk = np.max(np.abs(x), axis=1)
    g = np.minimum(1.0, ceil / np.maximum(pk, 1e-12))
    if g.min() >= 1.0:
        return x
    n = max(2, int(LOOKAHEAD_S * sr))
    # the minimum over 2n-1 samples, then a mean over n: every sample of that mean window has a minimum <= g[i], so the result never
    # exceeds the gain the peak at i needs
    g = uniform_filter1d(minimum_filter1d(g, size=2 * n - 1, mode="nearest"), size=n, mode="nearest")
    return x * g[:, None]


def normalise_limited(x: np.ndarray, sr: int, gain_db: float) -> tuple[np.ndarray, float, dict]:
    """(limited float signal, gain_db it was scaled by before limiting, info): loudness on the station target and the peak under
    the ceiling. gain_db is the starting point (the plain normalisation gain)."""
    ceiling = checks.PEAK_CEILING_DBFS - MARGIN_DB
    y = limit(x * 10 ** (gain_db / 20), ceiling, sr)
    for i in range(MAX_PASSES):
        lufs = checks.integrated_lufs(y, sr)
        off = checks.TARGET_LUFS - lufs
        if abs(off) <= LUFS_SLACK:
            break
        gain_db += off
        y = limit(x * 10 ** (gain_db / 20), ceiling, sr)
    peak = float(np.max(np.abs(y)))
    return y, gain_db, {"passes": i + 1, "ceiling_dbfs": round(ceiling, 3), "peak_dbfs": round(checks.to_db(peak), 3)}
