"""Soft delete of a song: hidden everywhere, queue protection, restore, purge dry run (card 4335bf3b...81ac)."""
import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from dj import httpapi, library, library_api, rendercache, station, stationdb, trash
from dj.djtools import DjTools
from tests.conftest import AUTHOR, IMAGE_ID, PROV, WavRender, song_json
from tests.test_station import Sink, add, run


@pytest.fixture
def env(tmp_path):
    lib = library.Library(tmp_path / "d")
    lib.init()
    conn = stationdb.open_db(tmp_path / "d" / "station.db")
    rc = rendercache.RenderCache(conn, lib, image_id=IMAGE_ID, render_fn=WavRender(25))
    for sid in "abc":
        add(lib, rc, sid)
    stationdb.reindex(conn, lib)
    st = station.Station(lib, conn, Sink(), rc=rc)
    return lib, conn, rc, st


# -- library ----------------------------------------------------------------------------------
def test_delete_hides_the_song_and_keeps_every_file_and_the_clearance_log(env):
    lib, conn, rc, st = env
    before = lib.clearance_events("a")
    files = sorted(p.relative_to(lib.song_dir("a")).as_posix() for p in lib.song_dir("a").rglob("*") if p.is_file())
    assert lib.is_cleared("a", 1)
    code, out = st.delete_song("a", "user:7", "bad take")
    assert code == 200 and out["deleted_by"] == "user:7" and out["deleted_at"].endswith("Z")
    meta = lib.meta("a")
    assert meta["deleted_at"] == out["deleted_at"] and meta["deletion_log"][-1]["note"] == "bad take"
    assert lib.is_deleted("a") and not lib.is_cleared("a", 1)
    assert lib.live_song_ids() == ["b", "c"] and lib.deleted_song_ids() == ["a"] and "a" in lib.song_ids()
    assert lib.clearance_events("a") == before                                # append-only log untouched
    assert sorted(p.relative_to(lib.song_dir("a")).as_posix() for p in lib.song_dir("a").rglob("*") if p.is_file()) == files
    assert rc.lookup("a", 1) is not None                                      # cached audio kept
    row = conn.execute("SELECT deleted_at, deleted_by FROM songs WHERE id='a'").fetchone()
    assert tuple(row) == (out["deleted_at"], "user:7")
    assert any(e["kind"] == "song_deleted" and e["song_id"] == "a" for e in st.activity_since(0))
    assert st.delete_song("a", "user:7")[0] == 409 and st.delete_song("zz", "user:7")[0] == 404


def test_restore_brings_the_song_back_with_its_clearance(env):
    lib, conn, rc, st = env
    st.delete_song("a", "user:7")
    code, out = st.restore_song("a", "user:8")
    assert code == 200 and out["restored"]
    assert not lib.is_deleted("a") and lib.is_cleared("a", 1) and "a" in lib.live_song_ids()
    assert [e["action"] for e in lib.meta("a")["deletion_log"]] == ["delete", "restore"]
    assert conn.execute("SELECT deleted_at FROM songs WHERE id='a'").fetchone()[0] is None
    assert st.restore_song("a", "user:8")[0] == 409
    assert st.enqueue("a", None, "end", 3, "user:u")["state"] == "queued"


def test_a_deleted_song_cannot_be_revised_lined_up_or_used_as_an_input(env):
    lib, conn, rc, st = env
    lib.create_tool("mix", "Mix", b"print(1)\n", AUTHOR)
    st.delete_song("a", "user:7")
    with pytest.raises(library.LibraryError, match="deleted"):
        lib.add_revision("a", song_json("a"), {"song.py": b"x"}, AUTHOR, PROV)
    with pytest.raises(library.LibraryError, match="deleted"):
        lib.save_lineup("l1", "L", "dj", [{"song_id": "a", "revision": 1}])
    with pytest.raises(library.LibraryError, match="deleted"):
        lib.create_tool_song({"id": "t1", "title": "t", "seed": 1}, {"id": "mix", "revision": 1},
                             [{"song_id": "a", "revision": 1}], {}, AUTHOR, PROV)


