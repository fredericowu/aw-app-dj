"""The re-creation gate (card 4415bf3b, slice 1 PR 1): a song rebuilt from someone's audio carries a permanent
`reverse` marker in meta.json. Clear refuses it without a licence stated at submission; auto-clear never takes it."""
import json

import pytest

from dj import autoclear, djtools, library, rendercache, restore, station, stationdb
from dj.djtools import Caller, DjTools
from tests.conftest import AUTHOR, IMAGE_ID, PROV, WavRender, song_json
from tests.test_autoclear import DPROV, DJ, Render, cache, on, render, st  # noqa: F401  (st is a fixture)
from tests.test_library_api import call, env, who  # noqa: F401  (env is a fixture)
from tests.test_station import Sink

NO_LICENCE = {"licence": None, "source": "x.wav"}
LICENCE = {"licence": "own work", "licence_note": "I wrote it", "source": "x.wav"}


def recreate(lib, sid, reverse, prov=DPROV, author=DJ):
    lib.create_song(song_json(sid), {"song.py": sid.encode()}, author, prov, reverse=reverse)


def test_clear_is_refused_for_every_caller_without_a_licence(lib):
    recreate(lib, "r1", NO_LICENCE)
    with pytest.raises(library.ReverseNoLicence):
        lib.clear("r1", 1, "user:7")
    with pytest.raises(library.ReverseNoLicence):
        lib.clear("r1", 1, autoclear.ACTOR)
    assert lib.clearance_events("r1") == [] and not lib.is_cleared("r1", 1)
    recreate(lib, "r2", {"licence": "  "})                       # blank is not a licence
    with pytest.raises(library.ReverseNoLicence):
        lib.clear("r2", 1, "user:7")


def test_licensed_recreation_is_cleared_by_a_person(lib):
    recreate(lib, "r1", LICENCE)
    lib.clear("r1", 1, "user:7")
    assert lib.is_cleared("r1", 1)


def test_unmarked_song_clears_as_before(lib):
    lib.create_song(song_json("p"), {"song.py": b"x"}, AUTHOR, PROV)
    lib.clear("p", 1, "user:7")
    assert lib.is_cleared("p", 1) and "reverse" not in lib.meta("p")


def test_http_clear_answers_409_reverse_no_licence(env):
    lib, rc, base = env
    recreate(lib, "r1", NO_LICENCE)
    rc.get_or_render("r1", 1)
    code, body, _ = call(base + "/library/songs/r1/revisions/1/clear", "POST", {}, who())
    assert code == 409 and json.loads(body)["error"] == "reverse_no_licence"
    assert lib.clearance_events("r1") == []
    recreate(lib, "r2", LICENCE)
    rc.get_or_render("r2", 1)
    assert call(base + "/library/songs/r2/revisions/1/clear", "POST", {}, who())[0] == 200


def test_unlicensed_recreation_stays_pending_under_scope_all_even_after_an_original_cc0_revision(lib, st):
    on(lib, "all")
    recreate(lib, "r1", NO_LICENCE)
    assert render(lib, st, "r1")["state"] == "done"
    assert not lib.is_cleared("r1", 1)
    tools = DjTools(lib, None, st, None)
    out = tools.add_revision(Caller("dj", "r9"), "r1", {"song.py": "y"},
                             provenance={"kind": "original", "licence": "CC0"})
    assert out["revision"] == 2 and "reverse" in lib.meta("r1")      # add_revision keeps the marker
    assert render(lib, st, "r1", 2)["state"] == "done"
    assert not lib.is_cleared("r1", 2) and lib.clearance_events("r1") == []
    v = autoclear.evaluate(lib, cache(lib), "r1", 2)
    assert v["eligible"] is False and "re-creation" in v["reason"]


def test_licensed_recreation_is_still_never_auto_cleared_but_a_person_can(lib, st):
    on(lib, "all")
    recreate(lib, "r1", LICENCE)
    render(lib, st, "r1")
    assert not lib.is_cleared("r1", 1)
    assert autoclear.evaluate(lib, cache(lib), "r1", 1)["eligible"] is False
    lib.clear("r1", 1, "user:7")
    assert lib.is_cleared("r1", 1)


def test_queue_song_says_not_cleared_for_an_unlicensed_recreation(lib, tmp_path):
    conn = stationdb.open_db(lib.data / "station.db")
    rc = rendercache.RenderCache(conn, lib, image_id=IMAGE_ID, render_fn=WavRender())
    s = station.Station(lib, conn, Sink(), rc=rc)
    recreate(lib, "r1", NO_LICENCE)
    rc.get_or_render("r1", 1)
    assert s.enqueue("r1", None, "end", None, "dj:r1")["error"] == "not_cleared"


def test_marker_survives_soft_delete_and_restore(lib):
    recreate(lib, "r1", NO_LICENCE)
    lib.soft_delete("r1", "user:7")
    lib.restore("r1", "user:7")
    assert lib.meta("r1")["reverse"] == NO_LICENCE
    with pytest.raises(library.ReverseNoLicence):
        lib.clear("r1", 1, "user:7")


def test_marker_survives_a_restore_from_git(lib, tmp_path):
    recreate(lib, "r1", NO_LICENCE)
    meta = json.loads((lib.song_dir("r1") / "meta.json").read_text())
    assert meta["reverse"] == NO_LICENCE                           # restore.py clones the library tree as-is
    fresh = library.Library(tmp_path / "again")
    (fresh.root / "songs").mkdir(parents=True)
    import shutil
    shutil.copytree(lib.song_dir("r1"), fresh.song_dir("r1"))
    with pytest.raises(library.ReverseNoLicence):
        fresh.clear("r1", 1, "user:7")
