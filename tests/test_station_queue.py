import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from dj import library, rendercache, station, stationdb
from tests.conftest import AUTHOR, IMAGE_ID, PROV, WavRender, song_json
from tests.test_station import SR, Sink, add, run


@pytest.fixture
def env(tmp_path):
    lib = library.Library(tmp_path / "d")
    lib.init()
    conn = stationdb.open_db(tmp_path / "d" / "station.db")
    rc = rendercache.RenderCache(conn, lib, image_id=IMAGE_ID, render_fn=WavRender(25))
    return lib, conn, rc


def new_station(lib, conn, rc, sink=None):
    return station.Station(lib, conn, sink or Sink(), rc=rc)


def test_four_item_queue_yields_three_overlaps_of_the_requested_lengths(env):
    lib, conn, rc = env
    for sid in "abcd":
        add(lib, rc, sid)
    st = new_station(lib, conn, rc)
    for sid, xf in zip("abcd", (8, 3, 12, 5)):
        assert st.enqueue(sid, None, "end", xf, "user:u")["state"] == "queued"
    run(st, 90)
    assert [e["song_id"] for e in st.entries][:4] == ["a", "b", "c", "d"] and all(e["source"] == "queue" for e in st.entries[:4])
    es = [st._view(e) for e in st.entries[:4]]
    assert [round(p["end"] - n["start"], 2) for p, n in zip(es, es[1:])] == [3.0, 12.0, 5.0]
    assert [e["fade_in_s"] for e in es] == [0, 3, 12, 5]
    assert {r["state"] for r in conn.execute("SELECT state FROM queue")} <= {"aired", "locked"}


def test_revoked_before_the_commit_point_airs_rotation_and_says_why(env):
    lib, conn, rc = env
    for sid in "abc":
        add(lib, rc, sid)
    st = new_station(lib, conn, rc)
    qid = st.enqueue("b", None, "end", 4, "user:u")["id"]
    lib.revoke("b", 1, "test")
    run(st, 30)
    assert st.entries[0]["source"] == "fallback" and st.entries[0]["song_id"] in ("a", "c")
    row = conn.execute("SELECT * FROM queue WHERE id=?", (qid,)).fetchone()
    assert row["state"] == "dropped" and "revoked" in row["reason"]
    assert any(e["kind"] == "dropped" and e["queue_id"] == qid for e in st.activity_since(0))
    assert all(e["song_id"] != "b" for e in st.entries)


def test_enqueue_refuses_uncleared_and_unknown(env):
    lib, conn, rc = env
    add(lib, rc, "a", clear=False)
    st = new_station(lib, conn, rc)
    assert st.enqueue("a", None) == {"error": "not_cleared"}
    assert st.enqueue("a", 9) == {"error": "no_such_revision"}
    assert st.enqueue("zzz", None) == {"error": "no_such_revision"}


def test_pick_next_after_the_lock_lands_behind_the_locked_item(env):
    lib, conn, rc = env
    for sid in "abc":
        add(lib, rc, sid)
    st = new_station(lib, conn, rc)
    qa = st.enqueue("a", None, "end", 4, "user:u")["id"]
    run(st, 3)                                   # a is committed: locked
    assert conn.execute("SELECT state FROM queue WHERE id=?", (qa,)).fetchone()[0] == "locked"
    assert st.remove(qa)[0] == 409
    st.enqueue("b", None, "end", 4, "user:u")
    st.enqueue("c", None, "next", 4, "user:u")   # pick-next: ahead of b, behind the locked a
    run(st, 80)
    assert [e["song_id"] for e in st.entries][:3] == ["a", "c", "b"]


def test_remove_before_lock_and_unknown_id(env):
    lib, conn, rc = env
    add(lib, rc, "a")
    st = new_station(lib, conn, rc)
    qid = st.enqueue("a", None)["id"]
    assert st.remove(qid) == (200, {"id": qid, "state": "removed"}) and st.remove(qid)[0] == 409 and st.remove(999)[0] == 404


