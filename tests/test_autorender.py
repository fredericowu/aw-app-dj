"""Autorender: new songs and revisions queue their own render, deduplicated, bounded on boot, never looping."""
import json

import pytest

from dj import library_api, rendercache, renderjobs, stationdb
from dj.djtools import Caller, DjTools
from tests.conftest import AUTHOR, IMAGE_ID, PROV, FakeRender, song_json

CALLER = Caller("dj", "run-1")


class NoStation:
    pass


@pytest.fixture
def jobs(lib):
    return renderjobs.RenderJobs(lib, lib.data / "station.db", image_id=IMAGE_ID, render_fn=FakeRender())


@pytest.fixture
def tools(lib, jobs):
    return DjTools(lib, NoStation(), jobs, None)


def cache(lib, ok=True):
    return rendercache.RenderCache(stationdb.open_db(lib.data / "station.db"), lib, image_id=IMAGE_ID, render_fn=FakeRender(ok=ok))


def rows(jobs):
    return sorted(jobs.list_jobs(), key=lambda j: j["id"])


def test_create_song_queues_exactly_one_auto_job(tools, jobs):
    r = tools.create_song(CALLER, "python", "Night Drive", {"song.py": "print(1)\n"})
    assert r["render"]["submitted"] is True and "queued automatically" in r["next"]
    js = rows(jobs)
    assert [(j["song_id"], j["revision"], j["requested_by"], j["state"]) for j in js] == [("night-drive", 1, "auto", "queued")]
    assert r["render"]["job"]["id"] == js[0]["id"]


def test_add_revision_queues_the_new_revision(tools, jobs, lib):
    tools.create_song(CALLER, "python", "A", {"song.py": "1"})
    r = tools.add_revision(CALLER, "a", {"song.py": "2"})
    assert r["revision"] == 2 and r["render"]["submitted"] is True
    assert [(j["song_id"], j["revision"]) for j in rows(jobs)] == [("a", 1), ("a", 2)]


def test_tool_song_queues_when_its_inputs_exist(tools, jobs, lib):
    tools.create_song(CALLER, "python", "In One", {"song.py": "1"})
    lib.clear("in-one", 1, "user:t")
    tools.create_tool(CALLER, "wobble", "Wobble", "print(1)\n")
    r = tools.create_song(CALLER, "tool", "Mash", tool={"id": "wobble", "revision": 1}, inputs=[{"song_id": "in-one", "revision": 1}])
    assert r["render"]["submitted"] is True
    assert ("mash", 1, "auto") in [(j["song_id"], j["revision"], j["requested_by"]) for j in rows(jobs)]


def test_tool_song_with_a_missing_input_is_not_queued(jobs, lib):
    lib.create_song(song_json("in1"), {"song.py": b"1"}, AUTHOR, PROV)
    lib.clear("in1", 1, "t")
    lib.create_tool("mix", "Mix", b"print(1)\n", AUTHOR)
    lib.create_tool_song({"id": "t1", "title": "t1", "seed": 1}, {"id": "mix", "revision": 1}, [{"song_id": "in1", "revision": 1}],
                         {}, AUTHOR, PROV)
    (lib.revision_dir("in1", 1) / "song.py").write_bytes(b"changed")      # the pinned input is no longer what it was
    got = jobs.auto_submit("t1", 1)
    assert got["submitted"] is False and "not renderable" in got["skipped"] and not [j for j in rows(jobs) if j["song_id"] == "t1"]


def test_a_queued_or_running_revision_is_not_submitted_twice(made, jobs):
    first = jobs.auto_submit("s1", 1)
    again = jobs.auto_submit("s1", 1)
    clicked = jobs.submit("s1", 1, "user:7")                 # a Render click while queued gets the same job back
    assert first["submitted"] and again == {"submitted": False, "skipped": "already queued"}
    assert clicked["id"] == first["job"]["id"] and len(rows(jobs)) == 1
    jobs._next()                                             # now running
    assert jobs.auto_submit("s1", 1)["skipped"] == "already running" and len(rows(jobs)) == 1


def test_a_cached_render_is_not_submitted_again(made, jobs):
    cache(made).get_or_render("s1", 1)
    assert jobs.auto_submit("s1", 1) == {"submitted": False, "skipped": "already rendered"} and rows(jobs) == []


