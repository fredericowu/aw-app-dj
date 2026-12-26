"""Scoring of an audio analysis against a ground-truth table (card 4415bf3b). Pure functions, numpy only."""
from __future__ import annotations

NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}


def pc_of(name: str) -> int:
    name = FLAT.get(name, name)
    return NOTES.index(name)


def note_prf(ref: list[dict], est: list[dict], onset_tol_s: float, pitch_class: bool = False) -> dict:
    """Melody note precision / recall / F1. A reference note is found when an unused estimate has the same pitch (or the
    same pitch class) and an onset within onset_tol_s; matching is one to one, nearest onset first."""
    key = (lambda p: int(p) % 12) if pitch_class else int
    used = set()
    hit = 0
    for r in sorted(ref, key=lambda n: n["onset_s"]):
        best, bd = None, onset_tol_s + 1e-9
        for i, e in enumerate(est):
            if i in used or key(e["pitch"]) != key(r["pitch"]):
                continue
            d = abs(e["onset_s"] - r["onset_s"])
            if d <= bd:
                best, bd = i, d
        if best is not None:
            used.add(best)
            hit += 1
    p = hit / len(est) if est else 0.0
    r_ = hit / len(ref) if ref else 0.0
    f = 2 * p * r_ / (p + r_) if p + r_ else 0.0
    return {"precision": round(p, 4), "recall": round(r_, 4), "f1": round(f, 4), "matched": hit, "ref": len(ref), "est": len(est)}


def root_accuracy(ref: list, est: list) -> float:
    """Fraction of positions where the estimated root pitch class equals the true one. None in ref = not played, skipped."""
    pairs = [(r, e) for r, e in zip(ref, est) if r is not None]
    if not pairs:
        return 0.0
    return round(sum(1 for r, e in pairs if e is not None and int(e) % 12 == int(r) % 12) / len(pairs), 4)


def tempo_ok(true_bpm: float, est_bpm: float | None, tol: float = 2.0) -> bool:
    return est_bpm is not None and abs(est_bpm - true_bpm) <= tol


def key_ok(true_key: dict, est_key: str | None) -> bool:
    """Same tonic pitch class and the same mode ('F# minor' vs {"tonic": "F#", "mode": "minor"})."""
    if not est_key:
        return False
    tonic, mode = est_key.split()
    return pc_of(tonic) == pc_of(true_key["tonic"]) and mode == true_key["mode"]


def sections_ok(true_starts: list[int], est_starts: list[int], tol_bars: int = 1) -> dict:
    """Boundary recall and precision within tol_bars; bar 0 is not a boundary."""
    ref = [b for b in true_starts if b > 0]
    est = [b for b in est_starts if b > 0]
    rec = sum(1 for r in ref if any(abs(r - e) <= tol_bars for e in est))
    pre = sum(1 for e in est if any(abs(r - e) <= tol_bars for r in ref))
    return {"recall": round(rec / len(ref), 4) if ref else 1.0, "precision": round(pre / len(est), 4) if est else (1.0 if not ref else 0.0),
            "ref": ref, "est": est, "all_found": rec == len(ref)}
