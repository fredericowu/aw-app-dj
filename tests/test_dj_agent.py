"""Agents FM 05: the DJ's requests/chat, its tools, the MCP server and the manifest wiring."""
import json
import threading
import time
from pathlib import Path

import pytest

from dj import djtools, requests as rq, stationdb
from dj.djtools import Caller, DjTools
from tests.conftest import AUTHOR, PROV, song_json

CALLER = Caller("dj", "run-1")
ROOT = Path(__file__).resolve().parent.parent


class FakeStation:
    def __init__(self, lib):
        self.lib, self.posted = lib, []

    def enqueue(self, song_id, revision, position="end", crossfade_s=None, requested_by="unknown"):
        rev = revision or 1
        if not self.lib.is_cleared(song_id, rev):
            return {"error": "not_cleared"}
        return {"id": 1, "song_id": song_id, "revision": rev, "requested_by": requested_by}

    def enqueue_lineup(self, slug, by):
        return None if self.lib.load_lineup(slug) is None else {"lineup": slug, "queued": [], "skipped": []}

    def post_activity(self, kind, detail):
        self.posted.append((kind, detail))
        return {"id": len(self.posted)}

    def snapshot(self):
        return {"state": "on_air"}

    def activity_since(self, after=0):
        return []

    def remove(self, qid):
        return 200, {"id": qid, "state": "removed"}


class FakeJobs:
    def __init__(self):
        self.rows = {}

    def submit(self, sid, rev, by):
        self.rows[1] = {"id": 1, "song_id": sid, "revision": rev, "requested_by": by, "state": "queued"}
        return self.rows[1]

    def get(self, jid):
        return self.rows.get(jid)

    def wait(self, jid, t):
        return self.rows.get(jid)


@pytest.fixture
def reqs(tmp_path):
    r = rq.Requests(tmp_path / "s.db", "http://x", "k", "dj", timeout_s=2, call=lambda prompt, t: "ok then")
    return r


@pytest.fixture
def tools(lib, reqs):
    return DjTools(lib, FakeStation(lib), FakeJobs(), reqs)


# -- requests and chat ---------------------------------------------------------------
def test_without_a_key_a_request_is_unavailable_with_what_to_configure(tmp_path):
    r = rq.Requests(tmp_path / "s.db", "", "")
    got = r.get(r.create("song", "make a tune")["id"])
    assert got["state"] == "unavailable" and "dj_agent_api_key" in got["error"]
    c = r.chat("hello")
    assert c["state"] == "unavailable" and r.chat_after(0)[-1]["role"] == "dj"
    assert r.status()["configured"] is False and r.check()["ok"] is False


def test_a_turn_runs_in_order_and_the_reply_is_chat(reqs):
    a, b = reqs.create("song", "one")["id"], reqs.create("mix", "two")["id"]
    assert reqs.run_one()["id"] == a and reqs.get(b)["state"] == "queued"
    done = reqs.get(a)
    assert done["state"] == "done" and done["messages"][-1]["text"] == "ok then"
    assert [m["role"] for m in reqs.chat_after(0)] == ["dj"]


def test_the_dj_can_close_a_request_with_results_and_the_turn_does_not_reopen_it(reqs):
    rid = reqs.create("song", "x")["id"]
    reqs._call = lambda p, t: (reqs.update(rid, "done", "made it", {"songs": [{"song_id": "s", "revision": 1}]}), "all done")[1]
    reqs.run_one()
    g = reqs.get(rid)
    assert g["state"] == "done" and g["result"]["songs"] == [{"song_id": "s", "revision": 1}]
    assert [m["text"] for m in g["messages"]] == ["made it"]


def test_a_failed_call_shows_its_reason_and_the_next_request_still_runs(reqs):
    def boom(p, t):
        raise RuntimeError("agents platform answered HTTP 500")
    reqs._call = boom
    a = reqs.create("song", "x")["id"]
    reqs.run_one()
    assert reqs.get(a)["state"] == "failed" and "HTTP 500" in reqs.get(a)["error"]
    reqs._call = lambda p, t: "fine"
    b = reqs.create("song", "y")["id"]
    reqs.run_one()
    assert reqs.get(b)["state"] == "done"