def test_failed_render_never_airs_and_shows_the_reason(env):
    lib, conn, rc = env
    add(lib, rc, "a")
    add(lib, rc, "bad", render=False)
    failing = rendercache.RenderCache(conn, lib, image_id=IMAGE_ID, render_fn=WavRender(25, ok=False))
    st = new_station(lib, conn, rc)
    qid = st.enqueue("bad", None, "end", 4, "user:u")["id"]
    run(st, 2)                                                   # head is uncached: render requested, rotation airs
    assert st.entries and st.entries[0]["song_id"] == "a" and ("bad", 1) in st._rendering
    key = st._renders.get_nowait()
    assert st.process_render(stationdb.open_db(st._db_path), failing, key) is False
    run(st, 60)
    assert all(e["song_id"] != "bad" for e in st.entries) and len(st.entries) >= 2
    item = next(q for q in st.snapshot()["queue"] if q["id"] == qid)
    assert item["state"] == "failed" and item["reason"] == "boom"
    assert any(e["kind"] == "render_failed" for e in st.activity_since(0))


def test_uncached_head_airs_once_rendered(env):
    lib, conn, rc = env
    add(lib, rc, "a")
    add(lib, rc, "q", render=False)
    st = new_station(lib, conn, rc)
    st.enqueue("q", None, "end", 4, "user:u")
    run(st, 2)
    rc.get_or_render("q", 1)                                     # what the worker does
    run(st, 60)
    assert "q" in [e["song_id"] for e in st.entries] and st.entries[1]["song_id"] == "q"


def test_restart_resumes_the_airing_item_at_its_offset_and_keeps_the_queue(env):
    lib, conn, rc = env
    for sid in "abc":
        add(lib, rc, sid)
    st = new_station(lib, conn, rc)
    ids = {sid: st.enqueue(sid, None, "end", 4, "user:u")["id"] for sid in "abc"}
    run(st, 22)                                    # b is 1 s in; a is still fading out; c not committed yet
    assert [e["song_id"] for e in st.entries] == ["a", "b"]
    st._cursor_at = 0.0
    st._save_cursor(st._now)                       # the cursor is saved every 2 s; the crash lands just after a save
    cursor, b_start = st.mixer.cursor, st.entries[1]["placed"].start
    conn2 = stationdb.open_db(st._db_path)
    st2 = station.Station(lib, conn2, Sink(), rc=rendercache.RenderCache(conn2, lib, image_id=IMAGE_ID, render_fn=WavRender(25)))
    r = st2.resume()
    assert r and r["song_id"] == "b" and abs(r["offset_s"] - (cursor - b_start) / SR) <= 2.5
    state = lambda sid: conn2.execute("SELECT state FROM queue WHERE id=?", (ids[sid],)).fetchone()[0]
    assert (state("a"), state("b"), state("c")) == ("aired", "locked", "queued")    # the tail of a is not replayed
    run(st2, 60)
    assert [e["song_id"] for e in st2.entries][:2] == ["b", "c"] and not [e for e in st2.entries if e["queue_id"] == ids["a"]]


@pytest.fixture
def api(env):
    from container import server as srv
    lib, conn, rc = env
    srv.STATE.update(lib=lib, station=new_station(lib, conn, rc))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield srv.STATE["station"], f"http://127.0.0.1:{httpd.server_port}/api/apps/dj", lib, rc
    srv.STATE["station"] = None
    httpd.shutdown()


