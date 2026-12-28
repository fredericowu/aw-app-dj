import io
import json
import shutil
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from dj import firstboot, library
from tests.conftest import IMAGE_ID, FakeRender, git

ROOT = Path(__file__).resolve().parent.parent


def test_first_boot_imports_five_uncleared_seeds_then_renders_nothing(tmp_path):
    fr = FakeRender()
    doc = firstboot.run(ROOT / "songs", tmp_path / "nobaked", tmp_path, Path("/x"), render_fn=fr, image_id=IMAGE_ID)
    assert doc["state"] == "complete" and fr.calls == 5 and all(r["status"] == "ok" for r in doc["engines"])
    lib = library.Library(tmp_path)
    assert lib.song_ids() == sorted(p.name for p in (ROOT / "songs").iterdir() if p.is_dir())
    for sid in lib.song_ids():
        assert lib.revisions(sid) == [1] and not lib.is_cleared(sid, 1)
    assert firstboot.check(tmp_path)["ok"]
    doc2 = firstboot.run(ROOT / "songs", tmp_path / "nobaked", tmp_path, Path("/x"), render_fn=fr, image_id=IMAGE_ID)
    assert fr.calls == 5 and all(r["cache"] == "hit" for r in doc2["engines"])        # a warm cache renders nothing


def test_baked_master_only_for_an_unchanged_seed(tmp_path):
    baked = tmp_path / "baked" / "glass-tide"
    baked.mkdir(parents=True)
    (baked / "glass-tide.wav").write_bytes(b"w")
    bad = FakeRender(ok=False)
    doc = firstboot.run(ROOT / "songs", tmp_path / "baked", tmp_path / "d", Path("/x"), render_fn=bad, image_id=IMAGE_ID)
    by = {r["song_id"]: r for r in doc["engines"]}
    assert by["glass-tide"]["playable"] == "baked" and by["copper-wire"]["playable"] == "none"
    lib = library.Library(tmp_path / "d")
    lib.add_revision("glass-tide", json.loads((ROOT / "songs/glass-tide/song.json").read_text()) | {"title": "v2"},
                     {"glass-tide.js": b"// new"}, {"kind": "agent", "slug": "x"}, {"kind": "original"})
    doc = firstboot.run(ROOT / "songs", tmp_path / "baked", tmp_path / "d", Path("/x"), render_fn=bad, image_id=IMAGE_ID)
    assert {r["song_id"]: r for r in doc["engines"]}["glass-tide"]["playable"] == "none"      # revision 2 is not the baked master


@pytest.fixture
def server(tmp_path, bare):
    from container import server as srv
    srv.init_state(tmp_path / "d", str(bare), "main")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield srv, f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def call(url, method="GET", body=None):
    req = urllib.request.Request(url, data=body, method=method)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_sandbox_check_route(server, monkeypatch):
    srv, base = server
    code, body = call(base + "/sandbox/check")
    assert code == 200 and json.loads(body)["ok"] is True and "limits" in json.loads(body)
    monkeypatch.setenv("DJ_SANDBOX", "on")
    monkeypatch.setattr("dj.sandbox._bwrap_path", lambda: None)
    d = json.loads(call(base + "/api/apps/dj/sandbox/check")[1])
    assert d["ok"] is False and "bubblewrap" in d["detail"]


def test_routes(server, bare):
    srv, base = server
    for pre in ("", "/api/apps/dj"):
        assert call(base + pre + "/library/status")[0] == 200
        st = json.loads(call(base + pre + "/mirror/status")[1])
        assert st["state"] == "no_secret" and not st["ok"] and st["armed"] is False
    assert call(base + "/mirror/credential")[0] == 404                       # no GET counterpart
    assert call(base + "/mirror/credential", "POST", b"x" * 5000)[0] == 413
    code, body = call(base + "/api/apps/dj/mirror/credential", "POST", b"SECRETTOKEN\n")
    assert (code, body) == (204, b"")
    assert srv.STATE["mirror"].armed
    code, body = call(base + "/mirror/sync", "POST")
    st = json.loads(body)
    assert code == 200 and st["state"] == "ok" and b"SECRETTOKEN" not in body
    assert b"SECRETTOKEN" not in call(base + "/mirror/status")[1]
    assert call(base + "/nope", "POST")[0] == 404


def test_manifest_paths_are_guarded_not_public():
    m = json.loads((ROOT / "aw-app.json").read_text())
    assert "routes:public" not in m["permissions"]
    assert all("public_paths" not in r for r in m["contributes"]["routes"])
    assert [d["route"] for d in m["contributes"]["doctor"]] == ["/engines/check", "/mirror/status", "/sandbox/check", "/station/check", "/dj/check", "/editor/check"]
    assert m["runtime"]["env"]["DJ_MIRROR_REMOTE"] == "${config.mirror_remote_url}"
    assert m["config_schema"]["properties"]["mirror_remote_url"]["default"] == ""
    assert not any("token" in k or "secret" in k for k in m["config_schema"]["properties"])


def test_manifest_exposes_only_now_playing_to_core_loopback():
    m = json.loads((ROOT / "aw-app.json").read_text())
    assert "routes:local" in m["permissions"]
    routes = m["contributes"]["routes"]
    assert [r["prefix"] for r in routes] == ["/api/apps/dj"]
    assert routes[0]["local_paths"] == ["/now-playing"]
