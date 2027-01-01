"""Automatic per-revision song scorecard: hard gates, musical metrics, style fit and a 0-100 score.

Computed by dj.render right after the audio is produced, from the exact 16-bit samples that get published.
Deterministic: numpy only, no randomness, no model, fixed analysis parameters, so the same audio in gives the
same scorecard out. ANALYZER_VERSION is stored with the result; bump it whenever a threshold, parameter or
formula changes so the render-all job (RenderCache.rescore) recomputes older scorecards.

Gates are pass/fail and a failing gate blocks clearance. Metrics and style fit only move the score.
"""
from __future__ import annotations

import math
import re

import numpy as np

from dj import checks

ANALYZER_VERSION = 4

# -- hard gates ---------------------------------------------------------------------------------------------
GATE_MIN_DURATION_S = checks.MIN_DURATION_S    # aligned with the render contract (60-300 s) so no revision the station
GATE_MAX_DURATION_S = checks.MAX_DURATION_S    # could air before becomes uncleareable; 1-5 min valid, 3 min is the target
TARGET_DURATION_S = 180.0         # soft target: a bonus, never a gate
DURATION_BONUS_MAX = 5.0          # points added at exactly the target
DURATION_BONUS_SPAN_S = 120.0     # the bonus fades linearly to 0 this far from the target (60 s and 300 s get none)
GATE_LUFS_TOLERANCE = 2.0         # around the station target (checks.TARGET_LUFS), looser than the render contract
GATE_PEAK_CEILING_DBFS = -0.1     # strictly below full scale
QUIET_DBFS = -50.0                # a 0.5 s frame below this RMS is "quiet"
FRAME_S = 0.5
MAX_DEAD_AIR_S = 2.0              # longest quiet run inside the song
MAX_TAIL_S = 5.0                  # longest quiet run at the end
MIN_LOUD_FRACTION = 0.5           # share of frames above QUIET_DBFS for "not silent"

# -- analysis parameters ------------------------------------------------------------------------------------
NFFT = 4096
KEY_NFFT = 1 << 16               # chroma FFT: ~0.67 Hz bins, so bass notes (65-130 Hz, 4-8 Hz per semitone) land on their own pitch class
KEY_MAX_SEGMENTS = 24            # evenly spaced KEY_NFFT windows averaged (bounds the cost on a long track)
BAND_EDGES_HZ = np.geomspace(50.0, 16000.0, 13)         # 12 log-spaced bands
ACTIVE_BELOW_MAX_DB = 30.0
LOOP_DECIMATE = 4
LOOP_MIN_LAG_S = 1.0
LOOP_R = 0.98
HOOK_MIN_LAG_S, HOOK_MAX_LAG_S = 4.0, 32.0
HOOK_SIM = 0.6
TEMPO_TOL = 0.05
TEMPO_TIE = 0.98                 # a higher multiple (x2, x3) of the best tempo wins when its comb score is within this share of it
TEMPO_COMB_K = 8                 # lag multiples summed per candidate tempo (a beat grid repeats; a subdivision does not)
TEMPO_FIT_RATIOS = (1.0, 2.0, 0.5, 1.5, 2.0 / 3.0, 3.0, 1.0 / 3.0)   # declared tempo read at another metrical level still fits
SCORE_CAP_ON_GATE_FAIL = 39

WEIGHTS = {"contrast": 20, "balance": 15, "layers": 15, "hook": 15, "not_loop": 15, "tempo": 10, "key": 10}

_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
_NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_FLAT = {"DB": "C#", "EB": "D#", "GB": "F#", "AB": "G#", "BB": "A#"}


def _clip01(v: float) -> float:
    return float(min(1.0, max(0.0, v)))


def _mono(pcm16: np.ndarray) -> np.ndarray:
    x = pcm16.astype(np.float64) / 32768.0
    return x.mean(axis=1) if x.ndim == 2 else x


def _frame_db(mono: np.ndarray, sr: int) -> np.ndarray:
    n = max(1, int(FRAME_S * sr))
    k = len(mono) // n
    if k == 0:
        return np.array([-120.0])
    fr = mono[: k * n].reshape(k, n)
    rms = np.sqrt((fr ** 2).mean(axis=1))
    return 20.0 * np.log10(np.maximum(rms, 1e-6))


