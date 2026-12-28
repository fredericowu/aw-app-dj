"""Operator requests and chat for the DJ agent (Agents FM 05).

The browser writes rows (POST /requests, POST /chat); ONE dispatcher thread sends the oldest queued
row to the DJ agent through Agents Platform's OpenAI-compatible surface (POST /v1/chat/completions,
model "agent/<slug>") with a key that is scoped to the DJ agent only, and the DJ reports progress and
structured results back through its MCP tools (update_request). The reply text is only ever stored as
text: runner replies can arrive wrapped in a code fence, so nothing is parsed out of it.

One turn at a time; a turn that passes TURN_TIMEOUT_S is marked failed. With no key and base URL
configured a request is "unavailable" at once, with a sentence saying what to configure. Chat history
lives here (the last HISTORY_N messages go with each turn); no platform session is relied on.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request

from dj import stationdb

KINDS = ("song", "mix", "mashup", "other", "chat")
OPEN_STATES = ("queued", "working")
TERMINAL = ("done", "failed", "unavailable")
TURN_TIMEOUT_S = 15 * 60
HISTORY_N = 20
TEXT_LIMIT = 4000
MSG_LIMIT = 2000
UNCONFIGURED = ("The DJ agent is not configured: set agents_platform_base and dj_agent_api_key "
                "(a key scoped to the dj agent) in the DJ app settings, then ask again.")


def _clip(text, n=MSG_LIMIT) -> str:
    return str(text or "").strip()[:n]


class AgentHTTPError(RuntimeError):
    """The platform answered with an HTTP error. Carries the status code only, never a body (it may name the key)."""
    def __init__(self, code: int):
        super().__init__(f"agents platform answered HTTP {code}")
        self.code = code


def agent_call(base: str, key: str, slug: str, prompt: str, deadline_s: float, label: str = "DJ") -> str:
    """One turn with agent <slug> through Agents Platform's OpenAI-compatible surface; returns the reply text. Shared by the
    DJ's dispatcher and the song editor's. A response body is never echoed into an error: it may name the key."""
    body = json.dumps({"model": f"agent/{slug}", "messages": [{"role": "user", "content": prompt}]}).encode()
    r = urllib.request.Request(base + "/v1/chat/completions", data=body, method="POST",
                               headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=deadline_s) as f:
            d = json.load(f)
    except urllib.error.HTTPError as e:
        raise AgentHTTPError(e.code) from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"agents platform unreachable: {e.reason}") from None
    if d.get("aw_status") not in (None, "success"):
        raise RuntimeError(f"the {label} run ended with status {d.get('aw_status')}")
    try:
        return str(d["choices"][0]["message"]["content"] or "")
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("agents platform returned no reply") from None


class Requests:
    def __init__(self, db_path, base: str = "", key: str = "", slug: str = "dj", timeout_s: float = TURN_TIMEOUT_S,
                 call=None):
        self.base, self.key, self.slug = (base or "").rstrip("/"), key or "", slug or "dj"
        self.timeout_s = timeout_s
        self._call = call or self._http_call            # (prompt, deadline_s) -> reply text; raises on failure
        self._conn = stationdb.open_db(db_path)
        self._lock = threading.RLock()
        self._wake, self._stop = threading.Event(), threading.Event()
        self.current: int | None = None
        self.last_error: str | None = None
        self.thread: threading.Thread | None = None

    @property
    def configured(self) -> bool:
        return bool(self.base and self.key)

    # -- rows ------------------------------------------------------------------
    def _row(self, r) -> dict:
        return {"id": r["id"], "kind": r["kind"], "text": r["text"], "state": r["state"],
                "song_ids": json.loads(r["song_ids"] or "[]"), "messages": json.loads(r["messages"] or "[]"),
                "result": json.loads(r["result"] or "{}"), "error": r["error"], "requested_by": r["requested_by"],
                "created_at": r["created_at"]}

    def create(self, kind: str, text: str, song_ids=None, requested_by: str = "unknown") -> dict:
        if kind not in KINDS:
            raise ValueError("kind must be one of song, mix, mashup, other")
        text = _clip(text, TEXT_LIMIT)
        if not text:
            raise ValueError("text is required")
        ids = [str(i) for i in (song_ids or [])][:20]
        now = time.time()
        state, err = ("queued", None) if self.configured else ("unavailable", UNCONFIGURED)
        with self._lock:
            cur = self._conn.execute("INSERT INTO requests(kind,text,song_ids,state,error,requested_by,created_at,finished_at)"
                                     " VALUES (?,?,?,?,?,?,?,?)",
                                     (kind, text, json.dumps(ids), state, err, requested_by, now, None if state == "queued" else now))
            rid = cur.lastrowid
        if state == "queued":
            self._wake.set()
        return {"id": rid, "state": state}

    def get(self, rid: int) -> dict | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
        return self._row(r) if r else None

    def list_after(self, after: int = 0, limit: int = 100) -> list[dict]:
        with self._lock:
            return [self._row(r) for r in self._conn.execute("SELECT * FROM requests WHERE id>? ORDER BY id LIMIT ?", (after, limit))]

    def recent(self, limit: int = 40) -> list[dict]:
        """The newest requests first (the on-air view filters and redacts them)."""
        with self._lock:
            return [self._row(r) for r in self._conn.execute("SELECT * FROM requests ORDER BY id DESC LIMIT ?", (int(limit),))]

    def add_chat(self, role: str, text: str, request_id=None) -> int:
        with self._lock:
            return self._conn.execute("INSERT INTO chat_messages(role,text,at,request_id) VALUES (?,?,?,?)",
                                      (role, _clip(text, TEXT_LIMIT), time.time(), request_id)).lastrowid

    def chat_after(self, after: int = 0, limit: int = 200) -> list[dict]:
        with self._lock:
            return [{"id": r["id"], "role": r["role"], "text": r["text"], "at": r["at"], "request_id": r["request_id"]}
                    for r in self._conn.execute("SELECT * FROM chat_messages WHERE id>? ORDER BY id LIMIT ?", (after, limit))]

    def chat(self, text: str, requested_by: str = "unknown") -> dict:
        text = _clip(text, TEXT_LIMIT)
        if not text:
            raise ValueError("text is required")
        r = self.create("chat", text, None, requested_by)
        cid = self.add_chat("operator", text, r["id"])
        if r["state"] == "unavailable":
            self.add_chat("dj", UNCONFIGURED, r["id"])
        return {"id": cid, "request_id": r["id"], "state": r["state"]}

    def update(self, rid: int, state=None, message=None, result=None, error=None) -> dict:
        """Used by the DJ's update_request tool and by the dispatcher. A finished request is never reopened."""
        if state not in (None, "working", "done", "failed"):
            raise ValueError("state must be working, done or failed")
        with self._lock:
            r = self._conn.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
            if r is None:
                return {"error": "no_such_request"}
            if r["state"] in TERMINAL:
                return {"error": "already_finished", "state": r["state"]}
            msgs = json.loads(r["messages"] or "[]")
            if message:
                msgs.append({"at": time.time(), "text": _clip(message)})
            res = json.loads(r["result"] or "{}")
            if isinstance(result, dict):
                for k in ("songs", "lineup", "note"):
                    if k in result:
                        res[k] = result[k]
            new = state or r["state"]
            self._conn.execute("UPDATE requests SET state=?, messages=?, result=?, error=?, finished_at=? WHERE id=?",
                               (new, json.dumps(msgs), json.dumps(res), _clip(error) if error else r["error"],
                                time.time() if new in TERMINAL else None, rid))
        return {"id": rid, "state": new}

    # -- dispatcher --------------------------------------------------------------
    def status(self) -> dict:
        return {"configured": self.configured, "busy": self.current is not None,
                "current_request": self.current, "last_error": self.last_error}

    def check(self) -> dict:
        alive = bool(self.thread and self.thread.is_alive())
        return {"ok": self.configured and alive and not self.last_error, "configured": self.configured,
                "dispatcher": alive, "last_error": self.last_error,
                "error": None if self.configured else UNCONFIGURED}

    def recover(self) -> int:
        with self._lock:
            return self._conn.execute("UPDATE requests SET state='failed', error='the service restarted during this turn', finished_at=?"
                                      " WHERE state='working'", (time.time(),)).rowcount

    def _history(self, rid: int) -> str:
        rows = [m for m in self.chat_after(0, 100000) if m["request_id"] != rid][-HISTORY_N:]
        return "\n".join(f"{m['role']}: {m['text']}" for m in rows)

    def prompt(self, req: dict) -> str:
        parts = [f"Operator request #{req['id']} (kind: {req['kind']}).", f"Text: {req['text']}"]
        if req["song_ids"]:
            parts.append("Songs the operator pointed at: " + ", ".join(req["song_ids"]))
        hist = self._history(req["id"])
        if hist:
            parts.append("Recent chat (oldest first):\n" + hist)
        parts.append(f"Report progress with update_request(id={req['id']}, state='working', message=...) and finish with "
                     f"update_request(id={req['id']}, state='done' or 'failed', message=..., result={{songs, lineup, note}}). "
                     "Your final reply is shown to the operator as chat.")
        return "\n\n".join(parts)

    def _http_call(self, prompt: str, deadline_s: float) -> str:
        return agent_call(self.base, self.key, self.slug, prompt, deadline_s)

    def run_one(self) -> dict | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM requests WHERE state='queued' ORDER BY id LIMIT 1").fetchone()
            if r is None:
                return None
            self._conn.execute("UPDATE requests SET state='working', started_at=? WHERE id=?", (time.time(), r["id"]))
        rid = r["id"]
        self.current = rid
        out: dict = {}
        t = threading.Thread(target=self._turn, args=(rid, out), daemon=True, name="dj-turn")
        t.start()
        t.join(self.timeout_s)
        try:
            if t.is_alive():
                out["abandoned"] = True
                reason = f"the DJ did not finish within {int(self.timeout_s // 60) or 1} minutes"
                self.last_error = reason
                self._finish_failed(rid, reason)
            elif "error" in out:
                self.last_error = out["error"]
                self._finish_failed(rid, out["error"])
            else:
                self.last_error = None
                reply = _clip(out.get("reply"), TEXT_LIMIT)
                if (self.get(rid) or {}).get("state") == "working":     # a request the DJ already closed stays as it closed it
                    self.update(rid, "done", reply)
                if reply:
                    self.add_chat("dj", reply, rid)
        finally:
            self.current = None
        return self.get(rid)

    def _finish_failed(self, rid: int, reason: str) -> None:
        r = self.update(rid, "failed", f"Failed: {reason}", error=reason)
        if "error" not in r:
            self.add_chat("dj", f"I could not finish that: {reason}", rid)

    def _turn(self, rid: int, out: dict) -> None:
        try:
            req = self.get(rid)
            out["reply"] = self._call(self.prompt(req), self.timeout_s)
        except Exception as e:                                  # noqa: BLE001 - every failure becomes the request's reason
            out["error"] = _clip(e, 300) or type(e).__name__

    def start(self) -> None:
        self.recover()
        self.thread = threading.Thread(target=self._loop, name="dj-requests", daemon=True)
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
