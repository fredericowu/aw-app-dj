"""#onairview: the read-only broadcast view. The data endpoint is the redaction boundary for a public stream."""
import json
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from dj import onair, requests as djrequests, station, ui
from dj.httpapi import Router
from tests.conftest import AUTHOR, PROV, song_json
from tests.test_station import Sink, add, env, run  # noqa: F401  (env is a fixture)

ROOT = Path(__file__).resolve().parent.parent
NOW = 1_800_000_100.0


class FakeStation:
    """snapshot / now_playing / played with internal fields present, as the real Station returns them."""
    def __init__(self, entries, queue, played, state="on_air"):
        self._e, self._q, self._p, self._s = entries, queue, played, state

    def snapshot(self):
        return {"state": self._s, "standby_reason": "", "current": None, "next": None, "queue": self._q, "rotation_size": 3}

    def now_playing(self):
        return {"clock": "program-date-time", "standby": self._s != "on_air", "entries": self._e}

    def played(self, limit=10):
        return self._p[:limit]


def entry(sid, title, start, end, source="queue", eng="python"):
    return {"id": 1, "song_id": sid, "revision": 1, "title": title, "engine": eng, "start": start, "end": end,
            "fade_in_s": 8.0, "fade_out_s": 0.0, "source": source}


def qrow(qid, sid, title, state="queued", by="user:alice@example.com"):
    return {"id": qid, "song_id": sid, "revision": 1, "title": title, "state": state, "reason": "render failed: /data/x" if state == "failed" else None,
            "crossfade_s": 8.0, "requested_by": by, "locked": False}


@pytest.fixture
def world(lib, tmp_path):
    for sid, title, clear in (("on-now", "Neon Rain", True), ("nx", "Glass Tide", True), ("q2", "Copper Wire", True),
                              ("q3", "Dotted Lanterns", True), ("secret-song", "Unreleased Demo", False),
                              ("boom", "Broken Render", True), ("old", "Yesterday", True)):
        lib.create_song(song_json(sid, title=title, bpm=96, key="A minor", mood="dreamy"), {"song.py": sid.encode()}, AUTHOR, PROV)
        if clear:
            lib.clear(sid, 1, "user:alice@example.com")
    entries = [entry("old", "Yesterday", NOW - 200, NOW - 60, "fallback"), entry("on-now", "Neon Rain", NOW - 68, NOW + 52),
               entry("secret-song", "Unreleased Demo", NOW + 44, NOW + 150)]
    queue = [qrow(5, "nx", "Glass Tide"), qrow(6, "secret-song", "Unreleased Demo"), qrow(7, "q2", "Copper Wire", by="dj:run-123"),
             qrow(8, "boom", "Broken Render", "failed"), qrow(9, "q3", "Dotted Lanterns", "dropped")]
    played = [{"song_id": "secret-song", "revision": 1, "title": "Unreleased Demo", "engine": "python", "start": NOW - 900, "end": NOW - 800},
              {"song_id": "old", "revision": 1, "title": "Yesterday", "engine": "python", "start": NOW - 200, "end": NOW - 60},
              {"song_id": "q3", "revision": 1, "title": "Dotted Lanterns", "engine": "strudel", "start": NOW - 400, "end": NOW - 300}]
    rq = djrequests.Requests(tmp_path / "rq.db")           # not configured: rows land as "unavailable"
    def row(kind, text, state, by="user:alice@example.com"):
        rid = rq.create(kind, text, None, by)["id"]
        rq._conn.execute("UPDATE requests SET state=?, error=? WHERE id=?", (state, "Traceback: /data/station.db" if state == "failed" else None, rid))
    row("song", "Play something chill with lofi drums for the morning", "queued")
    row("mashup", "mix neon rain and glass tide, this is fucking great https://evil.example/x?token=abc", "working")
    row("song", "a" * 400, "done")
    row("song", "failed one, see /data/library/songs/x", "failed")
    row("other", "unavailable request", "unavailable")
    rq.chat("hello dj, private chat message")
    oa = onair.OnAir(lambda: lib, lambda: FakeStation(entries, queue, played), lambda: rq, clock=lambda: NOW)
    return oa, lib, tmp_path


