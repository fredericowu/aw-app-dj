"""The station: a control loop that decides what airs, a pacer that is the only thing that knows wall time,
and a timeline anchored to the HLS playlist's PROGRAM-DATE-TIME.

Threads and what they may touch:
  pacer    mixer.pull + sink.write only. No library call, no hashing, no SQLite.
  control  step() every ~0.5 s: commit decisions, track loading, history, timeline rows, pins. Own SQLite connection.
  HTTP     reads the snapshot dict published by step(); never calls library.is_cleared or rendercache.lookup.

The commit point (when the planned audio has crossfade + 10 s left) asks exactly two questions of the next
candidate: library.is_cleared and rendercache.lookup. It never renders and never waits. Nothing cleared and
rendered means silence and state "standby".
"""
from __future__ import annotations

import collections
import json
import queue as queuemod
import random
import re
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from dj import library as libmod
from dj import mixer as mixmod
from dj import rendercache, renderjobs, stationdb

COMMIT_LEAD_S = 10.0
SR_MIN = 44100     # an item with under a second left is not resumed
REFRESH_ACTIVE_S = 30.0
REFRESH_IDLE_S = 5.0
RETRY_S = 5.0
NOW_WINDOW_S = 120.0
PACER_LEAD_S = 2.0
BLOCK = 4096
RECENT_FAMILIES = 3     # fallback avoids the families of this many most recent airs while something else is eligible
WEIGHT_MIN, WEIGHT_MAX, LIKE_NUDGE = 0.5, 2.0, 0.25   # fallback taste weight: 1 star .. 5 stars, and one whole-revision like/dislike

_FAMILY_SUFFIX = re.compile(r"(?:\s+(?:v?\d+(?:\.\d+)?|tape|mashup|remix|edit|mix|version|test|qa|demo))+$")


def title_families(title: str | None, song_id: str) -> frozenset[str]:
    """The audible families a track belongs to, from its title: parentheticals and trailing variant words dropped
    ("Slow Rain Study (tape 0.7)", "Slow Rain Study Tape Mashup" -> "slow rain study"), a mashup "A x B" belongs to
    both. Two songs titled "Sub Pressure" are one family whatever their ids."""
    base = re.sub(r"\([^)]*\)|\[[^]]*\]", " ", (title or song_id).lower())
    out = set()
    for part in re.split(r"\s+x\s+", base):
        part = _FAMILY_SUFFIX.sub("", re.sub(r"[^a-z0-9.]+", " ", part).strip()).strip()
        if part:
            out.add(part)
    return frozenset(out or {song_id})


