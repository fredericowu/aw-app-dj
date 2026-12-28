"""The song editor's chat (card 4445bf3b P2): one conversation per song, answered by the restricted dj-editor agent.

It has its own table (edit_messages), its own dispatcher thread and its own turn limit, so a DJ turn that takes minutes never holds
an editor turn up (and the other way round). An operator message is a row that is also the turn (queued, working, done, failed or
unavailable). ONE turn runs at a time; the song of that turn is what the agent's save_revision is allowed to write to (the app's
own state, see turn()). The reply row carries the revisions the turn created. The app, not the agent, decides what audio a reply
shows: an attachment is a revision number, and its state (rendering, failed with the gate, or playable) is read from the render jobs
and the render cache every time the chat is read, never from anything the agent said.

The prompt holds the song id, the base revision, the operator's text and the last messages of this song's chat. No key, no base URL.
"""
from __future__ import annotations

import json
import threading
import time

from dj import library as libmod
from dj import library_api, requests, stationdb

TURN_TIMEOUT_S = 15 * 60
HISTORY_N = 12
TEXT_LIMIT = 4000
MSG_LIMIT = 2000
OPEN_STATES = ("queued", "working")
UNCONFIGURED = ("The editor agent is not configured: set agents_platform_base and dj_agent_api_key in the DJ app settings, "
                "then ask again.")
NOT_SCOPED = ("The editor agent is not available: mint the Agents Platform API key again with agent_slugs [\"dj\", \"dj-editor\"] "
              "and set it as dj_agent_api_key in the DJ app settings.")
NOT_SCOPED_CODES = (401, 403, 404)


def _clip(text, n=MSG_LIMIT) -> str:
    return str(text or "").strip()[:n]


