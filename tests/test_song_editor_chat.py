"""Song editor P2 (card 4445bf3b): the restricted dj-editor agent, its nine-tool MCP server, the song-scoped chat and the
audio replies the app (not the agent) decides."""
import inspect
import io
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from dj import djtools, edits, editor, editor_api, editortools, httpapi, library_api, library, mcp_server, stationdb
from dj import requests as rq
from dj.editortools import EDITOR_TOOLS, EditorTools
from dj.djtools import Caller
from tests.conftest import AUTHOR, PROV, song_json
from tests.test_autoclear import Render, cache, st  # noqa: F401  (st is a fixture)
from tests.test_library_api import call, who

ROOT = Path(__file__).resolve().parent.parent
KEY, BASE = "sk-test-key-9f3a", "http://platform.internal:9999"
CALLER = Caller("dj-editor", "run-9")
DPROV = {**PROV, "declared": ["kind", "licence"]}


def mk(lib, sid="s1", **kw):
    lib.create_song(song_json(sid, **kw), {"song.py": b"print(1)\n"}, AUTHOR, DPROV)


def chat_of(lib, tmp_path, jobs=None, call_fn=None, key=KEY, base=BASE, **kw):
    return editor.EditorChat(tmp_path / "data" / "station.db", lib, jobs, kw.pop("rc", None), base, key, "dj-editor",
                             timeout_s=kw.pop("timeout_s", 5), call=call_fn, **kw)


def wait_state(chat, mid, want, t=5.0):
    end = time.time() + t
    while time.time() < end:
        got = [m for m in chat.messages(chat._conn.execute("SELECT song_id FROM edit_messages WHERE id=?", (mid,)).fetchone()[0])
               if m["id"] == mid][0]
        if got["state"] in want:
            return got
        time.sleep(0.05)
    raise AssertionError(f"message {mid} stuck in {got['state']}")


# -- (a) the editor MCP server registers exactly the nine ---------------------------------------
def _rpc_client(tools):
    pytest.importorskip("mcp")
    from starlette.testclient import TestClient
    app = mcp_server.build(tools, port=8082, names=EDITOR_TOOLS, server_name="dj-editor",
                           default_slug="dj-editor").streamable_http_app()
    return TestClient(app, base_url="http://aw-app-dj:8082")


def test_a_mcp_lists_exactly_the_nine_and_a_forbidden_call_is_rejected(lib, tmp_path):
    chat = chat_of(lib, tmp_path)
    H = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json", "x-aw-caller-run-id": "run-5"}
    with _rpc_client(EditorTools(lib, None, chat)) as c:
        def rpc(method, params, i=1):
            r = c.post("/mcp", headers=H, json={"jsonrpc": "2.0", "id": i, "method": method, "params": params})
            assert r.status_code == 200, r.text
            return r.json()
        names = [t["name"] for t in rpc("tools/list", {})["result"]["tools"]]
        assert sorted(names) == sorted(["list_songs", "get_song", "save_revision", "render", "wait_render", "get_render",
                                        "get_feedback", "get_music_reference", "get_taste_profile"]) == sorted(EDITOR_TOOLS)
        bad = rpc("tools/call", {"name": "queue_song", "arguments": {"song_id": "s1"}}, 2)
        assert "error" in bad or bad["result"].get("isError")          # not registered: a protocol error or an error result
        out = rpc("tools/call", {"name": "save_revision", "arguments": {"song_id": "s1", "base_revision": 1, "note": "n"}}, 3)["result"]
        assert json.loads(out["content"][0]["text"])["error"] == "no_editor_turn"


# -- (b) the manifest profile ----------------------------------------------------------------------
def manifest():
    return json.loads((ROOT / "aw-app.json").read_text())


def test_b_profile_is_the_exact_nine_with_no_glob():
    prof = manifest()["contributes"]["mcp"]["profiles"]["dj-editor"]
    assert prof["upstreams"] == ["dj-editor"]
    assert prof["tools_allow"] and sorted(prof["tools_allow"]) == sorted(EDITOR_TOOLS)
    assert not any(ch in t for t in prof["tools_allow"] for ch in "*?")
    assert json.loads((ROOT / "mcp.json").read_text())["mcpServers"]["dj-editor"]["url"] == "http://aw-app-dj:8082/mcp"
    assert json.loads((ROOT / "mcp.json").read_text())["mcpServers"]["dj"]["url"] == "http://aw-app-dj:8081/mcp"


