"""Operator panel gaps after v0.17.0 (card 4345bf3b-9510-8171): queue reordering, the fallback rotation flag,
lineups from the panel and the peak level of a render. Clearance is never touched by any of them."""
from tests.test_station import add, run
from tests.test_station_queue import api, call, env, new_station  # noqa: F401 - fixture reuse

API_KEY = {"x-aw-identity-sub": "workspace-api-key"}


def queued_ids(st):
    return [r["id"] for r in st.conn.execute("SELECT id FROM queue WHERE state='queued' ORDER BY sort_key, id")]


# -- queue reordering ---------------------------------------------------------------------------------------
def test_move_reorders_what_airs_and_keeps_next_and_end(env):
    lib, conn, rc = env
    for sid in "abcd":
        add(lib, rc, sid)
    st = new_station(lib, conn, rc)
    a, b, c = (st.enqueue(s, None, "end", 4, "user:u")["id"] for s in "abc")
    assert st.move(c, 0, "user:u") == (200, {"id": c, "position": 0, "order": [c, a, b]})
    assert queued_ids(st) == [c, a, b]
    assert st.move(c, 99, "user:u")[1]["order"] == [a, b, c]          # clamped to the end
    assert st.move(a, 1, "user:u")[1]["order"] == [b, a, c]
    d = st.enqueue("d", None, "next", 4, "user:u")["id"]               # next and end still mean what they did
    assert queued_ids(st) == [d, b, a, c]
    ev = [e for e in st.activity_since(0) if e["kind"] == "moved"]
    assert len(ev) == 3 and ev[0]["queue_id"] == c and ev[0]["detail"]["to"] == 0
    run(st, 140)
    assert [e["song_id"] for e in st.entries][:4] == ["d", "b", "a", "c"]


def test_move_refuses_locked_and_unknown(env):
    lib, conn, rc = env
    for sid in "ab":
        add(lib, rc, sid)
    st = new_station(lib, conn, rc)
    qa = st.enqueue("a", None, "end", 4, "user:u")["id"]
    st.enqueue("b", None, "end", 4, "user:u")
    run(st, 3)                                                          # a is committed: locked
    assert st.move(qa, 1, "user:u") == (409, {"error": "locked"})
    assert st.move(999, 0, "user:u")[0] == 404


def test_move_route_is_operator_only(api):
    st, base, lib, rc = api
    for sid in "ab":
        add(lib, rc, sid)
    a = call(base + "/queue", "POST", {"song_id": "a"})[1]["id"]
    b = call(base + "/queue", "POST", {"song_id": "b"})[1]["id"]
    assert call(base + f"/queue/{b}/move", "POST", {"to": 0}, API_KEY)[0] == 403
    assert queued_ids(st) == [a, b]
    assert call(base + f"/queue/{b}/move", "POST", {"to": "x"})[0] == 400
    assert call(base + f"/queue/{b}/move", "POST", {"to": True})[0] == 400
    assert call(base + "/queue/x/move", "POST", {"to": 0})[0] == 400
    assert call(base + f"/queue/{b}/up", "POST", {"to": 0})[0] == 404
    code, r = call(base + f"/queue/{b}/move", "POST", {"to": 0})
    assert code == 200 and r["order"] == [b, a] and queued_ids(st) == [b, a]
    assert call(base + "/queue/lineup", "POST", {"slug": "nope"})[0] == 404   # the exact route still wins


# -- fallback rotation ---------------------------------------------------------------------------------------
def test_excluded_song_leaves_rotation_but_stays_cleared_and_queueable(env):
    lib, conn, rc = env
    for sid in "abc":
        add(lib, rc, sid)
    st = new_station(lib, conn, rc)
    assert st.set_rotation("b", False, "user:op", "test variant") == (200, {"song_id": "b", "rotation": False})
    assert lib.meta("b")["rotation"] is False and lib.meta("b")["rotation_log"][-1]["by"] == "user:op"
    run(st, 200)
    assert len(st.entries) >= 5 and all(e["song_id"] != "b" for e in st.entries)
    assert lib.is_cleared("b", 1)                                       # clearance untouched
    view = st.rotation_view()
    assert {r["song_id"] for r in view["rotation"]} == {"a", "c"}
    assert view["excluded"] == [{"song_id": "b", "title": lib.meta("b")["title"], "engine": lib.meta("b")["engine"],
                                 "cleared_revisions": [1], "by": "user:op", "at": lib.meta("b")["rotation_log"][-1]["at"]}]
    assert st.enqueue("b", None, "next", 4, "user:u")["state"] == "queued"   # a hand-queued song still airs
    run(st, 80)
    assert any(e["song_id"] == "b" and e["source"] == "queue" for e in st.entries)
    st.set_rotation("b", True, "user:op")
    st.step(st._now)
    assert ("b", 1) in st.rotation and st.rotation_view()["excluded"] == []
    kinds = [e["kind"] for e in st.activity_since(0)]
    assert "rotation_excluded" in kinds and "rotation_included" in kinds


