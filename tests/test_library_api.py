"""Library read routes, operator clearance, preview and the static UI (Agents FM 06, slice A)."""
import hashlib
import json
import re
import stat
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from dj import httpapi, library, library_api, preview, renderjobs, rendercache, stationdb, ui
from tests.conftest import AUTHOR, IMAGE_ID, PROV, FakeRender, song_json

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "container" / "ui"
FAKE_FFMPEG = "#!/bin/sh\nfor a; do last=$a; done\nhead -c 4000 /dev/zero > \"$last\"\n"


class Stub:
    def __init__(self, rc):
        self.rc = rc
        self._db_path = rc.lib.data / "station.db"      # a real station has one: request threads get their own connection


@pytest.fixture
def env(tmp_path, monkeypatch):
    ff = tmp_path / "ffmpeg"
    ff.write_text(FAKE_FFMPEG)
    ff.chmod(ff.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("DJ_FFMPEG", str(ff))
    lib = library.Library(tmp_path / "d")
    lib.init()
    conn = stationdb.open_db(tmp_path / "d" / "station.db")
    rc = rendercache.RenderCache(conn, lib, image_id=IMAGE_ID, render_fn=FakeRender())
    lib.create_song(song_json("a"), {"song.py": b"print('hi')\n", "blob.bin": b"\xff\xfe\x00"}, AUTHOR, PROV, note="n1")
    lib.create_song(song_json("b", engine="csound"), {"song.py": b"x"}, AUTHOR, PROV)
    jobs = renderjobs.RenderJobs(lib, tmp_path / "d" / "station.db", image_id=IMAGE_ID, render_fn=FakeRender())
    rc.jobs = jobs
    router = httpapi.Router()
    library_api.register(router, lambda: lib, lambda: Stub(rc), lambda: jobs)
    ui.register(router)

    class H:
        def do_GET(s): router.dispatch(s, "GET")
        do_HEAD = lambda s: router.dispatch(s, "HEAD")
        def do_POST(s): router.dispatch(s, "POST")
        def log_message(s, *a): pass

    from http.server import BaseHTTPRequestHandler
    handler = type("Handler", (H, BaseHTTPRequestHandler), {})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield lib, rc, f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
    httpd.shutdown()


def call(url, method="GET", body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def who(sub="7"):
    return {"x-aw-identity-sub": sub}


def test_list_and_detail(env):
    lib, rc, base = env
    code, body, _ = call(base + "/library/songs")
    songs = {s["id"]: s for s in json.loads(body)["songs"]}
    assert code == 200 and set(songs) == {"a", "b"} and songs["b"]["engine"] == "csound"
    r = songs["a"]["revisions"][0]
    assert r["revision"] == 1 and r["cleared"] is False and r["rendered"] is False and r["provenance_kind"] == "original"
    assert len(r["source_sha256"]) == 64 and r["author"] == AUTHOR
    code, body, _ = call(base + "/library/songs/a/revisions/1")
    d = json.loads(body)
    files = {f["name"]: f for f in d["files"]}
    assert code == 200 and files["song.py"]["text"] == "print('hi')\n" and files["blob.bin"]["text"] is None
    assert "revision.json" not in files and "renders.json" not in files and d["preview_available"] is False
    assert call(base + "/library/songs/a/revisions/9")[0] == 404
    assert call(base + "/library/songs/A_/revisions/1")[0] == 400
    assert call(base + "/library/songs/a/revisions/x")[0] == 400


def test_listing_does_not_touch_the_render_cache_clock(env):
    lib, rc, base = env
    rc.get_or_render("a", 1)
    before = rc.conn.execute("SELECT last_used_at FROM render_cache").fetchone()[0]
    call(base + "/library/songs")
    call(base + "/library/songs/a/revisions/1")
    assert rc.conn.execute("SELECT last_used_at FROM render_cache").fetchone()[0] == before
    assert json.loads(call(base + "/library/songs")[1])["songs"][0]["revisions"][0]["rendered"] is True


def test_clear_needs_a_person_and_a_render(env):
    lib, rc, base = env
    url = base + "/library/songs/a/revisions/1/clear"
    assert call(url, "POST", {})[0] == 403                                        # no identity header
    assert call(url, "POST", {}, who("workspace-api-key"))[0] == 403              # automation is not a person
    assert call(url, "POST", {}, who("unknown"))[0] == 403
    assert not lib.is_cleared("a", 1) and lib.clearance_events("a") == []
    code, body, _ = call(url, "POST", {"note": "x"}, who())
    assert code == 409 and json.loads(body)["error"] == "no_render" and lib.clearance_events("a") == []
    rc.get_or_render("a", 1)
    code, body, _ = call(url, "POST", {"note": "heard it"}, who("42"))
    ev = json.loads(body)["event"]
    assert code == 200 and ev["by"] == "user:42" and ev["note"] == "heard it" and ev["action"] == "clear"
    assert ev["source_sha256"] == library.dir_source_sha256(lib.revision_dir("a", 1)) and lib.is_cleared("a", 1)
    row = json.loads(call(base + "/library/songs")[1])["songs"][0]["revisions"][0]
    assert row["cleared"] and row["cleared_by"] == "user:42" and row["cleared_at"] == ev["at"]
    assert call(base + "/library/songs/a/revisions/2/clear", "POST", {}, who())[0] == 404


def test_revoke_needs_a_person_and_is_recorded(env):
    lib, rc, base = env
    rc.get_or_render("a", 1)
    lib.clear("a", 1, "user:1")
    url = base + "/library/songs/a/revisions/1/revoke"
    assert call(url, "POST", {})[0] == 403 and call(url, "POST", {}, who("workspace-api-key"))[0] == 403
    assert lib.is_cleared("a", 1)
    code, body, _ = call(url, "POST", {"note": "off"}, who("3"))
    assert code == 200 and json.loads(body)["cleared"] is False and not lib.is_cleared("a", 1)
    assert lib.clearance_events("a")[-1]["by"] == "user:3"
    assert call(base + "/library/songs/a/revisions/1/clear", "POST", {"note": 5}, who())[0] in (400, 409)


def test_preview_is_lazy_beside_the_wav_and_ranged(env):
    lib, rc, base = env
    url = base + "/library/songs/a/revisions/1/preview"
    assert call(url)[0] == 404                                                    # nothing rendered
    wav = rc.get_or_render("a", 1)["path"]
    assert not preview.preview_path(wav).exists()
    code, body, h = call(url)
    assert code == 200 and h["Content-Type"] == "audio/mp4" and len(body) == 4000 and h["Accept-Ranges"] == "bytes"
    assert preview.preview_path(wav).parent == wav.parent                         # evicted with the wav
    code, body, h = call(url, headers={"Range": "bytes=10-19"})
    assert code == 206 and len(body) == 10 and h["Content-Range"] == "bytes 10-19/4000"
    assert call(url, headers={"Range": "bytes=99999-"})[0] == 416
    assert call(url, headers={"Range": "bytes=-5"})[0] == 206
    rc.evict()
    rc.max_bytes = 0
    rc.evict()
    assert not wav.parent.exists()
    assert call(url)[0] == 404


def test_parse_range():
    assert preview.parse_range(None, 100) is None and preview.parse_range("bytes=0-", 100) == (0, 99)
    assert preview.parse_range("bytes=5-500", 100) == (5, 99) and preview.parse_range("bytes=-10", 100) == (90, 99)
    assert preview.parse_range("bytes=0-1,5-6", 100) == "bad" and preview.parse_range("items=1-2", 100) == "bad"


def test_ui_is_served_and_nothing_else(env):
    lib, rc, base = env
    code, body, h = call(base + "/panel/")
    assert code == 200 and b"Agents FM" in body and h["Content-Type"].startswith("text/html")
    assert call(base + "/panel")[0] == 200
    assert call(base + "/panel/app.js")[1].startswith(b"/* Agents FM")
    code, _, h = call(base + "/panel/vendor/hls-1.7.5.min.js")
    assert code == 200 and "immutable" in h["Cache-Control"] and h["Content-Type"].startswith("text/javascript")
    assert call(base + "/panel/app.css")[2]["Cache-Control"] == "no-cache"
    for bad in ("/panel/../server.py", "/panel/%2e%2e/aw-app.json", "/panel/vendor/../app.js", "/panel/.hidden", "/panel/vendor/", "/panel/nope.js",
                "/panel/a/b/c.js"):
        assert call(base + bad)[0] == 404, bad


def test_ui_avoids_core_reserved_prefixes():
    """Core serves /api/apps/<slug>/ui/* itself and matches it first, so nothing of ours may live there."""
    reserved = ("/ui", "/config", "/install-status", "/versions", "/update")   # core RoutesFacade.RESERVED_PREFIXES
    spec = json.loads((ROOT / "windows" / "agents-fm.json").read_text())
    src = spec["regions"][0]["widgets"][0]["src"]
    sub = src[len("/api/apps/dj"):]
    for r in reserved:
        assert not (sub == r or sub.startswith(r + "/")), (src, r)


def test_no_route_lies_under_core_reserved_prefixes():
    """Every route the app registers, not just the window URL, stays clear of core's reserved prefixes (incl. /ui/)."""
    from dj import dj_api, station_api
    router = httpapi.Router()
    none = lambda: None   # noqa: E731 - getters are only called when a request is served
    station_api.register(router, none, none)
    dj_api.register(router, none)
    library_api.register(router, none, none, none)
    ui.register(router)
    paths = [p for _, p in router.exact] + [p for _, p, _ in router.prefixes]
    assert "/panel/" in paths
    for p in paths:
        for r in ("/ui", "/config", "/install-status", "/versions", "/update"):
            assert not (p == r or p.startswith(r + "/")), (p, r)


def test_resolve_refuses_traversal(tmp_path):
    (tmp_path / "vendor").mkdir()
    (tmp_path / "index.html").write_text("x")
    (tmp_path / "vendor" / "v.js").write_text("y")
    (tmp_path.parent / "secret.txt").write_text("s")
    assert ui.resolve(tmp_path, "") == tmp_path / "index.html" and ui.resolve(tmp_path, "vendor/v.js")
    for bad in ("../secret.txt", "vendor/../../secret.txt", "..", "/etc/passwd", "vendor", "x/y/z.js"):
        assert ui.resolve(tmp_path, bad) is None, bad
    (tmp_path / "link.js").symlink_to(tmp_path.parent / "secret.txt")
    assert ui.resolve(tmp_path, "link.js") is None


def test_ui_code_never_uses_native_dialogs():
    for f in (UI / "app.js", UI / "index.html"):
        assert not re.search(r"\b(confirm|alert|prompt)\s*\(", f.read_text()), f


def test_vendored_hls_matches_the_rights_ledger():
    ledger = json.loads((ROOT / "assets" / "ledger.json").read_text())
    ent = next(a for a in ledger["assets"] if a["name"] == "hls.js")
    f = UI / "vendor" / ent["file"]
    assert hashlib.sha256(f.read_bytes()).hexdigest() == ent["sha256"] and ent["licence"] == "Apache-2.0"
    assert (UI / "vendor" / "hls.js-LICENSE.txt").is_file()


def test_manifest_has_the_one_window():
    m = json.loads((ROOT / "aw-app.json").read_text())
    w = m["contributes"]["windows"]
    assert len(w) == 1 and w[0]["title"] == "Agents FM" and w[0]["body"]["spec"] == "windows/agents-fm.json"
    spec = json.loads((ROOT / "windows" / "agents-fm.json").read_text())
    ws = [x for r in spec["regions"] for x in r["widgets"]]
    assert ws == [{"type": "iframe", "src": "/api/apps/dj/panel/", "allow": "autoplay"}]
    assert "ui:code" not in m["permissions"]


def test_render_route_submits_a_job_and_reports_it(env):
    lib, rc, base = env
    code, body, _ = call(base + "/library/songs/a/revisions/1/render", "POST", {}, who("9"))
    job = json.loads(body)
    assert code == 201 and job["state"] == "queued" and job["requested_by"] == "user:9" and job["song_id"] == "a"
    code, body, _ = call(base + f"/renders/{job['id']}")
    assert code == 200 and json.loads(body)["state"] == "queued" and "requested_by" not in json.loads(body)
    rc.jobs.run_one(rendercache.RenderCache(rc.conn, lib, image_id=IMAGE_ID, render_fn=FakeRender()))
    assert json.loads(call(base + f"/renders/{job['id']}")[1])["state"] == "done"
    assert json.loads(call(base + "/library/songs")[1])["songs"][0]["revisions"][0]["rendered"] is True
    assert [j["id"] for j in json.loads(call(base + "/renders")[1])["jobs"]] == [job["id"]]
    assert call(base + "/renders/999")[0] == 404 and call(base + "/renders/x")[0] == 400
    assert call(base + "/library/songs/a/revisions/9/render", "POST", {})[0] == 404


def test_render_missing_queues_every_unrendered_and_failed_revision(env):
    lib, rc, base = env
    code, body, _ = call(base + "/library/render-missing", "POST", {}, who("9"))
    out = json.loads(body)
    assert code == 201 and out["queued"] == 2 and {j["song_id"] for j in out["jobs"]} == {"a", "b"} and out["cap_warning"] is None
    assert call(base + "/library/render-missing", "POST", {}, who("9"))[1] and json.loads(call(base + "/library/render-missing", "POST", {})[1])["queued"] == 0
    bad = rendercache.RenderCache(rc.conn, lib, image_id=IMAGE_ID, render_fn=FakeRender(ok=False))
    while rc.jobs.run_one(bad) is not None:
        pass
    again = json.loads(call(base + "/library/render-missing", "POST", {"retry_failed": True}, who("9"))[1])
    assert again["queued"] == 2                                    # Render all missing/failed retries what failed
    assert json.loads(call(base + "/library/render-missing", "POST", {"retry_failed": False})[1])["queued"] == 0


def test_library_list_never_touches_the_stations_own_connection(env):
    """GET /library/songs from request threads used the station's shared sqlite connection (sqlite3.InterfaceError, IndexError)."""
    lib, rc, base = env
    rc.get_or_render("a", 1)

    class Boom:
        def __getattr__(self, name):
            raise AssertionError("the station's connection was used from a request thread")

    rc.conn = Boom()
    errors, stop = [], threading.Event()

    def hammer():
        while not stop.is_set():
            code, body, _ = call(base + "/library/songs")
            if code != 200:
                errors.append((code, body[:200]))
            elif not json.loads(body)["songs"][0]["revisions"][0]["rendered"]:
                errors.append("a rendered revision showed as not rendered")

    ts = [threading.Thread(target=hammer) for _ in range(4)]
    [t.start() for t in ts]
    for _ in range(20):
        assert call(base + "/library/songs/a/revisions/1")[0] == 200
    stop.set()
    [t.join() for t in ts]
    assert errors == []


def test_failed_render_job_shows_its_reason(env):
    lib, rc, base = env
    job = json.loads(call(base + "/library/songs/b/revisions/1/render", "POST", {})[1])
    bad = rendercache.RenderCache(rc.conn, lib, image_id=IMAGE_ID, render_fn=FakeRender(ok=False))
    rc.jobs.run_one(bad)
    got = json.loads(call(base + f"/renders/{job['id']}")[1])
    assert got["state"] == "failed" and got["reason"] == "boom"


def test_tools_and_notes_are_readable(env):
    lib, rc, base = env
    assert json.loads(call(base + "/library/tools")[1]) == {"tools": []} and json.loads(call(base + "/library/notes")[1]) == {"notes": []}
    lib.create_tool("tape", "Tape", b"def run(): pass\n", AUTHOR, "wobble", note="first")
    lib.add_tool_revision("tape", b"def run(): return 1\n", AUTHOR, note="second")
    lib.save_note("lofi", "# plan\nslow")
    t = json.loads(call(base + "/library/tools")[1])["tools"][0]
    assert t["id"] == "tape" and t["current_revision"] == 2 and [r["revision"] for r in t["revisions"]] == [1, 2]
    code, body, _ = call(base + "/library/tools/tape/revisions/1")
    d = json.loads(body)
    assert code == 200 and d["tool"]["id"] == "tape" and {f["name"]: f["text"] for f in d["files"]}["tool.py"] == "def run(): pass\n" and d["revision"]["note"] == "first"
    assert call(base + "/library/tools/tape/revisions/9")[0] == 404 and call(base + "/library/tools/BAD_/revisions/1")[0] == 400
    n = json.loads(call(base + "/library/notes")[1])["notes"]
    assert n[0]["session"] == "lofi" and n[0]["text"] == "# plan\nslow"


def test_nothing_the_dj_or_the_config_can_do_clears_a_revision():
    """B4, revised for operator auto-clear (card 4335bf3b): auto-clear exists, but only as an operator switch.
    No tool, no config key, no env var clears or switches auto-clear; the DJ side never clears; the only clearers are
    the operator route and dj.autoclear (actor "auto-clear"); the only writer of the switch is the operator route."""
    m = json.loads((ROOT / "aw-app.json").read_text())
    allow = m["contributes"]["mcp"]["profiles"]["dj"]["tools_allow"]
    assert not [t for t in allow if "clear" in t or "revoke" in t or "approve" in t or "mirror" in t or "auto" in t]
    props = dict(m["config_schema"]["properties"])
    render = json.dumps(props.pop("autorender", {})).lower()     # autorender queues renders; it never clears
    assert "clear" not in render and "approv" not in render
    keys = json.dumps({**m["config_schema"], "properties": props}).lower()
    assert "auto" not in keys and "clear" not in keys              # auto-clear is NOT an app setting an agent could flip
    assert not [e for e in m["runtime"]["env"] if "CLEAR" in e.upper()]
    for mod in ("djtools", "mcp_server", "requests", "dj_api", "station", "station_api", "renderjobs", "mirror"):
        src = (ROOT / "dj" / f"{mod}.py").read_text()
        assert not re.search(r"\blib(rary)?\.(clear|revoke)\(|\.lib\.(clear|revoke)\(", src), mod   # the DJ side never clears
        assert "autoclear" not in src and "set_settings" not in src, mod                           # nor reads or flips the switch
    drills = ("drill.py", "sandboxdrill.py", "stationset.py")     # offline `python -m` drills on their own scratch library
    server = (ROOT / "container" / "server.py").read_text()
    assert not [d for d in drills if re.search(rf"\b{d[:-3]}\b", server)]                      # never loaded by the service
    clearers = sorted(p.name for p in (ROOT / "dj").glob("*.py") if p.name not in drills and re.search(r"\blib\.clear\(", p.read_text()))
    assert clearers == ["autoclear.py", "library_api.py"]                                        # the operator route, and auto-clear
    ac = (ROOT / "dj" / "autoclear.py").read_text()
    assert len(re.findall(r"\blib\.clear\(", ac)) == 1 and "lib.clear(sid, rev, ACTOR," in ac     # always as "auto-clear"
    writers = sorted(p.name for p in (ROOT / "dj").glob("*.py") if "set_settings(" in p.read_text() and p.name != "autoclear.py")
    assert writers == ["library_api.py"]
    assert "auto-clear in Library (off by default)" in m["description"]


# -- peak level ------------------------------------------------------------------------------------------------
def test_revision_detail_reports_the_peak_of_the_cached_render(env):
    lib, rc, base = env
    d = json.loads(call(base + "/library/songs/a/revisions/1")[1])
    assert "checks" not in d["summary"]["render"]                      # nothing rendered: no numbers
    rc.get_or_render("a", 1)
    d = json.loads(call(base + "/library/songs/a/revisions/1")[1])
    assert d["summary"]["render"]["checks"]["peak_dbfs"] == -3.0
    p = lib.revision_dir("a", 1) / "renders.json"                     # an older renders.json without the field
    doc = json.loads(p.read_text())
    doc[rc.fingerprint].pop("peak_dbfs")
    p.write_text(json.dumps(doc))
    d = json.loads(call(base + "/library/songs/a/revisions/1")[1])
    assert d["summary"]["render"]["checks"]["peak_dbfs"] == -3.0      # falls back to the cached render.json


def test_preview_falls_back_to_an_older_toolchain_render_but_never_clears_on_it(env):
    lib, rc, base = env
    url = base + "/library/songs/a/revisions/1"
    rc.get_or_render("a", 1)
    rc.fingerprint = "f" * 16                                                     # a release changed the toolchain
    assert rc.lookup("a", 1) is None and rc.peek("a", 1) is None                  # strict paths: no current render
    d = json.loads(call(url)[1])
    assert d["preview_available"] is False and d["older_render"] is True
    code, body, h = call(url + "/preview")
    assert code == 200 and len(body) == 4000 and h["X-Render-Older-Toolchain"] == "1"
    code, _, _ = call(url + "/clear", "POST", {}, who())                          # clearance gate unchanged
    assert code != 200 and not lib.is_cleared("a", 1)
    assert call(base + "/library/songs/b/revisions/1/preview")[0] == 404          # never rendered: still 404
    assert json.loads(call(base + "/library/songs/b/revisions/1")[1])["older_render"] is False


def _stamp_scorecard(rc, sid, rev, **sc):
    row = rc.peek(sid, rev)
    p = rc.renders / row["path"] / f"{sid}.render.json"
    rep = json.loads(p.read_text())
    rep["scorecard"] = {"analyzer_version": 1, "score": 30, "gates_pass": True, "failing": [], **sc}
    p.write_text(json.dumps(rep))


def test_failing_scorecard_gate_blocks_clearance_and_shows_in_library(env):
    lib, rc, base = env
    rc.get_or_render("a", 1)
    _stamp_scorecard(rc, "a", 1, gates_pass=False, failing=["gate:duration", "metric:exact_loop"])
    row = json.loads(call(base + "/library/songs")[1])["songs"][0]["revisions"][0]
    assert row["scorecard"]["score"] == 30 and row["scorecard"]["gates_pass"] is False
    d = json.loads(call(base + "/library/songs/a/revisions/1")[1])
    assert d["scorecard"]["failing"] == ["gate:duration", "metric:exact_loop"]
    code, body, _ = call(base + "/library/songs/a/revisions/1/clear", "POST", {}, who())
    assert code == 409 and json.loads(body)["error"] == "scorecard_gates" and json.loads(body)["failing"] == ["gate:duration"]
    assert not lib.is_cleared("a", 1)
    _stamp_scorecard(rc, "a", 1)                                    # gates pass: the same click now clears
    assert call(base + "/library/songs/a/revisions/1/clear", "POST", {}, who())[0] == 200


def test_rating_is_per_person_persisted_and_aggregated(env):
    lib, rc, base = env
    url = base + "/library/songs/a/revisions/1/rating"
    assert call(url, "POST", {"stars": 4})[0] == 403                          # needs a person
    assert call(url, "POST", {"stars": 4}, who("workspace-api-key"))[0] == 403
    for bad in (0, 6, 3.5, "5", True, [1]):
        assert call(url, "POST", {"stars": bad}, who("1"))[0] == 400
    assert call(url, "POST", {}, who("1"))[0] == 400
    code, body, _ = call(url, "POST", {"stars": 4}, who("1"))
    assert code == 200 and json.loads(body)["rating"] == {"avg": 4.0, "count": 1, "mine": 4}
    call(url, "POST", {"stars": 5}, who("2"))
    call(url, "POST", {"stars": 2}, who("1"))                                  # replaces person 1's rating
    row = json.loads(call(base + "/library/songs", headers=who("2"))[1])["songs"][0]
    assert row["revisions"][0]["rating"] == {"avg": 3.5, "count": 2, "mine": 5} and row["rating"]["avg"] == 3.5
    # persisted in the library files, so it survives a restart of the service
    assert library.Library(lib.data).rating_summary("a", 1, "user:1")["mine"] == 2
    code, body, _ = call(url, "POST", {"stars": None}, who("1"))
    assert json.loads(body)["rating"]["count"] == 1
    assert call(base + "/library/songs/a/revisions/9/rating", "POST", {"stars": 3}, who("1"))[0] == 404


def test_preview_revalidates_and_its_etag_follows_the_render(env):
    # 4455bf3b: the preview URL is stable per revision, so a browser cache keyed on it served the OLD audio after a re-render
    lib, rc, base = env
    url = base + "/library/songs/a/revisions/1"
    rc.get_or_render("a", 1)
    code, _, h = call(url + "/preview")
    assert code == 200 and h["Cache-Control"] == "private, no-cache" and h["ETag"]
    first, tok1 = h["ETag"], json.loads(call(url)[1])["render_token"]
    assert tok1 and first.strip('"').startswith(tok1)
    assert call(url + "/preview", headers={"If-None-Match": first})[0] == 304
    assert call(url + "/preview", headers={"If-None-Match": first, "Range": "bytes=0-9"})[0] == 304
    rc.fingerprint = "e" * 16                                                     # new toolchain: the re-render makes different audio
    rc.get_or_render("a", 1)
    code, _, h2 = call(url + "/preview", headers={"If-None-Match": first})
    assert code == 200 and h2["ETag"] != first                                    # the old validator no longer matches
    assert json.loads(call(url)[1])["render_token"] != tok1


def test_older_toolchain_preview_has_its_own_validator(env):
    lib, rc, base = env
    url = base + "/library/songs/a/revisions/1"
    rc.get_or_render("a", 1)
    fresh = call(url + "/preview")[2]["ETag"]
    rc.fingerprint = "f" * 16
    code, _, h = call(url + "/preview")
    assert code == 200 and h["X-Render-Older-Toolchain"] == "1" and h["ETag"] != fresh and h["ETag"].endswith('-old"')
    assert json.loads(call(url)[1])["render_token"] == ""


def test_ui_reloads_the_audio_when_the_render_changes():
    js = (UI / "app.js").read_text()
    assert 'pvLoad(E.sid, E.rev, E.d && E.d.render_token);' in js            # editor Play
    assert 'pvLoad(S.sel.sid, S.sel.rev, S.detail && S.detail.render_token);' in js
    assert "pvSync(sid, rev, r.data.render_token)" in js and "pvSync(sel.sid, sel.rev, r.data.render_token)" in js
    assert '"?v=" + encodeURIComponent(tok)' in js                           # cache-busting token in the URL
    assert 'PV.key = null; PV.tok = ""; });' in js                           # a failed load does not stick