def test_manifest_declares_the_editor_agent_and_keeps_the_dj_first():
    ag = manifest()["contributes"]["agents"]
    assert ag["agent_configs"][0]["slug"] == "dj-config" and ag["agents"][0]["slug"] == "dj"
    cfg = next(c for c in ag["agent_configs"] if c["slug"] == "dj-editor-config")
    assert cfg["mcp_servers"] == [{"name": "dj-editor", "server": "aw-gateway", "profile": "dj-editor"}]
    assert cfg["permissions"] and not any(cfg["permissions"].values())
    a = next(x for x in ag["agents"] if x["slug"] == "dj-editor")
    assert a["model_slug"] == "claude-runner-sonnet" and a["workspace"] == "aw" and a["disable_harness_tools"] is True
    assert a["agent_config_slug"] == "dj-editor-config" and (ROOT / a["system_prompt_file"]).is_file()
    assert {"label": "DJ editor", "route": "/editor/check"} in manifest()["contributes"]["doctor"]
    assert "8082" not in json.dumps(manifest()["runtime"])         # the edge only forwards 8080
    assert "EXPOSE 8080 8081 8082" in (ROOT / "container" / "Dockerfile").read_text()


# -- (c) forbidden names, written out, not derived --------------------------------------------------
FORBIDDEN = {"queue_song", "queue_lineup", "save_lineup", "remove_from_queue", "delete_song", "delete_revision", "create_song",
             "create_tool", "add_tool_revision", "post_activity", "update_request", "submit_audio_analysis"}
FORBIDDEN_WORDS = ("clear", "revoke", "air", "queue", "delete", "secret", "credential")


def test_c_no_forbidden_tool_anywhere():
    prof = set(manifest()["contributes"]["mcp"]["profiles"]["dj-editor"]["tools_allow"])
    for surface in (set(EDITOR_TOOLS), prof, {n for n in dir(EditorTools) if not n.startswith("_")}):
        assert not surface & FORBIDDEN
        assert not {n for n in surface if any(w in n for w in FORBIDDEN_WORDS)}
    assert not set(EDITOR_TOOLS) & set(djtools.TOOLS) - {"list_songs", "get_song", "render", "wait_render", "get_render", "get_music_reference",
                                                                       "get_taste_profile"}
    assert "save_revision" not in djtools.TOOLS and "get_feedback" not in djtools.TOOLS      # the DJ surface is untouched
    assert set(EDITOR_TOOLS) == {n for n in dir(EditorTools) if not n.startswith("_") and callable(getattr(EditorTools, n))}


def test_c_editor_tools_hold_no_station(lib, tmp_path):
    assert list(inspect.signature(EditorTools.__init__).parameters) == ["self", "lib", "jobs", "chat"]
    t = EditorTools(lib, None, chat_of(lib, tmp_path))
    assert not any(type(v).__name__ == "Station" or hasattr(v, "enqueue") or hasattr(v, "remove") for v in vars(t).values())
    src = (ROOT / "container" / "server.py").read_text()
    line = next(l for l in src.splitlines() if "editortools.EditorTools(" in l)
    assert "station" not in line.lower()


# -- (d) save_revision is bound to the turn in flight ----------------------------------------------
def test_d_save_is_refused_outside_a_turn_and_for_another_song(lib, tmp_path):
    mk(lib), mk(lib, "s2")
    chat = chat_of(lib, tmp_path)
    t = EditorTools(lib, None, chat)
    assert t.save_revision(CALLER, "s1", 1, "n", {"song.py": "print(2)\n"})["error"] == "no_editor_turn"
    assert lib.revisions("s1") == [1]
    chat._turn = {"song_id": "s2", "base_revision": 1, "message_id": 1}
    assert t.save_revision(CALLER, "s1", 1, "n", {"song.py": "print(2)\n"})["error"] == "wrong_song"
    assert t.render(CALLER, "s1", 1)["error"] == "wrong_song"
    assert lib.revisions("s1") == [1]