def test_shape(world):
    oa, _, _ = world
    s = oa.state()
    assert set(s) == {"station", "server_time", "on_air", "state", "timeline", "up_next", "history", "requests"}
    assert s["station"] == "Radio Agents FM" and s["on_air"] is True and s["state"] == "on_air" and s["server_time"] == NOW
    cur = [t for t in s["timeline"] if t["start"] <= NOW < t["end"]]
    assert [t["title"] for t in cur] == ["Neon Rain"]
    assert cur[0] | {} == {"title": "Neon Rain", "engine": "python", "bpm": 96.0, "key": "A minor", "mood": "dreamy",
                           "start": NOW - 68, "end": NOW + 52, "fade_in_s": 8.0, "fade_out_s": 0.0, "by": "Request"}
    assert [t["title"] for t in s["up_next"]] == ["Glass Tide", "Copper Wire"]
    assert [t["by"] for t in s["up_next"]] == ["Studio", "DJ"]
    assert [h["title"] for h in s["history"]] == ["Yesterday", "Dotted Lanterns"]
    assert [(r["kind"], r["status"]) for r in s["requests"]] == [("mashup", "In the studio"), ("song", "Queued"), ("song", "Done")]


def test_uncleared_failed_dropped_chat_and_internal_fields_never_leave(world):
    oa, _, tmp_path = world
    blob = json.dumps(oa.state())
    for bad in ("Unreleased Demo", "secret-song", "Broken Render", "boom", "alice", "user:", "dj:run-123", "run-123",
                "song_id", "requested_by", "queue_id", "revision", "reason", "error", "Traceback", "/data", str(tmp_path),
                "private chat", "unavailable request", "failed one", "clear", "token=abc", "evil.example", '"id"'):
        assert bad not in blob, bad
    assert "Dotted Lanterns" not in [t["title"] for t in oa.state()["up_next"]]     # dropped from the queue, aired earlier


def test_revoking_clearance_hides_a_song_at_once(world):
    oa, lib, _ = world
    lib.revoke("on-now", 1, "user:x")
    s = oa.state()
    assert "Neon Rain" not in json.dumps(s)


def test_request_masking():
    m = onair.mask_request_text
    assert m("this is fucking great") == "this is f****** great"
    assert m("PORRA que som") == "P**** que som"
    assert m("see https://x.example/a?token=1 now") == "see [link] now"
    assert m("mail me at bob@example.com") == "mail me at [hidden]"
    assert m("file /data/library/songs/x.py ok") == "file [hidden] ok"
    assert m("key sk_live_1234567890abcdefghijkl end") == "key [hidden] end"
    assert m("  multi\n line\ttext ") == "multi line text"
    long = m("word " * 100)
    assert len(long) == onair.REQUEST_TEXT_MAX and long.endswith("…")
    assert m("Scunthorpe classic") == "Scunthorpe classic"          # whole words only


def test_long_titles_are_clipped(lib):
    lib.create_song(song_json("long", title="L" * 500), {"song.py": b"x"}, AUTHOR, PROV)
    lib.clear("long", 1, "t")
    st = FakeStation([entry("long", "L" * 500, NOW - 1, NOW + 60)], [], [])
    t = onair.OnAir(lambda: lib, lambda: st, lambda: None, clock=lambda: NOW).state()["timeline"][0]
    assert len(t["title"]) == onair.TITLE_MAX


def test_no_station_is_tuning_not_an_error(lib):
    s = onair.OnAir(lambda: lib, lambda: None, lambda: None, clock=lambda: NOW).state()
    assert s["state"] == "tuning" and s["timeline"] == [] and s["requests"] == []


def test_endpoint_never_returns_an_error(lib):
    class Boom:
        def state(self):
            raise RuntimeError("/data/station.db is locked")
    r = Router()
    onair.register(r, Boom())
    sent = {}

    class Req:
        def send_json(self, code, body, headers=None):
            sent.update(code=code, body=body)
    r.find("GET", "/onair/state")[0](Req())
    # non-2xx: the page keeps its last good state and backs off instead of showing an empty OFF AIR screen
    assert sent["code"] == 503 and sent["body"] == {"state": "tuning"}


def test_page_keeps_its_last_state_on_a_failed_poll():
    js = (ROOT / "container" / "ui" / "onair" / "onair.js").read_text()
    assert 'if (!r.ok) throw new Error("http")' in js and "S.data = d" in js


def test_transparent_mode_clears_the_root_background():
    """?bg=transparent must clear <html> too, or OBS still gets an opaque root (a 'body.transparent html' selector
    never matches: html is body's parent)."""
    d = ROOT / "container" / "ui" / "onair"
    css, js = (d / "onair.css").read_text(), (d / "onair.js").read_text()
    assert "html.transparent" in css
    assert 'document.documentElement.classList.add("transparent")' in js