def test_a_turn_past_the_deadline_is_marked_failed(tmp_path):
    release = threading.Event()
    r = rq.Requests(tmp_path / "s.db", "http://x", "k", timeout_s=0.3, call=lambda p, t: release.wait(5) or "late")
    a = r.create("song", "slow")["id"]
    r.run_one()
    release.set()
    time.sleep(0.2)
    g = r.get(a)
    assert g["state"] == "failed" and "did not finish" in g["error"] and r.status()["busy"] is False
    assert r.update(a, "done", "late")["error"] == "already_finished"


def test_a_restart_fails_a_working_request_and_history_is_the_last_20(reqs):
    a = reqs.create("song", "x")["id"]
    reqs._conn.execute("UPDATE requests SET state='working' WHERE id=?", (a,))
    assert reqs.recover() == 1 and reqs.get(a)["state"] == "failed"
    for i in range(30):
        reqs.add_chat("operator", f"m{i}")
    assert reqs._history(999).count("\n") == rq.HISTORY_N - 1


def test_request_validation(reqs):
    for bad in (("nope", "x"), ("song", "  ")):
        with pytest.raises(ValueError):
            reqs.create(*bad)
    with pytest.raises(ValueError):
        reqs.update(1, "cleared")


def test_the_http_call_never_echoes_a_body_or_the_key(tmp_path, monkeypatch):
    import io
    import urllib.error
    import urllib.request

    def fake(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, io.BytesIO(b'{"detail":"bad key sekrit"}'))
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    r = rq.Requests(tmp_path / "s.db", "http://x", "sekrit")
    with pytest.raises(RuntimeError) as e:
        r._http_call("hi", 1)
    assert "401" in str(e.value) and "sekrit" not in str(e.value)


# -- tools ---------------------------------------------------------------------------
def test_create_song_records_the_agent_and_run_and_never_airs_uncleared(tools, lib):
    r = tools.create_song(CALLER, "python", "Night Drive", {"song.py": "print(1)\n"}, provenance={"kind": "original"}, note="n")
    assert r["song_id"] == "night-drive" and r["cleared"] is False
    info = lib.revision_info("night-drive", 1)
    assert info["author"] == {"kind": "agent", "slug": "dj", "run_id": "run-1"} and info["provenance"]["kind"] == "original"
    assert tools.create_song(CALLER, "python", "Night Drive", {"song.py": "x"})["song_id"] == "night-drive-2"
    q = tools.queue_song(CALLER, "night-drive", 1)
    assert q["error"] == "not_cleared" and "clear it in Library" in q["message"]


def test_a_cleared_revision_can_be_queued_and_a_new_one_is_not(tools, lib):
    tools.create_song(CALLER, "python", "A", {"song.py": "1"})
    lib.clear("a", 1, "op")
    assert tools.queue_song(CALLER, "a", 1)["requested_by"] == "dj:run-1"
    tools.add_revision(CALLER, "a", {"song.py": "2"}, note="v2")
    assert tools.queue_song(CALLER, "a", 2)["error"] == "not_cleared"
    assert tools.get_song(CALLER, "a")["revision"] == 2 and tools.list_songs(CALLER)["songs"][0]["cleared_revisions"] == [1]


def test_tool_then_two_songs_and_a_mashup_needs_cleared_inputs(tools, lib):
    tools.create_song(CALLER, "python", "In One", {"song.py": "1"})
    t = tools.create_tool(CALLER, "wobble", "Wobble", "print('t')\n", "d", "n")
    assert t["revision"] == 1 and tools.list_tools(CALLER)["tools"][0]["id"] == "wobble"
    with pytest.raises(djtools.libmod.LibraryError, match="not cleared"):
        tools.create_song(CALLER, "tool", "Mash", tool={"id": "wobble", "revision": 1}, inputs=[{"song_id": "in-one", "revision": 1}])
    lib.clear("in-one", 1, "op")
    for title in ("Mash One", "Mash Two"):
        r = tools.create_song(CALLER, "tool", title, tool={"id": "wobble", "revision": 1}, inputs=[{"song_id": "in-one", "revision": 1}], params={"hz": 3})
        assert r["revision"] == 1
    assert "wobble" in tools.get_tool(CALLER, "wobble")["files"]["tool.json"]