class EditorChat:
    def __init__(self, db_path, lib, jobs=None, rc=None, base: str = "", key: str = "", slug: str = "dj-editor",
                 timeout_s: float = TURN_TIMEOUT_S, call=None):
        self.lib, self.jobs, self.rc = lib, jobs, rc               # rc: () -> the render cache (peek), for the attachments
        self.base, self.key, self.slug = (base or "").rstrip("/"), key or "", slug or "dj-editor"
        self.timeout_s = timeout_s
        self._call = call or self._http_call                       # (prompt, deadline_s) -> reply text; raises on failure
        self._conn = stationdb.open_db(db_path)
        self._lock = threading.RLock()
        self._wake, self._stop = threading.Event(), threading.Event()
        self._turn: dict | None = None
        self._abandoned: list[tuple[threading.Thread, str]] = []     # timed-out turn threads still running: their song stays busy
        self.last_error: str | None = None
        self.thread: threading.Thread | None = None

    @property
    def configured(self) -> bool:
        return bool(self.base and self.key)

    def turn(self) -> dict | None:
        """The editor turn in flight: {song_id, base_revision, message_id}, or None. The only authority for who may save."""
        with self._lock:
            return dict(self._turn) if self._turn else None

    # -- rows --------------------------------------------------------------------
    def _row(self, r, live: bool = True) -> dict:
        atts = json.loads(r["attachments"] or "[]")
        if live:
            atts = [self.attachment(r["song_id"], a["revision"]) for a in atts]
        return {"id": r["id"], "song_id": r["song_id"], "role": r["role"], "text": r["text"], "at": r["at"], "state": r["state"],
                "base_revision": r["base_revision"], "attachments": atts, "error": r["error"]}

    def post(self, song_id: str, text: str, base_revision, by: str = "unknown") -> dict:
        libmod.check_slug(song_id, "song id")
        meta = self.lib.meta(song_id)
        if meta is None or meta.get("deleted_at"):
            raise libmod.LibraryError(f"no such song {song_id}")
        text = _clip(text, TEXT_LIMIT)
        if not text:
            raise ValueError("text is required")
        if isinstance(base_revision, bool) or not isinstance(base_revision, int) or base_revision not in self.lib.revisions(song_id):
            raise ValueError("base_revision must be a revision of this song")
        now = time.time()
        state = "queued" if self.configured else "unavailable"
        with self._lock:
            mid = self._conn.execute("INSERT INTO edit_messages(song_id,role,text,at,state,base_revision,error) VALUES (?,?,?,?,?,?,?)",
                                     (song_id, "operator", text, now, state, base_revision, None if self.configured else UNCONFIGURED)).lastrowid
            if state == "unavailable":
                self._conn.execute("INSERT INTO edit_messages(song_id,role,text,at,state,base_revision) VALUES (?,?,?,?,?,?)",
                                   (song_id, "editor", UNCONFIGURED, now, "unavailable", base_revision))
        if state == "queued":
            self._wake.set()
        return {"id": mid, "state": state}

    def messages(self, song_id: str, after: int = 0, limit: int = 200) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM (SELECT * FROM edit_messages WHERE song_id=? AND id>? ORDER BY id DESC LIMIT ?) ORDER BY id",
                                      (song_id, int(after), int(limit))).fetchall()      # the NEWEST rows: a long chat never freezes the poll
        return [self._row(r) for r in rows]

    def _add(self, song_id: str, role: str, text: str, state: str, base_revision, attachments=None, error=None) -> int:
        with self._lock:
            return self._conn.execute("INSERT INTO edit_messages(song_id,role,text,at,state,base_revision,attachments,error) VALUES (?,?,?,?,?,?,?,?)",
                                      (song_id, role, _clip(text, TEXT_LIMIT), time.time(), state, base_revision,
                                       json.dumps(attachments or []), error)).lastrowid

    def _set_state(self, mid: int, state: str, error=None) -> None:
        with self._lock:
            self._conn.execute("UPDATE edit_messages SET state=?, error=? WHERE id=?", (state, error, mid))

    # -- what the reply shows: decided here, from the render jobs and the cache ----------
    def attachment(self, song_id: str, rev: int) -> dict:
        """{revision, state: rendering|failed|playable|none, duration_s, failing, gate, can_play}. can_play is True only for a
        revision with a passing cached render (a cached render exists only when the checks passed) whose scorecard gates pass."""
        job = self.jobs.latest(song_id, rev) if self.jobs is not None and hasattr(self.jobs, "latest") else None
        cache = self.rc() if self.rc is not None else None
        cached = cache.peek(song_id, rev) if cache is not None else None
        out = {"revision": rev, "state": "none", "can_play": False, "duration_s": None, "failing": [], "gate": None}
        if job and job["state"] in ("queued", "running"):
            out["state"] = "rendering"
        elif cached is not None:
            sc = library_api.scorecard_summary(library_api.scorecard_of(cache, song_id, cached))
            failing = list((sc or {}).get("failing") or [])
            gates_ok = sc is None or sc.get("gates_pass") is not False
            out.update(state="playable" if gates_ok else "failed", can_play=gates_ok, duration_s=cached.get("duration_s"),
                       failing=[f for f in failing if f.startswith("gate:")] if not gates_ok else [],
                       gate=None if gates_ok else (next((f for f in failing if f.startswith("gate:")), None) or "gates"))
        elif job and job["state"] == "failed":
            out.update(state="failed", gate=_clip(job.get("reason") or job.get("limit_hit") or "the render failed", 200),
                       failing=[job["limit_hit"]] if job.get("limit_hit") else [])
        return out

    def _new_revisions(self, song_id: str, above: int) -> list[int]:
        return sorted(r for r in self.lib.revisions(song_id) if r > above)

    # -- dispatcher -----------------------------------------------------------------
    def status(self) -> dict:
        t = self.turn()
        return {"configured": self.configured, "busy": t is not None, "current_song": t["song_id"] if t else None,
                "dispatcher": bool(self.thread and self.thread.is_alive()), "last_error": self.last_error}

    def check(self) -> dict:
        alive = bool(self.thread and self.thread.is_alive())
        return {"ok": self.configured and alive and not self.last_error, "configured": self.configured, "dispatcher": alive,
                "last_error": self.last_error, "error": None if self.configured else UNCONFIGURED}

    def recover(self) -> int:
        with self._lock:
            return self._conn.execute("UPDATE edit_messages SET state='failed', error='the service restarted during this turn' "
                                      "WHERE role='operator' AND state='working'").rowcount

    def prompt(self, row) -> str:
        sid, base = row["song_id"], row["base_revision"]
        with self._lock:
            hist = self._conn.execute("SELECT role,text FROM edit_messages WHERE song_id=? AND id<? AND state!='unavailable' "
                                      "ORDER BY id DESC LIMIT ?", (sid, row["id"], HISTORY_N)).fetchall()
        lines = "\n".join(f"{'operator' if h['role'] == 'operator' else 'you'}: {_clip(h['text'], 600)}" for h in reversed(hist))
        parts = [f"Song to edit: {sid}. Base revision: {base} (read it with get_song, then save your changes on it with save_revision).",
                 f"The operator says: {row['text']}"]
        if lines:
            parts.append("Earlier in this song's chat (oldest first):\n" + lines)
        parts.append("Read get_feedback first. Save with save_revision(song_id, base_revision, note, files with only what you change), "
                     "then render and wait_render. Name the failing gate if a render fails. Say a revision plays only if wait_render says done.")
        return "\n\n".join(parts)

    def _http_call(self, prompt: str, deadline_s: float) -> str:
        return requests.agent_call(self.base, self.key, self.slug, prompt, deadline_s, label="editor")

    def run_one(self) -> dict | None:
        with self._lock:
            self._abandoned = [(t, s) for t, s in self._abandoned if t.is_alive()]
            busy = sorted({s for _, s in self._abandoned})     # a song whose timed-out call has not returned is not started again
            row = self._conn.execute("SELECT * FROM edit_messages WHERE role='operator' AND state='queued' AND song_id NOT IN (%s) ORDER BY id LIMIT 1"
                                     % ",".join("?" * len(busy)), busy).fetchone()
            if row is None:
                return None
            sid, mid = row["song_id"], row["id"]
            above = max(self.lib.revisions(sid) or [0])
            self._conn.execute("UPDATE edit_messages SET state='working' WHERE id=?", (mid,))
            self._turn = {"song_id": sid, "base_revision": row["base_revision"], "message_id": mid}
        out: dict = {}
        t = threading.Thread(target=self._do_turn, args=(row, out), daemon=True, name="dj-editor-turn")
        t.start()
        t.join(self.timeout_s)
        try:
            made = self._new_revisions(sid, above)
            atts = [{"revision": r} for r in made]
            if t.is_alive():
                with self._lock:
                    self._abandoned.append((t, sid))
                reason = f"the editor did not finish within {int(self.timeout_s // 60) or 1} minutes"
                self.last_error = reason
                self._set_state(mid, "failed", reason)
                self._add(sid, "editor", f"I could not finish that: {reason}", "failed", row["base_revision"], atts, reason)
            elif "unavailable" in out:
                self.last_error = out["unavailable"]        # the doctor line shows that the key cannot run the editor
                self._set_state(mid, "unavailable", out["unavailable"])
                self._add(sid, "editor", out["unavailable"], "unavailable", row["base_revision"], atts)
            elif "error" in out:
                self.last_error = out["error"]
                self._set_state(mid, "failed", out["error"])
                self._add(sid, "editor", f"I could not finish that: {out['error']}", "failed", row["base_revision"], atts, out["error"])
            else:
                self.last_error = None
                self._set_state(mid, "done")
                self._add(sid, "editor", out.get("reply") or ("I saved " + ", ".join(f"r{r}" for r in made) + "." if made else "Done."),
                          "done", row["base_revision"], atts)
        finally:
            with self._lock:
                self._turn = None       # the turn is over: no save is accepted until the next one (and that waits for an abandoned call on this song)
        return {"id": mid}

    def _do_turn(self, row, out: dict) -> None:
        try:
            out["reply"] = _clip(self._call(self.prompt(row), self.timeout_s), TEXT_LIMIT)
        except requests.AgentHTTPError as e:
            if e.code in NOT_SCOPED_CODES:
                out["unavailable"] = NOT_SCOPED
            else:
                out["error"] = _clip(e, 300)
        except Exception as e:                                  # noqa: BLE001 - every failure becomes the turn's reason
            out["error"] = _clip(e, 300) or type(e).__name__

    def start(self) -> None:
        self.recover()
        self.thread = threading.Thread(target=self._loop, name="dj-editor-chat", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if self.run_one() is None:
                    self._wake.wait(1.0)
                    self._wake.clear()
            except Exception as e:                              # noqa: BLE001 - the dispatcher must not die
                self.last_error = f"{type(e).__name__}: {e}"
                time.sleep(1.0)