def test_history_after_a_restart_lists_only_completed_plays(env):  # noqa: F811
    lib, conn, rc = env
    add(lib, rc, "a")
    st = station.Station(lib, conn, Sink(), rc=rc)
    run(st, 3)                                     # committed and locked, nothing has aired to its end
    assert st.entries and lib.recent_plays(5) == []
    st2 = station.Station(lib, conn, Sink(anchor=1_800_000_500.0), rc=rc)
    st2.resume()                                   # marks the old timeline rows played without airing them
    assert st2.played(5) == []
    s = onair.OnAir(lambda: lib, lambda: st2, lambda: None).state()
    assert s["history"] == []


def test_with_a_real_station(env):  # noqa: F811
    lib, conn, rc = env
    add(lib, rc, "a")
    add(lib, rc, "hidden", clear=False)
    st = station.Station(lib, conn, Sink(), rc=rc)
    run(st, 30)
    rq_none = lambda: None  # noqa: E731
    s = onair.OnAir(lambda: lib, lambda: st, rq_none).state()
    assert s["on_air"] and any(t["title"] == "T a" for t in s["timeline"])
    assert "hidden" not in json.dumps(s) and "T hidden" not in json.dumps(s)
    run(st, 60)                                                            # 25 s tracks: some have aired
    assert all(h["title"] == "T a" for h in st.played(5)) and st.played(5)


# -- read-only: routes, page, files -------------------------------------------------------------------------------

def test_every_onair_route_is_get_or_head():
    from container import server as srv
    routes = [(m, p) for (m, p) in srv.ROUTER.exact] + [(m, p) for (m, p, _) in srv.ROUTER.prefixes]
    on = [(m, p) for m, p in routes if p.startswith("/onair")]
    assert {p for _, p in on} == {"/onair", "/onair/", "/onair/state"}
    assert all(m in ("GET", "HEAD") for m, _ in on)


def test_page_has_no_controls_and_no_write_requests():
    d = ROOT / "container" / "ui" / "onair"
    html, js = (d / "index.html").read_text(), (d / "onair.js").read_text()
    assert not re.search(r"<(form|input|select|textarea)\b", html, re.I)
    # the only button is the local mute: no station control
    assert re.findall(r"<button\b[^>]*>", html, re.I) == [
        '<button id="mute" class="mute" type="button" aria-label="Mute" aria-pressed="false" title="Mute">']
    assert not re.search(r"\b(POST|PUT|DELETE|PATCH)\b", js)
    assert not re.search(r"method\s*:", js)
    fetches = re.findall(r"fetch\(([^,)]+)", js)
    assert fetches == ['API + "onair/state"']
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js        # text only, never markup from data
    assert not re.search(r"token|secret|key=", js, re.I)


def test_audio_is_on_by_default_and_audio_0_mutes():
    """The owner heard nothing: the gain node was 0 unless ?audio=1. Audio is now on by default; ?audio=0 mutes."""
    js = (ROOT / "container" / "ui" / "onair" / "onair.js").read_text()
    assert 'audible: P.get("audio") !== "0"' in js
    assert 'P.get("audio") === "1"' not in js
    assert "g.gain.value = this.muted ? 0 : 1" in js and "muted: !CFG.audible" in js
    # play is tried on load
    assert "this.kick();" in js