def test_an_existing_mashup_of_a_deleted_input_still_resolves(env):
    lib, conn, rc, st = env
    lib.create_tool("mix", "Mix", b"print(1)\n", AUTHOR)
    lib.create_tool_song({"id": "t1", "title": "t", "seed": 1}, {"id": "mix", "revision": 1},
                         [{"song_id": "a", "revision": 1}], {}, AUTHOR, PROV)
    st.delete_song("a", "user:7")
    _, ins = lib.resolve_tool_song(json.loads((lib.revision_dir("t1", 1) / "song.json").read_text()))
    assert ins == [("a", 1)]


# -- station: queue protection and selection --------------------------------------------------
def test_delete_is_refused_while_queued_and_allowed_once_removed(env):
    lib, conn, rc, st = env
    qid = st.enqueue("b", None, "end", 3, "user:u")["id"]
    code, out = st.delete_song("b", "user:7")
    assert code == 409 and out["error"] == "in_use" and f"#{qid}" in out["detail"] and "remove it from the queue" in out["detail"]
    assert not lib.is_deleted("b")
    assert st.remove(qid)[0] == 200
    assert st.delete_song("b", "user:7")[0] == 200
    assert st.enqueue("b", None, "end", 3, "user:u") == {"error": "deleted"}


def test_delete_is_refused_while_on_air(env):
    lib, conn, rc, st = env
    run(st, 3)
    cur = st.snapshot()["current"]
    assert cur is not None
    code, out = st.delete_song(cur["song_id"], "user:7")
    assert code == 409 and "on air" in out["detail"] and not lib.is_deleted(cur["song_id"])


def test_a_deleted_song_leaves_rotation_and_never_airs(env):
    lib, conn, rc, st = env
    st.delete_song("a", "user:7")
    run(st, 150)
    assert st.entries and all(e["song_id"] != "a" for e in st.entries)
    assert ("a", 1) not in st.rotation


def test_a_queued_row_of_a_song_deleted_behind_the_check_is_dropped_with_the_reason(env):
    lib, conn, rc, st = env
    qid = st.enqueue("b", None, "end", 3, "user:u")["id"]
    lib.soft_delete("b", "user:7")                  # bypasses delete_song's refusal: the race it covers
    run(st, 30)
    row = conn.execute("SELECT * FROM queue WHERE id=?", (qid,)).fetchone()
    assert row["state"] == "dropped" and row["reason"] == "song deleted before it aired"
    assert all(e["song_id"] != "b" for e in st.entries)


def test_a_saved_lineup_skips_a_deleted_entry(env):
    lib, conn, rc, st = env
    lib.save_lineup("l1", "L", "dj", [{"song_id": "a", "revision": 1}, {"song_id": "b", "revision": 1}])
    st.delete_song("a", "user:7")
    r = st.enqueue_lineup("l1", "user:u")
    assert [q["song_id"] for q in r["queued"]] == ["b"] and r["skipped"][0]["error"] == "deleted"


# -- MCP tools --------------------------------------------------------------------------------
def test_mcp_list_and_get_hide_deleted_by_default(env):
    lib, conn, rc, st = env
    st.delete_song("a", "user:7")
    t = DjTools(lib, st, None, None)
    from dj.djtools import Caller
    c = Caller()
    assert [s["id"] for s in t.list_songs(c)["songs"]] == ["b", "c"]
    every = {s["id"]: s for s in t.list_songs(c, include_deleted=True)["songs"]}
    assert set(every) == {"a", "b", "c"} and every["a"]["deleted_at"] and every["a"]["cleared_revisions"] == []
    assert t.get_song(c, "a")["error"] == "deleted"
    assert t.get_song(c, "a", include_deleted=True)["song_id"] == "a"
    q = t.queue_song(c, "a")
    assert q["error"] == "deleted" and "deleted" in q["message"]
    assert t.render(c, "a")["error"] == "deleted"


# -- HTTP -------------------------------------------------------------------------------------
@pytest.fixture
def http(env):
    lib, conn, rc, st = env
    holder = {"st": st}
    router = httpapi.Router()
    library_api.register(router, lambda: lib, lambda: holder["st"], lambda: None)

    class H(BaseHTTPRequestHandler):
        def do_GET(s): router.dispatch(s, "GET")
        def do_POST(s): router.dispatch(s, "POST")
        def log_message(s, *a): pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield lib, st, holder, f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
    httpd.shutdown()