class Station:
    def __init__(self, lib: libmod.Library, conn, sink, mixer: mixmod.Mixer | None = None,
                 rc: rendercache.RenderCache | None = None, default_crossfade_s: float = mixmod.DEFAULT_CROSSFADE_S,
                 free_pcm: bool = True, rng: random.Random | None = None):
        self.lib, self.conn, self.sink = lib, conn, sink
        self.rng = rng or random.Random()
        self.mixer = mixer or mixmod.Mixer()
        self.rc = rc or rendercache.RenderCache(conn, lib)
        self.default_xf = default_crossfade_s
        self.free_pcm = free_pcm                    # drop a track's audio once it has aired (entries are kept for 10 minutes)
        self.limit: int | None = None              # offline runs: stop committing after this many tracks
        self.lock = threading.Lock()                # guards the published snapshot and the entry list
        self.entries: list[dict] = []
        self._eid = 0
        self._air_seq: dict[tuple[str, int], int] = {}
        self._n_air = 0
        self.rotation: list[tuple[str, int]] = []
        self._weights: dict[tuple[str, int], float] = {}   # taste weight per rotation revision, computed in _refresh; absent = 1.0
        self._held: set[tuple[str, int]] = set()     # cleared, cached revisions of songs taken out of rotation
        self._next_refresh = 0.0
        self._retry_at = 0.0
        self.standby_reason = "starting"
        self.anchors: list[tuple[int, float]] = []   # (first sample of an encoder instance, epoch of it)
        self._enc_base = 0
        self._enc_anchored = False
        self._snap = {"state": "starting", "standby_reason": "starting", "current": None, "next": None,
                      "queue": [], "rotation_size": 0}
        self._stop = threading.Event()
        self.threads: list[threading.Thread] = []
        self._db_path = Path(conn.execute("PRAGMA database_list").fetchone()[2])
        self._api_conn = None                       # HTTP handlers: own connection behind api_lock
        self.api_lock = threading.RLock()
        self._renders: queuemod.Queue = queuemod.Queue()
        self._rendering: set[tuple[str, int]] = set()
        self._titles: dict[str, str] = {}
        self._cursor_at = 0.0
        self._recent: collections.deque[str] = collections.deque(maxlen=RECENT_FAMILIES)   # last plays, repeats kept
        for h in lib.history():
            self._n_air += 1
            self._air_seq[(h["song_id"], h["revision"])] = self._n_air
            self._recent.append(h["song_id"])

    # -- timeline clock ------------------------------------------------------
    def epoch_of(self, sample: int) -> float | None:
        best = None
        for base, ep in self.anchors:
            if base <= sample:
                best = (base, ep)
        return None if best is None else best[1] + (sample - best[0]) / self.mixer.sr

    def _poll_anchor(self) -> None:
        if self._enc_anchored:
            return
        a = self.sink.anchor()
        if a is not None:
            self.anchors.append((self._enc_base, a))
            self._enc_anchored = True

    def _ensure_encoder(self) -> None:
        if self.sink.alive():
            return
        self.sink.start()
        self._enc_base, self._enc_anchored = self.mixer.cursor, False
        self._activity("encoder_started", detail={"start_number": getattr(self.sink, "start_number", None)})

    # -- activity ------------------------------------------------------------
    def _activity(self, kind: str, song_id=None, revision=None, queue_id=None, detail=None) -> None:
        self.conn.execute("INSERT INTO activity(at,kind,song_id,revision,queue_id,detail) VALUES (?,?,?,?,?,?)",
                          (time.time(), kind, song_id, revision, queue_id, json.dumps(detail or {}, sort_keys=True)))

    # -- candidates ----------------------------------------------------------
    def _refresh(self, now: float) -> None:
        rows = self.conn.execute("SELECT DISTINCT song_id, revision FROM render_cache WHERE fingerprint=?",
                                 (self.rc.fingerprint,)).fetchall()
        out = {s for s in {r["song_id"] for r in rows} if not self.lib.in_rotation(s)}   # operator took it out of rotation
        cleared = [(r["song_id"], r["revision"]) for r in rows if self.lib.is_cleared(r["song_id"], r["revision"])]
        self.rotation = sorted((k for k in cleared if k[0] not in out), key=lambda k: (self._air_seq.get(k, 0), k))
        self._held = {k for k in cleared if k[0] in out}    # kept pinned, so Put back finds the render still cached
        self._weights = self._taste_weights(self.rotation)
        self._reconcile_pins(self._wanted_pins())
        self._next_refresh = now + (REFRESH_ACTIVE_S if self.rotation else REFRESH_IDLE_S)

    def _taste_weights(self, keys) -> dict[tuple[str, int], float]:
        """Fallback draw weight per revision, only for those with a human signal (everything else is 1.0, absent here).
        Stars: the average of the raters' stars maps linearly 1 -> 0.5 ... 5 -> 2.0 (unrated is 1.0). Whole-revision
        likes/dislikes: one vote per person (their latest label that is not retracted), each nudging by +/-LIKE_NUDGE.
        Element labels do not count. Clamped to WEIGHT_MIN..WEIGHT_MAX. Read here, never in _fallback_order."""
        out: dict[tuple[str, int], float] = {}
        by_song: dict[str, list[int]] = {}
        for sid, rev in keys:
            by_song.setdefault(sid, []).append(rev)
        for sid, revs in by_song.items():
            try:
                doc = self.lib.ratings_doc(sid)
                lines = self.lib.feedback_lines(sid)
            except Exception:                       # an unreadable file means no signal, never a failed refresh
                continue
            retracted = {l.get("ref") for l in lines if l.get("action") == "retract"}
            for rev in revs:
                stars = [v["stars"] for v in (doc.get(str(rev)) or {}).values()
                         if isinstance(v, dict) and isinstance(v.get("stars"), int) and 1 <= v["stars"] <= 5]
                votes: dict[str, str] = {}
                for l in lines:                     # file order is oldest first, so the last one per person wins
                    if (l.get("action") == "label" and l.get("scope") == "revision" and l.get("revision") == rev
                            and l.get("id") not in retracted and l.get("verdict") in ("like", "dislike")):
                        votes[str(l.get("by"))] = l["verdict"]
                if not stars and not votes:
                    continue
                w = 1.0 if not stars else WEIGHT_MIN + (sum(stars) / len(stars) - 1) / 4 * (WEIGHT_MAX - WEIGHT_MIN)
                w += LIKE_NUDGE * sum(1 if v == "like" else -1 for v in votes.values())
                w = min(WEIGHT_MAX, max(WEIGHT_MIN, w))
                if w != 1.0:
                    out[(sid, rev)] = w
        return out

    def _wanted_pins(self) -> set[tuple[str, int]]:
        wanted = set(self.rotation) | self._held
        for e in self.entries:
            if e["placed"].end > self.mixer.cursor:
                wanted.add((e["song_id"], e["revision"]))
        return wanted | self._extra_pins()

    def _extra_pins(self) -> set[tuple[str, int]]:
        return {(r["song_id"], r["revision"]) for r in self.conn.execute(
            "SELECT song_id, revision FROM queue WHERE state IN ('queued','locked')")}

    def _reconcile_pins(self, wanted: set) -> None:
        """Pins are one flag per (song, revision, fingerprint) and rescan() zeroes them, so the set is
        compared with the table on every refresh: set what is wanted, clear what is not."""
        have = {(r["song_id"], r["revision"]) for r in self.conn.execute(
            "SELECT song_id, revision FROM render_cache WHERE pinned=1 AND fingerprint=?", (self.rc.fingerprint,))}
        for s, r in wanted - have:
            self.rc.pin(s, r)
        for s, r in have - wanted:
            self.rc.unpin(s, r)

    def _load(self, path: Path) -> np.ndarray:
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        if sr != self.mixer.sr:
            raise ValueError(f"sample rate {sr}")
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
        return np.ascontiguousarray(data[:, :2])

    def _queued(self) -> list:
        return self.conn.execute("SELECT * FROM queue WHERE state='queued' ORDER BY sort_key, id").fetchall()

    def _set_state(self, qid: int, state: str, reason: str | None = None) -> None:
        self.conn.execute("UPDATE queue SET state=?, reason=COALESCE(?, reason), updated_at=? WHERE id=?",
                          (state, reason, time.time(), qid))

    def _next_item(self):
        """(source, queue_row_or_None, song_id, revision, wav_path, crossfade_s) or None. Two questions only.

        The first queued row that is cleared now and cached wins, in queue order. Revoked: dropped with a reason.
        Not cached: a background render is asked for and the next queued row is tried (the item stays queued and
        airs once rendered); rotation airs only when no queued row is ready."""
        for row in self._queued():
            key = (row["song_id"], row["revision"])
            if self.lib.is_deleted(key[0]):         # delete refuses a queued song; this covers a race with it
                self._set_state(row["id"], "dropped", "song deleted before it aired")
                self._activity("dropped", key[0], key[1], row["id"], {"reason": "song deleted before it aired"})
                continue
            if not self.lib.is_cleared(*key):
                self._set_state(row["id"], "dropped", "clearance revoked before it aired")
                self._activity("dropped", key[0], key[1], row["id"], {"reason": "clearance revoked before it aired"})
                continue
            hit = self.rc.lookup(*key)
            if hit:
                return ("queue", row, key[0], key[1], hit["path"], row["crossfade_s"])
            self._request_render(row)
        for key in self._fallback_order():
            if not self.lib.is_cleared(*key):
                continue
            hit = self.rc.lookup(*key)
            if hit:
                return ("fallback", None, key[0], key[1], hit["path"], self.default_xf)
        return None

    def _families(self, sid: str) -> frozenset[str]:
        try:                                        # read fresh: a revision can retitle a song
            title = (self.lib.meta(sid) or {}).get("title")
        except libmod.LibraryError:
            title = None
        return title_families(title, sid)

    def _fallback_order(self) -> list[tuple[str, int]]:
        """Rotation in the order to try. The first is drawn at random from the least recently aired half, so a
        track never returns before at least half the rotation has aired and the order is not a fixed loop;
        within that half, a track sharing a family with the last RECENT_FAMILIES airs is only drawn when no
        other is eligible. If the draw cannot air, the other family-fresh tracks of that half come next, then
        the rest least recently aired first.

        Taste: when any candidate has a human weight, the draw is weighted (liked airs more, disliked less, nothing
        is removed) and a track not aired in the last len(rotation) airs is drawn first, so none starves. With no
        weights it is the plain uniform draw, unchanged."""
        order = sorted(self.rotation, key=lambda k: (self._air_seq.get(k, 0), k))
        if len(order) < 2:
            return order
        pool = order[:(len(order) + 1) // 2]
        avoid = frozenset().union(*(self._families(sid) for sid in self._recent)) if self._recent else frozenset()
        fresh = [k for k in pool if not (self._families(k[0]) & avoid)]
        cand = fresh or pool
        ws = [self._weights.get(k, 1.0) for k in cand]
        if all(w == ws[0] for w in ws):
            pick = self.rng.choice(cand)
        else:
            overdue = [k for k in cand if self._n_air - self._air_seq.get(k, 0) >= len(order)]
            pick = overdue[0] if overdue else self.rng.choices(cand, weights=ws)[0]
        return [pick] + [k for k in fresh if k != pick] + [k for k in order if k != pick and k not in fresh]

    def _next_xf(self) -> float:
        rows = self._queued()
        for r in rows:                              # the row _next_item will air: the first cached one (an uncached head is skipped)
            if self.rc.lookup(r["song_id"], r["revision"]):
                return r["crossfade_s"]
        return rows[0]["crossfade_s"] if rows else self.default_xf

    # -- background render of an uncached queue head (card 04 replaces this with its job queue) ----
    def _request_render(self, row) -> None:
        key = (row["song_id"], row["revision"])
        if key in self._rendering:
            return
        self._rendering.add(key)
        self._activity("render_requested", key[0], key[1], row["id"])
        self._renders.put(key)

    def process_render(self, conn, rc, key) -> bool:
        """One background render on its own connection and cache. A failure marks the queued items failed, with the reason."""
        ok, why, rep, hit = False, "", {}, True
        try:
            who = conn.execute("SELECT requested_by FROM queue WHERE song_id=? AND revision=? ORDER BY id DESC LIMIT 1", key).fetchone()
            got = rc.get_or_render(*key, requested_by=(who["requested_by"] if who else None) or "station")
            rep, hit = got.get("report") or {}, bool(got.get("hit"))
            ok, why = bool(got.get("path")), str(rep.get("reason") or "render failed")
        except Exception as e:
            why = f"{type(e).__name__}: {e}"
        now = time.time()
        peak = None if hit else renderjobs.peak_feed_entry(key[0], key[1], rep, ok, why)
        if peak and peak[0] == "render_peak_retry":
            conn.execute("INSERT INTO activity(at,kind,song_id,revision,detail) VALUES (?,?,?,?,?)",
                         (now, peak[0], key[0], key[1], peak[1]))
        if ok:
            conn.execute("INSERT INTO activity(at,kind,song_id,revision,detail) VALUES (?,?,?,?,?)",
                         (now, "render_done", key[0], key[1], "{}"))
            self._next_refresh = 0.0
        else:
            conn.execute("UPDATE queue SET state='failed', reason=?, updated_at=? WHERE song_id=? AND revision=? AND state='queued'",
                         (why, now, key[0], key[1]))
            conn.execute("INSERT INTO activity(at,kind,song_id,revision,detail) VALUES (?,?,?,?,?)",
                         (now, "render_failed", key[0], key[1], peak[1] if peak and peak[0] == "render_failed" else json.dumps({"reason": why})))
        self._rendering.discard(key)
        return ok

    def _render_worker(self) -> None:
        conn = stationdb.open_db(self._db_path)
        rc = rendercache.RenderCache(conn, self.lib, image_id=self.rc.image_id, max_mb=self.rc.max_bytes / 1048576,
                                     assets=self.rc.assets, render_fn=self.rc.render_fn)
        while not self._stop.is_set():
            try:
                key = self._renders.get(timeout=0.5)
            except queuemod.Empty:
                continue
            self.process_render(conn, rc, key)

    # -- queue API (HTTP threads; own connection behind api_lock) ----------------
    def _api(self):
        if self._api_conn is None:
            self._api_conn = stationdb.open_db(self._db_path)
        return self._api_conn

    def enqueue(self, song_id: str, revision, position: str = "end", crossfade_s=None, requested_by: str = "unknown") -> dict:
        """Returns the queue row, or {"error": "not_cleared"|"no_such_revision"|"deleted"} (the caller answers 409)."""
        try:
            meta = self.lib.meta(song_id) if song_id and isinstance(song_id, str) else None
        except libmod.LibraryError:
            meta = None
        if meta is None:
            return {"error": "no_such_revision"}
        if meta.get("deleted_at"):
            return {"error": "deleted"}
        try:
            rev = int(meta.get("current_revision", 1) if revision in (None, "") else revision)
        except (TypeError, ValueError):
            return {"error": "no_such_revision"}
        if rev not in self.lib.revisions(song_id):
            return {"error": "no_such_revision"}
        if not self.lib.is_cleared(song_id, rev):
            return {"error": "not_cleared"}
        xf = mixmod.clamp_crossfade(self.default_xf if crossfade_s in (None, "") else crossfade_s)
        now = time.time()
        with self.api_lock:
            if self.lib.is_deleted(song_id):        # re-checked under the lock delete_song holds
                return {"error": "deleted"}
            c = self._api()
            c.execute("BEGIN IMMEDIATE")
            try:
                lo, hi = c.execute("SELECT MIN(sort_key), MAX(sort_key) FROM queue WHERE state='queued'").fetchone()
                key = (lo - 1.0 if lo is not None else 0.0) if position == "next" else (hi + 1.0 if hi is not None else 0.0)
                cur = c.execute("INSERT INTO queue(song_id,revision,crossfade_s,requested_by,state,sort_key,created_at,updated_at)"
                                " VALUES (?,?,?,?,?,?,?,?)", (song_id, rev, xf, requested_by, "queued", key, now, now))
                qid = cur.lastrowid
                c.execute("INSERT INTO activity(at,kind,song_id,revision,queue_id,detail) VALUES (?,?,?,?,?,?)",
                          (now, "enqueued", song_id, rev, qid, json.dumps({"by": requested_by, "position": position})))
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
        self._next_refresh = 0.0                    # pins and rotation refresh on enqueue
        return {"id": qid, "song_id": song_id, "revision": rev, "crossfade_s": xf, "state": "queued", "position": position}

    def remove(self, qid: int) -> tuple[int, dict]:
        with self.api_lock:
            c = self._api()
            c.execute("BEGIN IMMEDIATE")
            try:
                row = c.execute("SELECT * FROM queue WHERE id=?", (qid,)).fetchone()
                if row is None:
                    c.execute("ROLLBACK")
                    return 404, {"error": "no such queue item"}
                if row["state"] != "queued":
                    c.execute("ROLLBACK")
                    return 409, {"error": "locked" if row["state"] in ("locked", "aired") else row["state"]}
                c.execute("UPDATE queue SET state='removed', updated_at=? WHERE id=?", (time.time(), qid))
                c.execute("INSERT INTO activity(at,kind,song_id,revision,queue_id,detail) VALUES (?,?,?,?,?,?)",
                          (time.time(), "removed", row["song_id"], row["revision"], qid, "{}"))
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
        return 200, {"id": qid, "state": "removed"}

    def move(self, qid: int, to: int, by: str) -> tuple[int, dict]:
        """Move a queued (not locked) item to position `to` among the queued items (0 = next to air after anything
        locked). Positions outside the queue are clamped. Next/end keep working: sort keys stay ordered."""
        with self.api_lock:
            c = self._api()
            c.execute("BEGIN IMMEDIATE")
            try:
                row = c.execute("SELECT * FROM queue WHERE id=?", (qid,)).fetchone()
                if row is None:
                    c.execute("ROLLBACK")
                    return 404, {"error": "no such queue item"}
                if row["state"] != "queued":
                    c.execute("ROLLBACK")
                    return 409, {"error": "locked" if row["state"] in ("locked", "aired") else row["state"]}
                ids = [r["id"] for r in c.execute("SELECT id FROM queue WHERE state='queued' ORDER BY sort_key, id")]
                frm = ids.index(qid)
                to = max(0, min(len(ids) - 1, int(to)))
                ids.insert(to, ids.pop(frm))
                now = time.time()
                for i, x in enumerate(ids):
                    c.execute("UPDATE queue SET sort_key=?, updated_at=? WHERE id=? AND state='queued'", (float(i), now, x))
                c.execute("INSERT INTO activity(at,kind,song_id,revision,queue_id,detail) VALUES (?,?,?,?,?,?)",
                          (now, "moved", row["song_id"], row["revision"], qid,
                           json.dumps({"by": by, "from": frm, "to": to}, sort_keys=True)))
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
        return 200, {"id": qid, "position": to, "order": ids}

    # -- fallback rotation (HTTP threads) -----------------------------------------
    def rotation_view(self) -> dict:
        """The revisions the fallback rotation draws from now (least recently aired first) and the songs an operator
        took out of it, with their cleared revisions. Read-only."""
        rot = list(self.rotation)
        out = [{"song_id": s, "revision": r, "title": self._title(s), "engine": (self.lib.meta(s) or {}).get("engine"),
                "weight": self._weights.get((s, r), 1.0)} for s, r in rot]
        excluded = []
        for sid in self.lib.live_song_ids():
            meta = self.lib.meta(sid) or {}
            if meta.get("rotation", True) is not False:
                continue
            log = meta.get("rotation_log") or []
            excluded.append({"song_id": sid, "title": meta.get("title"), "engine": meta.get("engine"),
                             "cleared_revisions": [r for r in self.lib.revisions(sid) if self.lib.is_cleared(sid, r)],
                             "by": log[-1]["by"] if log else None, "at": log[-1]["at"] if log else None})
        return {"rotation": out, "excluded": excluded}

    def set_rotation(self, song_id: str, include: bool, by: str, note: str = "") -> tuple[int, dict]:
        """Operator only (the route checks). Changes no clearance and no queue item; the rotation refreshes next step."""
        with self.api_lock:
            if self.lib.meta(song_id) is None:
                return 404, {"error": "no such song"}
            if self.lib.is_deleted(song_id):
                return 409, {"error": "deleted"}
            self.lib.set_rotation(song_id, include, by, note)
            self._api().execute("INSERT INTO activity(at,kind,song_id,detail) VALUES (?,?,?,?)",
                                (time.time(), "rotation_included" if include else "rotation_excluded", song_id,
                                 json.dumps({"by": by}, sort_keys=True)))
        self._next_refresh = 0.0
        return 200, {"song_id": song_id, "rotation": include}

    # -- soft delete (HTTP threads) ---------------------------------------------
    def song_in_use(self, song_id: str, revision: int | None = None) -> str | None:
        """Why this song (or just this revision) cannot be deleted now, or None. Queued, locked or on air (current or committed next)."""
        cur = self.mixer.cursor
        with self.lock:
            airing = [e for e in self.entries if e["song_id"] == song_id and e["placed"].end > cur
                      and (revision is None or e["revision"] == revision)]
        if any(e["placed"].start <= cur for e in airing):
            return "it is on air now: delete it after it has played"
        if airing:
            return "it is committed to air next: delete it after it has played"
        q, args = "SELECT id, state FROM queue WHERE song_id=? AND state IN ('queued','locked')", [song_id]
        if revision is not None:
            q, args = q + " AND revision=?", args + [revision]
        with self.api_lock:
            rows = self._api().execute(q + " ORDER BY id", args).fetchall()
        if any(r["state"] == "locked" for r in rows):
            return "it is locked as next on air: delete it after it has played"
        if rows:
            return "it is in the queue (item %s): remove it from the queue first" % ", ".join("#%d" % r["id"] for r in rows)
        return None

    def delete_song(self, song_id: str, by: str, note: str = "", forced: bool = False) -> tuple[int, dict]:
        """Soft delete, refused with 409 while the song is queued or on air (it is never pulled off the queue
        or off air behind the operator's back). Under api_lock, so no enqueue can slip in between."""
        with self.api_lock:
            if self.lib.meta(song_id) is None:
                return 404, {"error": "no such song"}
            if self.lib.is_deleted(song_id):
                return 409, {"error": "already_deleted"}
            why = self.song_in_use(song_id)
            if why:
                return 409, {"error": "in_use", "detail": f"{song_id} cannot be deleted: {why}"}
            meta = self.lib.soft_delete(song_id, by, note)
            c = self._api()
            stationdb.index_deleted(c, song_id, meta)
            c.execute("INSERT INTO activity(at,kind,song_id,detail) VALUES (?,?,?,?)",
                      (time.time(), "song_deleted", song_id, json.dumps({"by": by, **({"forced": True} if forced else {})}, sort_keys=True)))
        self._next_refresh = 0.0                    # out of rotation and unpinned on the next step
        return 200, {"song_id": song_id, "deleted_at": meta["deleted_at"], "deleted_by": meta["deleted_by"]}

    def delete_revision(self, song_id: str, revision: int, by: str, note: str = "", forced: bool = False) -> tuple[int, dict]:
        """Soft delete of one revision, refused with 409 while that revision is queued or on air, or is the song's last one."""
        with self.api_lock:
            if self.lib.meta(song_id) is None:
                return 404, {"error": "no such song"}
            if self.lib.is_deleted(song_id):
                return 409, {"error": "deleted", "detail": f"{song_id} is deleted"}
            if revision not in self.lib.all_revisions(song_id):
                return 404, {"error": "no such revision"}
            if self.lib.is_revision_deleted(song_id, revision):
                return 409, {"error": "already_deleted"}
            why = self.song_in_use(song_id, revision)
            if why:
                return 409, {"error": "in_use", "detail": f"{song_id} r{revision} cannot be deleted: {why}"}
            try:
                meta = self.lib.soft_delete_revision(song_id, revision, by, note)
            except libmod.LibraryError as e:
                return 409, {"error": "last_revision" if "last live" in str(e) else "refused", "detail": str(e)}
            c = self._api()
            stationdb.index_deleted(c, song_id, meta)
            c.execute("INSERT INTO activity(at,kind,song_id,revision,detail) VALUES (?,?,?,?,?)",
                      (time.time(), "revision_deleted", song_id, revision, json.dumps({"by": by, **({"forced": True} if forced else {})}, sort_keys=True)))
            c.execute("DELETE FROM revisions WHERE song_id=? AND revision=?", (song_id, revision))
        self._next_refresh = 0.0
        return 200, {"song_id": song_id, "revision": revision, "deleted": True, "current_revision": meta["current_revision"]}

    def restore_song(self, song_id: str, by: str, note: str = "") -> tuple[int, dict]:
        with self.api_lock:
            if self.lib.meta(song_id) is None:
                return 404, {"error": "no such song"}
            if not self.lib.is_deleted(song_id):
                return 409, {"error": "not_deleted"}
            meta = self.lib.restore(song_id, by, note)
            c = self._api()
            stationdb.index_deleted(c, song_id, meta)
            c.execute("INSERT INTO activity(at,kind,song_id,detail) VALUES (?,?,?,?)",
                      (time.time(), "song_restored", song_id, json.dumps({"by": by}, sort_keys=True)))
        self._next_refresh = 0.0
        return 200, {"song_id": song_id, "restored": True}

    def enqueue_lineup(self, slug: str, requested_by: str) -> dict | None:
        doc = self.lib.load_lineup(slug)
        if doc is None:
            return None
        queued, skipped = [], []
        for e in doc.get("entries", []):
            r = self.enqueue(e["song_id"], e["revision"], "end", e.get("crossfade_s"), requested_by)
            (skipped if "error" in r else queued).append(r if "error" not in r else {**e, "error": r["error"]})
        return {"lineup": slug, "queued": queued, "skipped": skipped}

    def post_activity(self, kind: str, detail: dict) -> dict:
        """A line in the activity feed from outside the station thread (the DJ agent)."""
        with self.api_lock:
            cur = self._api().execute("INSERT INTO activity(at,kind,detail) VALUES (?,?,?)",
                                      (time.time(), kind, json.dumps(detail, sort_keys=True)))
        return {"id": cur.lastrowid}

    def queue_view(self) -> list:
        return self.snapshot()["queue"]

    def activity_since(self, after: int = 0, limit: int = 200) -> list:
        with self.api_lock:
            rows = self._api().execute("SELECT * FROM activity WHERE id>? ORDER BY id LIMIT ?", (after, limit)).fetchall()
        return [{"id": r["id"], "at": r["at"], "kind": r["kind"], "song_id": r["song_id"], "revision": r["revision"],
                 "queue_id": r["queue_id"], "detail": json.loads(r["detail"] or "{}")} for r in rows]

    def played(self, limit: int = 10) -> list:
        """The most recent completed plays, newest first (for the on-air view). Read from the play history, which
        holds only tracks that aired to their end, with wall-clock times; not the timeline, whose rows a restart
        marks played without airing and whose sample offsets belong to an earlier encoder clock."""
        out = []
        for h in self.lib.recent_plays(int(limit)):
            meta = (self.lib.meta(h["song_id"]) or {}) if h.get("song_id") else {}
            out.append(dict(h, title=meta.get("title"), engine=meta.get("engine")))
        return out

    # -- restart ---------------------------------------------------------------
    def resume(self) -> dict | None:
        """After a restart: put the item that was airing back on air at its recorded offset (only if it is still
        cleared and cached); locked items that never aired go back to the queue. The queue is otherwise intact."""
        saved = stationdb.kv_get(self.conn, "cursor", None)
        airing = None
        if saved is not None:       # the unplayed row of the last run that covers the saved cursor (latest start wins)
            airing = self.conn.execute("SELECT * FROM timeline WHERE played=0 AND start_sample<=? AND end_sample>? "
                                       "ORDER BY start_sample DESC, id DESC LIMIT 1", (int(saved), int(saved))).fetchone()
        if saved is not None:       # everything that had started by the saved cursor has aired (a crossfade tail is not replayed)
            self.conn.execute("UPDATE queue SET state='aired' WHERE state='locked' AND id IN "
                              "(SELECT queue_id FROM timeline WHERE played=0 AND start_sample<=? AND queue_id IS NOT NULL)", (int(saved),))
        self.conn.execute("UPDATE timeline SET played=1 WHERE played=0")
        resumed = None
        if airing is not None:
            off = int(saved) - airing["start_sample"]
            key = (airing["song_id"], airing["revision"])
            if 0 <= off < airing["end_sample"] - airing["start_sample"] - SR_MIN and self.lib.is_cleared(*key):
                hit = self.rc.lookup(*key)
                if hit:
                    try:
                        pcm = self._load(hit["path"])[off:]
                        qrow = {"id": airing["queue_id"]} if airing["queue_id"] else None
                        if qrow:
                            self._set_state(qrow["id"], "queued")
                        self._commit(airing["source"], qrow, key[0], key[1], pcm, 0.0)
                        resumed = {"song_id": key[0], "revision": key[1], "offset_s": round(off / self.mixer.sr, 2)}
                        self._activity("resumed", key[0], key[1], airing["queue_id"], resumed)
                    except Exception as ex:
                        self._activity("resume_failed", key[0], key[1], detail={"error": str(ex)})
        keep = resumed and airing["queue_id"]
        self.conn.execute("UPDATE queue SET state='queued', updated_at=? WHERE state='locked' AND id IS NOT ?",
                          (time.time(), keep if keep else None))
        if airing is not None and airing["queue_id"] and not resumed:
            self._set_state(airing["queue_id"], "aired")
        return resumed

    def _save_cursor(self, now: float) -> None:
        if now >= self._cursor_at:
            stationdb.kv_set(self.conn, "cursor", self.mixer.cursor)
            self._cursor_at = now + 2.0

    # -- the control step ----------------------------------------------------
    def step(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self._ensure_encoder()
        self._poll_anchor()
        if now >= self._next_refresh:
            self._refresh(now)
        self._commit_if_due(now)
        self._log_played()
        self._save_cursor(now)
        self._publish()

    def _commit_if_due(self, now: float) -> None:
        if self.limit is not None and self._eid >= self.limit:
            return
        if self.mixer.remaining_s() > mixmod.clamp_crossfade(self._next_xf()) + COMMIT_LEAD_S or now < self._retry_at:
            return
        item = self._next_item()
        while item is not None:
            source, qrow, sid, rev, path, xf = item
            try:
                pcm = self._load(path)
            except Exception as e:                                  # unreadable render: skip, say why
                self._activity("load_failed", sid, rev, detail={"error": str(e)})
                item = self._after_failed(item)
                continue
            with self.api_lock:                     # delete_song holds this across its check: commit and delete never interleave
                if self.lib.is_deleted(sid):
                    self._activity("skipped_deleted", sid, rev, qrow["id"] if qrow else None)
                    if qrow:
                        self._set_state(qrow["id"], "dropped", "song deleted before it aired")
                    item = self._after_failed(item)
                    continue
                if qrow is not None:                # the queue may have been reordered or edited while the audio loaded
                    again = self._next_item()       # re-pick: the first cached queued row now, whatever moved or dropped meanwhile
                    if again is None or again[1] is None or again[1]["id"] != qrow["id"]:
                        item = again
                        continue
                self._commit(source, qrow, sid, rev, pcm, xf)
            self.standby_reason = ""
            return
        self._retry_at = now + RETRY_S
        if not self.rotation:
            self._refresh(now)
        if self.mixer.remaining_s() <= 0:
            reason = "no cleared and rendered track" if not self.rotation else "nothing airable"
            if reason != self.standby_reason:
                self._activity("standby", detail={"reason": reason})
            self.standby_reason = reason

    def _after_failed(self, item):
        self.rotation = [k for k in self.rotation if k != (item[2], item[3])]
        return self._next_item()

    def _commit(self, source, qrow, sid, rev, pcm, xf) -> dict:
        meta = self.lib.meta(sid) or {}
        placed = self.mixer.append(pcm, xf, {"song_id": sid, "revision": rev})
        self._eid += 1
        self._n_air += 1
        self._air_seq[(sid, rev)] = self._n_air
        self._recent.append(sid)
        e = {"id": self._eid, "song_id": sid, "revision": rev, "title": meta.get("title"), "engine": meta.get("engine"),
             "source": source, "queue_id": qrow["id"] if qrow else None, "placed": placed, "logged": False}
        cur = self.conn.execute(
            "INSERT INTO timeline(run_id,song_id,revision,title,engine,start_sample,end_sample,fade_in_s,fade_out_s,source,queue_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (None, sid, rev, e["title"], e["engine"], placed.start, placed.end, placed.fade_in / self.mixer.sr, 0.0,
             source, e["queue_id"]))
        e["row"] = cur.lastrowid
        with self.lock:
            prev = self.entries[-1] if self.entries else None
            self.entries.append(e)
            self.entries = [x for x in self.entries if x["placed"].end > self.mixer.cursor - 600 * self.mixer.sr]
        if prev is not None and prev["placed"].fade_out:
            self.conn.execute("UPDATE timeline SET fade_out_s=? WHERE id=?", (prev["placed"].fade_out / self.mixer.sr, prev["row"]))
        if qrow:
            self._set_state(qrow["id"], "locked")          # from here on the item cannot be removed or reordered
        self._activity("committed", sid, rev, e["queue_id"], {"source": source, "crossfade_s": placed.fade_in / self.mixer.sr})
        return e

    def _log_played(self) -> None:
        for e in self.entries:
            if e["logged"] or e["placed"].end > self.mixer.cursor:
                continue
            a, b = self.epoch_of(e["placed"].start), self.epoch_of(e["placed"].end)
            if a is None:
                continue
            self.lib.append_play(e["song_id"], e["revision"], a, b, e["source"])
            e["logged"] = True
            if self.free_pcm:
                e["placed"].pcm = None
            self.conn.execute("UPDATE timeline SET played=1 WHERE id=?", (e["row"],))
            self._played(e)

    def _played(self, e: dict) -> None:
        if e["queue_id"]:
            self._set_state(e["queue_id"], "aired")

    # -- published state -----------------------------------------------------
    def _view(self, e: dict) -> dict:
        p = e["placed"]
        s, t = self.epoch_of(p.start), self.epoch_of(p.end)
        return {"id": e["id"], "song_id": e["song_id"], "revision": e["revision"], "title": e["title"], "engine": e["engine"],
                "start": s, "end": t, "fade_in_s": p.fade_in / self.mixer.sr, "fade_out_s": p.fade_out / self.mixer.sr,
                "source": e["source"]}

    def _publish(self) -> None:
        cur = self.mixer.cursor
        with self.lock:
            live = [e for e in self.entries if e["placed"].start <= cur < e["placed"].end]
            current = live[-1] if live else None
            nxt = next((e for e in self.entries if e["placed"].start > cur), None)
            queue = self._queue_view()
            if current is None and nxt is None:
                state = "starting" if self.standby_reason == "starting" else "standby"
            else:
                state = "on_air"
            self._snap = {"state": state, "standby_reason": self.standby_reason if state == "standby" else "",
                          "current": self._view(current) if current else None,
                          "next": dict(self._view(nxt), locked=True) if nxt else None,
                          "queue": queue, "rotation_size": len(self.rotation)}
            if self._snap["next"] is None:
                head = next((q for q in queue if q["state"] == "queued"), None)
                if head:
                    self._snap["next"] = {k: head[k] for k in ("id", "song_id", "revision", "title")} | {
                        "source": "queue", "locked": False}

    def _title(self, sid: str) -> str | None:
        if sid not in self._titles:
            self._titles[sid] = (self.lib.meta(sid) or {}).get("title")
        return self._titles[sid]

    def _queue_view(self) -> list:
        rows = self.conn.execute("SELECT * FROM queue WHERE state IN ('queued','locked','failed','dropped') "
                                 "ORDER BY CASE state WHEN 'locked' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END, sort_key, id "
                                 "LIMIT 100").fetchall()
        return [{"id": r["id"], "song_id": r["song_id"], "revision": r["revision"], "title": self._title(r["song_id"]),
                 "state": r["state"], "reason": r["reason"], "crossfade_s": r["crossfade_s"],
                 "requested_by": r["requested_by"], "locked": r["state"] == "locked"} for r in rows]

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self._snap)

    def now_playing(self) -> dict:
        cur = self.mixer.cursor
        with self.lock:
            es = [self._view(e) for e in self.entries if e["placed"].end >= cur - NOW_WINDOW_S * self.mixer.sr]
            standby = self._snap["state"] != "on_air"
        return {"clock": "program-date-time", "standby": standby, "entries": es}

    def check(self) -> dict:
        upd = self.sink.last_update()
        age = None if upd is None else round(time.time() - upd, 1)
        alive = self.sink.alive()
        stale = age is not None and age > 30
        return {"ok": bool(alive and not stale), "encoder_alive": alive, "playlist_age_s": age,
                "state": self._snap["state"], "rotation_size": len(self.rotation)}

    # -- threads -------------------------------------------------------------
    def pump(self, frames: int) -> bool:
        return self.sink.write(mixmod.to_s16le(self.mixer.pull(frames)))

    def _pacer(self) -> None:
        sr = self.mixer.sr
        t0, c0 = time.monotonic(), self.mixer.cursor
        while not self._stop.is_set():
            due = int((time.monotonic() - t0 + PACER_LEAD_S) * sr) - (self.mixer.cursor - c0)
            if due >= BLOCK:
                self.pump(min(due, 8 * BLOCK))
            else:
                time.sleep(0.02)

    def _control(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as e:                                  # the loop must survive a bad step
                try:
                    self._activity("step_error", detail={"error": f"{type(e).__name__}: {e}"})
                except Exception:
                    pass
            self._stop.wait(0.5)

    def start(self) -> None:
        self.resume()
        self.step()
        for fn in (self._control, self._pacer, self._render_worker):
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            self.threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        self.sink.stop()