def test_blocked_autoplay_shows_an_audio_off_button_and_only_that_button_starts_audio():
    """Owner decision: no "click anywhere" fallback. Blocked autoplay shows a visible audio-off button; its click starts
    the sound. Once playing it is the hover-only mute again. ?autoplay=1 (OBS) plays on load with no forced icon."""
    d = ROOT / "container" / "ui" / "onair"
    css, js = (d / "onair.css").read_text(), (d / "onair.js").read_text()
    # no page-wide gesture listener starts audio any more
    for ev in ("pointerdown", "pointerup", "touchend", "keydown"):
        assert 'window.addEventListener("%s"' % ev not in js and '"%s", "' % ev not in js
    assert 'window.addEventListener("click"' not in js
    # "actually playing" = element running and the Web Audio context not suspended; the button follows it
    assert 'this.ctx.state === "running"' in js and "Mute.silent(CFG.stream && !this.playing())" in js
    assert '["playing", "play", "pause", "ended", "emptied"]' in js and "this.ctx.onstatechange" in js
    # the button's own click is the gesture: unmute and play
    assert "if (self.off) Player.kick();" in js and "setMuted(false)" not in js   # mute (and ?audio=0) is kept
    # before audio has started once, neither the stall watchdog nor HLS recovery retries playback
    assert 'a.addEventListener("playing", function () { self.started = true; });' in js
    assert "if (!this.started) { this.live = false; return; }" in js and "if (self.started) self.kick();" in js
    assert 'setAttribute("aria-label", "Start audio")' in js
    # visible (not hover-only) while silent, unless ?autoplay=1
    assert "body.silent:not(.autoplay) .mute{opacity:1;pointer-events:auto" in css
    assert ".mute.silent .on{display:none}.mute.silent .off{display:inline}" in css
    assert 'autoplay: P.get("autoplay") === "1"' in js and 'body.classList.add("autoplay")' in js
    readme = (ROOT / "README.md").read_text()
    assert "?autoplay=1" in readme and "audio off" in readme.lower()


def test_mute_still_applies_when_web_audio_is_unavailable():
    """If the Web Audio graph cannot be built, the element plays directly: ?audio=0 and the mute button must mute it."""
    js = (ROOT / "container" / "ui" / "onair" / "onair.js").read_text()
    assert "this.an = null; this.gain = null; a.muted = this.muted;" in js
    # the element is attached last; if setup still fails after that, its audio is routed straight to the output
    assert js.index("g.connect(this.ctx.destination)") < js.index("srcNode = this.ctx.createMediaElementSource(a)")
    assert "srcNode.connect(this.ctx.destination)" in js
    assert "else this.el.muted = this.muted;" in js


def test_mute_button_is_invisible_unless_hovered_focused_or_tapped():
    d = ROOT / "container" / "ui" / "onair"
    css, js = (d / "onair.css").read_text(), (d / "onair.js").read_text()
    base = re.search(r"\.mute\{[^}]*\}", css).group(0)
    assert "opacity:0" in base and "pointer-events:none" in base
    assert "@media (hover:hover){body:hover .mute{opacity:1" in css
    assert "body.tapped .mute,.mute:focus-visible{opacity:1" in css
    assert 'body.classList.add("tapped")' in js and 'body.classList.remove("tapped")' in js
    # the button always does what it shows, also while the stream is paused or recovering
    assert "else Player.setMuted(!Player.muted);" in js
    assert "wasSilent" not in js
    # while playing the name stays "Mute" and aria-pressed carries the state
    assert 'aria-label="Mute"' in (d / "index.html").read_text()
    assert 'this.btn.setAttribute("aria-label", "Mute"); this.show(Player.muted);' in js


def test_panel_and_onair_link_to_each_other_in_the_same_tab():
    ui = ROOT / "container" / "ui"
    panel = (ui / "index.html").read_text()
    a = re.search(r'<a id="to-onair"[^>]*>', panel).group(0)
    assert 'href="../onair/"' in a and "target=" not in a                       # same tab
    assert 'if (name === "onairview") { location.href = API + "onair/"' in (ui / "app.js").read_text()  # hash alias kept
    d = ui / "onair"
    html, css, js = (d / "index.html").read_text(), (d / "onair.css").read_text(), (d / "onair.js").read_text()
    b = re.search(r'<a id="topanel"[^>]*>', html).group(0)
    assert 'href="../panel/"' in b and "target=" not in b
    # same look and visibility rules as the audio button: hidden unless hovered, focused or just tapped
    base = re.search(r"\.navbtn\{[^}]*\}", css).group(0)
    assert "opacity:0" in base and "pointer-events:none" in base and "right:92px" in base
    assert "@media (hover:hover){body:hover .navbtn{opacity:1" in css
    assert "body.tapped .navbtn,.navbtn:focus-visible{opacity:1" in css
    assert "body.silent" not in re.sub(r"body\.silent[^{]*\.mute\{", "", css).split(".navbtn{")[1]   # never forced visible
    # ?chrome=0 removes it; the tap listener no longer depends on the stream being on
    assert 'if (!CFG.chrome) { var nb = $("topanel"); if (nb) nb.parentNode.removeChild(nb); }' in js
    assert "body.nochrome .navbtn{display:none}" in css
    assert js.index('body.classList.add("tapped")') < js.index("if (!CFG.stream) { b.parentNode.removeChild(b)")


