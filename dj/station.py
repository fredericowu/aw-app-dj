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

import json
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from dj import library as libmod
from dj import mixer as mixmod
from dj import rendercache

COMMIT_LEAD_S = 10.0
REFRESH_ACTIVE_S = 30.0
REFRESH_IDLE_S = 5.0
RETRY_S = 5.0
NOW_WINDOW_S = 120.0
PACER_LEAD_S = 2.0
BLOCK = 4096


class Station:
    def __init__(self, lib: libmod.Library, conn, sink, mixer: mixmod.Mixer | None = None,
                 rc: rendercache.RenderCache | None = None, default_crossfade_s: float = mixmod.DEFAULT_CROSSFADE_S):
        self.lib, self.conn, self.sink = lib, conn, sink
        self.mixer = mixer or mixmod.Mixer()
        self.rc = rc or rendercache.RenderCache(conn, lib)
        self.default_xf = default_crossfade_s
        self.limit: int | None = None              # offline runs: stop committing after this many tracks
        self.lock = threading.Lock()                # guards the published snapshot and the entry list
        self.entries: list[dict] = []
        self._eid = 0
        self._air_seq: dict[tuple[str, int], int] = {}
        self._n_air = 0
        self.rotation: list[tuple[str, int]] = []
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
        for h in lib.history():
            self._n_air += 1
            self._air_seq[(h["song_id"], h["revision"])] = self._n_air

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
        cands = [(r["song_id"], r["revision"]) for r in rows if self.lib.is_cleared(r["song_id"], r["revision"])]
        self.rotation = sorted(cands, key=lambda k: (self._air_seq.get(k, 0), k))
        self._reconcile_pins(self._wanted_pins())
        self._next_refresh = now + (REFRESH_ACTIVE_S if self.rotation else REFRESH_IDLE_S)

    def _wanted_pins(self) -> set[tuple[str, int]]:
        wanted = set(self.rotation)
        for e in self.entries:
            if e["placed"].end > self.mixer.cursor:
                wanted.add((e["song_id"], e["revision"]))
        return wanted | self._extra_pins()

    def _extra_pins(self) -> set[tuple[str, int]]:
        return set()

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

    def _next_item(self):
        """(source, queue_row_or_None, song_id, revision, wav_path, crossfade_s) or None. Two questions only."""
        for key in sorted(self.rotation, key=lambda k: (self._air_seq.get(k, 0), k)):
            if not self.lib.is_cleared(*key):
                continue
            hit = self.rc.lookup(*key)
            if hit:
                return ("fallback", None, key[0], key[1], hit["path"], self.default_xf)
        return None

    def _next_xf(self) -> float:
        return self.default_xf

    # -- the control step ----------------------------------------------------
    def step(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self._ensure_encoder()
        self._poll_anchor()
        if now >= self._next_refresh:
            self._refresh(now)
        self._commit_if_due(now)
        self._log_played()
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
            self.conn.execute("UPDATE timeline SET played=1 WHERE id=?", (e["row"],))
            self._played(e)

    def _played(self, e: dict) -> None:
        pass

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
            if current is None and nxt is None:
                state = "starting" if self.standby_reason == "starting" else "standby"
            else:
                state = "on_air"
            self._snap = {"state": state, "standby_reason": self.standby_reason if state == "standby" else "",
                          "current": self._view(current) if current else None,
                          "next": dict(self._view(nxt), locked=True) if nxt else None,
                          "queue": self._queue_view(), "rotation_size": len(self.rotation)}

    def _queue_view(self) -> list:
        return []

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
        self.step()
        for fn in (self._control, self._pacer):
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            self.threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        self.sink.stop()
