"""Operator-controlled auto-clear (card 4335bf3b): off by default, operator-only switch, explicit eligibility rules,
audit in the clearance log, revoke respected until a new toolchain, and no agent or MCP path to flip it or clear."""
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from dj import autoclear, djtools, httpapi, library_api, rendercache, renderjobs, stationdb
from dj.djtools import Caller, DjTools
from tests.conftest import IMAGE_ID, PROV, song_json
from tests.test_library_api import call, who

DJ = {"kind": "agent", "slug": "dj", "run_id": "r9"}
CODER = {"kind": "agent", "slug": "coder", "run_id": "r1"}
PERSON = {"kind": "user", "slug": "7"}
DPROV = {**PROV, "declared": ["kind", "licence"]}      # what DjTools stores when the DJ states its provenance
OTHER_FP = {**IMAGE_ID, "toolchain_sha256": "cd" * 32, "fingerprint": "cd" * 8}


class Render:
    """A stand-in renderer whose report can be set per test (tool songs included)."""
    def __init__(self, **rep):
        self.rep, self.calls = rep, 0

    def __call__(self, song_dir, out_dir, assets=None, tool_dir=None, inputs=None, **_kw):
        self.calls += 1
        song = json.loads((song_dir / "song.json").read_text())
        out_dir.mkdir(parents=True, exist_ok=True)
        body = b"wav|%d|" % self.calls + song["id"].encode() + b"x" * 500
        (out_dir / f"{song['id']}.wav").write_bytes(body)
        rep = {"song_id": song["id"], "engine": song["engine"], "seed": song["seed"], "pass": True, "reason": "ok",
               "duration_s": 90.0, "loudness_lufs": -16.2, "peak_dbfs": -2.0, "sha256": hashlib.sha256(body).hexdigest()}
        rep.update(self.rep)
        (out_dir / f"{song['id']}.render.json").write_text(json.dumps(rep))
        return rep


@pytest.fixture
def st(lib):
    jobs = renderjobs.RenderJobs(lib, lib.data / "station.db", image_id=IMAGE_ID, render_fn=Render())
    logs = []
    autoclear.attach(jobs, lib, log=logs.append)
    jobs.logs = logs
    return jobs


def cache(lib, image_id=IMAGE_ID, **rep):
    return rendercache.RenderCache(stationdb.open_db(lib.data / "station.db"), lib, image_id=image_id, render_fn=Render(**rep))


def render(lib, jobs, sid, rev=1, image_id=IMAGE_ID, **rep):
    jobs.submit(sid, rev, "auto")
    return jobs.run_one(cache(lib, image_id, **rep))


def song(lib, sid, author=DJ, prov=DPROV, **kw):
    lib.create_song(song_json(sid, **kw), {"song.py": sid.encode()}, author, prov)


def on(lib, scope="dj"):
    autoclear.set_settings(lib, True, scope, "user:7")


def last(lib, sid):
    return lib.clearance_events(sid)[-1]


# -- default off ---------------------------------------------------------------------------------------------
def test_off_by_default_a_passing_dj_song_stays_pending(lib, st):
    assert autoclear.settings(lib)["enabled"] is False and not (lib.root / autoclear.SETTINGS_FILE).exists()
    song(lib, "s1")
    assert render(lib, st, "s1")["state"] == "done"
    assert not lib.is_cleared("s1", 1) and lib.clearance_events("s1") == []


def test_malformed_switch_file_reads_as_off(lib):
    (lib.root / autoclear.SETTINGS_FILE).write_text('{"enabled": "yes", "scope": "all"}\nnot json\n{"enabled": 1, "scope": "all"}\n')
    assert autoclear.settings(lib)["enabled"] is False


# -- the rule that fires, and the audit entry -----------------------------------------------------------------
def test_on_dj_original_song_with_all_checks_passing_is_auto_cleared_with_audit(lib, st):
    on(lib)
    song(lib, "s1")
    job = render(lib, st, "s1")
    assert lib.is_cleared("s1", 1)
    ev = last(lib, "s1")
    assert ev["action"] == "clear" and ev["by"] == "auto-clear" and ev["render_job_id"] == job["id"]
    assert ev["fingerprint"] == IMAGE_ID["fingerprint"] and ev["rule"].startswith("python: original declaration")
    assert len(ev["render_sha256"]) == 64 and ev["scope"] == "dj"
    assert any("auto-clear: s1 r1 cleared" in line for line in st.logs)


