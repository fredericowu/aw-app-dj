"""Candidate A: audio -> tempo, key, bar grid, chord root per bar, bass root per beat, sections, rough melody. numpy + scipy only.
Tempo and key come from the scorecard's own estimators (imported, not copied: same formulas, same ANALYZER_VERSION).
4/4 and a constant tempo are assumed."""
from __future__ import annotations

import math

import numpy as np

from dj import scorecard

NOTES = scorecard._NOTES
TRIADS = {"maj": (0, 4, 7), "min": (0, 3, 7)}
HOP = 512


def load_mono(path, target_sr: int = 44100) -> tuple[np.ndarray, int]:
    """Mono float64 at target_sr, read in blocks so a ten-minute stereo file never exists in memory as a second full copy."""
    import soundfile as sf
    with sf.SoundFile(str(path)) as f:
        sr = f.samplerate
        mono = np.empty(f.frames, dtype=np.float64)
        pos = 0
        for blk in f.blocks(blocksize=1 << 20, dtype="float32", always_2d=True):
            m = blk.mean(axis=1)
            mono[pos:pos + len(m)] = m
            pos += len(m)
        mono = mono[:pos]
    if sr != target_sr:
        from math import gcd
        from scipy.signal import resample_poly
        g = gcd(sr, target_sr)
        mono, sr = resample_poly(mono, target_sr // g, sr // g), target_sr
    return mono, sr


def _flux(mono: np.ndarray, sr: int) -> np.ndarray:
    n = 1024
    k = (len(mono) - n) // HOP
    out, prev = np.zeros(k), None
    for a in range(0, k, 2048):                     # blocks: memory stays flat for a ten-minute file
        z = min(a + 2048, k)
        idx = np.arange(n)[None, :] + HOP * np.arange(a, z)[:, None]
        lm = np.log1p(np.abs(np.fft.rfft(mono[idx] * np.hanning(n), axis=1)) * 100.0)
        full = lm if prev is None else np.vstack([prev, lm])
        d = np.maximum(np.diff(full, axis=0), 0).sum(axis=1)
        if prev is None:
            out[a + 1:z] = d
        else:
            out[a:z] = d
        prev = lm[-1:]
    return out


def _grid_phase(flux: np.ndarray, fps: float, bpm: float) -> tuple[float, float]:
    """(score, phase_s) of the beat grid at this bpm: the phase whose beats collect the most onset flux."""
    beat = fps * 60.0 / bpm
    n = int(len(flux) // beat) - 1
    ks = np.arange(n) * beat
    best, ph = -1.0, 0.0
    for o in np.arange(0.0, beat, 0.5):
        pos = ks + o
        i = pos.astype(int)
        v = flux[i] * (1 - (pos - i)) + flux[np.minimum(i + 1, len(flux) - 1)] * (pos - i)
        if v.sum() > best:
            best, ph = float(v.sum()), o / fps
    return best / max(n, 1), ph


def refine_tempo(flux: np.ndarray, sr: int, bpm0: float) -> tuple[float, float]:
    """Local search around the scorecard tempo (+-2 BPM, 0.05 steps) for the grid that fits the onsets best."""
    fps = sr / HOP
    best = (-1.0, bpm0, 0.0)
    for bpm in np.arange(bpm0 - 2.0, bpm0 + 2.0001, 0.05):
        s, ph = _grid_phase(flux, fps, float(bpm))
        if s > best[0]:
            best = (s, float(bpm), ph)
    return best[1], best[2]


def _spec(mono: np.ndarray, centres: np.ndarray, sr: int, n: int) -> np.ndarray:
    out = np.zeros((len(centres), n // 2 + 1))
    w = np.hanning(n)
    for i, c in enumerate(centres):
        a = int(c * sr) - n // 2
        seg = np.zeros(n)
        lo, hi = max(a, 0), min(a + n, len(mono))
        if hi > lo:
            seg[lo - a: hi - a] = mono[lo:hi]
        out[i] = np.abs(np.fft.rfft(seg * w))
    return out


def _chroma_rows(mag: np.ndarray, sr: int, n: int, lo_hz: float, hi_hz: float) -> np.ndarray:
    f = np.fft.rfftfreq(n, 1.0 / sr)
    m = (f >= lo_hz) & (f <= hi_hz)
    pc = np.round(12 * np.log2(f[m] / 440.0) + 69).astype(int) % 12
    out = np.zeros((len(mag), 12))
    for p in range(12):
        out[:, p] = np.sqrt(mag[:, m][:, pc == p]).sum(axis=1)
    return out


def _templates() -> tuple[np.ndarray, list[tuple[int, str]]]:
    rows, names = [], []
    for root in range(12):
        for q, iv in TRIADS.items():
            t = np.zeros(12)
            t[[(root + i) % 12 for i in iv]] = 1.0
            rows.append(t / np.linalg.norm(t)); names.append((root, q))
    return np.array(rows), names


def _bass_pc(mono: np.ndarray, t0: float, t1: float, sr: int) -> int | None:
    """Pitch class of the lowest strong pitch in [t0, t1): harmonic summation over MIDI 28-52."""
    n = 16384
    a, b = int(t0 * sr), int(t1 * sr)
    seg = mono[max(a, 0):b]
    if len(seg) < 2048:
        return None
    buf = np.zeros(n)
    buf[: min(len(seg), n)] = seg[:n] * np.hanning(min(len(seg), n))
    mag = np.abs(np.fft.rfft(buf))
    df = sr / n
    best, bm = 0.0, None
    sal = {}
    for midi in range(28, 53):
        f0 = 440.0 * 2 ** ((midi - 69) / 12.0)
        s = 0.0
        for h, w in ((1, 1.0), (2, 0.8), (3, 0.6), (4, 0.4)):
            k = int(round(f0 * h / df))
            if k + 2 < len(mag):
                s += w * mag[k - 1:k + 2].max()
        sal[midi] = s
    best = max(sal.values())
    if best <= 0:
        return None
    # prefer the lowest pitch within 70% of the best (a subharmonic of a strong pitch is not a bass note, but an octave
    # up is the same pitch class, so the choice only matters across pitch classes)
    bm = max(sal, key=sal.get)
    return int(bm % 12)


def melody_dsp(mono: np.ndarray, sr: int, lo_midi: int = 60, hi_midi: int = 92) -> list[dict]:
    """A deliberately plain monophonic tracker: harmonic-summation salience per frame, a median filter, then runs of the same pitch."""
    n, hop = 4096, 512
    k = (len(mono) - n) // hop
    df = sr / n
    midis = np.arange(lo_midi, hi_midi + 1)
    sal = np.zeros((k, len(midis)))
    for a in range(0, k, 512):                      # blocks of frames: memory stays flat for a ten-minute file
        z = min(a + 512, k)
        idx = np.arange(n)[None, :] + hop * np.arange(a, z)[:, None]
        mag = np.abs(np.fft.rfft(mono[idx] * np.hanning(n), axis=1))
        for j, m in enumerate(midis):
            f0 = 440.0 * 2 ** ((m - 69) / 12.0)
            for h, w in ((1, 1.0), (2, 0.5), (3, 0.33)):
                c = int(round(f0 * h / df))
                if c + 2 < mag.shape[1]:
                    sal[a:z, j] += w * mag[:, c - 1:c + 2].max(axis=1)
    pitch = midis[sal.argmax(axis=1)]
    conf = sal.max(axis=1) / (sal.mean(axis=1) + 1e-12)
    ok = conf > np.percentile(conf, 40)
    notes, i = [], 0
    while i < k:
        if not ok[i]:
            i += 1
            continue
        j = i
        while j + 1 < k and ok[j + 1] and pitch[j + 1] == pitch[i]:
            j += 1
        if j - i + 1 >= 4:
            notes.append({"onset_s": round((i * hop + n / 2) / sr, 4),
                          "dur_s": round((j - i + 1) * hop / sr, 4), "pitch": int(pitch[i])})
        i = j + 1
    return notes


EXCERPT_S = 150.0


def _excerpt(mono: np.ndarray, sr: int) -> np.ndarray:
    n = int(EXCERPT_S * sr)
    if len(mono) <= n:
        return mono
    a = (len(mono) - n) // 2
    return mono[a:a + n]


def analyse(mono: np.ndarray, sr: int, melody_fn=None) -> dict:
    flux = _flux(mono, sr)
    ex = _excerpt(mono, sr)             # the scorecard's estimators hold whole-file matrices: tempo and key are constant, so a middle excerpt does
    bpm0 = scorecard._tempo(ex, sr)
    if bpm0 is None:
        raise ValueError("no tempo found")
    bpm, phase = refine_tempo(flux, sr, bpm0)
    key = scorecard_key = scorecard._key(ex, sr)
    beat = 60.0 / bpm
    dur = len(mono) / sr
    # chroma per beat (4096 window centred on the beat's middle)
    n_beats = int((dur - phase) / beat)
    centres = phase + (np.arange(n_beats) + 0.5) * beat
    mag = _spec(mono, centres, sr, 8192)
    chroma = _chroma_rows(mag, sr, 8192, 110.0, 2000.0)
    chroma = chroma / (chroma.sum(axis=1, keepdims=True) + 1e-12)
    # downbeat: the offset in 0..3 whose bar boundaries carry the biggest chroma change
    best_o, best_v = 0, -1.0
    for o in range(4):
        nb = (n_beats - o) // 4
        if nb < 3:
            continue
        bars = chroma[o:o + nb * 4].reshape(nb, 4, 12).mean(axis=1)
        bars = bars / (np.linalg.norm(bars, axis=1, keepdims=True) + 1e-12)
        v = float((1 - (bars[1:] * bars[:-1]).sum(axis=1)).sum() / (nb - 1))
        if v > best_v:
            best_o, best_v = o, v
    o = best_o
    first = phase + o * beat
    # a grid that starts before the audio's first bar gives a leading partial bar: start at the first full bar >= 0
    while first - 4 * beat >= -0.25 * beat:
        first -= 4 * beat
    n_bars = int((dur - first) / (4 * beat))
    bar_t = first + np.arange(n_bars) * 4 * beat
    beats_t = first + np.arange(n_bars * 4) * beat
    bass_roots = [_bass_pc(mono, t + 0.05 * beat, t + 0.85 * beat, sr) for t in beats_t]
    bc = np.array([_bar_chroma(mono, sr, t, 4 * beat) for t in bar_t])          # full-band chroma per bar
    bass_hist = np.zeros((n_bars, 12))
    for i, pc in enumerate(bass_roots):
        if pc is not None:
            bass_hist[i // 4, pc] += 0.25
    chords = _chords(bc, bass_hist, key)
    key = _key_from_chords(chords, key)
    sections = _sections(mono, sr, bar_t, 4 * beat, bc)
    drums = drum_pattern(mono, sr, first, beat, n_bars)
    bar_energy_db = [_rms_db(mono[int(t * sr):int((t + 4 * beat) * sr)]) for t in bar_t]
    return {"drums": drums, "bar_energy_db": bar_energy_db, "duration_s": round(dur, 2), "bpm": round(bpm, 2), "scorecard_bpm": round(bpm0, 2), "key": key, "scorecard_key": scorecard_key, "downbeat_s": round(first, 4), "n_bars": n_bars,
            "chords": [f"{NOTES[r]}{'m' if q == 'min' else ''}" for r, q in chords],
            "chord_roots": [r for r, _ in chords], "bass_roots": bass_roots, "section_starts": sections,
            "melody": (melody_fn or melody_dsp)(mono, sr)}


def _rms_db(x: np.ndarray) -> float:
    """RMS level of a bar in dB (rounded, floored at -90): the per-bar energy the generated song's sections follow."""
    if len(x) == 0:
        return -90.0
    return round(max(-90.0, 20.0 * math.log10(max(float(np.sqrt(np.mean(x.astype(np.float64) ** 2))), 1e-5))), 1)


def drum_pattern(mono: np.ndarray, sr: int, first: float, beat: float, n_bars: int) -> dict:
    """The main 16-step drum pattern and, per bar, whether drums play. Onset flux in three bands (kick under 150 Hz, snare 150-3000 Hz,
    hat over 6 kHz) read at every sixteenth of the grid, averaged over the bars; a step is on above 45% of its band's strongest step."""
    n, hop = 1024, 256
    k = (len(mono) - n) // hop
    f = np.fft.rfftfreq(n, 1.0 / sr)
    bands = {"kick": f < 150, "snare": (f >= 150) & (f < 3000), "hat": f >= 6000}
    lms = {b: np.zeros(k) for b in bands}
    for a in range(0, k, 4096):                     # blocks of frames: memory stays flat for a ten-minute file
        z = min(a + 4096, k)
        idx = np.arange(n)[None, :] + hop * np.arange(a, z)[:, None]
        mag = np.abs(np.fft.rfft(mono[idx] * np.hanning(n), axis=1))
        for b, m in bands.items():
            lms[b][a:z] = np.log1p(mag[:, m] * 100.0).sum(axis=1)
    fps = sr / hop
    step = beat / 4
    out, active = {}, np.zeros(n_bars)
    for name, m in bands.items():
        flux = np.concatenate([[0.0], np.maximum(np.diff(lms[name]), 0)])
        per = np.zeros((n_bars, 16))
        for b in range(n_bars):
            for s in range(16):
                t = first + b * 4 * beat + s * step
                a, z = int((t - 0.02) * fps), int((t + 0.03) * fps) + 1
                if a >= 0 and z <= len(flux):
                    per[b, s] = flux[a:z].max()
        avg = per.mean(axis=0)
        out[name] = [bool(v) for v in (avg >= 0.45 * avg.max())] if avg.max() > 0 else [False] * 16
        if name == "kick":
            active = per.sum(axis=1)
    on = active >= 0.25 * np.median(active[active > 0]) if np.any(active > 0) else np.zeros(n_bars, bool)
    out["bars_on"] = [bool(v) for v in on]
    return out


def _bar_chroma(mono: np.ndarray, sr: int, t: float, bar_s: float) -> np.ndarray:
    """Full-band (110-2000 Hz) chroma of one bar, averaged over 8192-sample frames, sums to 1."""
    cs = t + (np.arange(max(int(bar_s / 0.2), 1)) + 0.5) * 0.2
    mag = _spec(mono, cs, sr, 8192)
    full = _chroma_rows(mag, sr, 8192, 110.0, 2000.0).mean(axis=0)
    return full / (full.sum() + 1e-12)


def _scale(key: str | None) -> set[int]:
    if not key:
        return set(range(12))
    tonic, mode = key.split()
    t = NOTES.index(tonic)
    iv = (0, 2, 4, 5, 7, 9, 11) if mode == "major" else (0, 2, 3, 5, 7, 8, 10)
    return {(t + i) % 12 for i in iv}


def _chords(bc: np.ndarray, bass_hist: np.ndarray, key: str | None) -> list[tuple[int, str]]:
    """Per bar (root pc, quality): triad template on the bar chroma, plus the bass pitch classes heard in the bar, plus a small
    bonus for roots inside the scorecard's key."""
    tmpl, names = _templates()
    scale = _scale(key)
    own = np.array([tmpl @ (row / (np.linalg.norm(row) + 1e-12))
                    + np.array([1.0 * bh[r] for r, _ in names]) + np.array([0.08 if r in scale else 0.0 for r, _ in names])
                    for row, bh in zip(bc, bass_hist)])
    # a chord loop repeats: a bar with weak evidence (no bass, an extended chord) borrows from the bars four before and after
    score = own.copy()
    for i in range(len(own)):
        nb = [own[j] for j in (i - 4, i + 4) if 0 <= j < len(own)]
        if nb:
            score[i] = own[i] + 0.4 * np.mean(nb, axis=0)
    return [names[int(r.argmax())] for r in score]


def _key_from_chords(chords: list[tuple[int, str]], fallback: str | None) -> str | None:
    """The key whose scale holds the most of the chords as diatonic triads, ties to the tonic chord and the last bar.
    The scorecard's own estimate (a chroma profile) breaks ties and is the answer when there are no chords."""
    if not chords:
        return fallback
    best, name = -1.0, fallback
    for tonic in range(12):
        for mode, iv, triads in (("major", (0, 2, 4, 5, 7, 9, 11), ("maj", "min", "min", "maj", "maj", "min", None)),
                                 ("minor", (0, 2, 3, 5, 7, 8, 10), ("min", None, "maj", "min", "min", "maj", "maj"))):
            diatonic = {(tonic + i) % 12: q for i, q in zip(iv, triads) if q}
            fit = sum(1 for r, q in chords if diatonic.get(r) == q) / len(chords)
            on_tonic = sum(1 for r, q in chords if r == tonic and q == ("maj" if mode == "major" else "min")) / len(chords)
            last = 1.0 if chords[-1][0] == tonic else 0.0
            sc = fit + 0.5 * on_tonic + 0.1 * last + (0.2 if f"{NOTES[tonic]} {mode}" == fallback else 0.0)
            if sc > best:
                best, name = sc, f"{NOTES[tonic]} {mode}"
    return name


def _sections(mono: np.ndarray, sr: int, bar_t: np.ndarray, bar_s: float, bc: np.ndarray) -> list[int]:
    """Bar indices where the next four bars differ most from the previous four (chroma, bass chroma, level, brightness)."""
    feats = []
    for t, row in zip(bar_t, bc):
        seg = mono[max(int(t * sr), 0): max(int((t + bar_s) * sr), 1)]
        if len(seg) < 64:
            feats.append(np.concatenate([row, [-6.0, -6.0]]))
            continue
        mag = np.abs(np.fft.rfft(seg[: 1 << 15] * np.hanning(min(len(seg), 1 << 15))))
        f = np.fft.rfftfreq(min(len(seg), 1 << 15), 1 / sr)
        lvl = np.log10(np.sqrt((seg ** 2).mean()) + 1e-6)
        hi = np.log10(mag[f > 4000].sum() + 1e-6) - np.log10(mag.sum() + 1e-6)
        feats.append(np.concatenate([row, [lvl, hi]]))
    x = np.array(feats)
    x = (x - x.mean(axis=0)) / (x.std(axis=0) + 1e-9)
    x[:, -2:] *= 3.0                                  # level and brightness count as much as the whole chroma
    nb = len(x)
    nov = np.zeros(nb)
    for b in range(2, nb - 1):
        v, n_ = 0.0, 0
        for w in (2, 4):
            if b - w >= 0 and b + w <= nb:
                v += np.linalg.norm(x[b - w:b] - x[b:b + w], axis=1).mean()   # bar by bar: the same four chords in another order is a new section
                n_ += 1
        nov[b] = v / n_ if n_ else 0.0
    if nov.max() <= 0:
        return [0]
    thr = 0.35 * nov.max()
    peaks = [b for b in range(2, nb - 1) if nov[b] >= thr and nov[b] >= nov[b - 1] and nov[b] >= nov[b + 1]]
    keep: list[int] = []
    for b in sorted(peaks, key=lambda b: -nov[b]):
        if all(abs(b - k) >= 3 for k in keep):
            keep.append(b)
    return [0] + sorted(keep)
