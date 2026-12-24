"""#onairview: the read-only broadcast view of the station (a page meant to be captured by OBS and streamed).

One GET endpoint, /onair/state, builds everything the page shows from the station, the library and the requests,
and nothing else. It is the redaction boundary for a public stream, so it is an allow-list: every field below is
built here by name, never copied from an internal row. What never leaves: song ids, queue/request ids, file paths,
requested_by identities (only a role label: Studio, DJ, Rotation), clearance state, uncleared or deleted songs,
failed or dropped queue items, failed renders, request errors, DJ replies, and chat.

Exposure: the page and this endpoint sit behind the workspace guard, exactly like /live.m3u8 and /segment (the
app declares no routes:public). See the README section "Streaming to YouTube with OBS"."""
from __future__ import annotations

import hashlib
import json
import re
import time

STATION_NAME = "Radio Agents FM"
UP_NEXT_N = 5
HISTORY_N = 5
REQUESTS_N = 5
REQUEST_TEXT_MAX = 80
TITLE_MAX = 120
REQUEST_KINDS = ("song", "mix", "mashup", "other")      # never chat
REQUEST_STATUS = {"queued": "Queued", "working": "In the studio", "done": "Done"}   # failed/unavailable: not shown

# Obvious profanity only (English and Portuguese); masked to the first letter plus stars. Not a moderation system.
_PROFANE = ("fuck", "fucking", "shit", "bitch", "cunt", "asshole", "dick", "pussy", "bastard", "motherfucker",
            "porra", "caralho", "merda", "puta", "foda", "fodase", "buceta", "cacete", "viado", "arrombado")
_PROFANE_RE = re.compile(r"\b(" + "|".join(sorted(_PROFANE, key=len, reverse=True)) + r")\b", re.IGNORECASE)
_URL_RE = re.compile(r"(https?://|www\.)\S+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\S+@\S+\.\S+")
_TOKENISH_RE = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{20,}\b")   # long ids/tokens/hashes
_PATH_RE = re.compile(r"(?<!\w)(/[\w.-]+){2,}/?")


