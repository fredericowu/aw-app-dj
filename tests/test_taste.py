"""Agents FM 3/3: the read-only taste profile (dj/taste.py, GET /library/taste, get_taste_profile on the DJ and the editor)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from dj import djtools, editortools, httpapi, library_api, taste
from dj.djtools import Caller, DjTools
from dj.editortools import EditorTools
from tests.conftest import AUTHOR, PROV, song_json
from tests.test_library_api import call, who

CALLER = Caller("dj", "run-1")


def mk(lib, sid, engine="python", revisions=1):
    lib.create_song(song_json(sid, engine=engine), {"song.py": b"print(1)\n"}, AUTHOR, PROV, note="n")
    for i in range(revisions - 1):
        lib.add_revision(sid, {"song.py": f"print({i + 2})\n".encode()}, AUTHOR, PROV, note="n") if hasattr(lib, "add_revision") else None


def vote(lib, sid, who_, stars=None, verdict=None, rev=1, element=None):
    if stars is not None:
        lib.rate(sid, rev, who_, stars)
    if verdict:
        return lib.feedback_append(sid, rev, who_, verdict, element)


def scored(lib, sid, bpm, key, rev=1):
    lib.record_render(sid, rev, "fp", {"rendered_at": "2026-01-01T00:00:00Z",
                                       "scorecard": {"style": {"tempo": {"measured_bpm": bpm}, "key": {"measured": key}}}})


def test_thin_data_says_not_enough(lib):
    mk(lib, "a")
    for i in range(taste.MIN_VOTES - 1):
        vote(lib, "a", f"user:{i}", stars=5)
    out = taste.profile(lib)
    assert out == {"enough": False, "message": taste.NOT_ENOUGH, "votes": taste.MIN_VOTES - 1, "min_votes": taste.MIN_VOTES}


def test_neutral_votes_alone_are_not_enough(lib):
    mk(lib, "a")
    for i in range(taste.MIN_VOTES + 3):
        vote(lib, "a", f"user:{i}", stars=3)
    out = taste.profile(lib)
    assert out["enough"] is False and out["votes"] == 0 and out["message"] == taste.NOT_ENOUGH


def test_aggregates_by_engine_tempo_key_and_element(lib):
    mk(lib, "a", "python"), mk(lib, "b", "csound")
    scored(lib, "a", 124.0, "A minor")
    scored(lib, "b", 95.0, "C major")
    for i in range(3):
        vote(lib, "a", f"user:{i}", stars=5)
    vote(lib, "a", "user:9", verdict="like", element="Bass")
    vote(lib, "b", "user:1", stars=1)
    vote(lib, "b", "user:2", verdict="dislike")
    out = taste.profile(lib)
    assert out["enough"] and out["votes"] == 5 and out["liked"] == 3 and out["disliked"] == 2
    eng = {r["value"]: r for r in out["engine"]}
    assert eng["python"]["liked"] == 3 and eng["csound"]["disliked"] == 2
    assert {r["value"] for r in out["tempo"]} == {"110-129 BPM", "90-109 BPM"}
    assert {r["value"]: r["liked"] for r in out["key"]}["A minor"] == 3
    assert out["element"] == [{"value": "bass", "liked": 1, "disliked": 0, "neutral": 0, "votes": 1}]


def test_one_vote_per_person_label_beats_stars_and_retraction_nets_out(lib):
    mk(lib, "a")
    vote(lib, "a", "user:1", stars=5, verdict="dislike")           # label wins: one vote, a dislike
    for i in range(2, 6):
        vote(lib, "a", f"user:{i}", stars=3)
    for i in range(10, 14):
        vote(lib, "a", f"user:{i}", stars=5)
    first = vote(lib, "a", "user:6", verdict="like")
    lib.feedback_retract("a", first["id"], "user:6")               # retracted: not a vote
    out = taste.profile(lib)
    assert out["votes"] == 9 and out["disliked"] == 1 and out["liked"] == 4 and out["neutral"] == 4


def test_no_identity_notes_titles_and_reverse_or_deleted_songs(lib):
    mk(lib, "a"), mk(lib, "gone")
    lib.create_song(song_json("rv"), {"song.py": b"print(1)\n"}, AUTHOR, {**PROV, "kind": "adapted"}, note="n", reverse={"licence": "CC0-1.0"})
    assert lib.meta("rv")["reverse"] is not None
    for sid in ("a", "rv", "gone"):
        for i in range(5 if sid == "a" else 3):
            vote(lib, sid, f"user:secret{i}", stars=5)
    lib.feedback_append("a", 1, "user:secret0", "like", "pad", note="private words")
    lib.soft_delete("gone", "user:1")
    assert taste.profile(lib)["enough"]
    blob = json.dumps(taste.profile(lib))
    for leaked in ("secret", "private words", "user:", '"a"', "rv", "gone"):
        assert leaked not in blob.replace('"enough"', "")
    assert taste.profile(lib)["votes"] == 5                 # only "a": the re-creation and the deleted song do not count


def test_tool_is_read_only_and_on_both_surfaces(lib, tmp_path):
    assert "get_taste_profile" in djtools.TOOLS and "get_taste_profile" in editortools.EDITOR_TOOLS
    mk(lib, "a")
    before = sorted(p.name for p in lib.root.rglob("*") if p.is_file())
    for t in (DjTools(lib, None, None, None), EditorTools(lib, None, None)):
        assert t.get_taste_profile(CALLER)["enough"] is False
    assert before == sorted(p.name for p in lib.root.rglob("*") if p.is_file())


@pytest.fixture
def http(lib):
    router = httpapi.Router()
    library_api.register(router, lambda: lib, lambda: None, lambda: None)

    class H(BaseHTTPRequestHandler):
        def do_GET(s): router.dispatch(s, "GET")
        def log_message(s, *a): pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/api/apps/dj"
    httpd.shutdown()


def test_route_needs_a_signed_in_person(http):
    assert call(http + "/library/taste")[0] == 403
    code, body, _ = call(http + "/library/taste", headers=who("7"))
    assert code == 200 and json.loads(body)["enough"] is False