def test_toggle_off_submits_nothing_but_a_click_still_renders(made, jobs, tools, monkeypatch):
    for off in ("False", "false", "0", "off"):
        monkeypatch.setenv("DJ_AUTORENDER", off)
        assert renderjobs.autorender_enabled() is False
    r = tools.create_song(CALLER, "python", "Quiet", {"song.py": "1"})
    assert r["render"] == {"submitted": False, "skipped": "autorender is off"} and "render(song_id, revision)" in r["next"]
    assert jobs.backfill() == {"enabled": False, "queued": [], "cap_warning": None} and rows(jobs) == []
    assert jobs.submit("s1", 1, "user:7")["state"] == "queued"
    monkeypatch.setenv("DJ_AUTORENDER", "True")
    assert renderjobs.autorender_enabled() is True


def test_a_failed_auto_render_stays_failed(made):
    jobs = renderjobs.RenderJobs(made, made.data / "station.db", image_id=IMAGE_ID, render_fn=FakeRender(ok=False))
    jobs.auto_submit("s1", 1)
    done = jobs.run_one(cache(made, ok=False))
    assert done["state"] == "failed" and done["reason"] == "boom"
    assert jobs.auto_submit("s1", 1)["skipped"].startswith("failed before")
    assert jobs.render_missing("auto:backfill", retry_failed=False, log=lambda t: None)["queued"] == []
    assert jobs.run_one(cache(made, ok=False)) is None and len(rows(jobs)) == 1
    retry = jobs.submit("s1", 1, "user:7")                   # Retry stays an explicit click
    assert retry["state"] == "queued" and len(rows(jobs)) == 2


def test_backfill_queues_every_playable_revision_and_skips_rendered_deleted_and_archived(lib, jobs):
    for i in range(13):
        lib.create_song(song_json(f"s{i:02d}"), {"song.py": b"%d" % i}, AUTHOR, PROV)
    lib.add_revision("s00", song_json("s00"), {"song.py": b"r2"}, AUTHOR, PROV)          # only the current revision
    cache(lib).get_or_render("s01", 1)                                                     # already rendered
    for sid, key in (("s02", "deleted_at"), ("s03", "archived")):
        p = lib.song_dir(sid) / "meta.json"
        p.write_text(json.dumps({**json.loads(p.read_text()), key: "2026-12-11T00:00:00Z" if key == "deleted_at" else True}))
    logged = []
    out = jobs.backfill(log=logged.append)
    assert [(q["song_id"], q["revision"]) for q in out["queued"]] == [("s00", 2)] + [(f"s{i:02d}", 1) for i in range(4, 13)]
    assert {j["requested_by"] for j in rows(jobs)} == {"auto:backfill"} and len(rows(jobs)) == 10     # no per-boot cap
    assert "queued 10" in logged[0]
    feed = jobs._conn.execute("SELECT kind, detail FROM activity").fetchall()
    assert [f["kind"] for f in feed] == ["autorender_backfill"]
    assert jobs.backfill(log=logged.append)["queued"] == [] and len(rows(jobs)) == 10     # queued ones are not queued twice


def test_backfill_works_through_the_whole_library_serially(lib, jobs):
    for i in range(14):
        lib.create_song(song_json(f"s{i:02d}"), {"song.py": b"%d" % i}, AUTHOR, PROV)
    jobs.backfill(log=lambda t: None)
    c = cache(lib)
    while jobs.run_one(c) is not None:
        pass
    assert [j["state"] for j in rows(jobs)] == ["done"] * 14
    assert jobs.missing() == [] and jobs.backfill(log=lambda t: None)["queued"] == []


def test_backfill_retries_a_failed_revision_once_per_boot_but_auto_submit_never_does(made):
    jobs = renderjobs.RenderJobs(made, made.data / "station.db", image_id=IMAGE_ID, render_fn=FakeRender(ok=False))
    jobs.auto_submit("s1", 1)
    assert jobs.run_one(cache(made, ok=False))["state"] == "failed"
    assert jobs.auto_submit("s1", 1)["skipped"].startswith("failed before")
    assert jobs.missing() == [] and jobs.missing(retry_failed=True) == [("s1", 1)]
    out = jobs.render_missing("user:7", retry_failed=True, log=lambda t: None)       # Render all missing/failed
    assert [q["song_id"] for q in out["queued"]] == ["s1"] and len(rows(jobs)) == 2
    assert jobs.render_missing("user:7", log=lambda t: None)["queued"] == []           # already queued