def test_generator_tool_song_needs_no_inputs(tools, lib):
    tools.create_tool(CALLER, "gen", "Gen", "print('t')\n", "d", "n")
    for kw in ({}, {"inputs": []}):
        r = tools.create_song(CALLER, "tool", "Gen Song" + str(len(kw)), tool={"id": "gen", "revision": 1}, **kw)
        assert r["revision"] == 1 and r["cleared"] is False
    with pytest.raises(ValueError, match="tool="):
        tools.create_song(CALLER, "tool", "No Tool")


def test_lineup_render_notes_and_activity(tools, lib):
    tools.create_song(CALLER, "python", "A", {"song.py": "1"})
    tools.create_song(CALLER, "python", "B", {"song.py": "1"})
    d = tools.save_lineup(CALLER, "set1", "Set 1", [{"song_id": "a", "revision": 1, "crossfade_s": 4}, {"song_id": "b", "revision": 1, "crossfade_s": 2}])
    assert [e["crossfade_s"] for e in d["entries"]] == [4.0, 2.0] and tools.queue_lineup(CALLER, "set1")["lineup"] == "set1"
    assert tools.queue_lineup(CALLER, "nope")["error"] == "no_such_lineup"
    assert tools.render(CALLER, "a")["requested_by"] == "dj:run-1" and tools.wait_render(CALLER, 1, 5000)["id"] == 1
    assert tools.render(CALLER, "zz")["error"] == "no_such_song"
    tools.save_dj_note(CALLER, "2026-12-09", "played A then B")
    txt = tools.get_dj_notes(CALLER, "2026-12-09")["text"]
    assert "played A then B" in txt and tools.get_dj_notes(CALLER)["sessions"] == ["2026-12-09"]
    tools.save_dj_note(CALLER, "2026-12-09", "then C")
    txt = tools.get_dj_notes(CALLER, "2026-12-09")["text"]
    assert "played A then B" in txt and "then C" in txt and txt.index("played A") < txt.index("then C") and txt.count("## 20") == 2
    assert (lib.root / "dj-notes" / "2026-12-09.md").is_file()
    assert tools.post_activity(CALLER, "mixing")["id"] == 1


def test_there_is_no_clear_or_revoke_or_credential_tool():
    assert not {n for n in djtools.TOOLS if any(w in n for w in ("clear", "revoke", "credential", "exec", "shell"))}
    assert set(djtools.TOOLS) == {n for n in dir(DjTools) if not n.startswith("_") and callable(getattr(DjTools, n))}


# -- the MCP server (needs the SDK; it is installed by requirements-server.txt) ------------------------
def test_mcp_lists_exactly_the_tools_and_a_call_carries_the_gateway_caller(tools, lib):
    pytest.importorskip("mcp")
    from starlette.testclient import TestClient
    from dj import mcp_server
    app = mcp_server.build(tools).streamable_http_app()
    H = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
         "x-aw-caller-agent": "dj", "x-aw-caller-run-id": "run-77"}
    with TestClient(app, base_url="http://aw-app-dj:8081") as c:
        def rpc(method, params, i=1):
            r = c.post("/mcp", headers=H, json={"jsonrpc": "2.0", "id": i, "method": method, "params": params})
            assert r.status_code == 200, r.text
            return r.json()["result"]
        names = [t["name"] for t in rpc("tools/list", {})["tools"]]
        assert sorted(names) == sorted(djtools.TOOLS)
        out = rpc("tools/call", {"name": "create_song", "arguments": {"engine": "python", "title": "Via MCP", "files": {"song.py": "1"}}})
        assert not out.get("isError") and json.loads(out["content"][0]["text"])["song_id"] == "via-mcp"
        assert lib.revision_info("via-mcp", 1)["author"]["run_id"] == "run-77"
        err = rpc("tools/call", {"name": "create_song", "arguments": {"engine": "wav", "title": "x"}}, 2)
        assert json.loads(err["content"][0]["text"])["error"] == "invalid"


