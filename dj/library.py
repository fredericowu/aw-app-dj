"""The song library: plain files, immutable numbered revisions, separate clearance.

Layout under <data>/library (a git worktree, see dj.mirror):

    .agents-fm-library.json                  schema_version, station_id, created_at
    songs/<id>/meta.json
    songs/<id>/revisions/<NNNN>/song.json    + source files (a render-contract song dir)
    songs/<id>/revisions/<NNNN>/revision.json   author, provenance, params, seed, source_sha256
    songs/<id>/revisions/<NNNN>/renders.json    latest render per toolchain fingerprint
    songs/<id>/clearance.jsonl               append-only clear / revoke events
    songs/<id>/meta.json deleted_at/deleted_by   soft delete (whole song): hidden everywhere, files kept until a purge
    songs/<id>/meta.json deleted_revisions       soft delete of single revisions {"<n>": {at, by, note}}: revisions() skips them
    auto-clear.jsonl                         append-only operator switch for auto-clear (dj.autoclear), off when absent
    tools/<id>/meta.json                     music tools: sandboxed Python programs, same shape as songs
    tools/<id>/revisions/<NNNN>/tool.json + tool.py + revision.json   immutable, hashed like a song revision
    lineups/<slug>.json   history/<yyyy-mm>.jsonl   dj-notes/<session>.md

A revision directory is never modified once written, except renders.json. Every
write goes through this module under an flock on <data>/locks/library.lock.
"""
from __future__ import annotations

import calendar
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

SCHEMA_VERSION = 1
MARKER = ".agents-fm-library.json"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
NOT_HASHED = ("revision.json", "renders.json")


class LibraryError(Exception):
    pass


class ReverseNoLicence(LibraryError):
    """Clearing a re-creation of someone else's audio (meta.json `reverse`) needs a licence stated at submission."""


def _now() -> float:
    return time.time()


