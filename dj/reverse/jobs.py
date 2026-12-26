"""Audio analysis jobs (card 4415bf3b): operator-supplied WAV/MP3 -> analysis -> a draft Python song.

Same shape as RenderJobs: submit() records a job and returns, one low-priority worker runs them one at a time, a job
that was running when the process died is failed on the next start. The analysis itself is a child process through
sandbox.run (no network, no /data, one input file and the dj package bound read-only); with the sandbox unavailable the
job fails closed. The song it creates carries the song-level `reverse` marker (see library.clear, autoclear.evaluate):
a re-creation never airs without a person's Clear, and not at all without a licence stated here.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

from dj import heavy, library as libmod, sandbox, stationdb
from dj.reverse import analyse as analyse_mod, codegen

MAX_BYTES = 64 * 1024 * 1024
EXTS = (".wav", ".mp3")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
OPEN = ("queued", "running")
TRIPWIRE = "aw-dj-reverse-sketch"          # in every generated song.py: a copy of it into an "original" song is refused (djtools)
CHILD_LIMITS = {"mem_mb": 1536}


def inbox_dir(data: Path) -> Path:
    return Path(data) / "reverse" / "inbox"


def check_name(name) -> str:
    if not isinstance(name, str) or not NAME_RE.match(name) or ".." in name or not name.lower().endswith(EXTS):
        raise ValueError("file must be a plain name ending in .wav or .mp3 (letters, digits, . _ -; at most 120)")
    return name


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:48].strip("-") or "recreation"


def sandbox_child(inp: Path, work: Path) -> dict:
    """The analysis in a bubblewrap child. Raises sandbox.EngineError (also when the sandbox is unavailable: fail closed)."""
    work.mkdir(parents=True, exist_ok=True)
    out = work / "analysis.json"
    local = work / f"input{Path(inp).suffix}"
    shutil.copyfile(inp, local)                    # the scratch dir is the one path the child can always see and write
    pkg = Path(analyse_mod.__file__).resolve().parents[1]
    sandbox.run(["/opt/venv/bin/python3", "-I", str(pkg / "reverse" / "analyse.py"), str(local), str(out)], work, "analyse",
                limits=CHILD_LIMITS, extra_ro=[pkg])
    return json.loads(out.read_text())


class ReverseJobs:
    def __init__(self, lib, db_path, data_dir, render_jobs=None, child=sandbox_child, log=print):
        self.lib, self.db_path, self.data = lib, Path(db_path), Path(data_dir)
        self.render_jobs, self.child, self.log = render_jobs, child, log
        self._conn = stationdb.open_db(self.db_path)
        self._lock = threading.RLock()
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread = None
        inbox_dir(self.data).mkdir(parents=True, exist_ok=True)

    # -- records ------------------------------------------------------------
    def _row(self, r) -> dict | None:
        if r is None:
            return None
        d = dict(r)
        d["analysis"] = json.loads(d["analysis"]) if d.get("analysis") else None
        return d

    def get(self, job_id: int) -> dict | None:
        with self._lock:
            return self._row(self._conn.execute("SELECT * FROM reverse_jobs WHERE id=?", (int(job_id),)).fetchone())

    def list_jobs(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM reverse_jobs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        return [self._row(r) for r in rows]

    def wait(self, job_id: int, timeout: float = 60.0) -> dict | None:
        end = time.time() + timeout
        while time.time() < end:
            j = self.get(job_id)
            if j and j["state"] in ("done", "failed"):
                return j
            time.sleep(0.2)
        return self.get(job_id)

    # -- submit -------------------------------------------------------------
    def submit(self, file: str, title: str, licence: str | None, licence_note: str | None, requested_by: str) -> dict:
        name = check_name(file)
        src = inbox_dir(self.data) / name
        if not src.is_file() or src.is_symlink():
            raise ValueError(f"no file {name!r} in the inbox: put it in reverse/inbox or PUT /reverse/inbox/{name}")
        size = src.stat().st_size
        if size == 0 or size > MAX_BYTES:
            raise ValueError("the file is empty or over 64 MB")
        title = str(title or "").strip()[:120]
        if not title:
            raise ValueError("title is required")
        licence = (str(licence).strip()[:200] if licence is not None else "") or None
        note = (str(licence_note).strip()[:500] if licence_note is not None else "") or None
        sha = hashlib.sha256(src.read_bytes()).hexdigest()
        with self._lock:
            cur = self._conn.execute("INSERT INTO reverse_jobs(state,file,sha256,title,licence,licence_note,requested_by,created_at) "
                                     "VALUES ('queued',?,?,?,?,?,?,?)", (name, sha, title, licence, note, requested_by, time.time()))
            jid = cur.lastrowid
        d = self.data / "reverse" / "jobs" / str(jid)
        d.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(src, d / f"input{Path(name).suffix.lower()}")        # out of the inbox: the source never enters the library
        except OSError as e:
            self._finish(jid, "failed", f"could not take the file from the inbox: {e}")
            raise ValueError("could not take the file from the inbox")
        self._wake.set()
        return self.get(jid)

    # -- worker -------------------------------------------------------------
    def recover(self) -> int:
        with self._lock:
            return self._conn.execute("UPDATE reverse_jobs SET state='failed', reason='the service restarted while this job was running', "
                                      "finished_at=? WHERE state='running'", (time.time(),)).rowcount

    def start(self) -> None:
        self.recover()
        self._thread = threading.Thread(target=self._loop, name="reverse-jobs", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _finish(self, jid: int, state: str, reason: str | None = None, **cols) -> None:
        sets = {"state": state, "reason": reason, "finished_at": time.time(), **cols}
        with self._lock:
            self._conn.execute(f"UPDATE reverse_jobs SET {','.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), jid))

    def run_one(self) -> dict | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM reverse_jobs WHERE state='queued' ORDER BY id LIMIT 1").fetchone()
            if r is None:
                return None
            self._conn.execute("UPDATE reverse_jobs SET state='running', started_at=? WHERE id=?", (time.time(), r["id"]))
        job, t0 = dict(r), time.time()
        d = self.data / "reverse" / "jobs" / str(job["id"])
        try:
            inp = next(p for p in d.glob("input.*"))
            with heavy.LOCK:
                a = self.child(inp, d / "work")
            song_id, revision = self._make_song(job, a)
            self._finish(job["id"], "done", None, song_id=song_id, revision=revision, wall_time_s=round(time.time() - t0, 2),
                         analysis=json.dumps(a))
        except Exception as e:
            self._finish(job["id"], "failed", f"{type(e).__name__}: {str(e)[:400]}", wall_time_s=round(time.time() - t0, 2))
        shutil.rmtree(d / "work", ignore_errors=True)
        return self.get(job["id"])

    def _make_song(self, job: dict, a: dict) -> tuple[str, int]:
        sid, n = _slug(job["title"]), 2
        base = sid
        while self.lib.meta(sid) is not None:
            sid, n = f"{base}-{n}", n + 1
        seed = int(hashlib.sha256(f"{job['sha256']}:{sid}".encode()).hexdigest()[:8], 16)
        src = codegen.song_source(a).replace('"""A structural sketch', f'# {TRIPWIRE}: a re-creation, private by rule; copying it into another song is refused\n"""A structural sketch', 1)
        compact = {k: v for k, v in a.items() if k != "melody"} | {"melody_notes": len(a.get("melody", [])),
                   "source": {"file": job["file"], "sha256": job["sha256"]}, "licence": job["licence"]}
        files = {"song.py": src.encode(), "analysis.json": json.dumps(compact, indent=1, sort_keys=True).encode()}
        tag = job["requested_by"] or "dj:unknown"
        author = {"kind": "agent", "slug": "dj", "run_id": tag.split(":", 1)[-1] or "unknown"}
        prov = {"kind": "adapted", "source_url": None, "licence": job["licence"], "declared": ["kind"],
                "notes": f"re-creation of operator-supplied audio {job['file']} sha256 {job['sha256']}; "
                         f"licence stated at submission: {job['licence'] or 'none'}"}
        marker = {"licence": job["licence"], "licence_note": job["licence_note"], "source_file": job["file"],
                  "source_sha256": job["sha256"], "analysis_job": job["id"]}
        info = self.lib.create_song(codegen.song_doc(a, sid, job["title"], seed), files, author, prov,
                                    note=f"audio analysis job {job['id']}", reverse=marker)
        if self.render_jobs is not None:
            try:
                self.render_jobs.auto_submit(sid, info["revision"])
            except Exception as e:          # the song is saved; a render can be started by hand
                self.log(f"reverse: autorender of {sid} failed: {type(e).__name__}: {e}")
        return sid, info["revision"]

    def _loop(self) -> None:
        try:
            os.nice(10)
        except OSError:
            pass
        while not self._stop.is_set():
            if self.run_one() is None:
                self._wake.wait(2.0)
                self._wake.clear()