def test_failed_render_is_never_auto_cleared(lib, st):
    on(lib)
    song(lib, "s1")
    assert render(lib, st, "s1", **{"pass": False, "reason": "boom"})["state"] == "failed"
    assert not lib.is_cleared("s1", 1)


@pytest.mark.parametrize("rep,why", [({"loudness_lufs": -19.0}, "loudness"), ({"peak_dbfs": -0.5}, "peak"),
                                     ({"duration_s": 20.0}, "duration"), ({"peak_dbfs": None}, "lacks")])
def test_each_check_is_rechecked_from_the_cached_report(lib, st, rep, why):
    on(lib)
    song(lib, "s1")
    render(lib, st, "s1", **rep)           # the stand-in says pass, the numbers say otherwise
    assert not lib.is_cleared("s1", 1)
    assert why in autoclear.evaluate(lib, cache(lib), "s1", 1)["reason"]


def test_a_render_cached_under_an_older_toolchain_does_not_count(lib, st):
    on(lib)
    song(lib, "s1")
    old = cache(lib, OTHER_FP)
    old.get_or_render("s1", 1)                                 # a passing render, but under another fingerprint
    v = autoclear.evaluate(lib, cache(lib), "s1", 1)
    assert v == {"eligible": False, "reason": f"no passing render under the current toolchain ({IMAGE_ID['fingerprint']})"}
    assert autoclear.on_render_done(lib, cache(lib), {"id": 1, "song_id": "s1", "revision": 1, "state": "done"}) is None
    assert not lib.is_cleared("s1", 1)


# -- scope -----------------------------------------------------------------------------------------------------
def test_scope_dj_only_skips_other_authors_and_all_takes_them(lib, st):
    on(lib, "dj")
    song(lib, "c1", author=CODER)
    song(lib, "p1", author=PERSON)
    render(lib, st, "c1")
    render(lib, st, "p1")
    assert not lib.is_cleared("c1", 1) and not lib.is_cleared("p1", 1)
    assert "not written by the DJ agent" in autoclear.evaluate(lib, cache(lib), "c1", 1)["reason"]
    on(lib, "all")
    song(lib, "c2", author=CODER)
    render(lib, st, "c2")
    assert lib.is_cleared("c2", 1) and last(lib, "c2")["scope"] == "all"


def test_dj_slug_follows_the_configured_agent_slug(lib, st, monkeypatch):
    monkeypatch.setenv("DJ_AGENT_SLUG", "radio")
    on(lib)
    song(lib, "s1")                       # written by slug "dj", which is not the DJ here
    render(lib, st, "s1")
    assert not lib.is_cleared("s1", 1)


# -- originality and known works ---------------------------------------------------------------------------------
@pytest.mark.parametrize("prov,ok", [
    ({"kind": "original", "licence": "CC0-1.0"}, True),
    ({"kind": "adapted", "licence": "CC0-1.0"}, True),
    ({"kind": "adapted", "license": "cc0"}, False),       # only the "licence" DjTools stores counts as declared
    ({"kind": "adapted", "licence": "CC-BY-4.0"}, False),
    ({"kind": "external_ref", "licence": ""}, False),
    ({"kind": "original", "licence": "CC0-1.0", "source_url": "https://example.org/x"}, False),
])
def test_originality_declaration_is_required(lib, st, prov, ok):
    on(lib)
    song(lib, "s1", prov={"source_url": None, "notes": "", **prov, "declared": [k for k in ("kind", "licence") if k in prov]})
    render(lib, st, "s1")
    assert lib.is_cleared("s1", 1) is ok


@pytest.mark.parametrize("field", [{"title": "Bohemian Rhapsody (lofi)"}, {"title": "Night drive in the style of Daft Punk"},
                                   {"description": "after taylor_swift"}])
def test_a_known_title_or_artist_in_title_or_metadata_stays_pending(lib, st, field):
    on(lib)
    song(lib, "s1", **field)
    render(lib, st, "s1")
    assert not lib.is_cleared("s1", 1)
    assert "known work or artist" in autoclear.evaluate(lib, cache(lib), "s1", 1)["reason"]


def test_known_work_in_provenance_notes_stays_pending_and_words_inside_words_do_not_match(lib, st):
    on(lib)
    song(lib, "s1", prov={**DPROV, "notes": "inspired by Radiohead"})
    song(lib, "s2", title="Princess of Queensland")         # 'prince' and 'queen' only inside other words
    render(lib, st, "s1")
    render(lib, st, "s2")
    assert not lib.is_cleared("s1", 1) and lib.is_cleared("s2", 1)