def test_backfill_queues_only_what_fits_and_names_the_numbers_when_the_library_cannot(lib, jobs):
    for i in range(6):
        lib.create_song(song_json(f"s{i}"), {"song.py": b"%d" % i}, AUTHOR, PROV)
    c = cache(lib)
    c.get_or_render("s0", 1)
    size = c.total_bytes()
    jobs._peek_cache = rendercache.RenderCache(jobs._conn, lib, image_id=IMAGE_ID, max_mb=(size * 3.5) / 1048576, render_fn=FakeRender())
    logged = []
    out = jobs.backfill(log=logged.append)
    assert len(out["queued"]) == 2 and "5 more" in out["cap_warning"] and "cap is" in out["cap_warning"] and "Only 2 are queued" in out["cap_warning"]
    assert any("render cache too small" in t for t in logged)
    assert jobs.render_missing("user:1", explicit=True, log=lambda t: None)["queued"] == []      # the same two are already queued


def test_boot_backfill_retries_failures_once_per_toolchain_not_every_boot(made):
    bad = renderjobs.RenderJobs(made, made.data / "station.db", image_id=IMAGE_ID, render_fn=FakeRender(ok=False))
    bad.auto_submit("s1", 1)
    assert bad.run_one(cache(made, ok=False))["state"] == "failed"
    first = bad.backfill(log=lambda t: None)                          # first boot under this toolchain: tried again
    assert [q["song_id"] for q in first["queued"]] == ["s1"]
    assert bad.run_one(cache(made, ok=False))["state"] == "failed"
    reboot = renderjobs.RenderJobs(made, made.data / "station.db", image_id=IMAGE_ID, render_fn=FakeRender(ok=False))
    assert reboot.backfill(log=lambda t: None)["queued"] == []        # same toolchain: a deterministic failure is not looped
    other = renderjobs.RenderJobs(made, made.data / "station.db", image_id={**IMAGE_ID, "fingerprint": "ef" * 8}, render_fn=FakeRender(ok=False))
    assert [q["song_id"] for q in other.backfill(log=lambda t: None)["queued"]] == ["s1"]     # new toolchain: once more


def test_library_rows_show_render_state(made, jobs):
    made.create_song(song_json("s2"), {"song.py": b"2"}, AUTHOR, PROV)
    made.create_song(song_json("s3"), {"song.py": b"3"}, AUTHOR, PROV)
    rc = cache(made)
    rc.get_or_render("s3", 1)
    jobs.auto_submit("s1", 1)
    failing = renderjobs.RenderJobs(made, made.data / "station.db", image_id=IMAGE_ID)
    failing.submit("s2", 1, "auto")
    jobs._next()                                            # s1 running
    failing.run_one(cache(made, ok=False))                  # s2 failed
    latest = jobs.latest_all()
    st = {sid: library_api._revision_row(made, rc, sid, 1, [], latest.get((sid, 1)))["render"] for sid in ("s1", "s2", "s3")}
    assert st["s1"]["state"] == "running" and st["s1"]["requested_by"] == "auto"
    assert st["s2"]["state"] == "failed" and st["s2"]["reason"] == "boom"
    assert st["s3"]["state"] == "rendered" and st["s3"]["checks"]["pass"] is True and st["s3"]["checks"]["duration_s"] == 60.0
    assert library_api.render_state(None, None) == {"state": "none", "job_id": None, "requested_by": None}


def test_the_sandbox_wall_limit_covers_a_200_s_track():
    from dj import checks, sandbox
    # slowest engine measured: 110.7 s of wall time for a 64 s song (Python engine) -> about 1.73x real time
    assert sandbox.LIMITS["wall_s"] >= 1.73 * 200 * 2 and sandbox.LIMITS["cpu_s"] >= sandbox.LIMITS["wall_s"]
    assert checks.MAX_DURATION_S == 200.0


