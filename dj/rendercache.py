"""Capped LRU cache of rendered audio, keyed by (song, revision, source hash, toolchain fingerprint).

Never keyed or validated by render hash: three of four engines are not bit-reproducible, so the
recorded sha256 identifies one rendered file and nothing more. A hit needs the index row, the file,
and the file's sha256 equal to the one recorded when it was rendered (file integrity, not
reproducibility). Layout: <data>/renders/<song>/<NNNN>-<fingerprint12>/<song>.wav + .render.json.

A render and a mirror push never run at the same time: both take <data>/locks/exclusive.lock.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import time
from pathlib import Path

from dj import library as libmod
from dj import render as render_mod
from dj import scorecard as scorecard_mod

DEFAULT_IMAGE_ID = Path("/opt/dj/assets/image-id.json")
DEFAULT_MAX_MB = 4096      # ~85 playable revisions at ~20 MB each is about 1.7 GB; 2048 left no room for revisions kept for air


def load_image_id(path: Path = DEFAULT_IMAGE_ID) -> dict:
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        doc = {}
    sha = doc.get("toolchain_sha256") or os.environ.get("DJ_TOOLCHAIN_SHA256") or "unknown"
    return {"git_sha": doc.get("git_sha", "unknown"), "toolchain_sha256": sha, "fingerprint": sha[:16],
            "image_digest": os.environ.get("DJ_IMAGE_DIGEST") or None}


@contextlib.contextmanager
def exclusive(locks: Path):
    locks.mkdir(parents=True, exist_ok=True)
    with open(locks / "exclusive.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class RenderCache:
    def __init__(self, conn: sqlite3.Connection, lib: libmod.Library, image_id: dict | None = None,
                 max_mb: float | None = None, assets: Path = render_mod.DEFAULT_ASSETS, render_fn=None):
        self.conn, self.lib = conn, lib
        self.renders = lib.data / "renders"
        self.image_id = image_id or load_image_id()
        self.fingerprint = self.image_id["fingerprint"]
        self.max_bytes = int(float(max_mb if max_mb is not None else (os.environ.get("DJ_RENDER_CACHE_MAX_MB") or DEFAULT_MAX_MB)) * 1024 * 1024)
        self.assets = assets
        self.render_fn = render_fn or render_mod.render

    def _dir(self, song_id: str, revision: int) -> Path:
        return self.renders / song_id / f"{int(revision):04d}-{self.fingerprint[:12]}"

    def _row(self, song_id, revision, sha):
        return self.conn.execute("SELECT * FROM render_cache WHERE song_id=? AND revision=? AND source_sha256=? AND fingerprint=?",
                                 (song_id, int(revision), sha, self.fingerprint)).fetchone()

    def lookup(self, song_id: str, revision: int) -> dict | None:
        """A valid cached render or None. Touches last_used_at on a hit."""
        sha = libmod.dir_source_sha256(self.lib.revision_dir(song_id, revision))
        row = self._row(song_id, revision, sha)
        if row is None:
            return None
        wav = self.renders / row["path"] / f"{song_id}.wav"
        if not wav.is_file() or file_sha256(wav) != row["sha256"]:
            self._drop(row)
            return None
        self.conn.execute("UPDATE render_cache SET last_used_at=? WHERE song_id=? AND revision=? AND source_sha256=? AND fingerprint=?",
                          (time.time(), song_id, int(revision), sha, self.fingerprint))
        report = json.loads((self.renders / row["path"] / f"{song_id}.render.json").read_text())
        return {"hit": True, "path": wav, "report": report, "sha256": row["sha256"]}

    def stale_lookup(self, song_id: str, revision: int) -> dict | None:
        """PREVIEW ONLY: the newest cached render of this revision's current source under ANY toolchain fingerprint
        (the audio is verified against its stored hash). Never use it for clearance, auto-clear or air: a render from
        an older toolchain has not passed today's checks. Does not touch the LRU clock. None when nothing usable."""
        try:
            sha = libmod.dir_source_sha256(self.lib.revision_dir(song_id, revision))
        except (libmod.LibraryError, OSError):
            return None
        rows = self.conn.execute("SELECT * FROM render_cache WHERE song_id=? AND revision=? AND source_sha256=? "
                                 "ORDER BY created_at DESC", (song_id, int(revision), sha)).fetchall()
        for row in rows:
            wav = self.renders / row["path"] / f"{song_id}.wav"
            if wav.is_file() and file_sha256(wav) == row["sha256"]:
                return {"hit": True, "path": wav, "fingerprint": row["fingerprint"], "stale": row["fingerprint"] != self.fingerprint, "sha256": row["sha256"]}
        return None

    def has_stale(self, song_id: str, revision: int) -> bool:
        """Cheap index-only check (no hashing) that some render of the current source exists under another fingerprint."""
        try:
            sha = libmod.dir_source_sha256(self.lib.revision_dir(song_id, revision))
        except (libmod.LibraryError, OSError):
            return False
        return self.conn.execute("SELECT 1 FROM render_cache WHERE song_id=? AND revision=? AND source_sha256=? AND fingerprint<>?",
                                 (song_id, int(revision), sha, self.fingerprint)).fetchone() is not None

    def peek(self, song_id: str, revision: int) -> dict | None:
        """The index row for a revision's current source, without hashing the audio or touching the LRU clock
        (the library view polls this; lookup() is the integrity check). None when nothing is cached."""
        try:
            sha = libmod.dir_source_sha256(self.lib.revision_dir(song_id, revision))
        except (libmod.LibraryError, OSError):
            return None
        row = self._row(song_id, revision, sha)
        return dict(row) if row is not None else None

    def _tool_stage(self, rev_dir: Path, depth: int = 0) -> dict:
        """For a tool song: its pinned tool directory and the cached renders of its inputs (rendered first,
        outside the exclusive lock). Raises LibraryError, or returns {"error": reason} when an input will not render."""
        if depth > 8:
            raise libmod.LibraryError("tool songs nested too deeply")
        song = json.loads((rev_dir / "song.json").read_text())
        tool_dir, ins = self.lib.resolve_tool_song(song)
        wavs = []
        for sid, rev in ins:
            got = self.get_or_render(sid, rev, requested_by="input of a tool song", _depth=depth + 1)
            if not got.get("path"):
                return {"error": f"input {sid} revision {rev} did not render: {(got.get('report') or {}).get('reason')}"}
            wavs.append(got["path"])
        return {"tool_dir": tool_dir, "inputs": wavs}

    def get_or_render(self, song_id: str, revision: int, requested_by: str | None = None, _depth: int = 0) -> dict:
        found = self.lookup(song_id, revision)
        if found:
            return found
        rev_dir = self.lib.revision_dir(song_id, revision)
        if not (rev_dir / "song.json").is_file():
            raise libmod.LibraryError(f"no revision {revision} of {song_id}")
        sha = libmod.dir_source_sha256(rev_dir)
        stage = {}
        if json.loads((rev_dir / "song.json").read_text()).get("engine") == "tool":
            try:
                stage = self._tool_stage(rev_dir, _depth)
            except libmod.LibraryError as e:
                stage = {"error": str(e)}
            if "error" in stage:
                return {"hit": False, "path": None, "report": {"song_id": song_id, "pass": False, "engine": "tool",
                                                                "reason": stage["error"], "sandboxed": False}}
        with exclusive(self.lib.locks):
            found = self.lookup(song_id, revision)      # another caller may have rendered while we waited
            if found:
                return found
            final = self._dir(song_id, revision)
            tmp = final.with_name(final.name + ".partial")
            shutil.rmtree(tmp, ignore_errors=True)
            if self.lib.is_cleared(song_id, revision):
                stage = {**stage, "grandfathered": True}     # cleared under the old 55 s floor: 55-60 s still airs, with a warning
            report = self.render_fn(rev_dir, tmp, self.assets, **stage)
            if not report["pass"]:
                shutil.rmtree(tmp, ignore_errors=True)
                return {"hit": False, "path": None, "report": report}
            old = self._row(song_id, revision, sha)
            if old is not None:
                self._drop(old)
            shutil.rmtree(final, ignore_errors=True)
            final.parent.mkdir(parents=True, exist_ok=True)
            os.rename(tmp, final)
            wav = final / f"{song_id}.wav"
            rel = final.relative_to(self.renders).as_posix()
            (final / "cache.json").write_text(json.dumps({"song_id": song_id, "revision": int(revision), "source_sha256": sha,
                                                          "fingerprint": self.fingerprint, "created_at": time.time()}))
            now = time.time()
            self.conn.execute("INSERT OR REPLACE INTO render_cache VALUES (?,?,?,?,?,?,?,?,?,?,?,0)",
                              (song_id, int(revision), sha, self.fingerprint, rel, report["sha256"], wav.stat().st_size,
                               report.get("duration_s"), report.get("loudness_lufs"), now, now))
            self.lib.record_render(song_id, revision, self.fingerprint, {
                "engine_version": report.get("engine_version"), "toolchain_fingerprint": self.fingerprint,
                "git_sha": self.image_id.get("git_sha"), "image_digest": self.image_id.get("image_digest"),
                "params": self.lib.revision_info(song_id, revision).get("params"), "seed": report.get("seed"),
                "sha256": report["sha256"], "loudness_lufs": report.get("loudness_lufs"),
                "peak_dbfs": report.get("peak_dbfs"), "duration_s": report.get("duration_s"),
                "rendered_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "run": None,
                "requested_by": requested_by, "sandboxed": report.get("sandboxed"),
                "wall_time_s": report.get("wall_time_s"), "scorecard": report.get("scorecard")})
            self.evict(keep=(song_id, int(revision), sha))
            return {"hit": False, "path": wav, "report": report}

    # -- scorecard backfill ---------------------------------------------------
    def outdated_scorecards(self) -> list[tuple[str, int]]:
        """(song, revision) of every cached render of the current toolchain whose scorecard is missing or from an older analyzer."""
        out = []
        for row in self.conn.execute("SELECT * FROM render_cache WHERE fingerprint=?", (self.fingerprint,)).fetchall():
            try:
                rep = json.loads((self.renders / row["path"] / f"{row['song_id']}.render.json").read_text())
            except (OSError, ValueError):
                continue
            if not scorecard_mod.current(rep):
                out.append((row["song_id"], row["revision"]))
        return out

    def rescore(self, song_id: str, revision: int) -> dict | None:
        """Recompute the scorecard of an existing cached render from its audio and store it beside the render (render.json and
        the revision's renders.json). The audio is never touched. None when there is no intact render to score."""
        import soundfile as sf
        with exclusive(self.lib.locks):
            sha = libmod.dir_source_sha256(self.lib.revision_dir(song_id, revision))
            row = self._row(song_id, revision, sha)
            if row is None:
                return None
            d = self.renders / row["path"]
            wav = d / f"{song_id}.wav"
            if not wav.is_file() or file_sha256(wav) != row["sha256"]:
                return None
            rep_path = d / f"{song_id}.render.json"
            rep = json.loads(rep_path.read_text())
            pcm, sr = sf.read(str(wav), dtype="int16", always_2d=True)
            song = json.loads((self.lib.revision_dir(song_id, revision) / "song.json").read_text())
            rep["scorecard"] = scorecard_mod.analyse(pcm, sr, scorecard_mod.declared_of(song))
            tmp = rep_path.with_name(rep_path.name + ".tmp")
            tmp.write_text(json.dumps(rep, indent=2) + "\n")
            os.replace(tmp, rep_path)
            rec = self.lib.renders(song_id, revision).get(self.fingerprint)
            if rec is not None:
                self.lib.record_render(song_id, revision, self.fingerprint, dict(rec, scorecard=rep["scorecard"]))
            return rep["scorecard"]

    # -- eviction ------------------------------------------------------------
    def _drop(self, row) -> None:
        shutil.rmtree(self.renders / row["path"], ignore_errors=True)
        self.conn.execute("DELETE FROM render_cache WHERE song_id=? AND revision=? AND source_sha256=? AND fingerprint=?",
                          (row["song_id"], row["revision"], row["source_sha256"], row["fingerprint"]))

    def total_bytes(self) -> int:
        return self.conn.execute("SELECT COALESCE(SUM(size_bytes),0) FROM render_cache").fetchone()[0]

    def evict(self, keep: tuple | None = None) -> int:
        """Evict until the total is under the cap. Unpinned rows from an older toolchain fingerprint always go. Over
        the cap, rows from an older fingerprint go next whether pinned or not (a pin only protects a render the
        station can air, which is the current toolchain's), then the least recently used unpinned current rows.
        `keep` = (song, revision, source_sha256) is the render that was just stored: never evicted by its own
        call (it is not pinned until the station's next refresh, and would otherwise be the only candidate).
        Returns the number of rows removed."""
        removed = 0
        for row in self.conn.execute("SELECT * FROM render_cache WHERE pinned=0 AND fingerprint<>?", (self.fingerprint,)).fetchall():
            self._drop(row)
            removed += 1
        while self.total_bytes() > self.max_bytes:
            rows = self.conn.execute("SELECT * FROM render_cache WHERE fingerprint<>? ORDER BY last_used_at ASC", (self.fingerprint,)).fetchall()
            rows += self.conn.execute("SELECT * FROM render_cache WHERE pinned=0 AND fingerprint=? ORDER BY last_used_at ASC", (self.fingerprint,)).fetchall()
            row = next((r for r in rows if keep is None or (r["song_id"], r["revision"], r["source_sha256"]) != tuple(keep)), None)
            if row is None:
                break      # only pinned current rows (and the fresh one) left: the cap is soft for them
            self._drop(row)
            removed += 1
        return removed

    def pin(self, song_id: str, revision: int) -> None:
        self.conn.execute("UPDATE render_cache SET pinned=1 WHERE song_id=? AND revision=? AND fingerprint=?",
                          (song_id, int(revision), self.fingerprint))

    def unpin(self, song_id: str, revision: int) -> None:
        self.conn.execute("UPDATE render_cache SET pinned=0 WHERE song_id=? AND revision=? AND fingerprint=?",
                          (song_id, int(revision), self.fingerprint))

    def rescan(self) -> int:
        """Rebuild the render_cache index from the cache.json files beside the audio (after station.db is lost)."""
        self.conn.execute("DELETE FROM render_cache")
        n = 0
        for cj in self.renders.glob("*/*/cache.json"):
            try:
                c = json.loads(cj.read_text())
                rep = json.loads((cj.parent / f"{c['song_id']}.render.json").read_text())
                wav = cj.parent / f"{c['song_id']}.wav"
                self.conn.execute("INSERT OR REPLACE INTO render_cache VALUES (?,?,?,?,?,?,?,?,?,?,?,0)",
                                  (c["song_id"], c["revision"], c["source_sha256"], c["fingerprint"],
                                   cj.parent.relative_to(self.renders).as_posix(), rep["sha256"], wav.stat().st_size,
                                   rep.get("duration_s"), rep.get("loudness_lufs"), c["created_at"], c["created_at"]))
                n += 1
            except (OSError, ValueError, KeyError):
                continue
        return n