def test_no_onairview_text_on_screen():
    html = (ROOT / "container" / "ui" / "onair" / "index.html").read_text()
    visible = re.sub(r"<!--.*?-->|<title>.*?</title>", "", html, flags=re.S)
    assert "#onairview" not in visible and "onairview" not in visible.lower()


def test_recently_played_is_in_the_side_bar_with_full_titles():
    """The bottom strip cut titles to 'L...', 'Mi...'. Recently played now sits in the side bar; titles wrap."""
    d = ROOT / "container" / "ui" / "onair"
    html, css = (d / "index.html").read_text(), (d / "onair.css").read_text()
    assert "<footer" not in html and "h-items" not in html
    side = html[html.index('<aside class="side">'):html.index("</aside>")]
    assert 'id="history"' in side and "Recently played" in side
    assert '"hist' not in css                              # no grid row left for the old strip
    title = re.search(r"\.h-title\{[^}]*\}", css).group(0)
    assert "white-space:normal" in title and "ellipsis" not in title and "nowrap" not in title
    # bounded: requests never collapse, history shrinks, rows that do not fit whole are hidden, never cut
    assert ".side .panel.rqp{flex:1 1 0;min-height:130px}" in css and ".side .panel.hist{flex:0 1 auto}" in css
    js = (d / "onair.js").read_text()
    assert "function fitRows()" in js and '["requests", "history"]' in js


def test_ui_serves_only_onair_files(tmp_path):
    root = tmp_path / "ui"
    (root / "onair").mkdir(parents=True)
    (root / "onair" / "index.html").write_text("<p>on air</p>")
    (root / "app.js").write_text("panel")
    r = Router()
    ui.register(r, root)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), type("H", (__import__("http.server").server.BaseHTTPRequestHandler,), {
        "do_GET": lambda self: r.dispatch(self, "GET"), "log_message": lambda *a: None}))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}/api/apps/dj"

    def get(p):
        try:
            with urllib.request.urlopen(urllib.request.Request(base + p)) as x:
                return x.status, x.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    try:
        assert get("/onair/") == (200, b"<p>on air</p>")
        assert get("/onair/index.html")[0] == 200
        for bad in ("/onair/../app.js", "/onair/%2e%2e/app.js", "/onair/x/index.html", "/onair/.hidden"):
            assert get(bad)[0] == 404, bad
    finally:
        srv.shutdown()


def test_manifest_still_declares_no_public_paths():
    m = json.loads((ROOT / "aw-app.json").read_text())
    assert "routes:public" not in m["permissions"] and all("public_paths" not in r for r in m["contributes"]["routes"])
    assert m["contributes"]["routes"][0]["local_paths"] == ["/now-playing"]          # /onair is not loopback-open either


def test_state_etag_ignores_server_time_and_answers_304(lib):
    clock = [NOW]
    st = FakeStation([], [], [])
    r = Router()
    onair.register(r, onair.OnAir(lambda: lib, lambda: st, lambda: None, clock=lambda: clock[0]))
    fn = r.find("GET", "/onair/state")[0]

    class H:
        def __init__(self, inm=None):
            self.headers = {"If-None-Match": inm} if inm else {}

    class Req:
        def __init__(self, inm=None):
            self.h, self.out = H(inm), {}

        def send(self, code, data=b"", ctype=None, headers=None):
            self.out = dict(code=code, data=data, headers=headers or {})

        def send_json(self, code, body, headers=None):
            self.out = dict(code=code, body=body, headers=headers or {})

    a = Req(); fn(a)
    tag = a.out["headers"]["ETag"]
    assert a.out["code"] == 200 and tag
    clock[0] += 5                                   # only server_time ticks
    b = Req(tag); fn(b)
    assert b.out["code"] == 304 and b.out["data"] == b"" and b.out["headers"]["ETag"] == tag
    w = Req("W/" + tag); fn(w)                      # a proxy-weakened validator still matches
    assert w.out["code"] == 304
    st._s = "standby"                               # a real change breaks the tag
    c = Req(tag); fn(c)
    assert c.out["code"] == 200 and c.out["headers"]["ETag"] != tag


def test_page_polls_adaptively():
    js = (ROOT / "container" / "ui" / "onair" / "onair.js").read_text()
    assert "If-None-Match" in js and "r.status === 304" in js
    assert "document.hidden" in js and "visibilitychange" in js
