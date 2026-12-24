"""Music tools in the library, the render jobs worker, and the migration (no engines, no sandbox needed)."""
import json
import threading
import time

import pytest

from dj import library, rendercache, renderjobs, stationdb
from tests.conftest import AUTHOR, IMAGE_ID, PROV, FakeRender, WavRender, song_json

TOOL = b"print('tool')\n"


@pytest.fixture
def env(lib):
    for sid in ("in1", "in2"):
        lib.create_song(song_json(sid), {"song.py": sid.encode()}, AUTHOR, PROV)
        lib.clear(sid, 1, "t")
    lib.create_tool("mix", "Mix", TOOL, AUTHOR)
    return lib


def tool_song(lib, sid, ins=("in1",), rev=1, **params):
    return lib.create_tool_song({"id": sid, "title": sid, "seed": 3}, {"id": "mix", "revision": rev},
                                [{"song_id": i, "revision": 1} for i in ins], params, AUTHOR, PROV)


def test_tool_song_pins_tool_and_inputs_by_hash(env):
    info = tool_song(env, "t1", ("in1", "in2"), hz=3)
    sj = json.loads((env.revision_dir("t1", 1) / "song.json").read_text())
    assert sj["engine"] == "tool" and sj["params"] == {"hz": 3}
    assert sj["tool"]["source_sha256"] == env.tool_revision_info("mix", 1)["source_sha256"]
    assert [i["source_sha256"] for i in sj["inputs"]] == [library.dir_source_sha256(env.revision_dir(s, 1)) for s in ("in1", "in2")]
    assert info["source_sha256"] == library.dir_source_sha256(env.revision_dir("t1", 1))
    d, ins = env.resolve_tool_song(sj)
    assert d == env.tool_revision_dir("mix", 1) and ins == [("in1", 1), ("in2", 1)]


def test_uncleared_or_unknown_input_is_refused_at_creation(env):
    env.create_song(song_json("loose"), {"song.py": b"x"}, AUTHOR, PROV)
    with pytest.raises(library.LibraryError, match="not cleared"):
        tool_song(env, "bad", ("loose",))
    with pytest.raises(library.LibraryError, match="does not exist"):
        tool_song(env, "bad", ("nope",))
    with pytest.raises(library.LibraryError, match="no revision 9 of tool mix"):
        tool_song(env, "bad", rev=9)
    assert env.meta("bad") is None


def test_a_changed_tool_or_input_file_is_refused_at_render_time(env):
    tool_song(env, "t1")
    sj = json.loads((env.revision_dir("t1", 1) / "song.json").read_text())
    (env.tool_revision_dir("mix", 1) / "tool.py").write_bytes(b"evil")
    with pytest.raises(library.LibraryError, match="missing or changed"):
        env.resolve_tool_song(sj)


def test_a_new_tool_revision_leaves_old_songs_cache_valid(env):
    conn = stationdb.open_db(env.data / "station.db")
    seen = []

    def fr(song_dir, out_dir, assets=None, tool_dir=None, inputs=None, **_kw):
        seen.append((tool_dir.name, len(inputs)))
        return WavRender(5)(song_dir, out_dir, assets)

    rc = rendercache.RenderCache(conn, env, image_id=IMAGE_ID, render_fn=fr)
    tool_song(env, "t1", ("in1",), hz=1)
    # inputs render through the same cache first (their own renders are plain songs)
    rc.render_fn = lambda sd, od, assets=None, **kw: (fr(sd, od, assets, **kw) if "tool_dir" in kw else WavRender(5)(sd, od, assets))
    assert rc.get_or_render("t1", 1, requested_by="agent:dj")["path"]
    assert seen == [("0001", 1)]
    env.add_tool_revision("mix", TOOL + b"# v2\n", AUTHOR, note="v2")
    assert rc.lookup("t1", 1) is not None                                        # old song: still a hit
    tool_song(env, "t2", ("in1",), rev=2, hz=1)
    assert rc.get_or_render("t2", 1)["path"] and seen[-1] == ("0002", 1)
    rec = env.renders("t1", 1)[IMAGE_ID["fingerprint"]]
    assert rec["requested_by"] == "agent:dj" and "sandboxed" in rec


def test_an_input_that_will_not_render_fails_the_tool_song_with_the_reason(env):
    conn = stationdb.open_db(env.data / "station.db")
    rc = rendercache.RenderCache(conn, env, image_id=IMAGE_ID, render_fn=FakeRender(ok=False))
    tool_song(env, "t1")
    got = rc.get_or_render("t1", 1)
    assert got["path"] is None and "input in1 revision 1 did not render" in got["report"]["reason"]


def test_tools_are_indexed_and_survive_a_reindex(env):
    conn = stationdb.open_db(env.data / "station.db")
    env.add_tool_revision("mix", TOOL + b"#2", AUTHOR)
    counts = stationdb.reindex(conn, env)
    assert counts["tools"] == 1 and counts["tool_revisions"] == 2
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(stationdb.MIGRATIONS) >= 3
    assert {"render_jobs", "tools", "tool_revisions"} <= {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert env.status()["tools"] == 1


class Slow:
    """Counts how many renders run at once."""
    def __init__(self, ok=True):
        self.now = self.peak = 0
        self.order = []
        self.ok, self.lock = ok, threading.Lock()
        self.inner = WavRender(5)

    def __call__(self, song_dir, out_dir, assets=None, **kw):
        with self.lock:
            self.now += 1
            self.peak = max(self.peak, self.now)
        self.order.append(song_dir.parent.parent.name)
        time.sleep(0.3)
        with self.lock:
            self.now -= 1
        if not self.ok:
            return {"song_id": "x", "pass": False, "reason": "mix stopped: memory limit 1024 MB", "engine": "tool"}
        return self.inner(song_dir, out_dir, assets)


def mk_jobs(lib, fn):
    return renderjobs.RenderJobs(lib, lib.data / "station.db", image_id=IMAGE_ID, render_fn=fn)


def test_two_submitted_renders_run_one_after_the_other(made):
    made.create_song(song_json("s2"), {"song.py": b"2"}, AUTHOR, PROV)
    fn = Slow()
    jobs = mk_jobs(made, fn)
    a, b = jobs.submit("s1", 1, "user:u")["id"], jobs.submit("s2", 1, "user:u")["id"]
    jobs.start()
    ja, jb = jobs.wait(a, 20), jobs.wait(b, 20)
    jobs.stop()
    assert fn.peak == 1 and ja["state"] == jb["state"] == "done" and ja["finished_at"] <= jb["started_at"] + 0.01
    assert ja["requested_by"] == "user:u" and ja["cache_hit"] == 0


def test_a_failed_job_keeps_its_reason_and_limit(made):
    jobs = mk_jobs(made, Slow(ok=False))
    j = jobs.submit("s1", 1)
    jobs.start()
    j = jobs.wait(j["id"], 20)
    jobs.stop()
    assert j["state"] == "failed" and "memory limit 1024 MB" in j["reason"] and j["limit_hit"] == "memory limit 1024 MB"


def test_a_job_running_at_restart_is_failed_not_stuck(made):
    jobs = mk_jobs(made, Slow())
    conn = stationdb.open_db(made.data / "station.db")
    conn.execute("INSERT INTO render_jobs(song_id,revision,requested_by,state,created_at,started_at) VALUES ('s1',1,'u','running',1,1)")
    again = mk_jobs(made, Slow())
    again.start()
    again.stop()
    row = conn.execute("SELECT state, reason, limit_hit FROM render_jobs").fetchone()
    assert row["state"] == "failed" and "restarted" in row["reason"] and row["limit_hit"] == "restart"
