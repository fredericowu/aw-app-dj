"""Acceptance checks for a rendered track. One module, used by the image build
stage, first boot and CI, so a track either passes everywhere or nowhere.

Contract: duration 55-65 s; not silent; zero clipped samples and sample peak at
or below -1 dBFS; integrated loudness within 1 LU of ONE station-wide target.
"""
from __future__ import annotations

import math

import numpy as np

TARGET_LUFS = -16.0
LUFS_TOLERANCE = 1.0
PEAK_CEILING_DBFS = -1.0
MIN_DURATION_S = 55.0
MAX_DURATION_S = 65.0
SILENCE_FLOOR_DBFS = -60.0
SILENCE_WINDOW_S = 2.0
SILENCE_HOP_S = 0.5
SILENCE_SKIP_START_S = 0.5   # opening half second may be quiet
SILENCE_SKIP_END_S = 2.0     # final fade may be quiet
FULL_SCALE_INT16 = 32767


def to_db(x: float) -> float:
    return 20.0 * math.log10(x) if x > 0 else -math.inf


def integrated_lufs(x: np.ndarray, sr: int) -> float:
    """ITU-R BS.1770-4 integrated loudness of a (frames, channels) float array."""
    import pyloudnorm

    return float(pyloudnorm.Meter(sr).integrated_loudness(x))


def quiet_windows(x: np.ndarray, sr: int) -> list[float]:
    """Start times (s) of every 2 s window whose RMS is below the silence floor,
    ignoring the opening half second and the final fade."""
    dur = len(x) / sr
    win, hop = int(SILENCE_WINDOW_S * sr), int(SILENCE_HOP_S * sr)
    power = np.mean(x.astype(np.float64) ** 2, axis=1) if x.ndim == 2 else x.astype(np.float64) ** 2
    bad = []
    start = int(SILENCE_SKIP_START_S * sr)
    # only windows that end before the final-fade region are judged
    while start + win <= len(x) and (start + win) / sr <= dur - SILENCE_SKIP_END_S:
        if to_db(math.sqrt(float(power[start:start + win].mean()))) < SILENCE_FLOOR_DBFS:
            bad.append(round(start / sr, 2))
        start += hop
    return bad


def clipped_samples(pcm16: np.ndarray) -> int:
    """Samples at digital full scale in the 16-bit file that gets published."""
    return int(np.count_nonzero(np.abs(pcm16.astype(np.int32)) >= FULL_SCALE_INT16))


def normalise_gain_db(x: np.ndarray, sr: int, target: float = TARGET_LUFS) -> float:
    lufs = integrated_lufs(x, sr)
    if not math.isfinite(lufs):
        raise ValueError("track has no measurable loudness (silent)")
    return target - lufs


AUTOGAIN_TARGET_DBFS = -3.0   # owner-accepted limiter level; mix tools scale their sum to this sample peak
RETRY_MARGIN_DB = 0.2         # the retry aims this far under the ceiling so 16-bit rounding cannot land on it


def peak_overshoot_db(stats: dict) -> float:
    """dB by which the measured sample peak is above the ceiling (<= 0 when it is not)."""
    return stats["peak_dbfs"] - PEAK_CEILING_DBFS


def to_pcm16(x: np.ndarray) -> np.ndarray:
    return np.clip(np.round(x * 32768.0), -32768, FULL_SCALE_INT16).astype(np.int16)


def analyse(pcm16: np.ndarray, sr: int) -> dict:
    """Measure a published (16-bit) track. Pure measurement, no verdict."""
    x = pcm16.astype(np.float64) / 32768.0
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    return {
        "sample_rate": sr,
        "channels": int(pcm16.shape[1]) if pcm16.ndim == 2 else 1,
        "duration_s": round(len(pcm16) / sr, 3),
        "peak_dbfs": round(to_db(peak), 3),
        "clipped_samples": clipped_samples(pcm16),
        "loudness_lufs": round(integrated_lufs(x, sr), 3) if peak > 0 else None,
        "quiet_windows_s": quiet_windows(x, sr),
    }


def verdict(stats: dict) -> list[str]:
    """Reasons this track fails; empty list means it passes."""
    why = []
    if stats["sample_rate"] != 44100:
        why.append(f"sample rate {stats['sample_rate']} != 44100")
    if stats["channels"] != 2:
        why.append(f"{stats['channels']} channels, expected stereo")
    d = stats["duration_s"]
    if not MIN_DURATION_S <= d <= MAX_DURATION_S:
        why.append(f"duration {d} s outside {MIN_DURATION_S:g}-{MAX_DURATION_S:g} s")
    if stats["quiet_windows_s"]:
        why.append(f"silent: {len(stats['quiet_windows_s'])} window(s) below {SILENCE_FLOOR_DBFS:g} dBFS RMS, first at {stats['quiet_windows_s'][0]} s")
    if stats["clipped_samples"]:
        why.append(f"{stats['clipped_samples']} clipped sample(s)")
    if stats["peak_dbfs"] > PEAK_CEILING_DBFS:
        over = round(stats["peak_dbfs"] - PEAK_CEILING_DBFS, 2)
        why.append(f"peak {stats['peak_dbfs']} dBFS above {PEAK_CEILING_DBFS:g} dBFS ceiling ({over} dB too loud)")
    lufs = stats["loudness_lufs"]
    if lufs is None or not math.isfinite(lufs) or abs(lufs - TARGET_LUFS) > LUFS_TOLERANCE:
        why.append(f"loudness {lufs} LUFS not within {LUFS_TOLERANCE:g} LU of {TARGET_LUFS:g}")
    return why
