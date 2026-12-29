"""Song editor P1 (card 4445bf3b): save-as-new-revision, the HTTP routes, auto-clear exclusion and the feedback dataset."""
import hashlib
import json

import pytest

from dj import autoclear, edits, library
from dj.reverse.jobs import TRIPWIRE
from tests.conftest import AUTHOR, PROV, song_json
from tests.test_autoclear import DPROV, DJ, cache, on, render, st  # noqa: F401  (st is a fixture)
from tests.test_library_api import call, env, who  # noqa: F401  (env is a fixture)

PERSON = {"kind": "operator", "id": "user:7"}


def tree(lib, sid, rev):
    d = lib.revision_dir(sid, rev)
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file() and p.name != "renders.json"}


def mk(lib, sid="s1", engine="python", files=None, **kw):
    files = files or {"song.py": b"print(1)\n", "blob.bin": b"\x00\xff\xfe" * 100}
    lib.create_song(song_json(sid, engine=engine, **kw), files, AUTHOR, {**PROV, "declared": ["kind", "licence"]})


def test_save_makes_revision_parented_on_edited_not_latest_and_keeps_the_rest(lib):
    mk(lib)
    lib.add_revision("s1", song_json("s1"), {"song.py": b"print(2)\n"}, AUTHOR, PROV)       # r2 is the latest
    lib.clear("s1", 1, "user:7")
    before = tree(lib, "s1", 1)
    sha = lib.revision_info("s1", 1)["source_sha256"]
    out = edits.save_edit(lib, None, "s1", 1, {"song.py": "print(3)\n"}, None, None, None, None, "tweak", PERSON)
    assert out["revision"] == 3 and out["parent"] == 1 and out["cleared"] is False
    info = lib.revision_info("s1", 3)
    assert info["parent"] == 1 and info["via"] == "editor" and info["author"] == PERSON and info["note"] == "tweak"
    new = tree(lib, "s1", 3)
    assert new["blob.bin"] == before["blob.bin"] and new["song.py"] == b"print(3)\n"      # unsent binary file identical
    assert tree(lib, "s1", 1) == before and lib.revision_info("s1", 1)["source_sha256"] == sha
    assert library.dir_source_sha256(lib.revision_dir("s1", 1)) == sha
    assert lib.is_cleared("s1", 1) and not lib.is_cleared("s1", 3)
    assert lib.revision_info("s1", 3)["provenance"] == lib.revision_info("s1", 1)["provenance"]     # from the parent
    assert lib.meta("s1")["current_revision"] == 3


def test_inherits_params_seed_from_parent_not_current(lib):
    mk(lib, params={"x": 1}, seed=11)
    lib.add_revision("s1", song_json("s1", params={"x": 2}, seed=22), {"song.py": b"b"}, AUTHOR, PROV, params={"x": 2}, seed=22)
    edits.save_edit(lib, None, "s1", 1, {"song.py": "c"}, None, None, None, None, "", PERSON)
    info = lib.revision_info("s1", 3)
    assert info["params"] == {"x": 1} and info["seed"] == 11


def test_identical_save_remove_and_bad_input_are_refused(lib):
    mk(lib)
    with pytest.raises(ValueError, match="nothing changed"):
        edits.save_edit(lib, None, "s1", 1, {"song.py": "print(1)\n"}, None, None, None, None, "", PERSON)
    edits.save_edit(lib, None, "s1", 1, None, ["blob.bin"], None, None, None, "", PERSON)
    assert "blob.bin" not in tree(lib, "s1", 2)
    for bad in ({"../x": "a"}, {"song.json": "{}"}, {"revision.json": "{}"}):
        with pytest.raises(ValueError):
            edits.save_edit(lib, None, "s1", 1, bad, None, None, None, None, "", PERSON)
    with pytest.raises(ValueError):
        edits.save_edit(lib, None, "s1", 1, None, ["nope.py"], None, None, None, "", PERSON)
    with pytest.raises(ValueError):                    # the entry file cannot be removed
        edits.save_edit(lib, None, "s1", 1, None, ["song.py"], None, None, None, "", PERSON)
    with pytest.raises(ValueError, match="borrowed_from"):
        edits.save_edit(lib, None, "s1", 1, {"song.py": "z"}, None, None, None, None, "", PERSON, borrowed_from=[{"song_id": "x"}])
    with pytest.raises(library.LibraryError):
        edits.save_edit(lib, None, "s1", 9, {"song.py": "z"}, None, None, None, None, "", PERSON)
    assert lib.all_revisions("s1") == [1, 2]


