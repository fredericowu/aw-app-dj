"""First boot: render the seed set into the data volume and write an engine report.

The service answers /healthz at once; this runs in a background thread. A render
that fails leaves the baked master (built into the image) as the playable file,
so a broken engine never takes a song off the air.

    python -m dj.firstboot [--songs DIR] [--baked DIR] [--data DIR] [--assets DIR]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from dj import render, seedset

DEFAULTS = {"songs": Path("/app/songs"), "baked": Path("/opt/dj/baked"), "data": Path("/data"),
            "assets": render.DEFAULT_ASSETS}


def _read(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return {}


def _write(p: Path, doc: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n")
    os.replace(tmp, p)


def run(songs: Path, baked: Path, data: Path, assets: Path) -> dict:
    report_path = data / "engine-report.json"
    started = time.time()
    dirs = seedset.song_dirs(songs)
    rows = []
    for d in dirs:
        song = _read(d / "song.json")
        b = _read(baked / d.name / f"{d.name}.render.json")
        rows.append({"song_id": d.name, "engine": song.get("engine", "unknown"), "status": "pending",
                     "baked_sha256": b.get("sha256"), "baked_ok": bool(b.get("pass")),
                     "playable": "baked" if (baked / d.name / f"{d.name}.wav").is_file() else "none"})
    doc = {"state": "rendering", "started_at": started, "finished_at": None, "elapsed_s": None, "engines": rows}
    _write(report_path, doc)
    for row, d in zip(rows, dirs):
        try:
            rep = render.render(d, data / "renders" / d.name, assets)
        except Exception as e:
            rep = {"pass": False, "reason": f"malformed song: {e}"}
        row.update({"status": "ok" if rep["pass"] else "failed", "reason": rep.get("reason"),
                    "engine_version": rep.get("engine_version"), "wall_time_s": rep.get("wall_time_s"),
                    "sha256": rep.get("sha256"), "loudness_lufs": rep.get("loudness_lufs"),
                    "peak_dbfs": rep.get("peak_dbfs"), "duration_s": rep.get("duration_s")})
        row["matches_baked"] = bool(rep["pass"] and rep.get("sha256") and rep.get("sha256") == row["baked_sha256"])
        if rep["pass"]:
            row["playable"] = "render"
        # a failed render must not leave a half-written or stale file next to a failing report
        elif (data / "renders" / d.name / f"{d.name}.wav").exists():
            (data / "renders" / d.name / f"{d.name}.wav").unlink()
        _write(report_path, doc)
    doc["state"] = "complete"
    doc["finished_at"] = time.time()
    doc["elapsed_s"] = round(doc["finished_at"] - started, 2)
    _write(report_path, doc)
    return doc


def check(data: Path, stale_after_s: float = 1800.0) -> dict:
    """The doctor answer: {"ok": bool, ...}. Rendering is not a failure until it overstays."""
    doc = _read(data / "engine-report.json")
    if not doc:
        return {"ok": False, "detail": "no engine report yet (first boot has not started rendering)"}
    if doc.get("error"):
        return {"ok": False, "detail": f"first-boot render crashed: {doc['error']}", **doc}
    failed = [r["song_id"] for r in doc["engines"] if r["status"] == "failed"]
    unplayable = [r["song_id"] for r in doc["engines"] if r["playable"] == "none"]
    if doc["state"] == "rendering" and time.time() - doc["started_at"] > stale_after_s:
        return {"ok": False, "detail": "first-boot render has been running over 30 minutes", **doc}
    ok = not failed and not unplayable
    detail = ("rendering" if doc["state"] == "rendering" else "all engines ok") if ok else \
        f"failed: {failed or '-'}; no playable file: {unplayable or '-'}"
    return {"ok": ok, "detail": detail, **doc}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    for k, v in DEFAULTS.items():
        ap.add_argument(f"--{k}", type=Path, default=v)
    a = ap.parse_args(argv)
    doc = run(a.songs, a.baked, a.data, a.assets)
    print(json.dumps({"state": doc["state"], "elapsed_s": doc["elapsed_s"],
                      "engines": {r["song_id"]: r["status"] for r in doc["engines"]}}))
    return 0 if all(r["status"] == "ok" for r in doc["engines"]) else 1


if __name__ == "__main__":
    sys.exit(main())
