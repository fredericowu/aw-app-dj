"""Audio file -> compact analysis, run as a sandboxed child (no network, no /data, scratch only).

    python /app/dj/reverse/analyse.py IN.wav OUT.json

The parent binds the dj package and the one input file read-only; the child writes OUT.json in its scratch dir. Everything
here is numpy/scipy/soundfile from the toolchain venv: the POC found no model that earns its image weight (reports/reverse-poc.json).
"""
from __future__ import annotations

import json
import os
import sys

MIN_S, MAX_S = 60.0, 600.0
VERSION = 1


def analyse_file(path: str) -> dict:
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(here))
    if root not in sys.path:
        sys.path.insert(0, root)
    from dj.reverse import dsp
    mono, sr = dsp.load_mono(path)
    dur = len(mono) / sr
    if not MIN_S <= dur <= MAX_S:
        raise ValueError(f"audio must be {MIN_S:g} s to {MAX_S / 60:g} min long, this is {dur:.1f} s")
    a = dsp.analyse(mono, sr, melody_fn=dsp.melody_dsp)
    mel = [{"t": n["onset_s"], "d": n["dur_s"], "p": n["pitch"]} for n in a.pop("melody")]
    a.update(version=VERSION, melody=mel, melody_confidence="low",
             notes="Structure from DSP on a constant 4/4 grid. The melody is a rough pitch track: low confidence, not note-for-note.")
    return a


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    out = analyse_file(argv[0])
    with open(argv[1], "w") as f:
        json.dump(out, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
