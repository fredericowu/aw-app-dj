"""Render jobs: one sequential, low-priority worker in front of the render cache.

submit() records a job and returns at once; the worker runs one job at a time through
RenderCache.get_or_render (so every render is sandboxed and lands in the capped cache exactly as
before). A failed job keeps its reason and the limit that stopped it. A job that was running when
the process died is marked failed on the next start, never left running. Cards 05 and 06 call
submit/get/list_jobs in process; no HTTP route is added here.

Autorender: every new song or revision is submitted here as requested_by "auto" right after it is written
(auto_submit), and on boot backfill() queues EVERY revision that should be playable and has no render under this toolchain (queued songs first, then
rotation, then the rest) and the single serial worker works through all of them; a revision whose last job failed is tried once
more per boot (a failure under an older toolchain may pass now). auto_submit skips a revision that already has a queued/running
job, a valid cached render for this toolchain, or a failed job (a failure stays failed until someone presses Retry: autorender
never loops). The panel's "Render all missing" does the same as the boot backfill on demand (render_missing()).
DJ_AUTORENDER=false (app setting `autorender`) turns both off; explicit Render clicks and DJ render calls still work.

on_done(job, cache), when set, is called after every finished job (container/server.py wires auto-clear there). This module never
clears anything itself.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

from dj import heavy
from dj import library as libmod
from dj import rendercache, stationdb

AUTO = "auto"
AUTO_BACKFILL = "auto:backfill"
OPEN = ("queued", "running")


def autorender_enabled() -> bool:
    """On unless DJ_AUTORENDER says off (the app setting arrives as text: True/False)."""
    return (os.environ.get("DJ_AUTORENDER") or "true").strip().lower() not in ("0", "false", "off", "no")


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
        self._rescore_all = threading.Event()      # set by render_missing: re-list the scorecards that need recomputing
        self._thread: threading.Thread | None = None
        self._conn = stationdb.open_db(db_path)
        self._lock = threading.Lock()
        self._peek_cache = None
        self.on_done = None

    # -- API ------------------------------------------------------------------
    def submit(self, song_id: str, revision: int, requested_by: str = "unknown", unless_failed: bool = False) -> dict | None:
        """Queue a render. A (song, revision) that already has a queued or running job gets that job back.
        unless_failed (autorender): None instead of a new job when the newest job failed, checked under the same lock
        as the insert, so a failure recorded after the caller's own check still is not retried automatically."""
        with self._lock:
            r = self._conn.execute("SELECT id FROM render_jobs WHERE song_id=? AND revision=? AND state IN ('queued','running') "
                                   "ORDER BY id LIMIT 1", (song_id, int(revision))).fetchone()
            last = None if r is not None or not unless_failed else self._conn.execute(
                "SELECT state FROM render_jobs WHERE song_id=? AND revision=? ORDER BY id DESC LIMIT 1", (song_id, int(revision))).fetchone()
            if r is not None:
                jid = r["id"]
            elif last is not None and last["state"] == "failed":
                return None
            else:
                jid = self._conn.execute("INSERT INTO render_jobs(song_id,revision,requested_by,state,created_at) VALUES (?,?,?,?,?)",
                                         (song_id, int(revision), requested_by, "queued", time.time())).lastrowid
        self._wake.set()
        return self.get(jid)

    def busy(self) -> bool:
        """True while any job is queued or running. Read only: a draft render (dj.drafts) asks this to yield to the Library."""
        with self._lock:
            return self._conn.execute("SELECT 1 FROM render_jobs WHERE state IN ('queued','running') LIMIT 1").fetchone() is not None

    def get(self, job_id: int) -> dict | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM render_jobs WHERE id=?", (job_id,)).fetchone()
        return dict(r) if r else None

    def list_jobs(self, limit: int = 50) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute("SELECT * FROM render_jobs ORDER BY id DESC LIMIT ?", (limit,))]

    def latest(self, song_id: str, revision: int) -> dict | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM render_jobs WHERE song_id=? AND revision=? ORDER BY id DESC LIMIT 1",
                                   (song_id, int(revision))).fetchone()
        return dict(r) if r else None

    def latest_all(self) -> dict:
        """{(song_id, revision): newest job} for every revision that ever had a job (one query, for the library view)."""
        with self._lock:
            rows = self._conn.execute("SELECT j.* FROM render_jobs j JOIN (SELECT MAX(id) id FROM render_jobs "
                                      "GROUP BY song_id, revision) m ON j.id=m.id").fetchall()
        return {(r["song_id"], r["revision"]): dict(r) for r in rows}

    def _pc(self):
        if self._peek_cache is None:
            self._peek_cache = rendercache.RenderCache(self._conn, self.lib, **self._kw)
        return self._peek_cache

    def _cached(self, song_id: str, revision: int) -> bool:
        """A valid cached render: lookup() checks the file and its hash (and drops a row whose audio is gone),
        the same check the preview route makes, so a lost WAV is rendered again rather than skipped."""
        with self._lock:
            if self._peek_cache is None:
                self._peek_cache = rendercache.RenderCache(self._conn, self.lib, **self._kw)
            return self._peek_cache.lookup(song_id, revision) is not None

    def _why_not(self, song_id: str, revision: int, retry_failed: bool = False, explicit: bool = False) -> str | None:
        """Why autorender should leave this revision alone, or None when it should render. An explicit (operator) request ignores the autorender switch."""
        if not explicit and not autorender_enabled():
            return "autorender is off"
        last = self.latest(song_id, revision)
        if last and last["state"] in OPEN:
            return "already " + last["state"]
        if self._cached(song_id, revision):
            return "already rendered"
        if last and last["state"] == "failed" and not retry_failed:
            return "failed before: press Retry to render it again"
        try:
            song = json.loads((self.lib.revision_dir(song_id, revision) / "song.json").read_text())
            if song.get("engine") == "tool":
                self.lib.resolve_tool_song(song)      # every pinned input revision (and the tool) must exist
        except (OSError, ValueError, libmod.LibraryError) as e:
            return f"not renderable: {e}"
        return None

    def auto_submit(self, song_id: str, revision: int, requested_by: str = AUTO) -> dict:
        """Submit a render for a revision that was just written. {"submitted": bool, "job" | "skipped"}."""
        why = self._why_not(song_id, int(revision))
        if why:
            return {"submitted": False, "skipped": why}
        job = self.submit(song_id, int(revision), requested_by, unless_failed=True)
        if job is None:
            return {"submitted": False, "skipped": "failed before: press Retry to render it again"}
        return {"submitted": True, "job": job}

    def wanted(self) -> list[tuple[str, int]]:
        """Every revision that should be playable: the current revision of each live, unarchived song, plus any
        other revision that is cleared or waiting in the queue (those can air)."""
        with self._lock:
            queued = {(r["song_id"], r["revision"]) for r in self._conn.execute("SELECT song_id, revision FROM queue WHERE state='queued'")}
        out = []
        for sid in self.lib.song_ids():
            meta = self.lib.meta(sid) or {}
            if meta.get("deleted_at") or not meta.get("current_revision"):
                continue
            cur = int(meta["current_revision"])
            for rev in self.lib.revisions(sid):
                if (rev == cur and not meta.get("archived")) or (sid, rev) in queued or (not meta.get("archived") and self.lib.is_cleared(sid, rev)):
                    out.append((sid, rev))
        return out

    def missing(self, retry_failed: bool = False, explicit: bool = False) -> list[tuple[str, int]]:
        """wanted() revisions with no render under this toolchain and no open job, queued songs first, then rotation, then the rest."""
        todo = [k for k in self.wanted() if self._why_not(k[0], k[1], retry_failed, explicit) is None]
        with self._lock:
            waiting = {r["song_id"] for r in self._conn.execute("SELECT song_id FROM queue WHERE state='queued'")}
        todo.sort(key=lambda k: 0 if k[0] in waiting else 1 if self.lib.in_rotation(k[0]) else 2)   # stable
        return todo

    def _fit(self, todo):
        """(how many of `todo` fit the render cache, numbers when not all of them do). A new render's size is estimated from
        the average of the renders already stored; None when everything fits (or there is nothing to judge from)."""
        cache = self._pc()
        if not todo:
            return len(todo), None
        with self._lock:
            n, tot = self._conn.execute("SELECT COUNT(*), COALESCE(SUM(size_bytes),0) FROM render_cache WHERE fingerprint=?",
                                        (cache.fingerprint,)).fetchone()
            avg = self._conn.execute("SELECT COALESCE(AVG(size_bytes),0) FROM render_cache").fetchone()[0] or 20 * 1048576
            pending = self._conn.execute("SELECT COUNT(*) FROM render_jobs WHERE state IN ('queued','running')").fetchone()[0]
        tot += avg * pending                                    # renders already queued will take their share
        if tot + avg * len(todo) <= cache.max_bytes:
            return len(todo), None
        fit = max(0, int((cache.max_bytes - tot) // avg))
        mb = lambda b: round(b / 1048576)
        return fit, (f"render cache too small for the whole library: {n} renders use {mb(tot)} MB, {len(todo)} more at about {mb(avg)} MB "
                     f"each need about {mb(tot + avg * len(todo))} MB, the cap is {mb(cache.max_bytes)} MB (DJ_RENDER_CACHE_MAX_MB). "
                     f"Only {fit} are queued so renders just made are not evicted again: raise the cap")

    def render_missing(self, requested_by: str, retry_failed: bool = True, log=print, explicit: bool = False) -> dict:
        """Queue a render for every missing revision (and, with retry_failed, every failed one). Serial worker, all of them,
        in priority order, as many as the render cache can hold (the numbers come back as cap_warning when that is fewer).
        explicit=True is an operator's click: it works with autorender switched off, like the Render button.
        Also asks the worker to backfill any scorecard that is missing or from an older analyzer (audio is not re-rendered)."""
        self._rescore_all.set()
        self._wake.set()
        if not explicit and not autorender_enabled():
            return {"enabled": False, "queued": [], "cap_warning": None}
        todo = self.missing(retry_failed, explicit)
        fit, warn = self._fit(todo)
        queued = []
        for s, r in todo[:fit]:
            job = self.submit(s, r, requested_by, unless_failed=not retry_failed)
            if job is not None:
                queued.append({"song_id": s, "revision": r, "job_id": job["id"]})
        if warn:
            log(warn)
        return {"enabled": True, "queued": queued, "cap_warning": warn}

    def backfill(self, log=print) -> dict:
        """On boot: queue every playable revision with no render under this toolchain, as many as the cache holds. Revisions
        whose last render failed are tried again once per toolchain (not on every boot: a deterministic failure would loop)."""
        with self._lock:
            fp = self._pc().fingerprint
            seen = stationdb.kv_get(self._conn, "backfill_retry_fingerprint")
        retry = fp != seen
        out = self.render_missing(AUTO_BACKFILL, retry_failed=retry, log=log)
        if retry:
            with self._lock:
                stationdb.kv_set(self._conn, "backfill_retry_fingerprint", fp)
        if out["queued"] or out.get("cap_warning"):
            text = f"autorender backfill: queued {len(out['queued'])} revision(s) for rendering" + (f"; WARNING {out['cap_warning']}" if out.get("cap_warning") else "")
            log(text)
            with self._lock:
                self._conn.execute("INSERT INTO activity(at,kind,song_id,revision,detail) VALUES (?,?,?,?,?)",
                                   (time.time(), "autorender_backfill", None, None, json.dumps({"text": text}, sort_keys=True)))
        return out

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
            r = self._conn.execute("SELECT * FROM render_jobs WHERE state='queued' ORDER BY "
                "(EXISTS (SELECT 1 FROM queue q WHERE q.state='queued' AND q.song_id=render_jobs.song_id "
                "AND q.revision=render_jobs.revision)) DESC, (requested_by=?) ASC, id LIMIT 1", (AUTO_BACKFILL,)).fetchone()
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
            if self.lib is not None and self.lib.is_deleted(job["song_id"]):     # deleted after submit (inputs of a mashup render through the cache, not here)
                raise RuntimeError("song deleted before the job ran")
            with heavy.LOCK:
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
        done = self.get(job["id"])
        if self.on_done is not None:
            self.on_done(done, cache)
        return done

    def _loop(self) -> None:
        try:
            os.nice(10)
        except OSError:
            pass
        conn = stationdb.open_db(self.db_path)
        cache = rendercache.RenderCache(conn, self.lib, **self._kw)
        todo: list | None = None
        while not self._stop.is_set():
            if self.run_one(cache) is None:
                # Idle: bring older or missing scorecards up to the current analyzer, one revision at a time, so a job never waits behind it.
                if self._rescore_all.is_set():
                    self._rescore_all.clear()
                    todo = None
                if todo is None:
                    try:
                        todo = cache.outdated_scorecards()
                    except Exception as e:
                        print(f"scorecard backfill: listing failed: {type(e).__name__}: {e}")
                        todo = []
                if todo:
                    sid, rev = todo.pop(0)
                    try:
                        cache.rescore(sid, rev)
                    except Exception as e:
                        print(f"scorecard backfill: {sid} r{rev}: {type(e).__name__}: {e}")
                    continue
                self._wake.wait(1.0)
                self._wake.clear()
