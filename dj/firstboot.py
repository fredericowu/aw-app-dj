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

from dj import library, render, rendercache, seedset, stationdb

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


def run(songs: Path, baked: Path, data: Path, assets: Path, render_fn=None, image_id: dict | None = None) -> dict:
    """Init the library, import the seed songs (only those not already there), reindex, then render
    the current revision of each seed through the render cache. A warm cache renders nothing."""
    report_path = data / "engine-report.json"
    started = time.time()
    dirs = seedset.song_dirs(songs)
    lib = library.Library(data)
    lib.init()
    for d in dirs:
        lib.import_seed(d)
    conn = stationdb.open_db(data / "station.db")
    stationdb.reindex(conn, lib)
    cache = rendercache.RenderCache(conn, lib, image_id=image_id, assets=assets, render_fn=render_fn)
    if conn.execute("SELECT COUNT(*) FROM render_cache").fetchone()[0] == 0:
        cache.rescan()
    rows = []
    for d in dirs:
        song = _read(d / "song.json")
        meta = lib.meta(d.name) or {}
        rev = meta.get("current_revision", 1)
        b = _read(baked / d.name / f"{d.name}.render.json")
        # the baked master is a valid fallback only for a seed still at its imported revision, same source
        baked_valid = (rev == 1 and (baked / d.name / f"{d.name}.wav").is_file()
                       and (lib.revision_info(d.name, 1) or {}).get("source_sha256") == library.dir_source_sha256(lib.revision_dir(d.name, 1)))
        rows.append({"song_id": d.name, "engine": song.get("engine", "unknown"), "status": "pending", "revision": rev,
                     "baked_sha256": b.get("sha256"), "baked_ok": bool(b.get("pass")),
                     "playable": "baked" if baked_valid else "none"})
    doc = {"state": "rendering", "started_at": started, "finished_at": None, "elapsed_s": None, "engines": rows}
    _write(report_path, doc)
    for row in rows:
        try:
            res = cache.get_or_render(row["song_id"], row["revision"])
            rep = res["report"]
            row["cache"] = "hit" if res["hit"] else "miss"
        except Exception as e:
            rep = {"pass": False, "reason": f"render failed: {e}"}
        row.update({"status": "ok" if rep["pass"] else "failed", "reason": rep.get("reason"),
                    "engine_version": rep.get("engine_version"),
                    "wall_time_s": 0.0 if row.get("cache") == "hit" else rep.get("wall_time_s"),
                    "sha256": rep.get("sha256"), "loudness_lufs": rep.get("loudness_lufs"),
                    "peak_dbfs": rep.get("peak_dbfs"), "duration_s": rep.get("duration_s")})
        row["matches_baked"] = bool(rep["pass"] and rep.get("sha256") and rep.get("sha256") == row["baked_sha256"])
        if rep["pass"]:
            row["playable"] = "render"
        _write(report_path, doc)
    doc["state"] = "complete"
    doc["finished_at"] = time.time()
    doc["elapsed_s"] = round(doc["finished_at"] - started, 2)
    _write(report_path, doc)
    conn.close()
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