def _power_frames(mono: np.ndarray) -> np.ndarray:
    """Hann-windowed power spectra of non-overlapping NFFT frames, shape (frames, NFFT//2+1)."""
    k = len(mono) // NFFT
    if k == 0:
        return np.zeros((0, NFFT // 2 + 1))
    fr = mono[: k * NFFT].reshape(k, NFFT) * np.hanning(NFFT)
    return np.abs(np.fft.rfft(fr, axis=1)) ** 2


def _runs(quiet: np.ndarray) -> list[tuple[int, int]]:
    out, i, n = [], 0, len(quiet)
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def _gates(stats: dict, fdb: np.ndarray) -> dict:
    quiet = fdb < QUIET_DBFS
    loud_frac = float(1.0 - quiet.mean())
    loud_idx = np.flatnonzero(~quiet)
    dead, tail = 0.0, 0.0
    if loud_idx.size:
        first, last = int(loud_idx[0]), int(loud_idx[-1])
        tail = (len(quiet) - 1 - last) * FRAME_S
        dead = max([(b - a) * FRAME_S for a, b in _runs(quiet[first:last + 1])] or [0.0])
    else:
        tail = len(quiet) * FRAME_S
    lufs = stats.get("loudness_lufs")
    d = stats["duration_s"]
    g = {
        "renders": {"pass": True},
        "not_silent": {"pass": loud_frac >= MIN_LOUD_FRACTION, "value": round(loud_frac, 3), "limit": MIN_LOUD_FRACTION},
        "peak": {"pass": stats["peak_dbfs"] <= GATE_PEAK_CEILING_DBFS and stats["clipped_samples"] == 0,
                 "value": stats["peak_dbfs"], "limit": GATE_PEAK_CEILING_DBFS, "clipped_samples": stats["clipped_samples"]},
        "loudness": {"pass": lufs is not None and math.isfinite(lufs) and abs(lufs - checks.TARGET_LUFS) <= GATE_LUFS_TOLERANCE,
                     "value": lufs, "target": checks.TARGET_LUFS, "tolerance": GATE_LUFS_TOLERANCE},
        "no_dead_air": {"pass": dead <= MAX_DEAD_AIR_S, "value": round(dead, 2), "limit": MAX_DEAD_AIR_S},
        "no_long_tail": {"pass": tail <= MAX_TAIL_S, "value": round(tail, 2), "limit": MAX_TAIL_S},
        "duration": {"pass": GATE_MIN_DURATION_S <= d <= GATE_MAX_DURATION_S, "value": d,
                     "min": GATE_MIN_DURATION_S, "max": GATE_MAX_DURATION_S},
    }
    return g


def _contrast(fdb: np.ndarray) -> dict:
    parts = np.array_split(fdb, 4)
    means = [float(p.mean()) if len(p) else -120.0 for p in parts]
    spread = max(means) - min(means)
    return {"sections_db": [round(m, 2) for m in means], "spread_db": round(spread, 2), "score": round(_clip01(spread / 6.0), 3)}


def _band_matrix(power: np.ndarray, sr: int) -> np.ndarray:
    freqs = np.fft.rfftfreq(NFFT, 1.0 / sr)
    cols = []
    for lo, hi in zip(BAND_EDGES_HZ[:-1], BAND_EDGES_HZ[1:]):
        m = (freqs >= lo) & (freqs < hi)
        cols.append(power[:, m].sum(axis=1) if m.any() else np.zeros(len(power)))
    return np.stack(cols, axis=1)


def _balance(power: np.ndarray, sr: int) -> dict:
    if not len(power):
        return {"low": 0.0, "mid": 0.0, "high": 0.0, "score": 0.0}
    freqs = np.fft.rfftfreq(NFFT, 1.0 / sr)
    mean = power.mean(axis=0)
    lo, mid, hi = (mean[(freqs >= 20) & (freqs < 250)].sum(), mean[(freqs >= 250) & (freqs < 4000)].sum(),
                   mean[(freqs >= 4000) & (freqs <= 20000)].sum())
    tot = lo + mid + hi
    if tot <= 0:
        return {"low": 0.0, "mid": 0.0, "high": 0.0, "score": 0.0}
    sh = [lo / tot, mid / tot, hi / tot]
    return {"low": round(float(sh[0]), 3), "mid": round(float(sh[1]), 3), "high": round(float(sh[2]), 3),
            "score": round(_clip01((0.95 - max(sh)) / 0.3), 3)}


def _layers(bands: np.ndarray) -> dict:
    if not len(bands):
        return {"active_bands_mean": 0.0, "score": 0.0}
    db = 10.0 * np.log10(np.maximum(bands, 1e-12))
    active = (db >= db.max(axis=1, keepdims=True) - ACTIVE_BELOW_MAX_DB) & (db > -80.0)
    mean = float(active.sum(axis=1).mean())
    return {"active_bands_mean": round(mean, 2), "score": round(_clip01(mean / 6.0), 3)}


def _exact_loop(mono: np.ndarray, sr: int) -> dict:
    """Highest normalised autocorrelation over lags of 1 s up to half the track (decimated by averaging)."""
    n = len(mono) // LOOP_DECIMATE
    if n < 4 or not np.any(mono):
        return {"is_loop": False, "r": 0.0, "lag_s": None}
    x = mono[: n * LOOP_DECIMATE].reshape(n, LOOP_DECIMATE).mean(axis=1)
    size = 1 << int(math.ceil(math.log2(2 * n)))
    f = np.fft.rfft(x, size)
    ac = np.fft.irfft(f * np.conj(f), size)[:n]
    e = np.concatenate(([0.0], np.cumsum(x * x)))
    lo, hi = int(LOOP_MIN_LAG_S * sr / LOOP_DECIMATE), n // 2
    if hi <= lo:
        return {"is_loop": False, "r": 0.0, "lag_s": None}
    lags = np.arange(lo, hi)
    e1 = e[n - lags]                    # energy of x[:n-lag]
    e2 = e[n] - e[lags]                 # energy of x[lag:]
    r = ac[lags] / np.sqrt(np.maximum(e1 * e2, 1e-18))
    # An exact loop repeats across the WHOLE length: the best few lags are re-measured on each quarter of the
    # overlap and the weakest quarter decides, so a repeating intro or one repeated phrase is not a loop.
    best, best_lag = 0.0, None
    for i in np.argsort(r)[::-1][:5]:
        lag = int(lags[i])
        a, b = x[: n - lag], x[lag:]
        q = len(a) // 4
        rq = [float(np.dot(a[j * q:(j + 1) * q], b[j * q:(j + 1) * q]) /
                    math.sqrt(max(float(np.dot(a[j * q:(j + 1) * q], a[j * q:(j + 1) * q]) *
                                        np.dot(b[j * q:(j + 1) * q], b[j * q:(j + 1) * q])), 1e-18))) for j in range(4)]
        if min(rq) > best:
            best, best_lag = min(rq), lag
    return {"is_loop": best >= LOOP_R, "r": round(best, 4),
            "lag_s": None if best_lag is None else round(best_lag * LOOP_DECIMATE / sr, 2)}


def _hook(bands: np.ndarray, sr: int) -> dict:
    """Self-similarity of the timbre/energy profile at lags of 4 to 32 s: a repeated section scores near 1."""
    group = 5
    k = len(bands) // group
    if k < 4:
        return {"similarity": 0.0, "lag_s": None, "present": False, "score": 0.0}
    feat = np.log10(np.maximum(bands[: k * group].reshape(k, group, -1).mean(axis=1), 1e-12))
    feat = feat - feat.mean(axis=1, keepdims=True)
    norm = np.linalg.norm(feat, axis=1)
    step = group * NFFT / sr
    best, best_lag = 0.0, None
    for lag in range(max(1, int(round(HOOK_MIN_LAG_S / step))), min(k - 1, int(round(HOOK_MAX_LAG_S / step))) + 1):
        a, b = feat[:-lag], feat[lag:]
        d = norm[:-lag] * norm[lag:]
        ok = d > 1e-9
        if ok.sum() < 3:
            continue
        sim = float(((a * b).sum(axis=1)[ok] / d[ok]).mean())
        if sim > best:
            best, best_lag = sim, lag * step
    return {"similarity": round(best, 3), "lag_s": None if best_lag is None else round(best_lag, 2),
            "present": best >= HOOK_SIM, "score": round(_clip01(best / HOOK_SIM), 3)}


def _tempo(mono: np.ndarray, sr: int) -> float | None:
    """BPM from a comb over the autocorrelation of positive spectral flux (60-180 BPM, 0.25 steps, hop 512)."""
    n, hop = 1024, 512
    k = (len(mono) - n) // hop
    if k < 64:
        return None
    idx = np.arange(n)[None, :] + hop * np.arange(k)[:, None]
    mag = np.abs(np.fft.rfft(mono[idx] * np.hanning(n), axis=1))
    lm = np.log1p(mag * 100.0)
    flux = np.maximum(np.diff(lm, axis=0), 0).sum(axis=1)
    flux = flux - flux.mean()
    if not np.any(flux):
        return None
    size = 1 << int(math.ceil(math.log2(2 * len(flux))))
    f = np.fft.rfft(flux, size)
    ac = np.fft.irfft(f * np.conj(f), size)[: len(flux)]
    fps = sr / hop
    ac = ac / ac[0]
    # Comb over candidate tempos: the mean autocorrelation at 1..K multiples of the candidate's period. A single-lag
    # argmax locks onto a strong subdivision (a dotted pattern gives 4/3 of the tempo); the true beat also scores at
    # its multiples, a subdivision does not.
    scores: dict[float, float] = {}
    for bpm in np.arange(60.0, 180.0 + 0.125, 0.25):
        lag = fps * 60.0 / bpm
        tot = cnt = 0
        for m in range(1, TEMPO_COMB_K + 1):
            pos = lag * m
            i = int(pos)
            if i + 1 >= len(ac):
                break
            tot += ac[i] * (1 - (pos - i)) + ac[i + 1] * (pos - i)
            cnt += 1
        if cnt == TEMPO_COMB_K:
            scores[float(bpm)] = tot / cnt
    return _pick_tempo(scores)


def _pick_tempo(scores: dict[float, float]) -> float | None:
    """Best comb score, except that a steady grid at 3x (or 2x) the tempo is also a grid at the tempo itself (every 3rd
    beat), so the comb is a near-tie between a tempo and its multiples and a strict '>' keeps the lowest (60 for a
    180 BPM song). The highest multiple whose score is within TEMPO_TIE of the best wins; a clearly weaker multiple
    (a real half-time feel) does not."""
    if not scores:
        return None
    best_bpm = max(scores, key=lambda b: (scores[b], -b))
    best = scores[best_bpm]
    pick = best_bpm
    for mult in (2, 3):
        cand = round(best_bpm * mult * 4) / 4
        if cand in scores and scores[cand] >= TEMPO_TIE * best and cand > pick:
            pick = cand
    return float(pick)


def _key(mono: np.ndarray, sr: int) -> str | None:
    """Tonic and mode from a chroma of a long-window spectrum (KEY_NFFT): the 4096-point frames of the band metrics are
    too coarse below ~250 Hz, so a bass-heavy track put its pitch classes in the wrong bins and read as another key."""
    n = len(mono)
    if n < sr:
        return None
    seg = min(KEY_NFFT, n)
    k = max(1, min(KEY_MAX_SEGMENTS, n // seg))
    starts = np.linspace(0, n - seg, k).astype(int) if k > 1 else [(n - seg) // 2]
    win = np.hanning(seg)
    mean = np.zeros(seg // 2 + 1)
    for a in starts:
        mean += np.abs(np.fft.rfft(mono[a:a + seg] * win)) ** 2
    freqs = np.fft.rfftfreq(seg, 1.0 / sr)
    m = (freqs >= 65.0) & (freqs <= 2000.0)
    pc = np.round(12 * np.log2(freqs[m] / 440.0) + 69).astype(int) % 12
    chroma = np.bincount(pc, weights=np.sqrt(mean[m]), minlength=12)
    if chroma.std() == 0:
        return None
    best, name = -2.0, None
    for tonic in range(12):
        for prof, mode in ((_MAJOR, "major"), (_MINOR, "minor")):
            c = float(np.corrcoef(chroma, np.roll(prof, tonic))[0, 1])
            if c > best:
                best, name = c, f"{_NOTES[tonic]} {mode}"
    return name


def parse_key(text) -> tuple[int, str] | None:
    """'A minor', 'F# major', 'Bb min', 'C' -> (pitch class, mode). None when it cannot be read."""
    m = re.match(r"^\s*([A-Ga-g])\s*([#b]?)\s*(major|minor|maj|min|m)?\b", str(text or ""))
    if not m:
        return None
    note = m.group(1).upper() + (m.group(2) or "")
    note = _FLAT.get(note.upper(), note)
    if note not in _NOTES:
        return None
    mode = (m.group(3) or "major").lower()
    return _NOTES.index(note), "minor" if mode in ("minor", "min", "m") else "major"


def _key_fit(measured: str | None, declared) -> float | None:
    want = parse_key(declared)
    if want is None or measured is None:
        return None
    got = parse_key(measured)
    if got == want:
        return 1.0
    rel = (want[0] - 3) % 12 if want[1] == "major" else (want[0] + 3) % 12
    if got is not None and got[0] == rel and got[1] != want[1]:
        return 0.5                      # relative major/minor: same notes, ambiguous by ear
    return 0.0


def _tempo_fit(measured: float | None, declared) -> float | None:
    try:
        want = float(declared)
    except (TypeError, ValueError):
        return None
    if measured is None or want <= 0:
        return None
    for mult in TEMPO_FIT_RATIOS:        # octave / 3:2 errors are the usual failure of a tempo estimator
        if abs(measured - want * mult) <= TEMPO_TOL * want * mult:
            return 1.0
    return 0.0


def duration_bonus(d: float) -> float:
    """Soft score bonus, 0..DURATION_BONUS_MAX points, for a length near TARGET_DURATION_S."""
    return round(DURATION_BONUS_MAX * _clip01(1.0 - abs(d - TARGET_DURATION_S) / DURATION_BONUS_SPAN_S), 2)


def analyse(pcm16: np.ndarray, sr: int, declared: dict | None = None, stats: dict | None = None) -> dict:
    """Scorecard of a published 16-bit track. `declared` = {"bpm", "key"} from song.json; `stats` = checks.analyse()."""
    declared = declared or {}
    stats = stats or checks.analyse(pcm16, sr)
    mono = _mono(pcm16)
    fdb = _frame_db(mono, sr)
    gates = _gates(stats, fdb)
    power = _power_frames(mono)
    bands = _band_matrix(power, sr)
    contrast, balance, layers = _contrast(fdb), _balance(power, sr), _layers(bands)
    loop, hook = _exact_loop(mono, sr), _hook(bands, sr)
    bpm, key = _tempo(mono, sr), _key(mono, sr)
    tfit, kfit = _tempo_fit(bpm, declared.get("bpm")), _key_fit(key, declared.get("key"))
    parts = {"contrast": contrast["score"], "balance": balance["score"], "layers": layers["score"], "hook": hook["score"],
             "not_loop": 0.0 if loop["is_loop"] else 1.0, "tempo": tfit, "key": kfit}
    used = {k: v for k, v in parts.items() if v is not None}
    raw = 100.0 * sum(WEIGHTS[k] * v for k, v in used.items()) / sum(WEIGHTS[k] for k in used)
    bonus = duration_bonus(stats["duration_s"])
    raw = min(100.0, raw + bonus)
    failing = [f"gate:{k}" for k, v in gates.items() if not v["pass"]]
    gates_pass = not failing
    if loop["is_loop"]:
        failing.append("metric:exact_loop")
    if contrast["score"] < 0.25:
        failing.append("metric:flat_energy")
    if balance["score"] < 0.25:
        failing.append("metric:unbalanced_spectrum")
    if hook["score"] < 0.25:
        failing.append("metric:no_repetition")
    if tfit == 0.0:
        failing.append("style:tempo_mismatch")
    if kfit == 0.0:
        failing.append("style:key_mismatch")
    score = int(round(raw))
    if not gates_pass:
        score = min(score, SCORE_CAP_ON_GATE_FAIL)
    return {
        "analyzer_version": ANALYZER_VERSION, "duration_bonus": bonus, "score": score, "gates_pass": gates_pass, "failing": failing, "gates": gates,
        "metrics": {"energy_contrast": contrast, "spectral_balance": balance, "layers": layers, "exact_loop": loop, "hook": hook},
        "style": {"tempo": {"declared_bpm": declared.get("bpm"), "measured_bpm": None if bpm is None else round(bpm, 1), "fit": tfit},
                  "key": {"declared": declared.get("key"), "measured": key, "fit": kfit}},
    }


def declared_of(song: dict) -> dict:
    return {"bpm": song.get("bpm"), "key": song.get("key")}


def current(rep: dict | None) -> bool:
    sc = (rep or {}).get("scorecard")
    return isinstance(sc, dict) and sc.get("analyzer_version") == ANALYZER_VERSION
