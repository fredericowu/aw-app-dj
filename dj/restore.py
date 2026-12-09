"""Restore a library from its mirror into a clean directory.

    printf %s "$TOKEN" | python -m dj.restore --remote URL --branch B --data DIR [--token-stdin]

Refuses a non-empty DIR/library. Clones, checks the marker and schema_version, verifies every
source_sha256, builds a fresh station.db by reindex, re-renders the current revision and every
cleared revision, and writes DIR/restore-report.json. The token is read from stdin only.

What "render hash" means here: three of four engines are not bit-reproducible, so a re-render
passes when it passes dj/checks.py and its duration is within 0.05 s and its loudness within
0.5 LU of the recorded values. Hash equality is reported per song as same or different, for
information only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dj import library as libmod
from dj import mirror, render, rendercache, stationdb

DURATION_TOL_S = 0.05
LOUDNESS_TOL_LU = 0.5


class RestoreError(Exception):
    pass


def _latest_record(lib: libmod.Library, song_id: str, revision: int) -> dict | None:
    recs = list(lib.renders(song_id, revision).values())
    return max(recs, key=lambda r: r.get("rendered_at", "")) if recs else None


def restore(remote: str, branch: str, data: Path, token: str | None = None, assets: Path = render.DEFAULT_ASSETS,
            image_id: dict | None = None, rerender: bool = True, render_fn=None) -> dict:
    data = Path(data)
    lib = libmod.Library(data)
    if lib.root.exists() and any(lib.root.iterdir()):
        raise RestoreError(f"{lib.root} is not empty: refusing to restore over it")
    mirror.validate_remote_url(remote)
    data.mkdir(parents=True, exist_ok=True)
    r = mirror.run_git(["clone", "-q", "--branch", branch, "--single-branch", remote, str(lib.root)], data,
                       token=token, remote_url=remote)
    if r.returncode != 0:
        raise RestoreError("git clone failed: " + mirror.scrub(r.stderr.strip(), token)[:500])
    marker = lib.marker()
    if marker is None:
        raise RestoreError(f"{libmod.MARKER} missing: this is not an Agents FM library")
    if marker.get("schema_version") != libmod.SCHEMA_VERSION:
        raise RestoreError(f"unsupported schema_version {marker.get('schema_version')!r}")
    report: dict = {"remote": remote, "branch": branch, "station_id": marker.get("station_id"), "songs": [], "ok": True}
    checks = lib.verify()
    report["source_hashes"] = {"verified": sum(c["ok"] for c in checks), "total": len(checks),
                               "failed": [c for c in checks if not c["ok"]]}
    conn = stationdb.open_db(data / "station.db")
    report["index"] = stationdb.reindex(conn, lib)
    cache = rendercache.RenderCache(conn, lib, image_id=image_id, assets=assets, render_fn=render_fn)
    todo = []
    for sid in lib.song_ids():
        revs = {(lib.meta(sid) or {}).get("current_revision")} | {r for r in lib.revisions(sid) if lib.is_cleared(sid, r)}
        todo += [(sid, r) for r in sorted(x for x in revs if x)]
    for sid, rev in todo:
        row = {"song_id": sid, "revision": rev, "cleared": lib.is_cleared(sid, rev)}
        if rerender:
            old = _latest_record(lib, sid, rev)
            res = cache.get_or_render(sid, rev)
            rep = res["report"]
            row["render_pass"] = bool(rep["pass"])
            row["reason"] = rep.get("reason")
            if rep["pass"] and old:
                row["duration_delta_s"] = round(abs(rep["duration_s"] - old["duration_s"]), 4)
                row["loudness_delta_lu"] = round(abs(rep["loudness_lufs"] - old["loudness_lufs"]), 4)
                row["within_tolerance"] = row["duration_delta_s"] <= DURATION_TOL_S and row["loudness_delta_lu"] <= LOUDNESS_TOL_LU
                row["hash"] = "same" if rep["sha256"] == old["sha256"] else "different"
            elif rep["pass"]:
                row["within_tolerance"] = True
                row["hash"] = "no_record"
            else:
                row["within_tolerance"] = False
            row["passed"] = row["render_pass"] and row["within_tolerance"]
        report["songs"].append(row)
    report["ok"] = (report["source_hashes"]["verified"] == report["source_hashes"]["total"]
                    and all(s.get("passed", True) for s in report["songs"]))
    (data / "restore-report.json").write_text(json.dumps(report, indent=2) + "\n")
    conn.close()
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="dj.restore")
    ap.add_argument("--remote", required=True)
    ap.add_argument("--branch", default="main")
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--assets", type=Path, default=render.DEFAULT_ASSETS)
    ap.add_argument("--token-stdin", action="store_true", help="read the token from stdin (the only way to pass one)")
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args(argv)
    token = sys.stdin.read().strip() if a.token_stdin else None
    try:
        rep = restore(a.remote, a.branch, a.data, token, a.assets, rerender=not a.no_render)
    except (RestoreError, mirror.MirrorError) as e:
        print(f"restore failed: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"ok": rep["ok"], "source_hashes": {k: rep["source_hashes"][k] for k in ("verified", "total")},
                      "index": rep["index"], "songs": [{k: s.get(k) for k in ("song_id", "revision", "passed", "hash")} for s in rep["songs"]]}))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