def call(url, method="GET", body=None, sub=None):
    hdr = {"x-aw-identity-sub": sub} if sub else {}
    req = urllib.request.Request(url, data=json.dumps(body or {}).encode() if method == "POST" else None, method=method, headers=hdr)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def test_http_delete_hides_from_library_and_restore_brings_it_back(http):
    lib, st, holder, base = http
    assert call(base + "/library/songs/a/delete", "POST")[0] == 403                       # no person
    assert call(base + "/library/songs/a/delete", "POST", sub="workspace-api-key")[0] == 403
    code, out = call(base + "/library/songs/a/delete", "POST", {"note": "n"}, sub="7")
    assert code == 200 and out["deleted_by"] == "user:7"
    assert [s["id"] for s in call(base + "/library/songs")[1]["songs"]] == ["b", "c"]
    gone = call(base + "/library/songs?deleted=1")[1]["songs"]
    assert [s["id"] for s in gone] == ["a"] and gone[0]["deleted_by"] == "user:7" and gone[0]["deleted_at"]
    assert call(base + "/library/songs/a/restore", "POST", sub="7")[0] == 200
    assert [s["id"] for s in call(base + "/library/songs")[1]["songs"]] == ["a", "b", "c"]
    assert call(base + "/library/songs?deleted=1")[1]["songs"] == []


def test_http_delete_of_a_queued_song_is_409_with_the_reason(http):
    lib, st, holder, base = http
    st.enqueue("b", None, "end", 3, "user:u")
    code, out = call(base + "/library/songs/b/delete", "POST", sub="7")
    assert code == 409 and "queue" in out["detail"]
    assert call(base + "/library/songs/nope/delete", "POST", sub="7")[0] == 404
    assert call(base + "/library/songs/BAD!/delete", "POST", sub="7")[0] == 400


def test_http_delete_needs_the_station_but_restore_does_not(http):
    lib, st, holder, base = http
    st.delete_song("a", "user:7")
    holder["st"] = None
    assert call(base + "/library/songs/b/delete", "POST", sub="7")[0] == 503 and not lib.is_deleted("b")
    assert call(base + "/library/songs/a/restore", "POST", sub="7")[0] == 200 and not lib.is_deleted("a")


# -- migration and index ------------------------------------------------------------------------
def test_migration_5_adds_the_columns_and_is_idempotent(tmp_path, env):
    db = tmp_path / "x.db"
    c = stationdb.open_db(db)
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(stationdb.MIGRATIONS) >= 5
    cols = {r[1] for r in c.execute("PRAGMA table_info(songs)")}
    assert {"deleted_at", "deleted_by"} <= cols
    stationdb._m5_soft_delete(c)                   # a second run changes nothing and does not fail
    assert {r[1] for r in c.execute("PRAGMA table_info(songs)")} == cols
    c.close()
    stationdb.open_db(db).close()                  # reopening does not re-run anything
    lib = env[0]
    lib.soft_delete("c", "user:9")
    c = stationdb.open_db(db)
    stationdb.reindex(c, lib)
    assert c.execute("SELECT deleted_by FROM songs WHERE id='c'").fetchone()[0] == "user:9"
    assert c.execute("SELECT deleted_at FROM songs WHERE id='a'").fetchone()[0] is None


def test_migration_5_upgrades_a_version_4_database(tmp_path):
    db = tmp_path / "old.db"
    raw = sqlite3.connect(db)
    for i, sql in enumerate(stationdb.MIGRATIONS[:4], start=1):
        raw.executescript(sql)
        raw.execute(f"PRAGMA user_version={i}")
    raw.execute("INSERT INTO songs(id,title) VALUES ('old','Old')")
    raw.commit()
    raw.close()
    c = stationdb.open_db(db)
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(stationdb.MIGRATIONS)
    assert tuple(c.execute("SELECT id, deleted_at FROM songs").fetchone()) == ("old", None)


def test_migration_sql_has_no_colon_words():
    import re
    for m in stationdb.MIGRATIONS:
        if isinstance(m, str):
            assert not re.search(r":[A-Za-z_]", m)


# -- purge ---------------------------------------------------------------------------------------
YEAR = 365 * 86400