def test_an_unknown_engine_is_never_auto_cleared(lib, st):
    on(lib, "all")
    song(lib, "w1", engine="wav")
    render(lib, st, "w1")
    assert not lib.is_cleared("w1", 1)
    assert "never auto-cleared" in autoclear.evaluate(lib, cache(lib), "w1", 1)["reason"]


# -- tool songs (mixes, mashups) ----------------------------------------------------------------------------------
def test_tool_song_needs_every_input_cleared_now(lib, st):
    for sid in ("in1", "in2"):
        song(lib, sid, author=CODER)
        lib.clear(sid, 1, "user:7")
    lib.create_tool("mix", "Mix", b"print(1)\n", DJ)
    mk = lambda sid: lib.create_tool_song({"id": sid, "title": sid, "seed": 3}, {"id": "mix", "revision": 1},
                                          [{"song_id": "in1", "revision": 1}, {"song_id": "in2", "revision": 1}], {}, DJ,
                                          {"kind": "adapted", "licence": "", "declared": ["kind"]})
    on(lib)
    mk("t1")
    render(lib, st, "t1")
    assert lib.is_cleared("t1", 1) and last(lib, "t1")["rule"].startswith("tool: all 2 input")
    mk("t2")
    lib.revoke("in2", 1, "user:7")                          # an input revoked after the mashup was made
    render(lib, st, "t2")
    assert not lib.is_cleared("t2", 1)
    assert autoclear.evaluate(lib, cache(lib), "t2", 1)["reason"] == "input in2 r1 is not cleared"


# -- revoke --------------------------------------------------------------------------------------------------------
def test_revoked_revision_is_not_re_auto_cleared_until_a_new_toolchain(lib, st):
    on(lib)
    song(lib, "s1")
    render(lib, st, "s1")
    assert lib.is_cleared("s1", 1)
    lib.revoke("s1", 1, "user:7", extra={"fingerprint": IMAGE_ID["fingerprint"]})   # what the operator route records
    render(lib, st, "s1")                                    # same toolchain: a cache hit, not re-cleared
    assert not lib.is_cleared("s1", 1)
    assert "revoked by the operator" in autoclear.evaluate(lib, cache(lib), "s1", 1)["reason"]
    new = renderjobs.RenderJobs(lib, lib.data / "station.db", image_id=OTHER_FP, render_fn=Render())
    autoclear.attach(new, lib, log=lambda t: None)
    new.submit("s1", 1, "auto")
    new.run_one(cache(lib, OTHER_FP))                         # re-rendered under a new fingerprint
    assert lib.is_cleared("s1", 1) and last(lib, "s1")["fingerprint"] == OTHER_FP["fingerprint"]


def test_a_legacy_revoke_without_fingerprint_blocks_auto_clear(lib, st):
    on(lib)
    song(lib, "s1")
    lib.clear("s1", 1, "user:7")
    lib.revoke("s1", 1, "user:7")
    render(lib, st, "s1")
    assert not lib.is_cleared("s1", 1)


def test_an_error_in_auto_clear_never_breaks_the_render_worker(lib, st, monkeypatch):
    on(lib)
    song(lib, "s1")
    monkeypatch.setattr(autoclear, "evaluate", lambda *a, **k: 1 / 0)
    assert render(lib, st, "s1")["state"] == "done"
    assert any("ZeroDivisionError" in line for line in st.logs)


# -- the operator route, the Library view and the badge ---------------------------------------------------------
@pytest.fixture
def server(lib, st):
    rc = cache(lib)

    class Stub:
        pass
    station = Stub()
    station.rc = rc
    router = httpapi.Router()
    library_api.register(router, lambda: lib, lambda: station, lambda: st)

    class H(BaseHTTPRequestHandler):
        def do_GET(s): router.dispatch(s, "GET")
        def do_POST(s): router.dispatch(s, "POST")
        def log_message(s, *a): pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield rc, f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
    httpd.shutdown()


@pytest.mark.parametrize("headers", [{}, who("workspace-api-key"), who("unknown"), who(""),
                                     {"x-aw-caller-agent": "dj", "x-aw-caller-run-id": "r1"}])