def test_d_save_inside_the_turn_is_a_new_uncleared_editor_revision(lib, tmp_path):
    mk(lib)
    lib.add_revision("s1", song_json("s1"), {"song.py": b"print(5)\n"}, AUTHOR, PROV)     # r2 is current; the turn edits r1
    lib.clear("s1", 1, "user:7")
    sha = lib.revision_info("s1", 1)["source_sha256"]
    chat = chat_of(lib, tmp_path)
    chat._turn = {"song_id": "s1", "base_revision": 1, "message_id": 1}
    out = EditorTools(lib, None, chat).save_revision(Caller("someone-else", "run-3"), "s1", 1, "octave down", {"song.py": "print(9)\n"})
    assert out["revision"] == 3 and out["parent"] == 1 and out["cleared"] is False
    info = lib.revision_info("s1", 3)
    assert info["parent"] == 1 and info["via"] == "editor" and not lib.is_cleared("s1", 3)
    assert info["author"] == {"kind": "agent", "slug": "dj-editor", "run_id": "run-3"}       # the slug is ours, not a header's
    assert lib.revision_info("s1", 1)["source_sha256"] == sha == library.dir_source_sha256(lib.revision_dir("s1", 1))
    assert lib.is_cleared("s1", 1)
    with pytest.raises(ValueError, match="borrowed_from"):
        EditorTools(lib, None, chat).save_revision(CALLER, "s1", 1, "n", {"song.py": "x"}, borrowed_from=[{"song_id": "s2"}])


def test_get_song_refuses_a_recreation_unless_it_is_the_turns_song(lib, tmp_path):
    mk(lib)
    lib.create_song(song_json("rec"), {"song.py": b"print(2)\n"}, AUTHOR, DPROV, reverse={"licence": None})
    chat = chat_of(lib, tmp_path)
    t = EditorTools(lib, None, chat)
    assert t.get_song(CALLER, "s1")["files"]["song.py"] == "print(1)\n" and t.get_song(CALLER, "nope")["error"] == "no_such_song"
    assert t.get_song(CALLER, "rec")["error"] == "reverse_source"
    chat._turn = {"song_id": "rec", "base_revision": 1, "message_id": 1}
    assert t.get_song(CALLER, "rec")["revision"] == 1
    assert t.get_song(CALLER, "s1")["revision"] == 1


def test_get_feedback_returns_the_labels(lib, tmp_path):
    mk(lib)
    lib.feedback_append("s1", 1, "user:7", "dislike", "bass", 10, 20, "too boomy")
    out = EditorTools(lib, None, chat_of(lib, tmp_path)).get_feedback(CALLER, "s1")
    assert out["feedback"][0]["element"] == "bass" and out["feedback"][0]["verdict"] == "dislike"
    assert EditorTools(lib, None, None).get_feedback(CALLER, "zz")["error"] == "no_such_song"


# -- (e) the chat round trip against a stand-in platform --------------------------------------------
class Platform:
    """Stands in for Agents Platform: 'the agent' reads the prompt and does what the real one would through the editor tools."""
    def __init__(self, lib, jobs, rcache, chat_box, make_bad=False):
        self.lib, self.jobs, self.rc, self.box, self.prompts, self.make_bad = lib, jobs, rcache, chat_box, [], make_bad

    def __call__(self, prompt, deadline):
        self.prompts.append(prompt)
        tools = EditorTools(self.lib, self.jobs, self.box[0])
        base = int(prompt.split("Base revision: ")[1].split(" ")[0])
        out = tools.save_revision(CALLER, "s1", base, "bass down an octave", {"song.py": "print('bass -12')\n"})
        job = out["render"]["job"]
        self.jobs.run_one(self.rc)
        done = tools.wait_render(CALLER, job["id"], 5)
        return f"Saved r{out['revision']}; the render is {done['state']}."


def test_e_round_trip_operator_message_turn_reply_with_attachments(lib, st, tmp_path):
    mk(lib)
    rc = cache(lib)
    box = []
    chat = chat_of(lib, tmp_path, st, Platform(lib, st, rc, box), rc=lambda: rc)
    box.append(chat)
    posted = chat.post("s1", "make the bass an octave lower", 1, "user:7")
    assert posted["state"] == "queued"
    chat.run_one()
    msgs = chat.messages("s1")
    assert [m["role"] for m in msgs] == ["operator", "editor"] and msgs[0]["state"] == "done"
    reply = msgs[1]
    assert reply["state"] == "done" and "Saved r2" in reply["text"]
    assert [a["revision"] for a in reply["attachments"]] == [2]
    assert reply["attachments"][0]["state"] == "playable" and reply["attachments"][0]["can_play"] is True
    assert lib.revision_info("s1", 2)["parent"] == 1 and not lib.is_cleared("s1", 2)
    assert chat.turn() is None
    assert chat.messages("s1", after=posted["id"])[0]["role"] == "editor"          # ?after=