# -- manifest and wiring ---------------------------------------------------------------------
def test_manifest_declares_the_profile_agent_and_config():
    m = json.loads((ROOT / "aw-app.json").read_text())
    prof = m["contributes"]["mcp"]["profiles"]["dj"]
    assert prof["upstreams"] == ["dj"] and sorted(prof["tools_allow"]) == sorted(djtools.TOOLS)
    ag = m["contributes"]["agents"]
    cfg = ag["agent_configs"][0]
    assert cfg["mcp_servers"] == [{"name": "dj", "server": "aw-gateway", "profile": "dj"}]
    assert not any(cfg["permissions"].values())
    a = ag["agents"][0]
    assert a["slug"] == "dj" and a["disable_harness_tools"] is True and a["agent_config_slug"] == cfg["slug"]
    assert (ROOT / a["system_prompt_file"]).is_file()
    assert json.loads((ROOT / "mcp.json").read_text())["mcpServers"]["dj"]["url"] == "http://aw-app-dj:8081/mcp"
    assert m["runtime"]["port"] == 8080 and "8081" not in json.dumps(m["runtime"])
    assert m["config_schema"]["properties"]["dj_agent_api_key"]["x-secret"] is True
    assert "DJ_AGENT_API_KEY" in m["runtime"]["env"]


def test_migration_4_adds_request_tables_and_reindex_keeps_them(lib, tmp_path):
    c = stationdb.open_db(tmp_path / "s.db")
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(stationdb.MIGRATIONS) >= 4
    c.execute("INSERT INTO requests(kind,text,state,created_at) VALUES ('song','x','queued',1)")
    stationdb.reindex(c, lib)
    assert c.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 1