def test_manifest_declares_the_autorender_setting():
    from pathlib import Path
    m = json.loads((Path(__file__).resolve().parent.parent / "aw-app.json").read_text())
    s = m["config_schema"]["properties"]["autorender"]
    assert s["type"] == "boolean" and s["default"] is True
    assert m["runtime"]["env"]["DJ_AUTORENDER"] == "${config.autorender}"


def test_a_failure_recorded_after_the_backfill_scan_is_not_retried(made, jobs, monkeypatch):
    real = jobs._why_not

    def scan_then_operator_render_fails(sid, rev, *a):
        why = real(sid, rev, *a)                                  # eligible at scan time
        manual = jobs.submit(sid, rev, "user:7")              # meanwhile an operator renders it and it fails
        jobs._next()
        jobs._conn.execute("UPDATE render_jobs SET state='failed', reason='boom' WHERE id=?", (manual["id"],))
        return why
    monkeypatch.setattr(jobs, "_why_not", scan_then_operator_render_fails)
    out = jobs.render_missing("auto:backfill", retry_failed=False, log=lambda t: None)     # without the boot-time retry
    assert out["queued"] == [] and [(j["requested_by"], j["state"]) for j in rows(jobs)] == [("user:7", "failed")]
    assert jobs.submit("s1", 1, "auto", unless_failed=True) is None and jobs.submit("s1", 1, "user:7")["state"] == "queued"


def test_a_cached_row_whose_audio_is_gone_is_rendered_again(made, jobs):
    rc = cache(made)
    wav = rc.get_or_render("s1", 1)["path"]
    wav.unlink()                                              # the index row stays, the file does not
    assert rc.peek("s1", 1) is not None
    got = jobs.auto_submit("s1", 1)
    assert got["submitted"] is True
    assert [(q["song_id"], q["revision"]) for q in jobs.backfill()["queued"]] == []   # already queued, not twice
    assert len(rows(jobs)) == 1


def test_a_finished_render_only_rebuilds_the_selected_revisions_detail():
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "container" / "ui" / "app.js").read_text()
    body = js[js.index("function pollJobs()"):js.index("/* ---------- Library: music tools")]
    done = [ln for ln in body.splitlines() if '"done"' in ln and "failed" in ln][0]
    assert 'jobKey(S.sel.sid, S.sel.rev) === k' in done and 'dataset.key = ""' in done


def test_queued_song_job_runs_before_older_and_backfill_jobs(lib, jobs):
    for sid in ("a", "b", "c", "d"):
        lib.create_song(song_json(sid), {"song.py": sid.encode()}, AUTHOR, PROV)
    jobs.submit("a", 1, renderjobs.AUTO_BACKFILL)
    jobs.submit("b", 1, "user:1")
    jobs.submit("c", 1, renderjobs.AUTO_BACKFILL)
    jobs.submit("d", 1, renderjobs.AUTO_BACKFILL)
    jobs._conn.execute("INSERT INTO queue(song_id,revision,state,sort_key,crossfade_s,requested_by,created_at,updated_at) "
                       "VALUES ('d',1,'queued',1,4,'user:1',0,0)")
    order = [jobs.run_one(cache(lib))["song_id"] for _ in range(4)]
    assert order == ["d", "b", "a", "c"]                         # queued song, then non-backfill, then backfill by id


def test_backfill_orders_queued_songs_then_rotation_first(lib, jobs):
    for sid in ("s0", "s1", "s2", "s3"):
        lib.create_song(song_json(sid), {"song.py": sid.encode()}, AUTHOR, PROV)
    lib.set_rotation("s0", False, "test")
    jobs._conn.execute("INSERT INTO queue(song_id,revision,state,sort_key,crossfade_s,requested_by,created_at,updated_at) "
                       "VALUES ('s3',1,'queued',1,4,'user:1',0,0)")
    out = jobs.backfill(log=lambda t: None)
    assert [q["song_id"] for q in out["queued"]] == ["s3", "s1", "s2", "s0"]


def test_get_song_shows_why_the_render_failed(tools, jobs, lib):
    tools.create_song(CALLER, "python", "Bad", {"song.py": "1"})
    job = rows(jobs)[0]
    jobs.run_one(cache(lib, ok=False))
    got = tools.get_song(CALLER, "bad")
    assert got["renders"] == {} and got["render"]["state"] == "failed"
    assert got["render"]["reason"] and got["render"]["job_id"] == job["id"]