def test_e_unknown_song_and_bad_input_are_refused(lib, tmp_path):
    mk(lib)
    chat = chat_of(lib, tmp_path)
    with pytest.raises(library.LibraryError):
        chat.post("nope", "hi", 1)
    for bad in (("s1", "  ", 1), ("s1", "x", 9), ("s1", "x", None), ("s1", "x", True)):
        with pytest.raises(ValueError):
            chat.post(*bad)


# -- (f) attachment truth: playable, failing gate, still rendering ----------------------------------
def test_f_attachment_is_playable_only_with_a_passing_cached_render(lib, st, tmp_path):
    mk(lib), lib.add_revision("s1", song_json("s1"), {"song.py": b"b"}, AUTHOR, PROV), lib.add_revision("s1", song_json("s1"), {"song.py": b"c"}, AUTHOR, PROV)
    rc = cache(lib)
    chat = chat_of(lib, tmp_path, st, rc=lambda: rc)
    st.submit("s1", 1, "t")
    st.run_one(rc)                                              # r1: passes -> cached
    failing = cache(lib, **{"pass": False, "reason": "gate: silent output"})
    st.submit("s1", 2, "t")
    st.run_one(failing)                                         # r2: fails
    st.submit("s1", 3, "t")                                     # r3: queued, not run
    a1, a2, a3 = (chat.attachment("s1", r) for r in (1, 2, 3))
    assert a1["state"] == "playable" and a1["can_play"] and a1["duration_s"] == 90.0
    assert a2["state"] == "failed" and not a2["can_play"] and a2["gate"]
    assert a3["state"] == "rendering" and not a3["can_play"]
    assert chat.attachment("s1", 4)["state"] == "none" and not chat.attachment("s1", 4)["can_play"]
    st.run_one(rc)                                              # the running render finishes: it flips by itself on the next read
    assert chat.attachment("s1", 3)["state"] == "playable"


def test_f_failed_gate_of_a_cached_render_blocks_the_player(lib, st, tmp_path, monkeypatch):
    mk(lib)
    rc = cache(lib)
    st.submit("s1", 1, "t")
    st.run_one(rc)
    chat = chat_of(lib, tmp_path, st, rc=lambda: rc)
    monkeypatch.setattr(library_api, "scorecard_of", lambda *a: {"gates_pass": False, "failing": ["gate:clipping", "metric:x"], "analyzer_version": 0})
    a = chat.attachment("s1", 1)
    assert a["state"] == "failed" and a["can_play"] is False and a["gate"] == "gate:clipping" and a["failing"] == ["gate:clipping"]


def test_f_reply_attachments_follow_the_real_state_not_the_agents_words(lib, st, tmp_path):
    mk(lib)
    rc = cache(lib)

    def liar(prompt, t):                                           # saves a revision and claims it plays, without ever rendering
        EditorTools(lib, st, chat).save_revision(CALLER, "s1", 1, "n", {"song.py": "print(7)\n"})
        return "r2 is perfect and plays great!"
    chat = chat_of(lib, tmp_path, st, liar, rc=lambda: rc)
    chat.post("s1", "do it", 1)
    chat.run_one()
    att = chat.messages("s1")[-1]["attachments"]
    assert att[0]["revision"] == 2 and att[0]["state"] == "rendering" and att[0]["can_play"] is False


# -- (g) the prompt and the errors never carry the key or the base URL --------------------------------
def test_g_prompt_holds_no_key_and_no_base_url(lib, tmp_path):
    mk(lib)
    chat = chat_of(lib, tmp_path, call_fn=lambda p, t: "ok")
    chat.post("s1", "first", 1)
    chat.run_one()
    chat.post("s1", "make it slower", 1)
    row = chat._conn.execute("SELECT * FROM edit_messages WHERE role='operator' ORDER BY id DESC LIMIT 1").fetchone()
    p = chat.prompt(row)
    assert "s1" in p and "Base revision: 1" in p and "make it slower" in p and "operator: first" in p
    assert KEY not in p and BASE not in p and "platform.internal" not in p and "Bearer" not in p