def _iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts if ts is not None else _now()))


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _write_json(path: Path, doc) -> None:
    _atomic_write(path, (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode())


def _read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def check_slug(value: str, what: str = "id") -> str:
    if not isinstance(value, str) or not SLUG_RE.match(value):
        raise LibraryError(f"invalid {what} {value!r}: lowercase letters, digits and dashes only")
    return value


def dir_source_sha256(d: Path) -> str:
    """sha256 over song.json and every source file of a revision directory: sorted
    relative path plus bytes. renders.json and revision.json are excluded."""
    h = hashlib.sha256()
    files = sorted(p for p in d.rglob("*") if p.is_file() and p.relative_to(d).as_posix() not in NOT_HASHED
                   and not p.name.endswith(".tmp"))
    for p in files:
        data = p.read_bytes()
        h.update(p.relative_to(d).as_posix().encode() + b"\0" + str(len(data)).encode() + b"\0")
        h.update(data)
        h.update(b"\0")
    return h.hexdigest()


class Library:
    def __init__(self, data: Path):
        self.data = Path(data)
        self.root = self.data / "library"
        self.locks = self.data / "locks"
        self.last_write = 0.0          # wall clock of the last write through this object
        self._tl = threading.local()
        self._thread_lock = threading.RLock()

    # -- locking / paths -------------------------------------------------
    @contextlib.contextmanager
    def lock(self):
        with self._thread_lock:
            depth = getattr(self._tl, "depth", 0)
            if depth:
                self._tl.depth = depth + 1
                try:
                    yield
                finally:
                    self._tl.depth -= 1
                return
            self.locks.mkdir(parents=True, exist_ok=True)
            with open(self.locks / "library.lock", "a") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                self._tl.depth = 1
                try:
                    yield
                finally:
                    self._tl.depth = 0
                    fcntl.flock(f, fcntl.LOCK_UN)

    def _touch(self) -> None:
        self.last_write = _now()

    def song_dir(self, song_id: str) -> Path:
        return self.root / "songs" / check_slug(song_id, "song id")

    def revision_dir(self, song_id: str, revision: int) -> Path:
        return self.song_dir(song_id) / "revisions" / f"{int(revision):04d}"

    # -- init ------------------------------------------------------------
    def init(self) -> dict:
        with self.lock():
            marker = self.root / MARKER
            doc = _read_json(marker)
            if doc is None:
                doc = {"schema_version": SCHEMA_VERSION, "station_id": str(uuid.uuid4()), "created_at": _iso()}
                _write_json(marker, doc)
                self._touch()
            for sub in ("songs", "tools", "lineups", "history", "dj-notes"):
                (self.root / sub).mkdir(parents=True, exist_ok=True)
            return doc

    def marker(self) -> dict | None:
        return _read_json(self.root / MARKER)

    # -- songs and revisions ---------------------------------------------
    def song_ids(self) -> list[str]:
        d = self.root / "songs"
        return sorted(p.name for p in d.iterdir() if (p / "meta.json").is_file()) if d.is_dir() else []

    def meta(self, song_id: str) -> dict | None:
        return _read_json(self.song_dir(song_id) / "meta.json")

    # -- soft delete -------------------------------------------------------
    # A delete hides the whole song (every revision): Library, the DJ's tools, rotation, the queue and
    # lineups. Nothing is removed: revisions, renders and clearance.jsonl stay as they were, so a restore
    # brings the song back exactly as it was (including its clearance). Rows and files only go in a purge
    # (dj.trash), which is manual. meta.json carries the current state and an append-only trail.
    def is_deleted(self, song_id: str) -> bool:
        try:
            return bool((self.meta(song_id) or {}).get("deleted_at"))
        except LibraryError:
            return False

    def live_song_ids(self) -> list[str]:
        """Every song that is not soft-deleted: what a list shows by default."""
        return [s for s in self.song_ids() if not self.is_deleted(s)]

    def deleted_song_ids(self) -> list[str]:
        return [s for s in self.song_ids() if self.is_deleted(s)]

    def soft_delete(self, song_id: str, by: str, note: str = "") -> dict:
        with self.lock():
            meta = self.meta(song_id)
            if meta is None:
                raise LibraryError(f"no such song {song_id}")
            if meta.get("deleted_at"):
                raise LibraryError(f"song {song_id} is already deleted")
            at = _iso()
            meta.update({"deleted_at": at, "deleted_by": by})
            meta.setdefault("deletion_log", []).append({"action": "delete", "by": by, "at": at, "note": note[:500]})
            _write_json(self.song_dir(song_id) / "meta.json", meta)
            self._touch()
            return meta

    def restore(self, song_id: str, by: str, note: str = "") -> dict:
        with self.lock():
            meta = self.meta(song_id)
            if meta is None:
                raise LibraryError(f"no such song {song_id}")
            if not meta.get("deleted_at"):
                raise LibraryError(f"song {song_id} is not deleted")
            meta.update({"deleted_at": None, "deleted_by": None})
            meta.setdefault("deletion_log", []).append({"action": "restore", "by": by, "at": _iso(), "note": note[:500]})
            _write_json(self.song_dir(song_id) / "meta.json", meta)
            self._touch()
            return meta

    # Fallback rotation (operator): meta.json "rotation": false keeps every revision of the song out of the station's
    # fallback rotation. Clearance is untouched: the song can still be queued by hand. Absent or true means included.
    def in_rotation(self, song_id: str) -> bool:
        return (self.meta(song_id) or {}).get("rotation", True) is not False

    def set_rotation(self, song_id: str, include: bool, by: str, note: str = "") -> dict:
        if not isinstance(include, bool):
            raise LibraryError("include must be true or false")
        with self.lock():
            meta = self.meta(song_id)
            if meta is None:
                raise LibraryError(f"no such song {song_id}")
            at = _iso()
            meta["rotation"] = include
            meta.setdefault("rotation_log", []).append({"include": include, "by": by, "at": at, "note": note[:500]})
            _write_json(self.song_dir(song_id) / "meta.json", meta)
            self._touch()
            return meta

    def all_revisions(self, song_id: str) -> list[int]:
        """Every revision on disk, soft-deleted ones included (numbering and integrity checks)."""
        d = self.song_dir(song_id) / "revisions"
        return sorted(int(p.name) for p in d.iterdir() if p.name.isdigit() and (p / "revision.json").is_file()) if d.is_dir() else []

    def deleted_revisions(self, song_id: str) -> dict:
        return (self.meta(song_id) or {}).get("deleted_revisions") or {}

    def revisions(self, song_id: str) -> list[int]:
        """The revisions that are not soft-deleted: what every list, render backfill and rotation works from."""
        gone = self.deleted_revisions(song_id)
        return [r for r in self.all_revisions(song_id) if str(r) not in gone]

    def is_revision_deleted(self, song_id: str, revision: int) -> bool:
        return str(int(revision)) in self.deleted_revisions(song_id)

    def soft_delete_revision(self, song_id: str, revision: int, by: str, note: str = "") -> dict:
        """Hide one revision everywhere. Files, renders and clearance.jsonl stay. The last live revision cannot go
        (delete the song instead); when the current revision goes, current_revision moves to the newest live one."""
        with self.lock():
            meta = self.meta(song_id)
            if meta is None:
                raise LibraryError(f"no such song {song_id}")
            rev = int(revision)
            if rev not in self.all_revisions(song_id):
                raise LibraryError(f"no revision {rev} of {song_id}")
            if self.is_revision_deleted(song_id, rev):
                raise LibraryError(f"revision {rev} of {song_id} is already deleted")
            live = [r for r in self.revisions(song_id) if r != rev]
            if not live:
                raise LibraryError(f"revision {rev} is the last live revision of {song_id}: delete the song instead")
            at = _iso()
            meta.setdefault("deleted_revisions", {})[str(rev)] = {"at": at, "by": by, "note": note[:500]}
            if meta.get("current_revision") == rev:
                meta["current_revision"] = live[-1]
            meta.setdefault("deletion_log", []).append({"action": "delete_revision", "revision": rev, "by": by, "at": at, "note": note[:500]})
            _write_json(self.song_dir(song_id) / "meta.json", meta)
            self._touch()
            return meta

    def revision_info(self, song_id: str, revision: int) -> dict | None:
        return _read_json(self.revision_dir(song_id, revision) / "revision.json")

    def _write_revision(self, song_id: str, revision: int, song_json: dict, files: dict[str, bytes],
                        author: dict, provenance: dict, params: dict | None, seed, note: str,
                        parent: int | None, extra: dict | None = None) -> dict:
        for k in ("id", "title", "engine", "entry", "seed"):
            if k not in song_json:
                raise LibraryError(f"song.json missing {k!r}")
        if song_json["id"] != song_id:
            raise LibraryError("song.json id does not match the song id")
        if song_json["entry"] not in files and not (song_json["engine"] == "tool" and song_json["entry"] == "song.json"):
            raise LibraryError(f"entry file {song_json['entry']!r} is not among the files")
        if not provenance or "kind" not in provenance:
            raise LibraryError("provenance.kind is required (original, adapted or external_ref)")
        if provenance["kind"] not in ("original", "adapted", "external_ref"):
            raise LibraryError(f"unknown provenance kind {provenance['kind']!r}")
        final = self.revision_dir(song_id, revision)
        if final.exists():
            raise LibraryError(f"revision {revision} of {song_id} already exists")
        tmp = final.with_name(final.name + ".partial")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        for name, data in files.items():
            rel = Path(name)
            if rel.is_absolute() or ".." in rel.parts or rel.name in NOT_HASHED or name == "song.json":
                raise LibraryError(f"bad source file name {name!r}")
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp / rel).write_bytes(data)
        (tmp / "song.json").write_text(json.dumps(song_json, indent=2, sort_keys=True) + "\n")
        info = {**(extra or {}), "revision": revision, "parent": parent, "created_at": _iso(), "author": author,
                "provenance": provenance, "params": params if params is not None else song_json.get("params", {}),
                "seed": seed if seed is not None else song_json["seed"],
                "source_sha256": dir_source_sha256(tmp), "note": note}
        _write_json(tmp / "revision.json", info)   # revision.json is not hashed: extra (e.g. via=editor) never moves the source hash
        os.rename(tmp, final)
        return info

    def create_song(self, song_json: dict, files: dict[str, bytes], author: dict, provenance: dict,
                    note: str = "", params: dict | None = None, seed=None, reverse: dict | None = None) -> dict:
        """reverse: the permanent re-creation marker {"licence": str|None, ...} of a song rebuilt from someone's audio.
        It lives in meta.json, so no later revision can restate it away (add_revision keeps meta).
        Only the audio-analysis submission path (reverse-engineering slice 1, PR 3) passes it; the MCP create_song
        tool and the HTTP routes do not accept it, so the gate is dormant until that path lands."""
        song_id = check_slug(song_json.get("id", ""), "song id")
        with self.lock():
            if (self.song_dir(song_id) / "meta.json").exists():
                raise LibraryError(f"song {song_id} already exists")
            info = self._write_revision(song_id, 1, song_json, files, author, provenance, params, seed, note, None)
            meta = {"id": song_id, "title": song_json["title"], "engine": song_json["engine"],
                    "created_at": info["created_at"], "created_by": author, "current_revision": 1,
                    "archived": False}
            if reverse is not None:
                meta["reverse"] = dict(reverse)
            _write_json(self.song_dir(song_id) / "meta.json", meta)
            self._touch()
            return info

    def add_revision(self, song_id: str, song_json: dict, files: dict[str, bytes], author: dict,
                     provenance: dict, note: str = "", params: dict | None = None, seed=None,
                     parent: int | None = None, extra: dict | None = None) -> dict:
        """parent: the live revision this one is made from (default: the latest, which is what the DJ's path always did).
        The new number is always one past the highest ever written, whatever the parent. extra: more revision.json fields."""
        with self.lock():
            meta = self.meta(song_id)
            if meta is None:
                raise LibraryError(f"no such song {song_id}")
            if meta.get("deleted_at"):
                raise LibraryError(f"song {song_id} is deleted: restore it before adding a revision")
            latest = self.all_revisions(song_id)[-1]
            if parent is None:
                parent = latest
            elif int(parent) not in self.revisions(song_id):
                raise LibraryError(f"parent revision {parent} of {song_id} does not exist or was deleted")
            info = self._write_revision(song_id, latest + 1, song_json, files, author, provenance,
                                        params, seed, note, int(parent), extra)
            meta.update({"current_revision": info["revision"], "title": song_json["title"], "engine": song_json["engine"]})
            _write_json(self.song_dir(song_id) / "meta.json", meta)
            self._touch()
            return info

    def import_seed(self, seed_dir: Path) -> dict | None:
        """Import a committed seed song dir as revision 1. A song already in the library is left alone."""
        song_json = json.loads((seed_dir / "song.json").read_text())
        song_json.pop("cleared_for_broadcast", None)
        song_id = song_json["id"]
        with self.lock():
            if self.meta(song_id) is not None:
                return None
            files = {p.relative_to(seed_dir).as_posix(): p.read_bytes() for p in sorted(seed_dir.rglob("*"))
                     if p.is_file() and p.name != "song.json"}
            prov = dict(song_json.pop("provenance", {"kind": "original"}))
            created_by = prov.pop("created_by", {})
            author = {"kind": "agent", "slug": created_by.get("agent_slug", "unknown"),
                      "run_id": created_by.get("run_id")}
            return self.create_song(song_json, files, author, prov, note="seed song imported from the image")

    # -- renders.json (the one mutable file in a revision) ------------------
    def record_render(self, song_id: str, revision: int, fingerprint: str, record: dict) -> None:
        with self.lock():
            p = self.revision_dir(song_id, revision) / "renders.json"
            doc = _read_json(p, {})
            doc[fingerprint] = record
            _write_json(p, doc)
            self._touch()

    def renders(self, song_id: str, revision: int) -> dict:
        return _read_json(self.revision_dir(song_id, revision) / "renders.json", {})

    # -- human ratings (songs/<id>/ratings.json: {"<rev>": {"<rater>": {"stars", "at"}}}) ------
    def ratings_doc(self, song_id: str) -> dict:
        return _read_json(self.song_dir(song_id) / "ratings.json", {})

    def rate(self, song_id: str, revision: int, rater: str, stars: int | None) -> dict:
        """One 1-5 rating per person per revision; setting it again replaces it, stars=None removes it."""
        if stars is not None and (isinstance(stars, bool) or not isinstance(stars, int) or not 1 <= stars <= 5):
            raise LibraryError("stars must be an integer from 1 to 5 (or null to clear)")
        if int(revision) not in self.all_revisions(song_id):
            raise LibraryError(f"no revision {revision} of {song_id}")
        with self.lock():
            p = self.song_dir(song_id) / "ratings.json"
            doc = _read_json(p, {})
            mine = doc.setdefault(str(int(revision)), {})
            if stars is None:
                mine.pop(rater, None)
            else:
                mine[rater] = {"stars": stars, "at": _iso()}
            if not mine:
                doc.pop(str(int(revision)), None)
            _write_json(p, doc)
            self._touch()
        return self.rating_summary(song_id, revision, rater)

    @staticmethod
    def _summarise(votes: list[int], mine: int | None) -> dict:
        return {"avg": round(sum(votes) / len(votes), 2) if votes else None, "count": len(votes), "mine": mine}

    def rating_summary(self, song_id: str, revision: int, rater: str | None = None, doc: dict | None = None) -> dict:
        doc = self.ratings_doc(song_id) if doc is None else doc
        rows = doc.get(str(int(revision)), {})
        return self._summarise([v["stars"] for v in rows.values()], (rows.get(rater) or {}).get("stars") if rater else None)

    def song_rating(self, song_id: str, doc: dict | None = None) -> dict:
        """Aggregate over every rating of every revision of the song."""
        doc = self.ratings_doc(song_id) if doc is None else doc
        return self._summarise([v["stars"] for rows in doc.values() for v in rows.values()], None)

    # -- feedback labels (songs/<id>/feedback.jsonl, append-only: a retraction is a new line) ------------
    FEEDBACK_VERDICTS = ("like", "dislike")
    ELEMENT_MAX, FEEDBACK_NOTE_MAX = 60, 300

    def _feedback_path(self, song_id: str) -> Path:
        return self.song_dir(song_id) / "feedback.jsonl"

    def feedback_lines(self, song_id: str) -> list[dict]:
        p = self._feedback_path(song_id)
        out = []
        if p.is_file():
            for line in p.read_text().splitlines():
                if line.strip():
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
        return out

    def _feedback_write(self, song_id: str, line: dict) -> dict:
        p = self._feedback_path(song_id)
        with open(p, "a") as f:
            f.write(json.dumps(line, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self._touch()
        return line

    @staticmethod
    def _seconds(v, what: str):
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v < 0 or v > 86400:
            raise LibraryError(f"{what} must be a number of seconds from 0 to 86400")
        return float(v)

    def feedback_append(self, song_id: str, revision: int, by: str, verdict: str, element: str | None = None,
                        t_start_s=None, t_end_s=None, note: str | None = None) -> dict:
        """A like or dislike of a whole revision (no element) or of one element of it (free text such as "bass", with an
        optional time range). Stored with who, when, song, revision and the source hash the label was made against."""
        if verdict not in self.FEEDBACK_VERDICTS:
            raise LibraryError("verdict must be like or dislike")
        element = element.strip() if isinstance(element, str) else element
        if element is not None and (not isinstance(element, str) or not element or len(element) > self.ELEMENT_MAX):
            raise LibraryError(f"element must be 1 to {self.ELEMENT_MAX} characters")
        if note is not None and (not isinstance(note, str) or len(note) > self.FEEDBACK_NOTE_MAX):
            raise LibraryError(f"note must be at most {self.FEEDBACK_NOTE_MAX} characters")
        t0, t1 = self._seconds(t_start_s, "t_start_s"), self._seconds(t_end_s, "t_end_s")
        if (t0 is not None or t1 is not None) and element is None:
            raise LibraryError("a time range needs an element label")
        if t0 is not None and t1 is not None and t1 < t0:
            raise LibraryError("t_end_s must not be before t_start_s")
        with self.lock():
            if self.meta(song_id) is None or int(revision) not in self.all_revisions(song_id):
                raise LibraryError(f"no revision {revision} of {song_id}")
            line = {"id": uuid.uuid4().hex[:12], "action": "label", "at": _iso(), "by": by, "song_id": song_id,
                    "revision": int(revision), "source_sha256": dir_source_sha256(self.revision_dir(song_id, revision)),
                    "verdict": verdict, "scope": "revision" if element is None else "element"}
            for k, v in (("element", element), ("t_start_s", t0), ("t_end_s", t1), ("note", note or None)):
                if v is not None:
                    line[k] = v
            return self._feedback_write(song_id, line)

    def feedback_retract(self, song_id: str, ref: str, by: str) -> dict:
        """Retract one of your own labels. The original line stays; the retraction is a new line pointing at it."""
        with self.lock():
            lines = self.feedback_lines(song_id)
            orig = next((l for l in lines if l.get("id") == ref and l.get("action") == "label"), None)
            if orig is None:
                raise LibraryError(f"no label {ref!r} on {song_id}")
            if orig.get("by") != by:
                raise LibraryError("you can only retract your own labels")
            if any(l.get("action") == "retract" and l.get("ref") == ref for l in lines):
                raise LibraryError("that label is already retracted")
            line = {"id": uuid.uuid4().hex[:12], "action": "retract", "at": _iso(), "by": by, "song_id": song_id,
                    "revision": orig["revision"], "source_sha256": orig.get("source_sha256"), "verdict": orig.get("verdict"),
                    "scope": orig.get("scope"), "ref": ref}
            return self._feedback_write(song_id, line)

    def feedback(self, song_id: str | None = None, since: str | None = None) -> list[dict]:
        """The labeled dataset: every line (labels and retractions) of one song or of all songs, oldest first.
        since: an ISO timestamp, keeps lines made at or after it."""
        ids = [song_id] if song_id else self.song_ids()
        rows = [l for sid in ids for l in self.feedback_lines(sid)]
        if since:
            rows = [l for l in rows if str(l.get("at", "")) >= since]
        return sorted(rows, key=lambda l: (l.get("at", ""), l.get("song_id", "")))

    # -- clearance ---------------------------------------------------------
    def _clearance_path(self, song_id: str) -> Path:
        return self.song_dir(song_id) / "clearance.jsonl"

    def clearance_events(self, song_id: str) -> list[dict]:
        p = self._clearance_path(song_id)
        out = []
        if p.is_file():
            for line in p.read_text().splitlines():
                if line.strip():
                    out.append(json.loads(line))
        return out

    def _clearance_append(self, song_id: str, action: str, revision: int, by: str, note: str, extra: dict | None = None) -> dict:
        with self.lock():
            if int(revision) not in self.revisions(song_id):
                raise LibraryError(f"no revision {revision} of {song_id}")
            ev = {**(extra or {}), "action": action, "revision": int(revision),
                  "source_sha256": dir_source_sha256(self.revision_dir(song_id, revision)),
                  "by": by, "at": _iso(), "note": note}
            p = self._clearance_path(song_id)
            with open(p, "a") as f:
                f.write(json.dumps(ev, sort_keys=True) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self._touch()
            return ev

    def clear(self, song_id: str, revision: int, by: str, note: str = "", extra: dict | None = None) -> dict:
        """extra: more fields for the event (auto-clear records its rule, render job and toolchain fingerprint).
        A re-creation (meta `reverse`) with no stated licence is refused here, for every caller."""
        rv = (self.meta(song_id) or {}).get("reverse")
        if rv is not None and not str((rv or {}).get("licence") or "").strip():
            raise ReverseNoLicence(f"{song_id} is a re-creation of someone else's audio and no licence was stated at submission")
        return self._clearance_append(song_id, "clear", revision, by, note, extra)

    def revoke(self, song_id: str, revision: int, by: str, note: str = "", extra: dict | None = None) -> dict:
        return self._clearance_append(song_id, "revoke", revision, by, note, extra)

    def is_cleared(self, song_id: str, revision: int) -> bool:
        """The only answer the mixer may use: the last clearance event for this revision
        is 'clear' and the source hash it recorded equals the hash of the files on disk, and the song is not
        soft-deleted (a restore brings the clearance back untouched: the log is never edited)."""
        if self.is_deleted(song_id) or self.is_revision_deleted(song_id, revision):
            return False
        try:
            d = self.revision_dir(song_id, revision)
            events = [e for e in self.clearance_events(song_id) if e["revision"] == int(revision)]
        except (LibraryError, ValueError, OSError):
            return False
        if not events or events[-1]["action"] != "clear" or not d.is_dir():
            return False
        return events[-1]["source_sha256"] == dir_source_sha256(d)

    # -- music tools -------------------------------------------------------
    def tool_dir(self, tool_id: str) -> Path:
        return self.root / "tools" / check_slug(tool_id, "tool id")

    def tool_revision_dir(self, tool_id: str, revision: int) -> Path:
        return self.tool_dir(tool_id) / "revisions" / f"{int(revision):04d}"

    def tool_ids(self) -> list[str]:
        d = self.root / "tools"
        return sorted(p.name for p in d.iterdir() if (p / "meta.json").is_file()) if d.is_dir() else []

    def tool_meta(self, tool_id: str) -> dict | None:
        return _read_json(self.tool_dir(tool_id) / "meta.json")

    def tool_revisions(self, tool_id: str) -> list[int]:
        d = self.tool_dir(tool_id) / "revisions"
        return sorted(int(p.name) for p in d.iterdir() if p.name.isdigit() and (p / "revision.json").is_file()) if d.is_dir() else []

    def tool_revision_info(self, tool_id: str, revision: int) -> dict | None:
        return _read_json(self.tool_revision_dir(tool_id, revision) / "revision.json")

    def _write_tool_revision(self, tool_id: str, revision: int, title: str, description: str, source: bytes,
                             author: dict, note: str, parent: int | None) -> dict:
        final = self.tool_revision_dir(tool_id, revision)
        if final.exists():
            raise LibraryError(f"revision {revision} of tool {tool_id} already exists")
        if not source.strip():
            raise LibraryError("tool source is empty")
        tmp = final.with_name(final.name + ".partial")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        (tmp / "tool.py").write_bytes(source)
        (tmp / "tool.json").write_text(json.dumps({"id": tool_id, "title": title, "description": description,
                                                   "entry": "tool.py", "language": "python"}, indent=2, sort_keys=True) + "\n")
        info = {"revision": revision, "parent": parent, "created_at": _iso(), "author": author,
                "source_sha256": dir_source_sha256(tmp), "note": note}
        _write_json(tmp / "revision.json", info)
        os.rename(tmp, final)
        return info

    def create_tool(self, tool_id: str, title: str, source: bytes, author: dict, description: str = "", note: str = "") -> dict:
        check_slug(tool_id, "tool id")
        with self.lock():
            if (self.tool_dir(tool_id) / "meta.json").exists():
                raise LibraryError(f"tool {tool_id} already exists")
            info = self._write_tool_revision(tool_id, 1, title, description, source, author, note, None)
            _write_json(self.tool_dir(tool_id) / "meta.json", {"id": tool_id, "title": title, "created_at": info["created_at"],
                                                              "created_by": author, "current_revision": 1})
            self._touch()
            return info

    def add_tool_revision(self, tool_id: str, source: bytes, author: dict, title: str | None = None,
                          description: str = "", note: str = "") -> dict:
        with self.lock():
            meta = self.tool_meta(tool_id)
            if meta is None:
                raise LibraryError(f"no such tool {tool_id}")
            parent = self.tool_revisions(tool_id)[-1]
            info = self._write_tool_revision(tool_id, parent + 1, title or meta["title"], description, source, author, note, parent)
            meta.update({"current_revision": info["revision"], "title": title or meta["title"]})
            _write_json(self.tool_dir(tool_id) / "meta.json", meta)
            self._touch()
            return info

    def _tool_song_doc(self, song_json: dict, tool: dict, inputs: list[dict], params: dict) -> dict:
        """song.json of a tool song. The tool revision and every input are pinned by source
        hash. An input must be a cleared revision now; the pins keep it what it was."""
        tid, trev = tool.get("id"), int(tool.get("revision", 0))
        tinfo = self.tool_revision_info(tid, trev) if tid and self.tool_meta(tid) else None
        if tinfo is None:
            raise LibraryError(f"no revision {trev} of tool {tid}")
        pins = []
        for i in inputs or []:
            sid, rev = i.get("song_id"), int(i.get("revision", 0))
            if self.meta(sid) is None or rev not in self.revisions(sid):
                raise LibraryError(f"input {sid} revision {rev} does not exist")
            if self.is_deleted(sid):
                raise LibraryError(f"input {sid} is deleted")
            if not self.is_cleared(sid, rev):
                raise LibraryError(f"input {sid} revision {rev} is not cleared")
            pins.append({"song_id": sid, "revision": rev, "source_sha256": dir_source_sha256(self.revision_dir(sid, rev))})
        return {**song_json, "engine": "tool", "entry": "song.json", "params": params or {},
                "tool": {"id": tid, "revision": trev, "source_sha256": tinfo["source_sha256"]}, "inputs": pins}

    def create_tool_song(self, song_json: dict, tool: dict, inputs: list[dict], params: dict, author: dict,
                         provenance: dict, note: str = "") -> dict:
        """A song whose engine is a stored tool (see _tool_song_doc)."""
        doc = self._tool_song_doc(song_json, tool, inputs, params)
        return self.create_song(doc, {}, author, provenance, note=note, params=params or {})

    def add_tool_song_revision(self, song_id: str, song_json: dict, tool: dict, inputs: list[dict], params: dict, author: dict,
                               provenance: dict, note: str = "", parent: int | None = None, extra: dict | None = None,
                               seed=None) -> dict:
        """A new revision of a tool song: same pin building as create_tool_song, written through add_revision."""
        doc = self._tool_song_doc(song_json, tool, inputs, params)
        return self.add_revision(song_id, doc, {}, author, provenance, note=note, params=params or {}, seed=seed,
                                 parent=parent, extra=extra)

    def resolve_tool_song(self, song_json: dict) -> tuple[Path, list[tuple[str, int]]]:
        """(tool revision dir, [(song_id, revision) of each input]) for a tool song, after checking every
        pin against the files on disk. Raises LibraryError on any mismatch: a tool song never renders from
        a tool or an input that is not exactly what it was created against."""
        t = song_json.get("tool") or {}
        try:
            d = self.tool_revision_dir(t["id"], t["revision"])
        except (KeyError, ValueError, TypeError):
            raise LibraryError("tool song has no tool pin")
        if not d.is_dir() or dir_source_sha256(d) != t.get("source_sha256"):
            raise LibraryError(f"tool {t.get('id')} revision {t.get('revision')} is missing or changed")
        ins = []
        for i in song_json.get("inputs") or []:
            rd = self.revision_dir(i["song_id"], i["revision"])
            if not rd.is_dir() or dir_source_sha256(rd) != i.get("source_sha256"):
                raise LibraryError(f"input {i['song_id']} revision {i['revision']} is missing or changed")
            ins.append((i["song_id"], int(i["revision"])))
        return d, ins

    # -- lineups -----------------------------------------------------------
    def save_lineup(self, slug: str, name: str, author: str, entries: list[dict]) -> dict:
        check_slug(slug, "lineup slug")
        clean = []
        for e in entries:
            if int(e["revision"]) not in self.revisions(e["song_id"]):
                raise LibraryError(f"lineup entry {e['song_id']} revision {e['revision']} does not exist")
            if self.is_deleted(e["song_id"]):
                raise LibraryError(f"lineup entry {e['song_id']} is deleted")
            clean.append({"song_id": e["song_id"], "revision": int(e["revision"]),
                          "crossfade_s": float(e.get("crossfade_s", 0))})
        with self.lock():
            p = self.root / "lineups" / f"{slug}.json"
            old = _read_json(p, {})
            doc = {"name": name, "author": author, "created": old.get("created", _iso()), "updated": _iso(),
                   "entries": clean}
            _write_json(p, doc)
            self._touch()
            return doc

    def load_lineup(self, slug: str) -> dict | None:
        return _read_json(self.root / "lineups" / f"{check_slug(slug, 'lineup slug')}.json")

    def lineup_slugs(self) -> list[str]:
        d = self.root / "lineups"
        return sorted(p.stem for p in d.glob("*.json")) if d.is_dir() else []

    # -- history and notes ---------------------------------------------------
    def append_play(self, song_id: str, revision: int, started_at: float, ended_at: float | None,
                    source: str) -> None:
        if source not in ("queue", "fallback"):
            raise LibraryError("source must be 'queue' or 'fallback'")
        line = json.dumps({"song_id": song_id, "revision": int(revision), "started_at": _iso(started_at),
                           "ended_at": _iso(ended_at) if ended_at else None, "source": source}, sort_keys=True)
        with self.lock():
            p = self.root / "history" / (time.strftime("%Y-%m", time.gmtime(started_at)) + ".jsonl")
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a") as f:
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
            self._touch()

    def history(self) -> list[dict]:
        out = []
        for p in sorted((self.root / "history").glob("*.jsonl")):
            out += [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
        return out

    def recent_plays(self, limit: int = 10) -> list[dict]:
        """The newest completed plays first, with epoch times. Reads the newest month files only as far as needed."""
        def epoch(v):
            try:
                return float(calendar.timegm(time.strptime(v, "%Y-%m-%dT%H:%M:%SZ"))) if v else None
            except (TypeError, ValueError):
                return None
        out: list[dict] = []
        for p in sorted((self.root / "history").glob("*.jsonl"), reverse=True):
            for x in reversed(p.read_text().splitlines()):
                if not x.strip():
                    continue
                try:
                    h = json.loads(x)
                except ValueError:
                    continue
                out.append({"song_id": h.get("song_id"), "revision": h.get("revision"),
                            "start": epoch(h.get("started_at")), "end": epoch(h.get("ended_at"))})
                if len(out) >= limit:
                    return out
        return out

    def save_note(self, session: str, text: str) -> None:
        check_slug(session, "session")
        with self.lock():
            _atomic_write(self.root / "dj-notes" / f"{session}.md", text.encode())
            self._touch()

    def append_note(self, session: str, entry: str, max_bytes: int) -> None:
        """Append one entry to a session's notes; earlier entries are kept."""
        check_slug(session, "session")
        with self.lock():
            f = self.root / "dj-notes" / f"{session}.md"
            old = f.read_text() if f.is_file() else ""
            new = (old + "\n" if old else "") + entry
            if len(new.encode()) > max_bytes:
                raise ValueError("notes for this session would exceed %d bytes" % max_bytes)
            _atomic_write(f, new.encode())
            self._touch()

    def read_note(self, session: str) -> str | None:
        p = self.root / "dj-notes" / f"{check_slug(session, 'session')}.md"
        return p.read_text() if p.is_file() else None

    # -- integrity -----------------------------------------------------------
    def verify(self) -> list[dict]:
        """Recompute every revision's source_sha256 and compare with revision.json."""
        out = []
        for sid in self.song_ids():
            for rev in self.all_revisions(sid):
                expected = (self.revision_info(sid, rev) or {}).get("source_sha256")
                actual = dir_source_sha256(self.revision_dir(sid, rev))
                out.append({"song_id": sid, "revision": rev, "expected": expected, "actual": actual,
                            "ok": expected == actual})
        return out

    def status(self) -> dict:
        songs = self.song_ids()
        return {"initialised": self.marker() is not None, "station_id": (self.marker() or {}).get("station_id"),
                "songs": len(songs), "deleted_songs": len(self.deleted_song_ids()), "revisions": sum(len(self.revisions(s)) for s in songs),
                "lineups": len(self.lineup_slugs()), "tools": len(self.tool_ids())}
