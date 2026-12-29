"""Song editor P3 (card 4445bf3b): borrowing with provenance, the re-creation source refusal, dead sources, helper paths."""
import pytest

from dj import autoclear, edits, library
from tests.conftest import AUTHOR, PROV, song_json
from tests.test_autoclear import DPROV, DJ, cache, on, render, st  # noqa: F401  (st is a fixture)
from tests.test_song_editor import PERSON, mk, tree

FREE = {**PROV, "declared": ["kind", "licence"]}
NOTFREE = {"kind": "adapted", "source_url": None, "licence": None, "notes": "", "declared": []}


def src(lib, sid, prov=FREE, code=b"x\n"):
    lib.create_song(song_json(sid), {"song.py": code}, AUTHOR, prov)


def b(sid, rev=1, el="bass"):
    return {"song_id": sid, "revision": rev, "element": el}


def save(lib, borrowed=None, files=None, sid="t", parent=1, **kw):
    return edits.save_edit(lib, None, sid, parent, files if files is not None else {"song.py": "mix\n"}, None,
                           kw.get("params"), None, None, "borrow", PERSON, borrowed)


def test_borrow_from_two_songs_pins_each_and_leaves_sources_untouched(lib):
    src(lib, "t"), src(lib, "a", code=b"A\n"), src(lib, "c", code=b"C\n")
    snap = {s: (tree(lib, s, 1), lib.revision_info(s, 1)["source_sha256"]) for s in ("a", "c")}
    out = save(lib, [b("a", 1, "bass"), b("c", 1, "drums")])
    pins = lib.revision_info("t", out["revision"])["provenance"]["borrowed_from"]
    assert [(p["song_id"], p["revision"], p["element"], p["source_sha256"]) for p in pins] == [
        ("a", 1, "bass", snap["a"][1]), ("c", 1, "drums", snap["c"][1])]
    for s in ("a", "c"):
        assert tree(lib, s, 1) == snap[s][0] and library.dir_source_sha256(lib.revision_dir(s, 1)) == snap[s][1]
        assert lib.meta(s).get("reverse") is None and lib.revisions(s) == [1]


def test_provenance_downgrades_with_one_non_free_source_and_is_kept_when_all_free(lib):
    src(lib, "t"), src(lib, "a"), src(lib, "n", prov=NOTFREE)
    ok = lib.revision_info("t", save(lib, [b("a")])["revision"])["provenance"]
    assert ok["kind"] == "original" and ok["declared"] == ["kind", "licence"]
    bad = lib.revision_info("t", save(lib, [b("a"), b("n")], files={"song.py": "mix2\n"})["revision"])["provenance"]
    assert bad["kind"] == "adapted" and bad["declared"] == []
    cc0 = {"kind": "adapted", "licence": "CC0-1.0", "declared": ["licence"], "source_url": None, "notes": ""}
    src(lib, "z", prov=cc0)
    assert lib.revision_info("t", save(lib, [b("z")], files={"song.py": "m3\n"})["revision"])["provenance"]["kind"] == "original"


def test_borrowing_never_improves_an_adapted_parent(lib):
    src(lib, "t", prov=NOTFREE), src(lib, "a")
    p = lib.revision_info("t", save(lib, [b("a")])["revision"])["provenance"]
    assert p["kind"] == "adapted" and p["declared"] == []


def test_reverse_source_refused_but_editing_the_recreation_itself_works(lib):
    src(lib, "t")
    lib.create_song(song_json("r"), {"song.py": b"r"}, DJ, DPROV, reverse={"licence": None, "source": "x.wav"})
    with pytest.raises(ValueError, match="reverse_source"):
        save(lib, [b("r")])
    assert lib.revisions("t") == [1]
    out = save(lib, [b("r")], sid="r")                     # the re-creation song itself: allowed
    assert lib.meta("r")["reverse"] is not None and out["revision"] == 2
    assert lib.meta("t").get("reverse") is None            # the marker is never copied onto another song


def test_tripwire_still_runs_on_pasted_code(lib):
    from dj.reverse.jobs import TRIPWIRE
    src(lib, "t"), src(lib, "a")
    with pytest.raises(ValueError, match="re-creation"):
        save(lib, [b("a")], files={"song.py": f"# {TRIPWIRE}\n"})


def test_dead_or_missing_sources_refused(lib):
    src(lib, "t"), src(lib, "a")
    lib.add_revision("a", song_json("a"), {"song.py": b"2"}, AUTHOR, PROV)
    for bad in (b("nope"), b("a", 9), b("a", 0)):
        with pytest.raises(library.LibraryError):
            save(lib, [bad])
    lib.soft_delete_revision("a", 1, "user:7")
    with pytest.raises(library.LibraryError):
        save(lib, [b("a", 1)])
    lib.soft_delete("a", "user:7")
    with pytest.raises(library.LibraryError):
        save(lib, [b("a", 2)])
    for malformed in ("x", [1], [{"song_id": "a"}], [{"song_id": "a", "revision": True, "element": "x"}],
                      [{"song_id": "a", "revision": 1, "element": " "}], [b("a")] * 9):
        with pytest.raises(ValueError):
            save(lib, malformed)
    assert lib.revisions("t") == [1]


@pytest.mark.parametrize("kind", ["key", "tempo", "section", "variation", "layer", "borrow"])
def test_every_helper_path_is_a_new_uncleared_editor_revision(lib, st, kind):
    on(lib, "all")
    lib.create_song(song_json("t"), {"song.py": b"a", "bass.py": b"b"}, DJ, DPROV)
    src(lib, "a")
    assert render(lib, st, "t")["state"] == "done" and lib.is_cleared("t", 1)
    kw = {"key": dict(files={"song.py": "k"}, params={"a": 1, "key": "D"}), "tempo": dict(files={"song.py": "t"}, params={"a": 1, "bpm": 90}),
          "section": dict(files={"song.py": "s", "bridge.py": "x"}), "variation": dict(files={"song.py": "v"}),
          "layer": dict(files={"bass.py": "new"}), "borrow": dict(files={"song.py": "bb"}, borrowed=[b("a")])}[kind]
    out = save(lib, **kw)
    info = lib.revision_info("t", out["revision"])
    assert info["parent"] == 1 and info["via"] == "editor" and not lib.is_cleared("t", out["revision"])
    assert render(lib, st, "t", out["revision"])["state"] == "done"
    assert not lib.is_cleared("t", out["revision"])
    v = autoclear.evaluate(lib, cache(lib), "t", out["revision"], autoclear.settings(lib), verify_audio=False)
    assert v["eligible"] is False and "made in the editor" in v["reason"]


def test_history_api_row_carries_borrowed_from(lib):
    from dj import library_api
    src(lib, "t"), src(lib, "a")
    out = save(lib, [b("a", 1, "bass")])
    assert lib.revision_info("t", out["revision"])["provenance"]["borrowed_from"][0]["element"] == "bass"
    assert "borrowed_from" in open(library_api.__file__).read()
