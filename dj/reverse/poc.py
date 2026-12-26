"""POC runner (card 4415bf3b PR 2): one (song, candidate) per process so wall time and peak RSS are the candidate's own.

    python -m dj.reverse.poc one --wav X.wav --truth T.json --cand A|B [--model nmp.onnx]   -> one JSON line
"""
from __future__ import annotations

import argparse
import json
import resource
import sys
import time

from dj.reverse import dsp, metrics


def run_one(wav: str, truth: dict, cand: str, model: str | None) -> dict:
    t0 = time.time()
    mono, sr = dsp.load_mono(wav)
    melody_fn = None
    if cand == "B":
        from dj.reverse import ml
        melody_fn = lambda m, s: ml.melody_ml(m, s, model)       # noqa: E731
    est = dsp.analyse(mono, sr, melody_fn)
    wall = time.time() - t0
    step = 60.0 / truth["bpm"] / 4
    n = min(len(truth["chord_roots"]), len(est["chord_roots"]))
    nb = min(len(truth["bass_roots"]), len(est["bass_roots"]))
    secs = metrics.sections_ok([s["start_bar"] for s in truth["sections"]], est["section_starts"])
    return {
        "song": truth["id"], "candidate": cand, "audio_s": round(len(mono) / sr, 2), "wall_s": round(wall, 2),
        "wall_x_audio": round(wall / (len(mono) / sr), 3), "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        "tempo": {"true": truth["bpm"], "est": est["bpm"], "ok": metrics.tempo_ok(truth["bpm"], est["bpm"])},
        "key": {"true": truth["key"], "est": est["key"], "ok": metrics.key_ok(truth["key"], est["key"])},
        "sections": secs, "n_bars": {"true": truth["n_bars"], "est": est["n_bars"]},
        "chord_root_bars": metrics.root_accuracy(truth["chord_roots"][:n], est["chord_roots"][:n]),
        "bass_root_beats": metrics.root_accuracy(truth["bass_roots"][:nb], est["bass_roots"][:nb]),
        "melody": {"exact": metrics.note_prf(truth["melody"], est["melody"], step),
                   "pitch_class": metrics.note_prf(truth["melody"], est["melody"], step, pitch_class=True)},
    }


SONGS = ["dotted-lanterns", "fx-amber-steps", "fx-slow-tide", "fx-hard-bloom"]
HARD = "fx-hard-bloom"
LIMITS = {"mean_f1": 0.80, "min_f1": 0.65, "over_dsp": 0.10, "rss_mb": 1024, "wall_x_audio": 2.0, "image_mb": 500}


def decide(rows: dict, image_mb: dict) -> dict:
    """The branch rule of the design: ML melody, else DSP melody, else the structural sketch with melody confidence low."""
    def agg(c):
        f = [r["melody"]["exact"]["f1"] for r in rows[c]]
        return {"mean_f1": round(sum(f) / len(f), 4), "min_f1": round(min(f), 4),
                "max_rss_mb": max(r["peak_rss_mb"] for r in rows[c]), "max_wall_x_audio": max(r["wall_x_audio"] for r in rows[c]),
                "image_mb": image_mb.get(c)}
    a, b = agg("A"), agg("B")
    ml_ok = (b["mean_f1"] >= LIMITS["mean_f1"] and b["min_f1"] >= LIMITS["min_f1"] and b["mean_f1"] - a["mean_f1"] >= LIMITS["over_dsp"]
             and b["max_rss_mb"] <= LIMITS["rss_mb"] and b["max_wall_x_audio"] <= LIMITS["wall_x_audio"] and (b["image_mb"] or 0) <= LIMITS["image_mb"])
    dsp_ok = a["mean_f1"] >= LIMITS["mean_f1"] and a["min_f1"] >= LIMITS["min_f1"]
    return {"A": a, "B": b, "limits": LIMITS,
            "branch": "ml_melody" if ml_ok else "dsp_melody" if dsp_ok else "structural_sketch_melody_low_confidence"}


def dir_mb(path: str | None) -> float:
    """Size on disk of an analysis prefix (what a candidate adds to the image), 0 when it adds nothing."""
    import pathlib
    if not path:
        return 0.0
    return round(sum(f.stat().st_size for f in pathlib.Path(path).rglob("*") if f.is_file()) / 1048576, 1)


def run_all(work: str, model: str, out: str, prefix: str | None = None) -> dict:
    """Render the four ground-truth songs through dj.render, run candidates A and B on each (one process per run, so wall time
    and peak RSS are the candidate's own), write the report."""
    import pathlib
    import subprocess
    root = pathlib.Path(__file__).resolve().parents[2]
    fx = root / "tests" / "fixtures" / "reverse"
    work_p = pathlib.Path(work)
    rows = {"A": [], "B": []}
    for sid in SONGS:
        sdir = root / "songs" / sid if sid == "dotted-lanterns" else fx / sid
        subprocess.run([sys.executable, "-m", "dj.render", str(sdir), str(work_p / sid)], check=True, capture_output=True, cwd=root)
        wav, truth = work_p / sid / f"{sid}.wav", fx / f"{sid}.truth.json"
        for c in ("A", "B"):
            r = subprocess.run([sys.executable, "-m", "dj.reverse.poc", "one", "--wav", str(wav), "--truth", str(truth), "--cand", c,
                                "--model", model], check=True, capture_output=True, text=True, cwd=root)
            rows[c].append(json.loads(r.stdout.strip().splitlines()[-1]))
    rep = {"card": "4415bf3b", "rows": rows, "decision": decide(rows, {"A": 0.0, "B": dir_mb(prefix) + dir_mb(model)}), "note": "clean soundfont renders: an upper bound"}
    pathlib.Path(out).write_text(json.dumps(rep, indent=2) + "\n")
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="dj.reverse.poc")
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("one")
    o.add_argument("--wav", required=True)
    o.add_argument("--truth", required=True)
    o.add_argument("--cand", choices=("A", "B"), required=True)
    o.add_argument("--model")
    al = sub.add_parser("all")
    al.add_argument("--work", required=True)
    al.add_argument("--model", required=True)
    al.add_argument("--out", required=True)
    al.add_argument("--prefix", required=True, help="directory holding the candidate B dependencies; its measured size is the image delta")
    a = ap.parse_args(argv)
    if a.cmd == "all":
        print(json.dumps(run_all(a.work, a.model, a.out, a.prefix)["decision"], indent=2))
        return 0
    truth = json.load(open(a.truth))
    print(json.dumps(run_one(a.wav, truth, a.cand, a.model)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
