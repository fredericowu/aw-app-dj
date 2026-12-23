"""Deleted songs: list, restore, and the manual purge (retention policy in README, "Deleting songs").

    python -m dj.trash list                                  songs an operator deleted, oldest first
    python -m dj.trash restore <song_id> [--by NAME]         undelete (the song comes back exactly as it was)
    python -m dj.trash purge [--older-than-days 365]         DRY RUN: what a purge would remove, and what blocks it
    python -m dj.trash purge --older-than-days 365 --apply   remove them for real

Nothing calls purge on a schedule. A purge removes songs/<id> from the library (the mirror commits the removal,
so the git history of the mirror still has it) and the song's cached renders. A deleted song still pinned as an
input by a tool song that stays (live, or deleted but not purged in the same run) is never purged: that mashup
would stop rendering. It is reported as blocked instead. In the container: docker exec aw-app-dj python -m dj.trash ... (data dir /data).
"""
from __future__ import annotations

import argparse
import calendar
import json
import shutil
import sys
import time
from pathlib import Path

from dj import library as libmod
from dj import stationdb

RETENTION_DAYS = 365


def _epoch(iso: str) -> float:
    return calendar.timegm(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ"))


def deleted(lib: libmod.Library, now: float | None = None) -> list[dict]:
    now = time.time() if now is None else now
    out = []
    for sid in lib.deleted_song_ids():
        m = lib.meta(sid) or {}
        out.append({"song_id": sid, "title": m.get("title"), "deleted_at": m["deleted_at"], "deleted_by": m.get("deleted_by"),
                    "age_days": round((now - _epoch(m["deleted_at"])) / 86400, 1)})
    return sorted(out, key=lambda r: r["deleted_at"])


def dependents(lib: libmod.Library, song_id: str) -> list[str]:
    """Tool songs (deleted or not) that pin any revision of song_id as an input."""
    out = []
    for sid in lib.song_ids():
        if (lib.meta(sid) or {}).get("engine") != "tool":
            continue
        for rev in lib.all_revisions(sid):
            try:
                doc = json.loads((lib.revision_dir(sid, rev) / "song.json").read_text())
            except (OSError, ValueError):
                continue
            if any(i.get("song_id") == song_id for i in doc.get("inputs") or []):
                out.append(sid)
                break
    return out


def purge(lib: libmod.Library, older_than_days: float = RETENTION_DAYS, apply: bool = False, conn=None,
          now: float | None = None) -> dict:
    """Songs deleted more than older_than_days ago. Dry run unless apply: then each unblocked one is removed."""
    if older_than_days < 0:
        raise ValueError("older_than_days must not be negative")
    due, blocked, purged = [], [], []
    old = [r for r in deleted(lib, now) if r["age_days"] >= older_than_days]
    deps = {r["song_id"]: dependents(lib, r["song_id"]) for r in old}
    going = set(deps)
    changed = True
    while changed:              # a pin from a song purged in the same run does not block; one kept (blocked) does
        changed = False
        for sid in sorted(going):
            if any(d not in going for d in deps[sid]):
                going.discard(sid)
                changed = True
    for r in old:
        if r["song_id"] in going:
            due.append(r)
        else:
            blocked.append({**r, "blocked_by": [d for d in deps[r["song_id"]] if d not in going]})
    if apply:
        with lib.lock():
            for r in due:
                sid = r["song_id"]
                if not lib.is_deleted(sid):        # restored since the list was made
                    continue
                shutil.rmtree(lib.song_dir(sid))
                shutil.rmtree(lib.data / "renders" / sid, ignore_errors=True)
                if conn is not None:
                    for t in ("render_cache", "songs", "revisions", "clearance"):
                        conn.execute(f"DELETE FROM {t} WHERE {'id' if t == 'songs' else 'song_id'}=?", (sid,))
                purged.append(sid)
            lib._touch()
    return {"dry_run": not apply, "older_than_days": older_than_days, "due": due, "blocked": blocked, "purged": purged}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m dj.trash", description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", type=Path, default=Path("/data"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("restore")
    r.add_argument("song_id")
    r.add_argument("--by", default="cli")
    r.add_argument("--note", default="")
    p = sub.add_parser("purge")
    p.add_argument("--older-than-days", type=float, default=RETENTION_DAYS)
    p.add_argument("--apply", action="store_true", help="really remove; without it this is a dry run")
    a = ap.parse_args(argv)
    lib = libmod.Library(a.data)
    db = a.data / "station.db"
    conn = stationdb.open_db(db) if db.is_file() else None
    try:
        if a.cmd == "list":
            out = {"deleted": deleted(lib)}
        elif a.cmd == "restore":
            if lib.meta(a.song_id) is None:
                print(json.dumps({"error": f"no such song {a.song_id}"}))
                return 1
            if not lib.is_deleted(a.song_id):
                print(json.dumps({"error": f"song {a.song_id} is not deleted"}))
                return 1
            meta = lib.restore(a.song_id, f"cli:{a.by}" if not a.by.startswith(("cli", "user:")) else a.by, a.note)
            if conn is not None:
                stationdb.index_deleted(conn, a.song_id, meta)
            out = {"song_id": a.song_id, "restored": True}
        else:
            out = purge(lib, a.older_than_days, a.apply, conn)
    finally:
        if conn is not None:
            conn.close()
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