def test_purge_is_a_dry_run_by_default_and_respects_the_age(env):
    lib, conn, rc, st = env
    st.delete_song("a", "user:7")
    st.delete_song("b", "user:7")
    now = time.time()
    assert trash.purge(lib, now=now)["due"] == []                                   # deleted today
    r = trash.purge(lib, now=now + YEAR + 86400)
    assert r["dry_run"] and [x["song_id"] for x in r["due"]] == ["a", "b"] and r["purged"] == []
    assert lib.song_dir("a").is_dir() and lib.meta("a") is not None                # nothing removed
    assert [x["song_id"] for x in trash.purge(lib, older_than_days=0, now=now + 5)["due"]] == ["a", "b"]
    with pytest.raises(ValueError):
        trash.purge(lib, older_than_days=-1)


def test_purge_reports_a_song_a_live_mashup_still_needs_as_blocked(env):
    lib, conn, rc, st = env
    lib.create_tool("mix", "Mix", b"print(1)\n", AUTHOR)
    lib.create_tool_song({"id": "t1", "title": "t", "seed": 1}, {"id": "mix", "revision": 1},
                         [{"song_id": "a", "revision": 1}], {}, AUTHOR, PROV)
    st.delete_song("a", "user:7")
    r = trash.purge(lib, older_than_days=0, now=time.time() + 5)
    assert r["due"] == [] and r["blocked"][0]["song_id"] == "a" and r["blocked"][0]["blocked_by"] == ["t1"]
    st.delete_song("t1", "user:7")                 # both going in the same run: no longer blocked
    r = trash.purge(lib, older_than_days=0, now=time.time() + 5)
    assert sorted(x["song_id"] for x in r["due"]) == ["a", "t1"] and r["blocked"] == []


def test_purge_apply_removes_only_due_songs(env):
    lib, conn, rc, st = env
    st.delete_song("a", "user:7")
    r = trash.purge(lib, older_than_days=0, apply=True, conn=conn, now=time.time() + 5)
    assert r["purged"] == ["a"] and not lib.song_dir("a").exists() and not (lib.data / "renders" / "a").exists()
    assert conn.execute("SELECT COUNT(*) FROM render_cache WHERE song_id='a'").fetchone()[0] == 0
    assert lib.song_ids() == ["b", "c"] and rc.lookup("b", 1) is not None