def test_no_person_no_switch_read_or_write(lib, server, headers):
    _, base = server
    assert call(base + "/library/auto-clear", "GET", None, headers)[0] == 403
    assert call(base + "/library/auto-clear", "POST", {"enabled": True, "scope": "all"}, headers)[0] == 403
    assert autoclear.settings(lib)["enabled"] is False and autoclear.history(lib) == []
    body = json.loads(call(base + "/library/songs", "GET", None, headers)[1])
    assert "auto_clear" not in body                           # nor does the list reveal it


def test_operator_turns_it_on_with_audit_and_bad_values_are_refused(lib, server):
    _, base = server
    code, body, _ = call(base + "/library/auto-clear", "GET", None, who("7"))
    assert code == 200 and json.loads(body)["enabled"] is False and json.loads(body)["scope"] == "dj"
    for bad in ({"enabled": "true"}, {"scope": "everyone"}, {"enabled": 1}):
        assert call(base + "/library/auto-clear", "POST", bad, who("7"))[0] == 400
    code, body, _ = call(base + "/library/auto-clear", "POST", {"enabled": True, "note": "trial"}, who("7"))
    d = json.loads(body)
    assert code == 200 and d["enabled"] is True and d["scope"] == "dj" and d["by"] == "user:7"
    assert d["history"][-1]["note"] == "trial"
    call(base + "/library/auto-clear", "POST", {"scope": "all"}, who("8"))
    assert autoclear.settings(lib)["enabled"] is True and autoclear.settings(lib)["scope"] == "all"
    assert [h["by"] for h in autoclear.history(lib)] == ["user:7", "user:8"]


def test_library_shows_badge_reason_and_pending_count(lib, st, server):
    rc, base = server
    song(lib, "good")
    song(lib, "cover", title="Hey Jude again")
    on(lib)
    render(lib, st, "good")
    render(lib, st, "cover")
    body = json.loads(call(base + "/library/songs", "GET", None, who("7"))[1])
    revs = {s["id"]: s["revisions"][0] for s in body["songs"]}
    assert revs["good"]["auto_cleared"] is True and revs["good"]["auto_clear_rule"].startswith("python: original")
    assert revs["cover"]["auto_cleared"] is False and revs["cover"]["pending_manual"] is True
    assert "known work or artist ('hey jude')" in revs["cover"]["auto_clear"]["reason"]
    assert body["auto_clear"] == {"enabled": True, "scope": "dj", "pending_manual": 1}
    d = json.loads(call(base + "/library/songs/cover/revisions/1", "GET", None, who("7"))[1])
    assert d["summary"]["pending_manual"] is True and "hey jude" in d["summary"]["auto_clear"]["reason"]
    # a person clears it by hand: no longer pending; that clear is not an auto-clear
    assert call(base + "/library/songs/cover/revisions/1/clear", "POST", {}, who("7"))[0] == 200
    assert json.loads(call(base + "/library/auto-clear", "GET", None, who("7"))[1])["pending_manual"] == 0
    assert last(lib, "cover")["by"] == "user:7"


def test_operator_revoke_records_the_fingerprint(lib, st, server):
    _, base = server
    on(lib)
    song(lib, "s1")
    render(lib, st, "s1")
    assert call(base + "/library/songs/s1/revisions/1/revoke", "POST", {}, who("7"))[0] == 200
    assert last(lib, "s1")["fingerprint"] == IMAGE_ID["fingerprint"]
    render(lib, st, "s1")
    assert not lib.is_cleared("s1", 1)


# -- the DJ and its MCP tools -------------------------------------------------------------------------------------
def test_dj_tools_cannot_read_flip_or_clear(lib, st):
    names = set(djtools.TOOLS)
    assert not {n for n in names if "auto" in n or "clear" in n or "setting" in n}
    tools = DjTools(lib, None, st, None)
    caller = Caller("dj", "r1")
    out = tools.create_song(caller, engine="python", title="Fresh", files={"song.py": "x"})
    assert "auto_clear" not in json.dumps(out) and "auto-clear" not in json.dumps(out)
    st.run_one(cache(lib))                                     # auto-clear off: the DJ's song stays uncleared
    assert not lib.is_cleared(out["song_id"], 1)
    assert autoclear.history(lib) == []


def test_a_deleted_song_is_never_auto_cleared(lib, st):
    on(lib)
    song(lib, "s1")
    lib.soft_delete("s1", "user:7")
    render(lib, st, "s1")
    assert not lib.is_cleared("s1", 1)
    assert autoclear.evaluate(lib, cache(lib), "s1", 1)["reason"] == "the song is deleted"