@pytest.mark.parametrize("engine,entry,fname", [("csound", "song.csd", "song.csd"), ("python", "song.py", "song.py"),
                                                ("strudel", "song.js", "song.js"), ("scsynth", "song.py", "song.py"),
                                                ("sonicpi", "song.rb", "song.rb")])
def test_every_source_engine_is_editable_and_strudel_sonicpi_keep_seconds(lib, engine, entry, fname):
    params = {"seconds": 90} if engine in ("strudel", "sonicpi") else {}
    mk(lib, "e1", engine=engine, entry=entry, files={fname: b"v1"}, params=params)
    edits.save_edit(lib, None, "e1", 1, {fname: "v2"}, None, {"other": 1}, None, "New title", "", PERSON)
    assert tree(lib, "e1", 2)[fname] == b"v2" and lib.meta("e1")["title"] == "New title"
    got = lib.revision_info("e1", 2)["params"]
    assert got.get("seconds") == params.get("seconds") and got["other"] == 1


def test_tool_song_edit_changes_params_and_keeps_pins(lib):
    lib.create_tool("t1", "T", b"def make(ctx):\n    pass\n", AUTHOR)
    lib.create_tool_song({"id": "ts", "title": "TS", "seed": 3}, {"id": "t1", "revision": 1}, [], {"k": 1}, AUTHOR, PROV)
    out = edits.save_edit(lib, None, "ts", 1, None, None, {"k": 2}, None, None, "", PERSON)
    doc = json.loads((lib.revision_dir("ts", out["revision"]) / "song.json").read_text())
    assert doc["engine"] == "tool" and doc["params"] == {"k": 2} and doc["tool"]["id"] == "t1"
    assert lib.revision_info("ts", 2)["parent"] == 1 and lib.revision_info("ts", 2)["via"] == "editor"
    with pytest.raises(ValueError):
        edits.save_edit(lib, None, "ts", 1, {"song.py": "x"}, None, None, None, None, "", PERSON)


def test_tripwire_marker_cannot_be_saved_into_a_normal_song(lib):
    mk(lib)
    with pytest.raises(ValueError, match="re-creation"):
        edits.save_edit(lib, None, "s1", 1, {"song.py": f"# {TRIPWIRE}\nprint(1)\n"}, None, None, None, None, "", PERSON)
    assert lib.all_revisions("s1") == [1]


# -- HTTP ------------------------------------------------------------------------------------------------------
def test_http_save_needs_a_person_and_returns_the_new_revision(env):
    lib, rc, base = env
    url = base + "/library/songs/a/revisions"
    body = {"parent": 1, "files": {"song.py": "print('edited')\n"}, "note": "n"}
    assert call(url, "POST", body)[0] == 403
    assert call(url, "POST", body, who("workspace-api-key"))[0] == 403
    assert call(url, "POST", body, who("unknown"))[0] == 403
    assert lib.all_revisions("a") == [1]
    code, raw, _ = call(url, "POST", body, who("7"))
    out = json.loads(raw)
    assert code == 201 and out["revision"] == 2 and out["parent"] == 1 and out["cleared"] is False
    assert lib.revision_info("a", 2)["author"] == {"kind": "operator", "id": "user:7"}
    assert tree(lib, "a", 2)["blob.bin"] == b"\xff\xfe\x00"
    assert call(url, "POST", {"parent": 1}, who("7"))[0] == 400                    # nothing changed
    assert call(url, "POST", {"parent": "1", "files": {}}, who("7"))[0] == 400
    assert call(url, "POST", {"parent": 8, "files": {"song.py": "q"}}, who("7"))[0] == 404
    assert call(base + "/library/songs/zz/revisions", "POST", {"parent": 1, "files": {"song.py": "q"}}, who("7"))[0] == 404
    big = {"parent": 1, "files": {"song.py": "x" * 200_000, "b.py": "y" * 200_000}}      # over the old 64 KB default, within 1 MB
    assert call(url, "POST", big, who("7"))[0] == 201