def _clip(s, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def mask_request_text(text) -> str:
    """A request's text as it may appear on a public stream: one line, no links, e-mails, paths or token-like
    strings, obvious profanity masked, at most REQUEST_TEXT_MAX characters."""
    s = " ".join(str(text or "").split())
    s = _URL_RE.sub("[link]", s)
    s = _EMAIL_RE.sub("[hidden]", s)
    s = _PATH_RE.sub("[hidden]", s)
    s = _TOKENISH_RE.sub("[hidden]", s)
    s = _PROFANE_RE.sub(lambda m: m.group(0)[0] + "*" * (len(m.group(0)) - 1), s)
    return _clip(s, REQUEST_TEXT_MAX)


def who(requested_by, source: str = "queue") -> str:
    """A role label for a requester. Never the identity itself."""
    if source != "queue":
        return "Rotation"
    r = str(requested_by or "")
    if r.startswith("user:"):
        return "Studio"
    if r == "dj" or r.startswith("dj:"):
        return "DJ"
    return "Agents FM"


class OnAir:
    def __init__(self, get_lib, get_station, get_requests, clock=time.time):
        self.get_lib, self.get_station, self.get_requests, self.clock = get_lib, get_station, get_requests, clock
        self._details: dict[tuple[str, int], dict] = {}

    @property
    def lib(self):
        return self.get_lib()

    # -- helpers -----------------------------------------------------------
    def _cleared(self, sid, rev) -> bool:
        try:
            return bool(sid) and rev is not None and self.lib.is_cleared(sid, int(rev))
        except Exception:
            return False

    def _details_of(self, sid: str, rev: int) -> dict:
        """bpm / key / mood from the revision's song.json, when present. Cached: a revision never changes."""
        k = (sid, int(rev))
        if k not in self._details:
            out = {}
            try:
                sj = json.loads((self.lib.revision_dir(sid, int(rev)) / "song.json").read_text())
                if isinstance(sj.get("bpm"), (int, float)) and 20 <= sj["bpm"] <= 400:
                    out["bpm"] = round(float(sj["bpm"]), 1)
                for f in ("key", "mood"):
                    if isinstance(sj.get(f), str) and sj[f].strip():
                        out[f] = _clip(sj[f], 32)
            except Exception:
                pass
            self._details[k] = out
        return dict(self._details[k])

    def _track(self, sid, rev, title, engine) -> dict:
        d = {"title": _clip(title or "Untitled", TITLE_MAX), "engine": _clip(engine or "", 24)}
        d.update(self._details_of(sid, rev))
        try:
            r = self.lib.rating_summary(sid, int(rev))
            if r["count"]:
                d["rating"] = {"avg": r["avg"], "count": r["count"]}
        except Exception:
            pass
        return d

    # -- the state ---------------------------------------------------------
    def state(self) -> dict:
        now = self.clock()
        st = self.get_station()
        out = {"station": STATION_NAME, "server_time": round(now, 3), "on_air": False, "state": "tuning",
               "timeline": [], "up_next": [], "history": [], "requests": []}
        if st is not None:
            snap = st.snapshot()
            out["state"] = "on_air" if snap.get("state") == "on_air" else ("starting" if snap.get("state") == "starting" else "standby")
            out["on_air"] = out["state"] == "on_air"
            out["timeline"] = self._timeline(st)
            out["up_next"] = self._up_next(snap, out["timeline"], now)
            out["history"] = self._history(st, out["timeline"], now)
        out["requests"] = self._requests()
        return out

    def _timeline(self, st) -> list:
        """Committed entries (recently aired, airing, and the locked next), with station-clock times. The page picks
        the current one by its own clock (the server's, or the player's program date when audio is on)."""
        try:
            entries = st.now_playing().get("entries") or []
        except Exception:
            return []
        tl = []
        for e in entries:
            if not self._cleared(e.get("song_id"), e.get("revision")) or e.get("start") is None or e.get("end") is None:
                continue
            t = self._track(e["song_id"], e["revision"], e.get("title"), e.get("engine"))
            t.update(start=round(float(e["start"]), 3), end=round(float(e["end"]), 3),
                     fade_in_s=round(float(e.get("fade_in_s") or 0), 2), fade_out_s=round(float(e.get("fade_out_s") or 0), 2),
                     by="Request" if e.get("source") == "queue" else "Rotation")
            tl.append(t)
        return tl

    def _up_next(self, snap: dict, timeline: list, now: float) -> list:
        out = [dict(t, eta=t["start"]) for t in timeline if t["start"] > now]
        for q in snap.get("queue") or []:
            if len(out) >= UP_NEXT_N:
                break
            if q.get("state") != "queued" or not self._cleared(q.get("song_id"), q.get("revision")):
                continue
            meta = {}
            try:
                meta = self.lib.meta(q["song_id"]) or {}
            except Exception:
                pass
            t = self._track(q["song_id"], q["revision"], q.get("title") or meta.get("title"), meta.get("engine"))
            t["by"] = who(q.get("requested_by"))
            out.append(t)
        return out[:UP_NEXT_N]

    def _history(self, st, timeline: list, now: float) -> list:
        rows = []
        try:
            rows = st.played(HISTORY_N + 5)
        except Exception:
            rows = []
        hist = [dict(t, ended=t["end"]) for t in reversed(timeline) if t["end"] <= now]
        seen = {(h["title"], round(h["start"])) for h in hist}
        for r in rows:
            if len(hist) >= HISTORY_N:
                break
            if not self._cleared(r.get("song_id"), r.get("revision")):
                continue
            t = self._track(r["song_id"], r["revision"], r.get("title"), r.get("engine"))
            if r.get("start") is not None and (t["title"], round(r["start"])) in seen:
                continue
            if r.get("start") is not None and r["start"] > now - 1:     # airing now: not history
                continue
            t["ended"] = r.get("end")
            hist.append(t)
        return [{k: v for k, v in h.items() if k in ("title", "engine", "bpm", "key", "mood", "ended")} for h in hist[:HISTORY_N]]

    def _requests(self) -> list:
        rq = self.get_requests()
        if rq is None:
            return []
        try:
            rows = rq.recent(40)
        except Exception:
            return []
        rows = [r for r in rows if r.get("kind") in REQUEST_KINDS and r.get("state") in REQUEST_STATUS]
        rows.sort(key=lambda r: (r["state"] == "done", -(r.get("created_at") or 0)))
        return [{"text": mask_request_text(r.get("text")), "kind": r["kind"], "status": REQUEST_STATUS[r["state"]],
                 "at": round(float(r.get("created_at") or 0), 3)} for r in rows[:REQUESTS_N]]


def register(router, onair: OnAir) -> None:
    """GET only. The page itself is served by dj.ui (/onair/)."""
    def state(req):
        try:
            body = onair.state()
        except Exception:
            # Never a stack trace or a raw error on a broadcast; a non-2xx keeps the page on its last good state
            # (it shows "tuning..." and backs off) instead of replacing it with an empty OFF AIR screen.
            return req.send_json(503, {"state": "tuning"}, {"Cache-Control": "no-cache"})
        # ETag over the body minus the ticking server_time: an unchanged state answers 304 with no body.
        tag = '"%s"' % hashlib.sha1(json.dumps({k: v for k, v in body.items() if k != "server_time"},
                                               sort_keys=True).encode()).hexdigest()[:20]
        hdrs = {"Cache-Control": "no-cache", "ETag": tag}
        # weak comparison (RFC 9110): a proxy that compresses may send the validator back as W/"..."; "*" matches too
        sent = [t.strip().removeprefix("W/") for t in (req.h.headers.get("If-None-Match") or "").split(",")]
        if tag in sent or "*" in sent:
            return req.send(304, b"", None, hdrs)
        req.send_json(200, body, hdrs)

    router.add(("GET", "HEAD"), "/onair/state", state)