# -- the browser contract, over real HTTP, with a stand-in Agents Platform -----------------------------
def _call(url, method="GET", body=None, headers=None):
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), method=method,
                                 headers={"x-aw-identity-sub": "alice", "Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


@pytest.fixture
def platform():
    """A stand-in for /v1/chat/completions: records the auth header and model, answers with `reply`."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    seen = {"calls": [], "reply": "Made it.", "status": 200, "on_call": None}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen["calls"].append({"auth": self.headers.get("Authorization"), "path": self.path, "model": body["model"],
                                  "prompt": body["messages"][0]["content"]})
            if seen["on_call"]:
                seen["on_call"](seen["calls"][-1])
            out = json.dumps({"aw_status": "success", "choices": [{"message": {"content": seen["reply"]}}]}).encode()
            self.send_response(seen["status"])
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    seen["base"] = f"http://127.0.0.1:{httpd.server_port}"
    yield seen
    httpd.shutdown()


@pytest.fixture
def web(tmp_path, platform):
    from http.server import ThreadingHTTPServer
    from container import server as srv
    r = rq.Requests(tmp_path / "s.db", platform["base"], "scoped-key", "dj", timeout_s=5)
    r.start()
    old = srv.STATE["requests"]
    srv.STATE["requests"] = r
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield r, f"http://127.0.0.1:{httpd.server_port}/api/apps/dj", platform
    srv.STATE["requests"] = old
    r.stop()
    httpd.shutdown()


def _wait_state(base, rid, states, t=8):
    end = time.time() + t
    while time.time() < end:
        code, body = _call(f"{base}/requests/{rid}")
        if body.get("state") in states:
            return body
        time.sleep(0.1)
    raise AssertionError(f"request {rid} stayed {body.get('state')}")


def test_a_posted_request_reaches_the_agent_with_the_scoped_key_and_is_answered(web):
    r, base, plat = web
    code, body = _call(base + "/requests", "POST", {"kind": "song", "text": "something slow", "song_ids": ["a"]})
    assert code == 201
    got = _wait_state(base, body["id"], ("done",))
    assert plat["calls"][0]["auth"] == "Bearer scoped-key" and plat["calls"][0]["model"] == "agent/dj"
    assert plat["calls"][0]["path"] == "/v1/chat/completions" and "something slow" in plat["calls"][0]["prompt"]
    assert got["messages"][-1]["text"] == "Made it." and got["requested_by"] == "user:alice"
    assert _call(base + "/requests?after=0")[1]["requests"][0]["id"] == body["id"]
    assert _call(base + "/requests", "POST", {"kind": "bogus", "text": "x"})[0] == 400
    assert _call(base + "/requests/999")[0] == 404 and _call(base + "/dj/status")[1]["configured"] is True


def test_chat_roundtrip_and_history_goes_with_the_next_turn(web):
    r, base, plat = web
    code, c = _call(base + "/chat", "POST", {"text": "hi DJ"})
    assert code == 201
    end = time.time() + 8
    while time.time() < end and len(_call(base + "/chat?after=0")[1]["messages"]) < 2:
        time.sleep(0.1)
    msgs = _call(base + "/chat?after=0")[1]["messages"]
    assert [m["role"] for m in msgs] == ["operator", "dj"] and msgs[1]["text"] == "Made it."
    _call(base + "/chat", "POST", {"text": "and another"})
    end = time.time() + 8
    while time.time() < end and len(plat["calls"]) < 2:
        time.sleep(0.1)
    assert "operator: hi DJ" in plat["calls"][1]["prompt"] and "dj: Made it." in plat["calls"][1]["prompt"]


def test_agent_failure_and_platform_error_are_visible(web):
    r, base, plat = web
    plat["status"] = 500
    code, body = _call(base + "/requests", "POST", {"kind": "other", "text": "x"})
    got = _wait_state(base, body["id"], ("failed",))
    assert "HTTP 500" in got["error"] and _call(base + "/dj/status")[1]["last_error"]
    assert _call(base + "/dj/check")[1]["ok"] is False


def test_with_the_key_removed_requests_are_unavailable_and_nothing_is_sent(tmp_path, platform):
    from http.server import ThreadingHTTPServer
    from container import server as srv
    r = rq.Requests(tmp_path / "s.db", platform["base"], "")
    r.start()
    old, srv.STATE["requests"] = srv.STATE["requests"], r
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
    try:
        code, body = _call(base + "/requests", "POST", {"kind": "song", "text": "x"})
        got = _call(f"{base}/requests/{body['id']}")[1]
        assert code == 201 and got["state"] == "unavailable" and "dj_agent_api_key" in got["error"]
        assert _call(base + "/dj/check")[1]["ok"] is False and not platform["calls"]
    finally:
        srv.STATE["requests"] = old
        r.stop()
        httpd.shutdown()


def test_the_mcp_path_is_not_served_on_the_edge_port(web):
    """Port 8080 (the only port the edge proxy forwards) has no /mcp: a signed-in caller gets 404."""
    r, base, plat = web
    assert _call(base + "/mcp")[0] == 404 and _call(base + "/mcp", "POST", {})[0] == 404
    from dj import mcp_server
    assert mcp_server.PORT == 8081


# -- default song length and arrangement guidance ---------------------------------------------
def test_the_dj_prompt_defaults_to_three_minutes_with_an_arrangement_and_keeps_the_rules():
    text = (ROOT / "prompts/dj.md").read_text()
    assert "1 to 5 minutes (60-300 s)" in text and "target is 3 minutes" in text and "about 180 s" in text
    assert "60-300 s (one to five minutes) is the hard check" in text
    assert "or the operator asks" in text and "never below 60 s or above 300 s" in text
    assert "not a one-minute loop" in text and "intro 16 | build 8 | drop 24 | breakdown 16" in text
    assert "list_songs and get_dj_notes" in text and "motif" in text
    # the rules that never bend are still there
    assert "You cannot clear a song for air and you must not try" in text
    assert 'provenance={kind: "original", licence: "CC0-1.0"}' in text
    assert "one and three minutes" not in text


def test_a_new_strudel_song_stores_three_minutes_and_stored_revisions_keep_their_length(tools, tmp_path, monkeypatch):
    from dj import engines
    r = tools.create_song(CALLER, "strudel", "Long Tide", {"song.js": "note('a')"}, params={"cps": 0.5})
    assert tools.lib.revision_info(r["song_id"], r["revision"])["params"] == {"seconds": 180, "cps": 0.5}
    r2 = tools.create_song(CALLER, "strudel", "Short Tide", {"song.js": "note('a')"}, params={"seconds": 70})
    assert tools.lib.revision_info(r2["song_id"], r2["revision"])["params"] == {"seconds": 70}
    r3 = tools.create_song(CALLER, "python", "Not Strudel", {"song.py": "1"})
    assert "seconds" not in (tools.lib.revision_info(r3["song_id"], r3["revision"])["params"] or {})
    # a revision stored without seconds (made before this default, maybe already cleared) still renders 60 s
    seen = {}

    def fake_run(cmd, work, name, assets=None):
        seen["cmd"] = cmd
        (work / "raw.wav").write_bytes(b"x")
        return ""

    monkeypatch.setattr(engines, "_run", fake_run)
    engines.strudel({"entry": "song.js", "seed": 1, "params": {"cps": 0.5}}, tmp_path, tmp_path, tmp_path)
    assert seen["cmd"][4] == "60"
    assert "seconds = '60'" in (ROOT / "strudel-harness/render.mjs").read_text()