def test_http_feedback_dataset_both_formats_and_retraction(env):
    lib, rc, base = env
    fb = base + "/library/songs/a/revisions/1/feedback"
    assert call(fb, "POST", {"verdict": "like"})[0] == 403
    assert call(fb, "POST", {"verdict": "like"}, who("workspace-api-key"))[0] == 403
    assert call(base + "/library/feedback")[0] == 403
    assert call(fb, "POST", {"verdict": "meh"}, who("7"))[0] == 400
    assert call(fb, "POST", {"verdict": "like", "element": "x" * 61}, who("7"))[0] == 400
    assert call(fb, "POST", {"verdict": "like", "note": "n" * 301}, who("7"))[0] == 400
    assert call(fb, "POST", {"verdict": "like", "t_start_s": 1}, who("7"))[0] == 400            # a range needs an element
    assert call(base + "/library/songs/a/revisions/9/feedback", "POST", {"verdict": "like"}, who("7"))[0] == 404
    c1 = json.loads(call(fb, "POST", {"verdict": "like"}, who("7"))[1])["feedback"]
    c2 = json.loads(call(fb, "POST", {"verdict": "dislike", "element": "bass", "t_start_s": 4, "t_end_s": 12.5, "note": "muddy"}, who("7"))[1])["feedback"]
    assert c1["scope"] == "revision" and c2["scope"] == "element" and c2["element"] == "bass" and c2["t_end_s"] == 12.5
    sha = lib.revision_info("a", 1)["source_sha256"]
    for c in (c1, c2):
        assert c["by"] == "user:7" and c["song_id"] == "a" and c["revision"] == 1 and c["source_sha256"] == sha and c["at"] and c["action"] == "label"
    rev = base + "/library/songs/a/revisions/1"                                                   # the Radio panel reads "me" from here
    assert json.loads(call(rev, headers=who("7"))[1])["me"] == "user:7"
    assert json.loads(call(rev, headers=who("workspace-api-key"))[1])["me"] is None
    assert call(fb, "POST", {"retract": c2["id"]}, who("8"))[0] == 400                          # not yours
    code, raw, _ = call(fb, "POST", {"retract": c2["id"]}, who("7"))
    ret = json.loads(raw)["feedback"]
    assert code == 201 and ret["action"] == "retract" and ret["ref"] == c2["id"]
    assert call(fb, "POST", {"retract": c2["id"]}, who("7"))[0] == 400                          # already
    rows = json.loads(call(base + "/library/feedback?song_id=a", headers=who("7"))[1])["feedback"]
    assert [r["id"] for r in rows] == [c1["id"], c2["id"], ret["id"]] or {r["id"] for r in rows} == {c1["id"], c2["id"], ret["id"]}
    assert any(r["id"] == c2["id"] and r["action"] == "label" for r in rows)                    # the original line stays
    code, raw, hdr = call(base + "/library/feedback?format=jsonl", headers=who("7"))
    lines = [json.loads(l) for l in raw.decode().splitlines()]
    assert code == 200 and "ndjson" in hdr["Content-Type"] and len(lines) == 3
    assert json.loads(call(base + "/library/feedback?since=2999-01-01T00:00:00Z", headers=who("7"))[1])["feedback"] == []
    assert call(base + "/library/feedback?format=csv", headers=who("7"))[0] == 400
    assert call(base + "/library/feedback?song_id=nope", headers=who("7"))[0] == 404
    d = json.loads(call(base + "/library/songs/a/revisions/1")[1])
    assert len(d["feedback"]) == 3 and d["parent"] is None
    # append-only on disk
    assert len((lib.song_dir("a") / "feedback.jsonl").read_text().splitlines()) == 3


# -- auto-clear -----------------------------------------------------------------------------------------------
def test_editor_revision_is_never_auto_cleared_even_with_scope_all(lib, st):
    on(lib, "all")
    lib.create_song(song_json("s1"), {"song.py": b"a"}, DJ, DPROV)
    assert render(lib, st, "s1")["state"] == "done" and lib.is_cleared("s1", 1)         # the DJ's own revision does clear
    out = edits.save_edit(lib, None, "s1", 1, {"song.py": "b"}, None, None, None, None, "", PERSON)
    assert render(lib, st, "s1", out["revision"])["state"] == "done"
    assert not lib.is_cleared("s1", 2) and lib.is_cleared("s1", 1)
    rc = cache(lib)
    v = autoclear.evaluate(lib, rc, "s1", 2, autoclear.settings(lib), verify_audio=False)
    assert v["eligible"] is False and "made in the editor" in v["reason"]