# -- review round 1 regressions -----------------------------------------------------------------------------------
def test_dj_defaults_are_not_a_declaration_only_a_stated_provenance_is(lib, st):
    on(lib)
    tools = DjTools(lib, None, st, None)
    c = Caller("dj", "r1")
    bare = tools.create_song(c, engine="python", title="Bare", files={"song.py": "x"})           # no provenance given
    said = tools.create_song(c, engine="python", title="Said", files={"song.py": "y"}, provenance={"kind": "original"})
    assert lib.revision_info(bare["song_id"], 1)["provenance"]["declared"] == []
    st.run_one(cache(lib)), st.run_one(cache(lib))
    assert not lib.is_cleared(bare["song_id"], 1) and lib.is_cleared(said["song_id"], 1)
    assert "no originality declaration" in autoclear.evaluate(lib, cache(lib), bare["song_id"], 1)["reason"]
    tools.add_revision(c, said["song_id"], files={"song.py": "z"})                                 # inherits the stated one
    assert lib.revision_info(said["song_id"], 2)["provenance"]["declared"] == ["kind"]
    tools.add_revision(c, bare["song_id"], files={"song.py": "w"}, provenance={"declared": ["kind"]})   # cannot be faked
    assert lib.revision_info(bare["song_id"], 2)["provenance"]["declared"] == []


def test_a_record_from_before_the_declared_list_needs_a_manual_clear(lib, st):
    on(lib)
    song(lib, "old", prov=PROV)                                                                   # no "declared" at all
    render(lib, st, "old")
    assert not lib.is_cleared("old", 1)


def test_a_revoke_and_switch_off_racing_the_worker_wins(lib, st, monkeypatch):
    """The worker found the revision eligible; the operator revokes and turns auto-clear off before it appends."""
    on(lib)
    song(lib, "s1")
    lib.clear("s1", 1, "user:7")                     # cleared by a person, then revoked mid-decision below
    real = autoclear.evaluate
    done = threading.Event()

    def racing(lib_, rc_, sid, rev, cfg=None, **kw):
        v = real(lib_, rc_, sid, rev, cfg, **kw)
        if sid == "s1" and not done.is_set():
            def operator():
                lib_.revoke(sid, rev, "user:7", extra={"fingerprint": rc_.fingerprint})
                autoclear.set_settings(lib_, False, "dj", "user:7")
                done.set()
            threading.Thread(target=operator, daemon=True).start()
            done.wait(0.5)                           # old code: the operator finishes here, before the append
        return v
    lib.revoke("s1", 1, "user:7", extra={"fingerprint": OTHER_FP["fingerprint"]})   # an old revoke: still eligible now
    monkeypatch.setattr(autoclear, "evaluate", racing)
    render(lib, st, "s1")
    done.wait(5)
    assert lib.clearance_events("s1")[-1]["action"] == "revoke" and not lib.is_cleared("s1", 1)
    assert autoclear.settings(lib)["enabled"] is False


def test_a_scope_change_does_not_resurrect_a_concurrent_switch_off(lib, monkeypatch):
    on(lib)
    real, done, threads = autoclear.settings, threading.Event(), []

    def racing(lib_):
        cur = real(lib_)
        if not done.is_set():
            done.set()
            t = threading.Thread(target=lambda: autoclear.set_settings(lib_, False, "dj", "user:8"), daemon=True)
            threads.append(t)
            t.start()
            t.join(0.5)                              # old code: the switch-off lands between the read and the append
        return cur
    monkeypatch.setattr(autoclear, "settings", racing)
    rc = cache(lib)

    class Req:
        method, identity = "POST", "7"
        def json(self): return {"scope": "all"}
        def send_json(self, code, doc, headers=None): self.out = (code, doc)
    r = httpapi.Router()
    library_api.register(r, lambda: lib, lambda: type("S", (), {"rc": rc})(), lambda: None)
    handler = r.exact[("POST", "/library/auto-clear")]
    req = Req()
    handler(req)
    threads[0].join(5)
    monkeypatch.setattr(autoclear, "settings", real)
    assert req.out[0] == 200 and [h["by"] for h in autoclear.history(lib)][-1] == "user:8"
    assert autoclear.settings(lib)["enabled"] is False
