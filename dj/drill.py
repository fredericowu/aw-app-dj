"""Restore drill, offline: seed library -> mirror to a bare repo -> restore into a clean dir.

    python -m dj.drill [--work DIR]

Runs with real engines against a bare repo inside the container, so it needs no network. Exits
0 when every source hash verifies and every re-render passes (checks and tolerances in dj.restore).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from dj import firstboot, library, mirror, restore, stationdb


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path)
    ap.add_argument("--songs", type=Path, default=firstboot.DEFAULTS["songs"])
    a = ap.parse_args(argv)
    work = a.work or Path(tempfile.mkdtemp(prefix="dj-drill-"))
    bare, src, dst = work / "remote.git", work / "src", work / "restored"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    doc = firstboot.run(a.songs, work / "nobaked", src, firstboot.DEFAULTS["assets"])
    lib = library.Library(src)
    lib.clear("glass-tide", 1, "drill", "drill clearance")
    conn = stationdb.open_db(src / "station.db")
    m = mirror.Mirror(lib, conn, str(bare), "main")
    m.arm("drill-token-unused-for-file-remotes")
    st = m.tick(force=True)
    print("mirror:", json.dumps({k: st[k] for k in ("state", "unpushed_commits")}))
    if st["state"] != "ok":
        return 1
    rep = restore.restore(str(bare), "main", dst)
    print(json.dumps({"ok": rep["ok"], "source_hashes": rep["source_hashes"]["verified"], "index": rep["index"],
                      "songs": [{k: s.get(k) for k in ("song_id", "revision", "cleared", "passed", "hash")} for s in rep["songs"]]}, indent=1))
    return 0 if rep["ok"] and all(r["status"] == "ok" for r in doc["engines"]) else 1


if __name__ == "__main__":
    sys.exit(main())