def test_cli_list_restore_and_purge_dry_run(env, capsys):
    lib, conn, rc, st = env
    st.delete_song("a", "user:7")
    data = ["--data", str(lib.data)]
    assert trash.main(data + ["purge", "--older-than-days", "0"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] and [x["song_id"] for x in out["due"]] == ["a"] and lib.song_dir("a").is_dir()
    assert trash.main(data + ["list"]) == 0
    assert [x["song_id"] for x in json.loads(capsys.readouterr().out)["deleted"]] == ["a"]
    assert trash.main(data + ["restore", "a", "--by", "fred"]) == 0
    capsys.readouterr()
    assert not lib.is_deleted("a") and lib.meta("a")["deletion_log"][-1]["by"] == "cli:fred"
    assert trash.main(data + ["restore", "a"]) == 1


# -- review round 1 ------------------------------------------------------------------------------
def test_purge_keeps_the_input_of_a_mashup_kept_because_a_live_one_pins_it(env):
    lib, conn, rc, st = env
    lib.create_tool("mix", "Mix", b"print(1)\n", AUTHOR)
    for sid, inp in (("t1", "a"), ("t2", "t1")):
        if not lib.is_cleared(inp, 1):
            lib.clear(inp, 1, "t")
        lib.create_tool_song({"id": sid, "title": sid, "seed": 1}, {"id": "mix", "revision": 1},
                             [{"song_id": inp, "revision": 1}], {}, AUTHOR, PROV)
    st.delete_song("a", "user:7")
    st.delete_song("t1", "user:7")                 # t2 (live) pins t1, t1 pins a: both must stay
    r = trash.purge(lib, older_than_days=0, apply=True, conn=conn, now=time.time() + 5)
    assert r["due"] == [] and r["purged"] == []
    assert {x["song_id"]: x["blocked_by"] for x in r["blocked"]} == {"a": ["t1"], "t1": ["t2"]}
    assert lib.song_dir("a").is_dir() and lib.song_dir("t1").is_dir()
    lib.resolve_tool_song(json.loads((lib.revision_dir("t1", 1) / "song.json").read_text()))


def test_a_delete_between_selection_and_commit_wins_and_the_song_never_airs(env):
    lib, conn, rc, st = env
    lib.soft_delete("b", "x")
    lib.soft_delete("c", "x")                       # only "a" is airable
    st._refresh(0.0)
    lib.restore("b", "x"); lib.restore("c", "x")
    results, real_load = [], st._load

    def load_then_delete(path):                    # rotation picked "a"; an operator deletes it during the load
        t = threading.Thread(target=lambda: results.append(st.delete_song("a", "user:7")))
        t.start()
        t.join(5)
        return real_load(path)
    st._load = load_then_delete
    st._commit_if_due(1.0)
    st._load = real_load
    assert results and results[0][0] == 200
    assert all(e["song_id"] != "a" for e in st.entries)
    assert any(e["kind"] == "skipped_deleted" and e["song_id"] == "a" for e in st.activity_since(0))


def test_render_of_a_deleted_song_is_refused_on_submit_and_when_the_job_starts(env):
    from dj import renderjobs
    lib, conn, rc, st = env
    jobs = renderjobs.RenderJobs(lib, lib.data / "station.db", image_id=IMAGE_ID, render_fn=WavRender(5))
    router = httpapi.Router()
    library_api.register(router, lambda: lib, lambda: st, lambda: jobs)

    class H(BaseHTTPRequestHandler):
        def do_POST(s): router.dispatch(s, "POST")
        def log_message(s, *a): pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
        job = call(base + "/library/songs/b/revisions/1/render", "POST", sub="7")
        assert job[0] == 201
        st.delete_song("a", "user:7")
        code, out = call(base + "/library/songs/a/revisions/1/render", "POST", sub="7")
        assert code == 409 and out["error"] == "deleted"
        st.delete_song("b", "user:7")              # deleted after it was submitted
        done = jobs.run_one(rc)
        assert done["state"] == "failed" and "deleted" in done["reason"]
    finally:
        httpd.shutdown()


# -- revision delete + the DJ's delete tools (card 43f5bf3b) -------------------------------------------
def _rev2(lib, sid="a"):
    lib.add_revision(sid, song_json(sid), {"song.py": b"v2"}, AUTHOR, PROV)


def test_delete_revision_hides_it_everywhere_but_keeps_files_and_clearance(env):
    lib, conn, rc, st = env
    _rev2(lib)
    files = sorted(p.relative_to(lib.song_dir("a")).as_posix() for p in lib.song_dir("a").rglob("*") if p.is_file())
    code, out = st.delete_revision("a", 2, "user:7", "bad take")
    assert code == 200 and out["current_revision"] == 1
    assert lib.revisions("a") == [1] and lib.all_revisions("a") == [1, 2] and lib.is_revision_deleted("a", 2)
    assert lib.meta("a")["current_revision"] == 1 and lib.meta("a")["deleted_revisions"]["2"]["by"] == "user:7"
    assert sorted(p.relative_to(lib.song_dir("a")).as_posix() for p in lib.song_dir("a").rglob("*") if p.is_file()) == files
    assert conn.execute("SELECT current_revision FROM songs WHERE id='a'").fetchone()[0] == 1
    assert conn.execute("SELECT revision FROM revisions WHERE song_id='a'").fetchall()[0][0] == 1 and conn.execute("SELECT count(*) FROM revisions WHERE song_id='a'").fetchone()[0] == 1
    assert any(e["kind"] == "revision_deleted" and e["revision"] == 2 for e in st.activity_since(0))
    assert st.delete_revision("a", 2, "user:7")[0] == 409 and st.delete_revision("a", 9, "user:7")[0] == 404
    assert lib.add_revision("a", song_json("a"), {"song.py": b"v3"}, AUTHOR, PROV)["revision"] == 3   # numbers never reused


def test_a_deleted_revision_is_not_cleared_queued_or_in_the_render_backfill(env):
    lib, conn, rc, st = env
    _rev2(lib)
    lib.clear("a", 2, "user:7")
    assert lib.is_cleared("a", 2)
    from dj import renderjobs
    jobs = renderjobs.RenderJobs(lib, lib.data / "station.db", image_id=IMAGE_ID, render_fn=WavRender(25))
    assert ("a", 2) in jobs.wanted()
    st.delete_revision("a", 2, "user:7")
    assert not lib.is_cleared("a", 2)
    assert st.enqueue("a", 2, "end", 3, "user:u") == {"error": "no_such_revision"}
    assert ("a", 2) not in jobs.wanted() and ("a", 1) in jobs.wanted()


def test_delete_current_revision_moves_current_and_last_revision_is_refused(env):
    lib, conn, rc, st = env
    _rev2(lib)
    assert lib.meta("a")["current_revision"] == 2
    assert st.delete_revision("a", 2, "user:7")[0] == 200 and lib.meta("a")["current_revision"] == 1
    code, out = st.delete_revision("a", 1, "user:7")
    assert code == 409 and out["error"] == "last_revision" and lib.revisions("a") == [1]


def test_delete_revision_is_refused_while_that_revision_is_queued_only(env):
    lib, conn, rc, st = env
    _rev2(lib)
    lib.clear("a", 2, "user:7")
    assert rc.get_or_render("a", 2)["path"]
    qid = st.enqueue("a", 2, "end", 3, "user:u")["id"]
    code, out = st.delete_revision("a", 2, "user:7")
    assert code == 409 and out["error"] == "in_use" and f"#{qid}" in out["detail"]
    assert st.delete_revision("a", 1, "user:7")[0] == 200            # r1 is not queued: only r2 is protected


def test_dj_delete_tools_refuse_cleared_unless_force_and_never_queued(env):
    lib, conn, rc, st = env
    from dj.djtools import Caller
    t, c = DjTools(lib, st, None, None), Caller("dj", "r9")
    _rev2(lib, "b")
    out = t.delete_revision(c, "b", 2)                                # r2 uncleared: allowed
    assert out["deleted"] and lib.meta("b")["deleted_revisions"]["2"]["by"] == "dj:r9"
    out = t.delete_song(c, "a")                                       # cleared: refused without force
    assert out["error"] == "cleared" and out["cleared_revisions"] == [1] and not lib.is_deleted("a")
    assert t.delete_revision(c, "b", 1)["error"] == "cleared"
    qid = st.enqueue("c", None, "end", 3, "user:u")["id"]
    out = t.delete_song(c, "c", force=True)                           # force never beats the queue
    assert out["status"] == 409 and out["error"] == "in_use" and not lib.is_deleted("c")
    st.remove(qid)
    assert t.delete_song(c, "a", force=True)["deleted_by"] == "dj:r9" and lib.is_deleted("a")
    assert lib.meta("a")["deletion_log"][-1]["note"].startswith("forced over clearance")
    assert any(e["kind"] == "song_deleted" and e["detail"].get("forced") for e in st.activity_since(0))
    assert t.delete_revision(c, "b", "latest")["error"] == "no_such_revision" and t.delete_revision(c, "b", None)["error"] == "no_such_revision"
    assert t.delete_song(c, "a", force=True)["status"] == 409
    assert t.delete_song(c, "nope")["error"] == "no_such_song"
    assert [s["id"] for s in t.list_songs(c)["songs"]] == ["b", "c"]
    assert t.get_song(c, "b", 2)["error"] == "no_such_revision"


def test_http_revision_delete_is_operator_only_and_hides_the_revision(http):
    lib, st, holder, base = http
    _rev2(lib)
    u = base + "/library/songs/a/revisions/2/delete"
    assert call(u, "POST")[0] == 403 and call(u, "POST", sub="workspace-api-key")[0] == 403
    code, out = call(u, "POST", {"note": "n"}, sub="7")
    assert code == 200 and out["deleted"] and out["current_revision"] == 1
    row = [s for s in call(base + "/library/songs")[1]["songs"] if s["id"] == "a"][0]
    assert [r["revision"] for r in row["revisions"]] == [1]
    assert call(u, "POST", sub="7")[0] == 404                                     # gone from the revision list
    assert call(base + "/library/songs/a/revisions/1/delete", "POST", sub="7")[0] == 409   # the last one