def test_rotation_route_is_operator_only_and_never_clears(api):
    st, base, lib, rc = api
    add(lib, rc, "a")
    add(lib, rc, "u", clear=False)
    st.step(0)
    assert call(base + "/station/rotation", "POST", {"song_id": "a", "include": False}, API_KEY)[0] == 403
    assert lib.in_rotation("a")
    assert call(base + "/station/rotation", "POST", {"song_id": "a", "include": "no"})[0] == 400
    assert call(base + "/station/rotation", "POST", {"song_id": "Bad Id", "include": False})[0] == 400
    assert call(base + "/station/rotation", "POST", {"song_id": "zzz", "include": False})[0] == 404
    assert call(base + "/station/rotation", "POST", {"song_id": "u", "include": True})[0] == 200
    assert not lib.is_cleared("u", 1)                                   # including an uncleared song does not clear it
    assert call(base + "/station/rotation", "POST", {"song_id": "a", "include": False}) == (200, {"song_id": "a", "rotation": False})
    st.step(1)
    code, v = call(base + "/station/rotation")
    assert code == 200 and v["rotation"] == [] and [x["song_id"] for x in v["excluded"]] == ["a"]
    assert lib.is_cleared("a", 1)


# -- lineups ------------------------------------------------------------------------------------------------
def test_lineup_routes_list_save_and_queue_are_gated(api):
    st, base, lib, rc = api
    add(lib, rc, "a")
    add(lib, rc, "u", clear=False)
    assert call(base + "/lineups") == (200, {"lineups": []})
    body = {"slug": "late-set", "name": "Late set", "entries": [{"song_id": "a", "revision": 1, "crossfade_s": 6},
                                                               {"song_id": "u", "revision": 1}]}
    assert call(base + "/lineups", "POST", body, API_KEY)[0] == 403
    assert call(base + "/lineups", "POST", {**body, "entries": []})[0] == 400
    assert call(base + "/lineups", "POST", {**body, "slug": "Bad Slug"})[0] == 400
    assert call(base + "/lineups", "POST", {**body, "entries": [{"song_id": "zzz", "revision": 1}]})[0] == 400
    assert call(base + "/lineups", "POST", {**body, "entries": [{"song_id": "a", "revision": 9}]})[0] == 400
    code, r = call(base + "/lineups", "POST", body)
    assert code == 201 and r["author"] == "user:alice" and len(r["entries"]) == 2
    code, ls = call(base + "/lineups")
    assert code == 200 and [(x["slug"], x["name"]) for x in ls["lineups"]] == [("late-set", "Late set")]
    assert [(e["song_id"], e["cleared"], e["deleted"]) for e in ls["lineups"][0]["entries"]] == [("a", True, False), ("u", False, False)]
    assert call(base + "/queue/lineup", "POST", {"slug": "late-set"}, API_KEY)[0] == 403
    assert st.conn.execute("SELECT COUNT(*) FROM queue").fetchone()[0] == 0
    code, q = call(base + "/queue/lineup", "POST", {"slug": "late-set"})
    assert code == 201 and len(q["queued"]) == 1 and q["skipped"][0]["error"] == "not_cleared"
    assert not lib.is_cleared("u", 1)


def test_a_move_during_the_audio_load_is_honoured(env):
    # review of PR 35: the head is picked and its audio loaded outside api_lock; a move in that window must win
    lib, conn, rc = env
    for sid in "abc":
        add(lib, rc, sid)
    st = new_station(lib, conn, rc)
    a, b = (st.enqueue(s, None, "end", 4, "user:u")["id"] for s in "ab")
    real, moved = st._load, []

    def load(path):
        if not moved:
            moved.append(st.move(b, 0, "user:u"))   # the operator moves b ahead while a's audio loads
        return real(path)
    st._load = load
    run(st, 3)
    assert moved[0][0] == 200 and st.entries[0]["song_id"] == "b"
    assert conn.execute("SELECT state FROM queue WHERE id=?", (a,)).fetchone()[0] == "queued"


def test_an_excluded_song_keeps_its_render_pinned_so_put_back_works(env):
    # review of PR 35: unpinned, eviction could drop the render and Put back would leave the rotation without it
    lib, conn, rc = env
    for sid in "ab":
        add(lib, rc, sid)
    st = new_station(lib, conn, rc)
    st.set_rotation("b", False, "user:op")
    st.step(0)
    assert ("b", 1) not in st.rotation
    assert conn.execute("SELECT pinned FROM render_cache WHERE song_id='b'").fetchone()[0] == 1
    rc.max_bytes = 0
    rc.evict()                                                          # every unpinned render would go
    st.set_rotation("b", True, "user:op")
    st.step(1)
    assert ("b", 1) in st.rotation