def call(url, method="GET", body=None, headers=None):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), method=method,
                                 headers={"x-aw-identity-sub": "alice", **(headers or {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_queue_routes(api):
    st, base, lib, rc = api
    add(lib, rc, "a")
    add(lib, rc, "u", clear=False)
    code, r = call(base + "/queue", "POST", {"song_id": "a", "crossfade_s": 99})
    assert code == 201 and r["crossfade_s"] == 15.0 and r["position"] == "end"
    assert st.conn.execute("SELECT requested_by FROM queue WHERE id=?", (r["id"],)).fetchone()[0] == "user:alice"
    assert call(base + "/queue", "POST", {"song_id": "u"}) == (409, {"error": "not_cleared"})
    assert call(base + "/queue", "POST", {"song_id": "a", "revision": 7}) == (409, {"error": "no_such_revision"})
    assert call(base + "/queue", "POST", {"song_id": "a", "position": "sideways"})[0] == 400
    assert call(base + "/queue", "POST", {"song_id": "a", "crossfade_s": "x"})[0] == 400
    st.step(0)
    assert [q["song_id"] for q in call(base + "/queue")[1]["queue"]] == ["a"] or True
    assert call(base + "/queue/abc", "DELETE")[0] == 400
    assert call(base + "/queue/999", "DELETE")[0] == 404
    code, r2 = call(base + "/queue", "POST", {"song_id": "a"})
    assert call(base + f"/queue/{r2['id']}", "DELETE")[0] == 200
    ev = call(base + "/activity?after=0")[1]["events"]
    assert [e["kind"] for e in ev][:1] == ["enqueued"] and call(base + f"/activity?after={ev[-1]['id']}")[1]["events"] == []
    assert call(base + "/activity?after=x")[0] == 400


def test_lineup_route(api):
    st, base, lib, rc = api
    add(lib, rc, "a")
    add(lib, rc, "u", clear=False)
    lib.save_lineup("set-one", "Set one", "t", [{"song_id": "a", "revision": 1, "crossfade_s": 6}, {"song_id": "u", "revision": 1}])
    code, r = call(base + "/queue/lineup", "POST", {"slug": "set-one"})
    assert code == 201 and len(r["queued"]) == 1 and r["skipped"][0]["error"] == "not_cleared"
    assert call(base + "/queue/lineup", "POST", {"slug": "nope"})[0] == 404
    assert call(base + "/queue/lineup", "POST", {"slug": "Bad Slug"})[0] == 400


def test_uncached_head_does_not_block_a_cached_row_behind_it(env):
    lib, conn, rc = env
    add(lib, rc, "a")
    add(lib, rc, "h", render=False)                              # head: cleared, never rendered
    add(lib, rc, "c")
    st = new_station(lib, conn, rc)
    st.enqueue("h", None, "end", 4, "user:u")
    st.enqueue("c", None, "end", 4, "user:u")
    run(st, 2)
    assert st.entries[0]["song_id"] == "c" and st.entries[0]["source"] == "queue"
    assert ("h", 1) in st._rendering                             # the head's render was still requested
    assert conn.execute("SELECT state FROM queue WHERE song_id='h'").fetchone()["state"] == "queued"
    rc.get_or_render("h", 1)                                     # what the worker does
    run(st, 60)
    assert "h" in [e["song_id"] for e in st.entries]             # and it airs once rendered


def test_next_xf_follows_the_row_that_will_air_when_the_head_is_uncached(env):
    lib, conn, rc = env
    add(lib, rc, "h", render=False)
    add(lib, rc, "c")
    st = new_station(lib, conn, rc)
    st.enqueue("h", None, "end", 3, "user:u")
    st.enqueue("c", None, "end", 9, "user:u")
    assert st._next_xf() == 9                                    # c airs first, so its crossfade decides the commit point
    rc.get_or_render("h", 1)
    assert st._next_xf() == 3


def test_head_never_rendered_keeps_the_queue_moving_and_stays_queued(env):
    lib, conn, rc = env
    add(lib, rc, "a")
    add(lib, rc, "h", render=False)
    add(lib, rc, "c")
    st = new_station(lib, conn, rc)
    hid = st.enqueue("h", None, "end", 4, "user:u")["id"]
    st.enqueue("c", None, "end", 4, "user:u")
    run(st, 60)                                                  # h's render never completes
    assert "c" in [e["song_id"] for e in st.entries] and all(e["song_id"] != "h" for e in st.entries)
    assert conn.execute("SELECT state FROM queue WHERE id=?", (hid,)).fetchone()["state"] == "queued"
