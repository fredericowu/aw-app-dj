"""Candidate B: a pretrained polyphonic note model (Spotify basic-pitch, Apache-2.0, 230 KB ONNX) on onnxruntime, CPU.

No librosa, numba or tensorflow: the model graph takes raw 22.05 kHz audio windows, the pre/post-processing below is numpy
and scipy. onnxruntime lives in the analysis prefix (/opt/dj-analysis), never in the toolchain venv; the weights file is
pinned by sha256 and nothing is fetched at run time."""
from __future__ import annotations

import hashlib
import os
import sys

import numpy as np

PREFIX = os.environ.get("DJ_ANALYSIS_PREFIX", "/opt/dj-analysis")
MODEL = os.environ.get("DJ_ANALYSIS_MODEL", "/opt/dj-analysis/models/nmp.onnx")
MODEL_SHA256 = "2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec"
SR = 22050
HOP = 256
WIN = 2 * SR - HOP                    # 43844 samples
OVERLAP = 30 * HOP
MIDI0 = 21
_sess = None


def session(model: str | None = None):
    global _sess
    if _sess is None:
        model = model or MODEL
        if hashlib.sha256(open(model, "rb").read()).hexdigest() != MODEL_SHA256:
            raise RuntimeError("note model does not match its pinned sha256")
        if PREFIX and os.path.isdir(PREFIX) and PREFIX not in sys.path:
            sys.path.append(PREFIX)
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 2
        so.log_severity_level = 3
        _sess = ort.InferenceSession(model, so, providers=["CPUExecutionProvider"])
    return _sess


def infer(mono: np.ndarray, sr: int, model: str | None = None) -> tuple[np.ndarray, np.ndarray]:
    """(frames, onsets), each (n_frames, 88) at 86.13 fps."""
    from math import gcd
    from scipy.signal import resample_poly
    g = gcd(sr, SR)
    x = resample_poly(mono, SR // g, sr // g).astype(np.float32) if sr != SR else mono.astype(np.float32)
    n0 = len(x)
    x = np.concatenate([np.zeros(OVERLAP // 2, np.float32), x])
    hop = WIN - OVERLAP
    wins = []
    for i in range(0, len(x), hop):
        w = x[i:i + WIN]
        wins.append(np.pad(w, (0, WIN - len(w))))
    sess = session(model)
    name = sess.get_inputs()[0].name
    outs = {"note": [], "onset": []}
    for w in wins:
        o = sess.run(None, {name: w[None, :, None]})
        # TF names sort alphabetically: StatefulPartitionedCall:0 = contour (264 bins), :1 = note (frames), :2 = onset
        byname = {out.name: a for out, a in zip(sess.get_outputs(), o)}
        outs["note"].append(byname["StatefulPartitionedCall:1"])
        outs["onset"].append(byname["StatefulPartitionedCall:2"])
    n_olap = 15

    def unwrap(a):
        a = np.concatenate(a)[:, n_olap:-n_olap, :]
        a = a.reshape(-1, a.shape[-1])
        return a[: int(np.floor(n0 * (SR / HOP) / SR))]
    return unwrap(outs["note"]), unwrap(outs["onset"])


def decode(frames: np.ndarray, onsets: np.ndarray, onset_thresh: float = 0.5, frame_thresh: float = 0.3,
           min_len: int = 11, energy_tol: int = 11) -> list[dict]:
    """Onset peaks above onset_thresh start a note that runs while the frame activation stays above frame_thresh."""
    from scipy.signal import argrelmax
    n = frames.shape[0]
    pk = np.zeros_like(onsets)
    ix = argrelmax(onsets, axis=0)
    pk[ix] = onsets[ix]
    t_idx, f_idx = np.where(pk >= onset_thresh)
    notes = []
    fps = SR / HOP
    for t, f in zip(t_idx, f_idx):
        i, k = t + 1, 0
        while i < n - 1 and k < energy_tol:
            k = k + 1 if frames[i, f] < frame_thresh else 0
            i += 1
        i -= k
        if i - t <= min_len:
            continue
        notes.append({"onset_s": round(float(t / fps), 4), "dur_s": round(float((i - t) / fps), 4), "pitch": int(f + MIDI0),
                      "amp": round(float(frames[t:i, f].mean()), 3)})
    return sorted(notes, key=lambda x: x["onset_s"])


def skyline(notes: list[dict], floor_midi: int = 55, merge_s: float = 0.06) -> list[dict]:
    """Melody from polyphonic notes: drop the bass register, then keep the highest of every onset cluster."""
    ns = [n for n in notes if n["pitch"] >= floor_midi]
    out: list[dict] = []
    for n in ns:
        if out and n["onset_s"] - out[-1]["onset_s"] <= merge_s:
            if n["pitch"] > out[-1]["pitch"]:
                out[-1] = n
        else:
            out.append(n)
    return out


def melody_ml(mono: np.ndarray, sr: int, model: str | None = None) -> list[dict]:
    frames, onsets = infer(mono, sr, model)
    return skyline(decode(frames, onsets))