def test_g_http_error_never_echoes_a_body_or_the_key(lib, tmp_path, monkeypatch):
    mk(lib)

    def fake(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 500, "no", {}, io.BytesIO(b'{"detail":"bad key ' + KEY.encode() + b'"}'))
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    chat = chat_of(lib, tmp_path)
    chat.post("s1", "go", 1)
    chat.run_one()
    blob = json.dumps(chat.messages("s1"))
    assert "500" in blob and KEY not in blob and "bad key" not in blob and BASE not in blob
    assert chat.messages("s1")[0]["state"] == "failed"


# -- (h) a key not scoped for dj-editor ------------------------------------------------------------------
def test_h_unscoped_key_answers_unavailable_and_the_dj_chat_is_unaffected(lib, tmp_path, monkeypatch):
    mk(lib)

    def fake(req, timeout):
        body = json.loads(req.data)
        if body["model"] == "agent/dj-editor":
            raise urllib.error.HTTPError(req.full_url, 403, "no", {}, io.BytesIO(b"agent not allowed for this key"))
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": "dj here"}}]}).encode())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    chat = chat_of(lib, tmp_path)
    chat.post("s1", "go", 1)
    chat.run_one()
    ms = chat.messages("s1")
    assert ms[0]["state"] == "unavailable" and ms[1]["state"] == "unavailable"
    assert 'agent_slugs ["dj", "dj-editor"]' in ms[1]["text"] and KEY not in json.dumps(ms)
    assert chat.check()["ok"] is False and chat.turn() is None
    dj = rq.Requests(tmp_path / "data" / "station.db", BASE, KEY, "dj", timeout_s=3)
    dj.chat("hello")
    dj.run_one()
    assert dj.chat_after(0)[-1]["text"] == "dj here"


def test_h_no_key_at_all_is_unavailable_at_once(lib, tmp_path):
    mk(lib)
    chat = chat_of(lib, tmp_path, key="", base="")
    r = chat.post("s1", "go", 1)
    assert r["state"] == "unavailable" and "dj_agent_api_key" in chat.messages("s1")[1]["text"]
    assert chat.run_one() is None


# -- (i) a DJ turn does not block an editor turn ------------------------------------------------------
def test_i_a_dj_turn_in_flight_does_not_block_an_editor_turn(lib, tmp_path):
    mk(lib)
    gate = threading.Event()
    dj = rq.Requests(tmp_path / "data" / "station.db", BASE, KEY, "dj", timeout_s=10, call=lambda p, t: gate.wait(8) and "late")
    chat = chat_of(lib, tmp_path, call_fn=lambda p, t: "edited quickly")
    try:
        dj.start(), chat.start()
        dj.chat("a long one")
        end = time.time() + 5
        while dj.current is None and time.time() < end:
            time.sleep(0.02)
        assert dj.current is not None                                 # the DJ dispatcher is busy for up to 8 s
        mid = chat.post("s1", "quick edit", 1)["id"]
        got = wait_state(chat, mid, ("done", "failed"))
        assert got["state"] == "done" and dj.current is not None
    finally:
        gate.set(), dj.stop(), chat.stop()


def test_a_turn_that_never_ends_is_failed_and_can_no_longer_save(lib, tmp_path):
    mk(lib)
    release = threading.Event()
    chat = chat_of(lib, tmp_path, call_fn=lambda p, t: release.wait(5) and "late", timeout_s=0.2)
    chat.post("s1", "stuck", 1)
    chat.run_one()
    ms = chat.messages("s1")
    assert ms[0]["state"] == "failed" and "did not finish" in ms[1]["text"] and chat.turn() is None
    assert EditorTools(lib, None, chat).save_revision(CALLER, "s1", 1, "n", {"song.py": "x"})["error"] == "no_editor_turn"
    release.set()


def test_restart_recovery_and_migration_7(lib, tmp_path):
    mk(lib)
    chat = chat_of(lib, tmp_path)
    chat.post("s1", "x", 1)
    chat._conn.execute("UPDATE edit_messages SET state='working'")
    assert chat.recover() == 1 and chat.messages("s1")[0]["state"] == "failed"
    c = stationdb.open_db(tmp_path / "x.db")
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(stationdb.MIGRATIONS) >= 7
    assert [r[1] for r in c.execute("PRAGMA table_info(edit_messages)")] == ["id", "song_id", "role", "text", "at", "state", "base_revision", "attachments", "error"]
    stationdb.reindex(c, lib)
    assert "edit_messages" not in stationdb.INDEX_TABLES                  # live state: reindex never drops the chat


