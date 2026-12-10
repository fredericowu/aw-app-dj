"""Render jobs: one sequential, low-priority worker in front of the render cache.

submit() records a job and returns at once; the worker runs one job at a time through
RenderCache.get_or_render (so every render is sandboxed and lands in the capped cache exactly as
before). A failed job keeps its reason and the limit that stopped it. A job that was running when
the process died is marked failed on the next start, never left running. Cards 05 and 06 call
submit/get/list_jobs in process; no HTTP route is added here.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

from dj import rendercache, stationdb


def _limit_of(reason: str) -> str | None:
    m = re.search(r"stopped: (.*?(?:limit [^;|]*))", reason or "")
    return m.group(1).strip() if m else ("sandbox unavailable" if (reason or "").startswith("sandbox unavailable") else None)


def peak_feed_entry(song_id: str, revision, rep: dict, ok: bool, reason: str | None):
    """(kind, detail JSON) for the DJ activity feed when a render hit the peak ceiling, else None.
    Shared by the job queue and the station's own render worker so both log the same thing."""
    r = rep.get("peak_retry")
    if r:
        kind, text = "render_peak_retry", (f"{song_id} r{revision}: peak {r['first_peak_dbfs']} dBFS was {r['over_db']} dB over the "
                                           f"-1 dBFS ceiling; retried once at -{r['cut_db']} dB -> {'passed' if ok else 'failed again'}")
    elif not ok and "above" in (reason or "") and "ceiling" in (reason or ""):
        kind, text = "render_failed", f"{song_id} r{revision}: {reason}"
    else:
        return None
    return kind, json.dumps({"text": text, "reason": reason}, sort_keys=True)


class RenderJobs:
    def __init__(self, lib, db_path, image_id: dict | None = None, assets=None, render_fn=None, max_mb=None):
        self.lib, self.db_path = lib, db_path
        self._kw = {k: v for k, v in dict(image_id=image_id, assets=assets, render_fn=render_fn, max_mb=max_mb).items() if v is not None}
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._conn = stationdb.open_db(db_path)
        self._lock = threading.Lock()

    # -- API ------------------------------------------------------------------
    def submit(self, song_id: str, revision: int, requested_by: str = "unknown") -> dict:
        with self._lock:
            cur = self._conn.execute("INSERT INTO render_jobs(song_id,revision,requested_by,state,created_at) VALUES (?,?,?,?,?)",
                                     (song_id, int(revision), requested_by, "queued", time.time()))
            jid = cur.lastrowid
        self._wake.set()
        return self.get(jid)

    def get(self, job_id: int) -> dict | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM render_jobs WHERE id=?", (job_id,)).fetchone()
        return dict(r) if r else None

    def list_jobs(self, limit: int = 50) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute("SELECT * FROM render_jobs ORDER BY id DESC LIMIT ?", (limit,))]

    def wait(self, job_id: int, timeout: float = 600.0) -> dict | None:
        end = time.time() + timeout
        while time.time() < end:
            j = self.get(job_id)
            if j and j["state"] in ("done", "failed"):
                return j
            time.sleep(0.2)
        return self.get(job_id)

    # -- worker -----------------------------------------------------------------
    def recover(self) -> int:
        """Mark every job left 'running' by a previous process as failed."""
        with self._lock:
            cur = self._conn.execute("UPDATE render_jobs SET state='failed', reason='the service restarted while this job was running', "
                                     "limit_hit='restart', finished_at=? WHERE state='running'", (time.time(),))
            return cur.rowcount

    def start(self) -> None:
        self.recover()
        self._thread = threading.Thread(target=self._loop, name="render-jobs", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _next(self):
        with self._lock:
            r = self._conn.execute("SELECT * FROM render_jobs WHERE state='queued' ORDER BY id LIMIT 1").fetchone()
            if r is None:
                return None
            self._conn.execute("UPDATE render_jobs SET state='running', started_at=? WHERE id=?", (time.time(), r["id"]))
            return dict(r)

    def _feed(self, job: dict, rep: dict, ok: bool, reason: str | None) -> None:
        entry = peak_feed_entry(job["song_id"], job["revision"], rep, ok, reason)
        if entry is None:
            return
        with self._lock:
            self._conn.execute("INSERT INTO activity(at,kind,song_id,revision,detail) VALUES (?,?,?,?,?)",
                               (time.time(), entry[0], job["song_id"], job["revision"], entry[1]))

    def run_one(self, cache) -> dict | None:
        job = self._next()
        if job is None:
            return None
        t0, ok, reason, hit, sandboxed = time.time(), False, None, None, None
        try:
            got = cache.get_or_render(job["song_id"], job["revision"], requested_by=job["requested_by"])
            rep = got.get("report") or {}
            ok, hit, sandboxed = bool(got.get("path")), bool(got.get("hit")), rep.get("sandboxed")
            reason = None if ok else str(rep.get("reason") or "render failed")
            if not got.get("hit"):
                self._feed(job, rep, ok, reason)
        except Exception as e:
            reason = f"{type(e).__name__}: {e}"
        with self._lock:
            self._conn.execute("UPDATE render_jobs SET state=?, reason=?, limit_hit=?, cache_hit=?, sandboxed=?, finished_at=?, wall_time_s=? WHERE id=?",
                               ("done" if ok else "failed", reason, None if ok else _limit_of(reason), None if hit is None else int(hit),
                                None if sandboxed is None else int(bool(sandboxed)), time.time(), round(time.time() - t0, 2), job["id"]))
        return self.get(job["id"])

    def _loop(self) -> None:
        try:
            os.nice(10)
        except OSError:
            pass
        conn = stationdb.open_db(self.db_path)
        cache = rendercache.RenderCache(conn, self.lib, **self._kw)
        while not self._stop.is_set():
            if self.run_one(cache) is None:
                self._wake.wait(1.0)
                self._wake.clear()