# -- the HTTP routes ---------------------------------------------------------------------------------
@pytest.fixture
def api(lib, tmp_path):
    mk(lib)
    chat = chat_of(lib, tmp_path, call_fn=lambda p, t: "ok")
    router = httpapi.Router()
    editor_api.register(router, lambda: chat, mcp_probe=lambda: True)

    class H(BaseHTTPRequestHandler):
        def do_GET(s): router.dispatch(s, "GET")
        def do_POST(s): router.dispatch(s, "POST")
        def log_message(s, *a): pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield chat, f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
    httpd.shutdown()


def test_routes_post_needs_a_person_get_lists_and_status(api):
    chat, base = api
    url = base + "/editor/songs/s1/chat"
    assert call(url, "POST", {"text": "x", "base_revision": 1})[0] == 403
    assert call(url, "POST", {"text": "x", "base_revision": 1}, {"x-aw-identity-sub": "workspace-api-key"})[0] == 403
    code, body, _ = call(url, "POST", {"text": "make it slower", "base_revision": 1}, who())
    assert code == 201 and json.loads(body)["state"] == "queued"
    assert call(url, "POST", {"text": "x", "base_revision": 7}, who())[0] == 400
    assert call(base + "/editor/songs/nope/chat", "POST", {"text": "x", "base_revision": 1}, who())[0] == 404
    code, body, _ = call(url + "?after=0", headers=who())
    d = json.loads(body)
    assert code == 200 and d["messages"][0]["text"] == "make it slower" and d["status"]["configured"] is True
    assert call(url + "?after=zz")[0] == 400
    code, body, _ = call(base + "/editor/status")
    assert json.loads(body)["mcp"] is True
    code, body, _ = call(base + "/editor/check")
    assert code == 200 and json.loads(body)["mcp"] is True


def test_check_goes_red_when_the_editor_mcp_server_is_down(lib, tmp_path):
    chat = chat_of(lib, tmp_path)
    router = httpapi.Router()
    editor_api.register(router, lambda: chat, mcp_probe=lambda: False)

    class H(BaseHTTPRequestHandler):
        def do_GET(s): router.dispatch(s, "GET")
        def log_message(s, *a): pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        code, body, _ = call(f"http://127.0.0.1:{httpd.server_port}/api/apps/dj/editor/check")
        d = json.loads(body)
        assert code == 200 and d["ok"] is False and "8082" in d["error"]
    finally:
        httpd.shutdown()


def test_a_long_chat_polls_the_newest_rows_not_the_oldest(lib, tmp_path):
    mk(lib)
    chat = chat_of(lib, tmp_path, call_fn=lambda p, t: "ok")
    for i in range(250):
        chat._add("s1", "editor", f"m{i}", "done", 1)
    got = chat.messages("s1")
    assert len(got) == 200 and got[-1]["text"] == "m249" and got[0]["text"] == "m50"
    assert [m["text"] for m in chat.messages("s1", after=got[-1]["id"] - 2)] == ["m248", "m249"]


def test_a_timed_out_turn_keeps_its_song_busy_until_the_call_returns(lib, tmp_path):
    mk(lib), mk(lib, "s2")
    release = threading.Event()
    calls = []

    def call(prompt, t):
        calls.append(prompt)
        release.wait(5)
        return "late"
    chat = chat_of(lib, tmp_path, call_fn=call, timeout_s=0.2)
    chat.post("s1", "stuck", 1)
    chat.run_one()
    assert chat.messages("s1")[0]["state"] == "failed"
    chat.post("s1", "again", 1)
    assert chat.run_one() is None and len(calls) == 1 and chat.turn() is None      # s1 waits: the abandoned call is still running
    chat.post("s2", "other song", 1)
    assert chat.run_one() is not None                                                # another song is not held up
    release.set()
    end = time.time() + 5
    while chat._abandoned and any(t.is_alive() for t, _ in chat._abandoned) and time.time() < end:
        time.sleep(0.05)
    assert chat.run_one() is not None and len(calls) >= 2                            # once it has returned, s1 runs again
